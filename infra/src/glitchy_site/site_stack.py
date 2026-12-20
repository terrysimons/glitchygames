"""The site: a private S3 bucket behind CloudFront at play.glitchy.games.

Distribution 1 of the spec (Architecture): it serves ``SITE_HOSTS``, one apex domain, so one
CloudFront Free flat-rate plan covers it. Its redirect function sends glitchy.games and
www.glitchy.games to play.glitchy.games and gives directory URLs their index.html.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import aws_cdk
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as cloudfront_origins
from aws_cdk import aws_s3 as s3

from glitchy_site.hosting import (
    add_alias_records,
    certificate_for,
    redirect_function_association,
    web_acl_for,
)
from glitchy_site.settings import SITE_HOSTS

if TYPE_CHECKING:
    import constructs
    from aws_cdk import aws_route53 as route53

NONCURRENT_VERSION_DAYS = 7
"""How long an overwritten or deleted file's old version is kept, for rolling back a deploy.

Seven days (the owner, 2026-12-19), down from 30 when the browser games joined the site:
versions count toward the Free plan's 5 GB of S3, and a merge changes about 15 MB of engine
archives (the publisher skips unchanged files), at up to 10 merges a day: 30 days of that is
about 4.5 GB, a week about 1 GB. A bad deploy is rolled back within days or published over by
the next merge.
"""

NOT_FOUND_PAGE = '/404.html'
"""The site's "not found" page (``src/website/404.html``)."""
ERROR_PAGE_CACHE_SECONDS = 60
"""How long CloudFront keeps an error answer: as briefly as a page, so a fixed link shows soon."""
# S3 answers a missing key with 403, as CloudFront's Origin Access Control may read objects but
# not list the bucket; 404 only if it ever may. Both show the not-found page, as a 404
MISSING_FILE_STATUSES = (403, 404)


class SiteStack(aws_cdk.Stack):
    """The site's bucket, certificate, distribution and DNS records.

    Attributes:
        bucket: The site's files (written by ``glitchy_site.publish``).
        distribution: The distribution serving them.

    """

    def __init__(
        self,
        scope: constructs.Construct,
        construct_id: str,
        *,
        zone: route53.IHostedZone,
        **kwargs: Any,
    ) -> None:
        """Build the site.

        Args:
            scope: The app.
            construct_id: The stack's name.
            zone: The glitchy.games zone.
            **kwargs: Passed to ``aws_cdk.Stack`` (its ``env``).

        """
        super().__init__(scope, construct_id, **kwargs)
        self.bucket = s3.Bucket(
            self,
            'Bucket',
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            versioned=True,
            lifecycle_rules=[
                s3.LifecycleRule(
                    noncurrent_version_expiration=aws_cdk.Duration.days(NONCURRENT_VERSION_DAYS),
                    # A deleted file leaves a delete marker; once its old versions have expired
                    # the marker is all that is left, and this removes it
                    expired_object_delete_marker=True,
                )
            ],
            removal_policy=aws_cdk.RemovalPolicy.RETAIN,
        )
        self.distribution = cloudfront.Distribution(
            self,
            'Distribution',
            default_behavior=cloudfront.BehaviorOptions(
                origin=cloudfront_origins.S3BucketOrigin.with_origin_access_control(self.bucket),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                # gzip and brotli; honours the Cache-Control the publisher sets on each file
                cache_policy=cloudfront.CachePolicy.CACHING_OPTIMIZED,
                compress=True,
                # HSTS and the other standard headers; no COOP/COEP, which would block PyScript
                # from pyscript.net (spec, CloudFront (site))
                response_headers_policy=cloudfront.ResponseHeadersPolicy.SECURITY_HEADERS,
                function_associations=[redirect_function_association(self)],
            ),
            domain_names=list(SITE_HOSTS),
            certificate=certificate_for(self, zone=zone, host_names=SITE_HOSTS),
            default_root_object='index.html',
            error_responses=[
                cloudfront.ErrorResponse(
                    http_status=status,
                    response_http_status=404,
                    response_page_path=NOT_FOUND_PAGE,
                    ttl=aws_cdk.Duration.seconds(ERROR_PAGE_CACHE_SECONDS),
                )
                for status in MISSING_FILE_STATUSES
            ],
            http_version=cloudfront.HttpVersion.HTTP2_AND_3,
            web_acl_id=web_acl_for(self, name='glitchy-games-site').attr_arn,
            comment='play.glitchy.games (glitchy.games and www redirect here)',
        )
        add_alias_records(self, zone=zone, host_names=SITE_HOSTS, distribution=self.distribution)
        aws_cdk.CfnOutput(self, 'SiteBucketName', value=self.bucket.bucket_name)
        aws_cdk.CfnOutput(self, 'SiteDistributionId', value=self.distribution.distribution_id)
