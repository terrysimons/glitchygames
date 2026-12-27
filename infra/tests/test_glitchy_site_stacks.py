"""The CDK stacks synthesize the spec's AWS setup.

Spec: docs/specs/2026-10-27-glitchy-games-website-design.md.
"""

from __future__ import annotations

import dataclasses
import operator
import re
from pathlib import Path

import aws_cdk
import pytest
from aws_cdk.assertions import Match, Template
from cdk_context import project_context

from glitchy_site.app import build_app, main
from glitchy_site.dns_zones_stack import DnsZonesStack
from glitchy_site.redirect_function import REDIRECT_FUNCTION_PATH
from glitchy_site.redirect_stack import GlitchygamesAiRedirectStack
from glitchy_site.settings import (
    MissingSettingError,
    WrongAccountError,
    expected_account_from_environment,
)
from glitchy_site.site_stack import SiteStack

TEST_ENVIRONMENT = aws_cdk.Environment(account='123456789012', region='us-east-1')
WEBSITE_DIRECTORY = Path(__file__).resolve().parents[2] / 'src' / 'website'


def zones_stack(*, app: aws_cdk.App) -> DnsZonesStack:
    """Return the DNS zones stack, built in the test account."""
    return DnsZonesStack(app, 'GlitchyGamesDnsZones', env=TEST_ENVIRONMENT)


def test_the_zones_stack_holds_both_zones_and_names_their_servers():
    """Both domains get a zone, each zone's name servers are an output, and no other records.

    The Namecheap email-forwarding records (MX, SPF) are deliberately not copied: the owner
    uses no email at these domains yet (spec, Risks).
    """
    template = Template.from_stack(zones_stack(app=aws_cdk.App(context=project_context())))

    template.resource_count_is('AWS::Route53::HostedZone', 2)
    template.has_resource_properties('AWS::Route53::HostedZone', {'Name': 'glitchy.games.'})
    template.has_resource_properties('AWS::Route53::HostedZone', {'Name': 'glitchygames.ai.'})
    template.resource_count_is('AWS::Route53::RecordSet', 0)
    assert template.find_outputs('GlitchyGamesNameServers')
    assert template.find_outputs('GlitchygamesAiNameServers')


def test_the_zones_outlive_their_stack():
    """Deleting the stack keeps the zones: their name servers are set at Namecheap."""
    template = Template.from_stack(zones_stack(app=aws_cdk.App(context=project_context())))

    zones = template.find_resources('AWS::Route53::HostedZone')
    assert {zone['DeletionPolicy'] for zone in zones.values()} == {'Retain'}


SITE_HOST_NAMES = ['play.glitchy.games', 'glitchy.games', 'www.glitchy.games']
GLITCHYGAMES_AI_HOST_NAMES = ['glitchygames.ai', 'www.glitchygames.ai']
# AWS's managed policies, by their fixed ids
SECURITY_HEADERS_POLICY_ID = '67f7725c-6f97-4210-82d7-5512b31e9d03'
CACHING_OPTIMIZED_POLICY_ID = '658327ea-f89d-4fab-a63d-7e88639e58f6'


@dataclasses.dataclass(frozen=True, kw_only=True)
class SiteTemplates:
    """The synthesized templates of the site and the glitchygames.ai redirect."""

    site: Template
    redirect: Template


def site_templates() -> SiteTemplates:
    """Build the zones, site and redirect stacks in one app and return the two templates."""
    app = aws_cdk.App(context=project_context())
    zones = zones_stack(app=app)
    site = SiteStack(app, 'GlitchyGamesSite', zone=zones.glitchy_games_zone, env=TEST_ENVIRONMENT)
    redirect = GlitchygamesAiRedirectStack(
        app, 'GlitchyGamesAiRedirect', zone=zones.glitchygames_ai_zone, env=TEST_ENVIRONMENT
    )
    return SiteTemplates(site=Template.from_stack(site), redirect=Template.from_stack(redirect))


def only_resource(*, template: Template, resource_type: str) -> dict:
    """Return the template's one resource of a type, failing when there are none or several."""
    resources = template.find_resources(resource_type)
    assert len(resources) == 1, f'{len(resources)} {resource_type} resources'
    return next(iter(resources.values()))


def distribution_config(*, template: Template) -> dict:
    """Return the template's one distribution's configuration."""
    distribution = only_resource(template=template, resource_type='AWS::CloudFront::Distribution')
    return distribution['Properties']['DistributionConfig']


def test_the_site_bucket_is_private_and_versioned():
    """Only CloudFront reads the bucket; old versions go after 7 days, then their delete markers.

    Versions are for rolling a bad deploy back within days (the next merge publishes over it in
    any case), and they count toward the Free plan's 5 GB of S3: about 15 MB of engine archives
    change per merge, at up to 10 merges a day.
    """
    bucket = only_resource(template=site_templates().site, resource_type='AWS::S3::Bucket')

    properties = bucket['Properties']
    assert properties['PublicAccessBlockConfiguration'] == {
        'BlockPublicAcls': True,
        'BlockPublicPolicy': True,
        'IgnorePublicAcls': True,
        'RestrictPublicBuckets': True,
    }
    assert properties['VersioningConfiguration'] == {'Status': 'Enabled'}
    assert properties['LifecycleConfiguration']['Rules'] == [
        {
            'ExpiredObjectDeleteMarker': True,
            'NoncurrentVersionExpiration': {'NoncurrentDays': 7},
            'Status': 'Enabled',
        }
    ]
    assert bucket['DeletionPolicy'] == 'Retain'


def test_a_missing_file_gets_the_sites_404_page():
    """S3 answers a missing key with 403 (CloudFront may not list the bucket): shown as 404.

    Without this a visitor saw S3's AccessDenied XML. The page is src/website/404.html, kept
    briefly in the cache so a fixed link shows within a minute.
    """
    config = distribution_config(template=site_templates().site)

    assert sorted(config['CustomErrorResponses'], key=operator.itemgetter('ErrorCode')) == [
        {
            'ErrorCachingMinTTL': 60,
            'ErrorCode': status,
            'ResponseCode': 404,
            'ResponsePagePath': '/404.html',
        }
        for status in (403, 404)
    ]
    assert (WEBSITE_DIRECTORY / '404.html').is_file()


def test_the_site_distribution_serves_the_three_glitchy_games_names():
    """Distribution 1: one apex (one Free plan), HTTPS only, index.html at the root."""
    config = distribution_config(template=site_templates().site)

    assert config['Aliases'] == SITE_HOST_NAMES
    assert config['DefaultCacheBehavior']['ViewerProtocolPolicy'] == 'redirect-to-https'
    assert config['DefaultCacheBehavior']['CachePolicyId'] == CACHING_OPTIMIZED_POLICY_ID
    assert config['DefaultCacheBehavior']['Compress'] is True
    assert config['DefaultRootObject'] == 'index.html'
    assert config['HttpVersion'] == 'http2and3'


def test_the_redirect_distribution_serves_the_glitchygames_ai_names():
    """Distribution 2: the second apex, HTTPS only."""
    config = distribution_config(template=site_templates().redirect)

    assert config['Aliases'] == GLITCHYGAMES_AI_HOST_NAMES
    assert config['DefaultCacheBehavior']['ViewerProtocolPolicy'] == 'redirect-to-https'


def test_the_site_reaches_s3_through_origin_access_control_only():
    """OAC, never an origin access identity (a flat-rate plan refuses OAI); no real-time logs."""
    templates = site_templates()

    templates.site.resource_count_is('AWS::CloudFront::OriginAccessControl', 1)
    for template in (templates.site, templates.redirect):
        template.resource_count_is('AWS::CloudFront::CloudFrontOriginAccessIdentity', 0)
        template.resource_count_is('AWS::CloudFront::RealtimeLogConfig', 0)


def test_each_distribution_has_its_own_function():
    """Each distribution runs the redirect code from its own Function, as a viewer request.

    A function already associated with another distribution can't be used on a flat-rate plan.
    """
    templates = site_templates()

    for template in (templates.site, templates.redirect):
        functions = template.find_resources('AWS::CloudFront::Function')
        assert len(functions) == 1
        ((function_id, function),) = functions.items()
        assert function['Properties']['FunctionConfig']['Runtime'] == 'cloudfront-js-2.0'
        assert function['Properties']['FunctionCode'] == REDIRECT_FUNCTION_PATH.read_text(
            encoding='utf-8'
        )
        associations = distribution_config(template=template)['DefaultCacheBehavior'][
            'FunctionAssociations'
        ]
        assert associations == [
            {
                'EventType': 'viewer-request',
                'FunctionARN': {'Fn::GetAtt': [function_id, 'FunctionARN']},
            }
        ]


def test_the_site_sends_no_cross_origin_isolation_headers():
    """AWS's managed security headers (HSTS among them); no custom policy, so no COEP.

    COEP would block PyScript, which loads from pyscript.net (spec, CloudFront (site)).
    """
    templates = site_templates()

    config = distribution_config(template=templates.site)
    assert config['DefaultCacheBehavior']['ResponseHeadersPolicyId'] == SECURITY_HEADERS_POLICY_ID
    for template in (templates.site, templates.redirect):
        template.resource_count_is('AWS::CloudFront::ResponseHeadersPolicy', 0)


def test_every_host_has_ipv4_and_ipv6_alias_records():
    """A and AAAA alias records for each host, in its own domain's zone."""
    templates = site_templates()

    for template, host_names in (
        (templates.site, SITE_HOST_NAMES),
        (templates.redirect, GLITCHYGAMES_AI_HOST_NAMES),
    ):
        records = template.find_resources('AWS::Route53::RecordSet')
        named = sorted(
            (record['Properties']['Name'], record['Properties']['Type'])
            for record in records.values()
        )
        assert named == sorted(
            (f'{host_name}.', record_type)
            for host_name in host_names
            for record_type in ('A', 'AAAA')
        )
        for record in records.values():
            assert 'AliasTarget' in record['Properties']


def test_the_certificates_cover_exactly_their_hosts():
    """One DNS-validated certificate per distribution, naming exactly that distribution's hosts."""
    templates = site_templates()

    for template, host_names in (
        (templates.site, SITE_HOST_NAMES),
        (templates.redirect, GLITCHYGAMES_AI_HOST_NAMES),
    ):
        certificate = only_resource(
            template=template, resource_type='AWS::CertificateManager::Certificate'
        )
        properties = certificate['Properties']
        assert [properties['DomainName'], *properties.get('SubjectAlternativeNames', [])] == (
            host_names
        )
        assert properties['ValidationMethod'] == 'DNS'


def test_the_site_stack_names_its_bucket_and_distribution():
    """The publisher finds the bucket and distribution through these outputs."""
    template = site_templates().site

    assert template.find_outputs('SiteBucketName')
    assert template.find_outputs('SiteDistributionId')


COMPLETE_CONTEXT = {
    'budget_alert_email': 'owner@example.com',
    'circleci_organization_id': 'organization-id',
    'circleci_project_id': 'project-id',
}
CIRCLECI_ISSUER = 'oidc.circleci.com/org/organization-id'
# Every role CircleCI assumes trusts exactly this: the organization's audience, this project's
# jobs building main of this repository, and a sub naming one ref (no crafted branch)
MAIN_BRANCH_TRUST_CONDITION = {
    'StringEquals': {f'{CIRCLECI_ISSUER}:aud': 'organization-id'},
    'StringLike': {
        f'{CIRCLECI_ISSUER}:sub': (
            'org/organization-id/project/project-id/user/*'
            '/vcs-origin/github.com/terrysimons/glitchygames/vcs-ref/refs/heads/main'
        )
    },
    'StringNotLike': {f'{CIRCLECI_ISSUER}:sub': '*/vcs-ref/*/vcs-ref/*'},
}


def built_app(*, context: dict[str, str]) -> aws_cdk.App:
    """Return an app with every stack built for the test account."""
    app = aws_cdk.App(context=project_context(**context))
    build_app(app=app, account='123456789012', expected_account='123456789012')
    return app


def stack_template(*, app: aws_cdk.App, stack_name: str) -> Template:
    """Return one of the app's stacks' template."""
    stack = app.node.find_child(stack_name)
    assert isinstance(stack, aws_cdk.Stack)
    return Template.from_stack(stack)


def test_the_app_builds_six_stacks_in_us_east_1():
    """Zones, site, redirect, deploy role, budget and performance data, all in us-east-1."""
    assembly = built_app(context=COMPLETE_CONTEXT).synth()

    stacks = {stack.stack_name: stack.environment.region for stack in assembly.stacks}
    assert stacks == {
        'GlitchyGamesDnsZones': 'us-east-1',
        'GlitchyGamesSite': 'us-east-1',
        'GlitchyGamesAiRedirect': 'us-east-1',
        'GlitchyGamesSiteDeployRole': 'us-east-1',
        'GlitchyGamesBudget': 'us-east-1',
        'GlitchyGamesPerformanceData': 'us-east-1',
    }


def test_the_app_refuses_to_build_without_the_budget_email():
    """No budget without its subscriber: the build stops naming GLITCHY_SITE_BUDGET_EMAIL."""
    context = {key: value for key, value in COMPLETE_CONTEXT.items() if key != 'budget_alert_email'}

    with pytest.raises(MissingSettingError, match='GLITCHY_SITE_BUDGET_EMAIL'):
        built_app(context=context)


def test_circleci_is_an_identity_provider_for_this_organization():
    """AWS trusts tokens CircleCI issues for the organization, with the organization as audience."""
    template = stack_template(
        app=built_app(context=COMPLETE_CONTEXT), stack_name='GlitchyGamesSiteDeployRole'
    )

    provider = only_resource(template=template, resource_type='AWS::IAM::OIDCProvider')
    assert provider['Properties']['Url'] == f'https://{CIRCLECI_ISSUER}'
    assert provider['Properties']['ClientIdList'] == ['organization-id']


def test_the_deploy_role_trusts_only_this_projects_main_branch():
    """Only jobs of this project, building main of this repository, may assume the role.

    A V2 token's ``sub`` names the repository and ref
    (``org/<org>/project/<project>/user/<user>/vcs-origin/<origin>/vcs-ref/<ref>``), so IAM
    itself refuses another branch's job, whatever its configuration says.
    """
    template = stack_template(
        app=built_app(context=COMPLETE_CONTEXT), stack_name='GlitchyGamesSiteDeployRole'
    )

    role = only_resource(template=template, resource_type='AWS::IAM::Role')
    assert role['Properties']['RoleName'] == 'glitchy-games-site-deploy'
    (statement,) = role['Properties']['AssumeRolePolicyDocument']['Statement']
    assert statement['Action'] == 'sts:AssumeRoleWithWebIdentity'
    assert statement['Condition'] == MAIN_BRANCH_TRUST_CONDITION


def iam_wildcard_matches(*, pattern: str, value: str) -> bool:
    """Return whether IAM's ``StringLike`` would match ``value`` against ``pattern``.

    IAM's ``*`` matches any run of characters, ``/`` included, and ``?`` exactly one; every
    other character is literal. The pattern is translated to a regular expression rather than
    given to ``fnmatch``, whose ``[...]`` sets IAM does not have.
    """
    expression = ''.join(
        '.*' if character == '*' else '.' if character == '?' else re.escape(character)
        for character in pattern
    )
    return re.fullmatch(expression, value, flags=re.DOTALL) is not None


def trust_conditions_allow(
    *, conditions: dict[str, dict[str, str]], claims: dict[str, str]
) -> bool:
    """Return whether a trust statement's conditions allow a token with these claims.

    Every operator must hold (IAM ands them); an operator this evaluator does not know fails
    the test rather than being skipped.

    Raises:
        AssertionError: The conditions use an operator this evaluator does not know.
    """
    evaluators = {
        'StringEquals': operator.eq,
        'StringLike': lambda pattern, value: iam_wildcard_matches(pattern=pattern, value=value),
        'StringNotLike': lambda pattern, value: (
            not iam_wildcard_matches(pattern=pattern, value=value)
        ),
    }
    for condition_operator, keys in conditions.items():
        if condition_operator not in evaluators:
            message = f'The evaluator does not know the condition operator {condition_operator}'
            raise AssertionError(message)
        for key, pattern in keys.items():
            if not evaluators[condition_operator](pattern, claims[key]):
                return False
    return True


def circleci_trust_statements() -> dict[str, dict]:
    """Return the trust statement of every role CircleCI assumes, by role name."""
    app = built_app(context=COMPLETE_CONTEXT)
    statements = {}
    for stack_name in ('GlitchyGamesSiteDeployRole', 'GlitchyGamesPerformanceData'):
        template = stack_template(app=app, stack_name=stack_name)
        for role in template.find_resources('AWS::IAM::Role').values():
            (statement,) = role['Properties']['AssumeRolePolicyDocument']['Statement']
            statements[role['Properties']['RoleName']] = statement
    return statements


MAIN_BRANCH_SUBJECT = (
    'org/organization-id/project/project-id/user/user-id'
    '/vcs-origin/github.com/terrysimons/glitchygames/vcs-ref/refs/heads/main'
)


@pytest.mark.parametrize(
    ('subject', 'allowed'),
    [
        pytest.param(MAIN_BRANCH_SUBJECT, True, id='main'),
        pytest.param(
            'org/organization-id/project/project-id/user/user-id'
            '/vcs-origin/github.com/terrysimons/glitchygames/vcs-ref/refs/heads/x'
            '/vcs-origin/github.com/terrysimons/glitchygames/vcs-ref/refs/heads/main',
            False,
            id='crafted-branch-ending-in-main',
        ),
        pytest.param(
            MAIN_BRANCH_SUBJECT.replace('refs/heads/main', 'refs/heads/feature'),
            False,
            id='another-branch',
        ),
        pytest.param(
            MAIN_BRANCH_SUBJECT.replace('refs/heads/main', 'refs/pull/1/head'),
            False,
            id='pull-request',
        ),
        pytest.param(
            MAIN_BRANCH_SUBJECT.replace('project/project-id', 'project/another-project-id'),
            False,
            id='another-project',
        ),
        pytest.param(
            MAIN_BRANCH_SUBJECT.replace(
                'github.com/terrysimons/glitchygames', 'github.com/someone-else/glitchygames'
            ),
            False,
            id='another-vcs-origin',
        ),
    ],
)
def test_every_circleci_role_trusts_only_main_branch_subjects(*, subject: str, allowed: bool):
    """Evaluated as IAM evaluates them, the trust conditions admit only this project's main.

    IAM's ``*`` spans ``/``, so the pattern alone would let a branch named
    ``x/vcs-origin/<this repository>/vcs-ref/refs/heads/main`` through
    (bugs/2026-12-13-circleci-trust-sub-wildcard-matches-crafted-branch.md).
    """
    statements = circleci_trust_statements()
    assert sorted(statements) == [
        'glitchy-games-site-deploy',
        'glitchygames-performance-read',
        'glitchygames-performance-write',
    ]
    claims = {f'{CIRCLECI_ISSUER}:aud': 'organization-id', f'{CIRCLECI_ISSUER}:sub': subject}

    for role_name, statement in statements.items():
        assert (
            trust_conditions_allow(conditions=statement['Condition'], claims=claims) is allowed
        ), role_name


def test_an_existing_circleci_provider_is_reused():
    """An account that already trusts CircleCI keeps its provider: IAM allows one per URL."""
    existing_arn = 'arn:aws:iam::123456789012:oidc-provider/oidc.circleci.com/org/organization-id'
    template = stack_template(
        app=built_app(context={**COMPLETE_CONTEXT, 'circleci_oidc_provider_arn': existing_arn}),
        stack_name='GlitchyGamesSiteDeployRole',
    )

    template.resource_count_is('AWS::IAM::OIDCProvider', 0)
    role = only_resource(template=template, resource_type='AWS::IAM::Role')
    (statement,) = role['Properties']['AssumeRolePolicyDocument']['Statement']
    assert statement['Principal'] == {'Federated': existing_arn}


def test_each_distribution_has_its_own_web_acl():
    """A flat-rate plan needs a WAF web ACL on its distribution, one no other distribution uses.

    It is in the stacks, so a later deploy never detaches the one the plan requires. It allows
    by default and stays within the Free plan's 5 rules.
    """
    templates = site_templates()

    for template in (templates.site, templates.redirect):
        web_acls = template.find_resources('AWS::WAFv2::WebACL')
        assert len(web_acls) == 1
        ((web_acl_id, web_acl),) = web_acls.items()
        properties = web_acl['Properties']
        assert properties['Scope'] == 'CLOUDFRONT'
        assert properties['DefaultAction'] == {'Allow': {}}
        assert len(properties['Rules']) <= 5
        assert distribution_config(template=template)['WebACLId'] == {
            'Fn::GetAtt': [web_acl_id, 'Arn']
        }


def test_the_deploy_role_may_only_publish_the_site():
    """List and write the site bucket, invalidate its distribution, read its stack: nothing else."""
    template = stack_template(
        app=built_app(context=COMPLETE_CONTEXT), stack_name='GlitchyGamesSiteDeployRole'
    )

    policy = only_resource(template=template, resource_type='AWS::IAM::Policy')
    statements = policy['Properties']['PolicyDocument']['Statement']
    actions = sorted(
        action
        for statement in statements
        for action in (
            statement['Action'] if isinstance(statement['Action'], list) else [statement['Action']]
        )
    )
    assert actions == [
        'cloudformation:DescribeStacks',
        'cloudfront:CreateInvalidation',
        's3:DeleteObject',
        's3:ListBucket',
        's3:PutObject',
    ]
    for statement in statements:
        assert statement['Effect'] == 'Allow'
        assert statement['Resource'] != '*'
    assert template.find_outputs('DeployRoleArn')


def test_the_budget_emails_the_owner_at_ten_dollars():
    """$10 a month, an email when the actual or the forecast spend passes it."""
    template = stack_template(
        app=built_app(context=COMPLETE_CONTEXT), stack_name='GlitchyGamesBudget'
    )

    budget = only_resource(template=template, resource_type='AWS::Budgets::Budget')
    properties = budget['Properties']
    assert properties['Budget']['BudgetType'] == 'COST'
    assert properties['Budget']['TimeUnit'] == 'MONTHLY'
    assert properties['Budget']['BudgetLimit'] == {'Amount': 10, 'Unit': 'USD'}
    notifications = sorted(
        (
            entry['Notification']['NotificationType'],
            entry['Notification']['ComparisonOperator'],
            entry['Notification']['Threshold'],
            entry['Notification']['ThresholdType'],
            tuple(
                (subscriber['SubscriptionType'], subscriber['Address'])
                for subscriber in entry['Subscribers']
            ),
        )
        for entry in properties['NotificationsWithSubscribers']
    )
    assert notifications == [
        ('ACTUAL', 'GREATER_THAN', 100, 'PERCENTAGE', (('EMAIL', 'owner@example.com'),)),
        ('FORECASTED', 'GREATER_THAN', 100, 'PERCENTAGE', (('EMAIL', 'owner@example.com'),)),
    ]


def test_the_app_refuses_another_account():
    """A CLI signed in to the wrong account stops the build, and the message prints no number."""
    app = aws_cdk.App(context=project_context(**COMPLETE_CONTEXT))

    with pytest.raises(WrongAccountError, match='GLITCHYGAMES_AWS_ACCOUNT_ID') as refusal:
        build_app(app=app, account='123456789012', expected_account='210987654321')

    assert '--profile glitchygames' in str(refusal.value)
    assert '123456789012' not in str(refusal.value)
    assert '210987654321' not in str(refusal.value)
    assert app.node.children == []


@pytest.mark.parametrize('environment', [{}, {'GLITCHYGAMES_AWS_ACCOUNT_ID': ''}])
def test_the_expected_account_is_required(environment: dict[str, str]):
    """No expected account (absent or empty), no build: the refusal names the variable."""
    with pytest.raises(MissingSettingError, match='GLITCHYGAMES_AWS_ACCOUNT_ID'):
        expected_account_from_environment(environment=environment)


def test_main_builds_every_stack_in_the_clis_account(
    *, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    """main() builds for CDK_DEFAULT_ACCOUNT when GLITCHYGAMES_AWS_ACCOUNT_ID names it.

    The CDK CLI hands the app its context and output folder through the environment of the
    jsii kernel, which started before this test could set them; the App the test gives main()
    carries both instead.
    """
    expected_stack_names = {
        stack.stack_name for stack in built_app(context=COMPLETE_CONTEXT).synth().stacks
    }
    cdk_app = aws_cdk.App
    monkeypatch.setattr(
        aws_cdk,
        'App',
        lambda: cdk_app(context=project_context(**COMPLETE_CONTEXT), outdir=str(tmp_path)),
    )
    monkeypatch.setenv('CDK_DEFAULT_ACCOUNT', '123456789012')
    monkeypatch.setenv('GLITCHYGAMES_AWS_ACCOUNT_ID', '123456789012')

    main()

    assembly = aws_cdk.cx_api.CloudAssembly(str(tmp_path))
    assert {stack.environment.account for stack in assembly.stacks} == {'123456789012'}
    assert {stack.stack_name for stack in assembly.stacks} == expected_stack_names


def test_main_refuses_a_cli_signed_in_to_another_account(*, monkeypatch: pytest.MonkeyPatch):
    """main() stops when CDK_DEFAULT_ACCOUNT is not GLITCHYGAMES_AWS_ACCOUNT_ID's account."""
    monkeypatch.setenv('CDK_DEFAULT_ACCOUNT', '123456789012')
    monkeypatch.setenv('GLITCHYGAMES_AWS_ACCOUNT_ID', '210987654321')

    with pytest.raises(WrongAccountError, match='GLITCHYGAMES_AWS_ACCOUNT_ID'):
        main()


def test_main_refuses_without_the_expected_account(*, monkeypatch: pytest.MonkeyPatch):
    """main() stops naming GLITCHYGAMES_AWS_ACCOUNT_ID when the variable is not set."""
    monkeypatch.setenv('CDK_DEFAULT_ACCOUNT', '123456789012')
    monkeypatch.delenv('GLITCHYGAMES_AWS_ACCOUNT_ID', raising=False)

    with pytest.raises(MissingSettingError, match='GLITCHYGAMES_AWS_ACCOUNT_ID'):
        main()


def test_the_performance_bucket_is_private_versioned_and_kept():
    """The performance bucket is generated-name, private, encrypted, versioned and retained."""
    template = stack_template(
        app=built_app(context=COMPLETE_CONTEXT), stack_name='GlitchyGamesPerformanceData'
    )

    buckets = template.find_resources('AWS::S3::Bucket')
    bucket = only_resource(template=template, resource_type='AWS::S3::Bucket')
    properties = bucket['Properties']
    assert 'BucketName' not in properties
    assert properties['PublicAccessBlockConfiguration'] == {
        'BlockPublicAcls': True,
        'BlockPublicPolicy': True,
        'IgnorePublicAcls': True,
        'RestrictPublicBuckets': True,
    }
    assert properties['OwnershipControls'] == {
        'Rules': [{'ObjectOwnership': 'BucketOwnerEnforced'}]
    }
    encryption = properties['BucketEncryption']['ServerSideEncryptionConfiguration']
    assert encryption == [{'ServerSideEncryptionByDefault': {'SSEAlgorithm': 'AES256'}}]
    assert properties['VersioningConfiguration'] == {'Status': 'Enabled'}
    assert {'NoncurrentVersionExpiration': {'NoncurrentDays': 90}, 'Status': 'Enabled'} in (
        properties['LifecycleConfiguration']['Rules']
    )
    assert bucket['DeletionPolicy'] == 'Retain'
    outputs = template.find_outputs('PerformanceBucketName')
    assert outputs['PerformanceBucketName']['Value'] == {'Ref': next(iter(buckets))}
    assert 'GLITCHYGAMES_PERFORMANCE_BUCKET' in outputs['PerformanceBucketName']['Description']
    template.has_resource_properties(
        'AWS::S3::BucketPolicy',
        {
            'PolicyDocument': {
                'Statement': Match.array_with([
                    Match.object_like({
                        'Effect': 'Deny',
                        'Condition': {'Bool': {'aws:SecureTransport': 'false'}},
                    })
                ])
            }
        },
    )


PERFORMANCE_STACK = 'GlitchyGamesPerformanceData'
PERFORMANCE_ROLE_NAMES = ['glitchygames-performance-read', 'glitchygames-performance-write']


def performance_role_statements(*, template: Template, role_name: str) -> tuple[str, list[dict]]:
    """Return the role's logical ID and the statements of the policy attached to it."""
    (role_id,) = [
        logical_id
        for logical_id, role in template.find_resources('AWS::IAM::Role').items()
        if role['Properties']['RoleName'] == role_name
    ]
    (policy,) = [
        policy
        for policy in template.find_resources('AWS::IAM::Policy').values()
        if policy['Properties']['Roles'] == [{'Ref': role_id}]
    ]
    return role_id, policy['Properties']['PolicyDocument']['Statement']


def as_list(value: str | list[str]) -> list[str]:
    """Return an IAM Action or Resource value as a list."""
    return [value] if isinstance(value, str) else value


def test_both_performance_roles_trust_only_this_projects_main_branch():
    """Both roles trust the same main-branch jobs of this project as the deploy role.

    With no existing provider, the principal is the deploy-role stack's provider, read across
    stacks from the output CDK publishes for it.
    """
    app = built_app(context=COMPLETE_CONTEXT)
    template = stack_template(app=app, stack_name=PERFORMANCE_STACK)
    deploy_role_template = stack_template(app=app, stack_name='GlitchyGamesSiteDeployRole')
    (provider_id,) = deploy_role_template.find_resources('AWS::IAM::OIDCProvider')

    roles = template.find_resources('AWS::IAM::Role')
    assert (
        sorted(role['Properties']['RoleName'] for role in roles.values()) == PERFORMANCE_ROLE_NAMES
    )
    for role in roles.values():
        (statement,) = role['Properties']['AssumeRolePolicyDocument']['Statement']
        assert statement['Effect'] == 'Allow'
        assert statement['Action'] == 'sts:AssumeRoleWithWebIdentity'
        assert statement['Condition'] == MAIN_BRANCH_TRUST_CONDITION
        stack_output = statement['Principal']['Federated']['Fn::GetStackOutput']
        assert stack_output['StackName'] == 'GlitchyGamesSiteDeployRole'
        assert stack_output['Region'] == 'us-east-1'
        provider_output = deploy_role_template.find_outputs(stack_output['OutputName'])
        assert provider_output[stack_output['OutputName']]['Value'] == {'Ref': provider_id}


def bucket_resources(*, template: Template) -> tuple[dict, list[dict]]:
    """Return the bucket's ARN and its objects' ARN under each prefix, as CloudFormation says."""
    (bucket_id,) = template.find_resources('AWS::S3::Bucket')
    bucket_arn = {'Fn::GetAtt': [bucket_id, 'Arn']}
    return bucket_arn, [
        {'Fn::Join': ['', [bucket_arn, f'/{prefix}*']]} for prefix in ('replay-rows/', 'history/')
    ]


def test_the_read_role_reads_only_rows_and_history():
    """The read role lists the bucket and gets rows and history objects: nothing else."""
    template = stack_template(app=built_app(context=COMPLETE_CONTEXT), stack_name=PERFORMANCE_STACK)
    bucket_arn, (rows_arn, history_arn) = bucket_resources(template=template)

    _, statements = performance_role_statements(
        template=template, role_name='glitchygames-performance-read'
    )

    list_statement, get_statement = statements
    assert list_statement == {
        'Action': 's3:ListBucket',
        'Effect': 'Allow',
        'Resource': bucket_arn,
    }
    # CDK sorts a statement's resources, so their order is not the code's
    assert {key: value for key, value in get_statement.items() if key != 'Resource'} == {
        'Action': 's3:GetObject',
        'Effect': 'Allow',
    }
    assert sorted(get_statement['Resource'], key=repr) == sorted([rows_arn, history_arn], key=repr)


def test_the_write_role_reads_only_the_rows_so_a_retried_upload_can_compare():
    """The write role allows s3:GetObject on exactly the rows prefix (HeadObject needs it too).

    After a 412 the upload compares the stored row's checksum with the local body; without
    GetObject that comparison is a 403 and the row stays in the outbox.
    """
    template = stack_template(app=built_app(context=COMPLETE_CONTEXT), stack_name=PERFORMANCE_STACK)
    _, (rows_arn, history_arn) = bucket_resources(template=template)

    _, statements = performance_role_statements(
        template=template, role_name='glitchygames-performance-write'
    )

    read_statements = [
        statement for statement in statements if 's3:GetObject' in as_list(statement['Action'])
    ]
    assert read_statements == [{'Action': 's3:GetObject', 'Effect': 'Allow', 'Resource': rows_arn}]
    assert str(history_arn) not in str(read_statements)


def test_the_write_role_writes_rows_once_and_never_deletes():
    """The write role lists, reads rows, and puts rows only with If-None-Match: no delete."""
    template = stack_template(app=built_app(context=COMPLETE_CONTEXT), stack_name=PERFORMANCE_STACK)
    bucket_arn, (rows_arn, _) = bucket_resources(template=template)

    _, statements = performance_role_statements(
        template=template, role_name='glitchygames-performance-write'
    )

    assert statements == [
        {'Action': 's3:ListBucket', 'Effect': 'Allow', 'Resource': bucket_arn},
        {
            'Action': 's3:PutObject',
            'Effect': 'Allow',
            'Resource': rows_arn,
            'Condition': {'Null': {'s3:if-none-match': 'false'}},
        },
        {'Action': 's3:GetObject', 'Effect': 'Allow', 'Resource': rows_arn},
    ]
    allowed_actions = {
        action for statement in statements for action in as_list(statement['Action'])
    }
    assert allowed_actions == {'s3:ListBucket', 's3:PutObject', 's3:GetObject'}


def test_the_performance_roles_reuse_an_existing_circleci_provider():
    """An account that already trusts CircleCI keeps its provider for both roles."""
    existing_arn = 'arn:aws:iam::123456789012:oidc-provider/oidc.circleci.com/org/organization-id'
    template = stack_template(
        app=built_app(context={**COMPLETE_CONTEXT, 'circleci_oidc_provider_arn': existing_arn}),
        stack_name=PERFORMANCE_STACK,
    )

    template.resource_count_is('AWS::IAM::OIDCProvider', 0)
    roles = template.find_resources('AWS::IAM::Role')
    assert len(roles) == len(PERFORMANCE_ROLE_NAMES)
    for role in roles.values():
        (statement,) = role['Properties']['AssumeRolePolicyDocument']['Statement']
        assert statement['Principal'] == {'Federated': existing_arn}


def test_the_performance_stack_names_its_role_arns():
    """Each role's ARN is an output naming the CircleCI variable it goes in."""
    template = stack_template(app=built_app(context=COMPLETE_CONTEXT), stack_name=PERFORMANCE_STACK)

    for output_name, variable in (
        ('PerformanceReadRoleArn', 'PERFORMANCE_READ_ROLE_ARN'),
        ('PerformanceWriteRoleArn', 'PERFORMANCE_WRITE_ROLE_ARN'),
    ):
        outputs = template.find_outputs(output_name)
        assert variable in outputs[output_name]['Description']
        assert 'never in the public .circleci/config.yml' in outputs[output_name]['Description']
