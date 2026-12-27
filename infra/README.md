# The website's infrastructure (`infra/`)

`play.glitchy.games` is served from a private S3 bucket behind CloudFront, on CloudFront's Free
flat-rate plan. `glitchy.games`, `www.glitchy.games`, `glitchygames.ai` and
`www.glitchygames.ai` answer `301` to it. This directory is the AWS CDK app (Python) that builds
all of it, and the publisher that uploads the site. The why is in the design,
`docs/specs/2026-10-27-glitchy-games-website-design.md`; the record of building and first
deploying it is in the plan, `plans/2026-10-28-glitchy-games-website-implementation.md` (Task 8).

`infra/` is its own uv project with its own `uv.lock`, not a workspace member, so the engine's
lock never holds the CDK. Run everything from the repository root through the nox sessions below.

## What it deploys

Six stacks, all in us-east-1 (`glitchy_site.app`):

| Stack | What it holds | Outputs |
|---|---|---|
| `GlitchyGamesDnsZones` | The Route 53 hosted zones for `glitchy.games` and `glitchygames.ai` | Each zone's four name servers |
| `GlitchyGamesSite` | The versioned private bucket (old versions expire after 7 days, then their delete markers), Origin Access Control, certificate, distribution 1 (`play.` and the `glitchy.games` names; a missing file gets `/404.html` with status 404), its alias records | `SiteBucketName`, `SiteDistributionId` |
| `GlitchyGamesAiRedirect` | Distribution 2, for `glitchygames.ai` (a Free plan covers one apex domain), with its certificate and records | |
| `GlitchyGamesSiteDeployRole` | CircleCI as an OIDC provider, and a least-privilege role only this project's jobs on `main` can assume | `DeployRoleArn` |
| `GlitchyGamesBudget` | A $10 / month budget, emailing at actual and forecast spend | |
| `GlitchyGamesPerformanceData` | The engine's performance data: a private, versioned bucket (CloudFormation generates its name), and two roles only this project's jobs on `main` can assume | `PerformanceBucketName`, `PerformanceReadRoleArn`, `PerformanceWriteRoleArn` |

Each distribution runs the redirect CloudFront Function
(`infra/src/glitchy_site/functions/redirect_to_play.js`: every host but `play.glitchy.games` gets
a `301` with the path and query kept; directory URLs fetch their `index.html`) and has its own web
ACL, because a Free plan needs both unshared. The site itself is `src/website/` (its root, with
`404.html`) and the browser games at `/games/`: the games site
`python -m scripts.build_browser_bundle all` builds (`build/browser/site`), its index at
`/games/` and each game at `/games/<game>/`.

The domains stay registered at Namecheap; only their name servers point at Route 53.

## The nox sessions

```bash
nox -s infra-test                                   # pytest infra/tests + node --test 'infra/tests/functions/**/*.test.mjs' (no AWS)
GLITCHYGAMES_AWS_ACCOUNT_ID=... GLITCHY_SITE_BUDGET_EMAIL=... nox -s infra-diff -- --profile <profile>   # What a deploy would change
GLITCHYGAMES_AWS_ACCOUNT_ID=... GLITCHY_SITE_BUDGET_EMAIL=... nox -s infra-diff -- GlitchyGamesSite --profile <profile>
GLITCHYGAMES_AWS_ACCOUNT_ID=... GLITCHY_SITE_BUDGET_EMAIL=... nox -s infra-deploy -- GlitchyGamesDnsZones --profile <profile>
GLITCHYGAMES_AWS_ACCOUNT_ID=... GLITCHY_SITE_BUDGET_EMAIL=... nox -s infra-deploy -- --profile <profile>  # Every stack
nox -s site-publish                                 # src/website + build/browser/site at games/: upload what changed, delete stale files, invalidate /*
nox -s site-publish -- --dry-run                    # Print the plan for an empty bucket, change nothing (no AWS call)
nox -s site-publish -- --games DIR                  # Another games build (of HEAD) at games/
nox -s site-publish -- --without-games              # src/website alone: deletes the games from the bucket
nox -s site-publish -- --upload-all                 # Upload unchanged files too (after changing a Content-Type or Cache-Control)
```

- `infra-diff` and `infra-deploy` run the CDK CLI at the version the noxfile pins
  (`_AWS_CDK_CLI_VERSION`, through `npx`), and pass anything after `--` to it: stack names,
  `--profile`. `infra-deploy` stops for approval when a change widens IAM permissions. Naming
  a stack also deploys the stacks it depends on, unless `--exclusively` follows it.
- `GLITCHYGAMES_AWS_ACCOUNT_ID` is the AWS account the stacks belong to, and every CDK command
  that synthesizes the app (`infra-diff`, `infra-deploy`) needs it: the app refuses to
  synthesize without it, or when the CLI's account differs. Export it in `.envrc.local` (step 1
  of the performance data stack below), or set it in the command.
- `GLITCHY_SITE_BUDGET_EMAIL` is the budget alert's address. It is never written in the
  repository: set it in the command each time. Only the budget stack uses it, but the app needs
  it set to synthesize at all.
- `site-publish` uses boto3, which takes `AWS_PROFILE`, not a `--profile` option. It reads the
  bucket and distribution from the site stack's outputs, and refuses a missing, empty or
  index-less source before calling AWS, so a wrong path can't empty the site.
- **The games.** `site-publish` composes `src/website` with a games site at `games/`
  (`glitchy_site.games_site.compose_site`) and refuses, before any AWS call, a games site that
  is missing, unstamped (`site_build.json`), built from another commit than HEAD, or short a
  game its stamp lists: the same check (`games_site_problem`) the docs deploy runs before it
  copies the games into the docs as `play/`. The session passes HEAD as the publisher's
  `--commit` itself (a typed `--commit` is refused). Build the games first:
  `uv run python -m scripts.build_browser_bundle all` (needs the pygame-ce WebAssembly
  toolchain; `nox -s browser` explains it). A publish names its games or says
  `--without-games`, which deletes any games the bucket holds.
- **Only changed files are uploaded.** A file whose MD5 equals its key's ETag is skipped (the
  publisher uploads in one part, whose ETag is the MD5 under S3-managed encryption, the
  bucket's default; under SSE-KMS every file would be uploaded each time, slower but safe; a
  multipart ETag never matches, so such a key is uploaded again). The ETag says nothing about a key's
  Content-Type or Cache-Control: after changing `CONTENT_TYPES` or the cache settings in
  `glitchy_site.publish`, publish once with `-- --upload-all`. Pages (`.html`) are uploaded
  after every other file, then stale keys are deleted, then `/*` is invalidated. A key S3
  fails to delete fails the publish, after the invalidation: the uploads have landed, and
  without it CloudFront would serve day-old assets under the new pages. `.well-known/` is the
  one dot-directory published.

## Credentials

Sign in with the AWS CLI (2.32 or later), in the browser, to a named profile. `<profile>` below
is the glitchygames account's profile, named `glitchygames` on the owner's Mac (the app's
wrong-account refusal names it so):

```bash
aws login --region us-east-1 --profile <profile>
aws sts get-caller-identity --profile <profile>      # Check: the account and who you are
```

The credentials last 12 hours and renew without signing in again for 90 days; run `aws login`
again when they lapse. The CDK CLI reads an `aws login` session itself.

- **Pass `--profile` to the CDK, rather than setting `AWS_PROFILE`, if your shell exports
  `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`.** Keys in the environment take precedence over
  `AWS_PROFILE`; if they are stale, the CDK's account lookup fails and the app stops with
  `KeyError: 'CDK_DEFAULT_ACCOUNT'`. For `site-publish` (no `--profile`), unset them:
  `env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY AWS_PROFILE=<profile> nox -s site-publish`.
- **Use an administrator identity that is not the root user** (an IAM Identity Center user, or
  an IAM user in an administrators group). Root works, but it cannot assume the CDK bootstrap's
  roles, so the CDK warns "current credentials could not be used to assume ..." and deploys with
  root's own credentials, and nothing can restrict what root does.
- No AWS keys are stored anywhere for CI: CircleCI's `deploy-site` job signs in with its OIDC
  token and assumes the deploy role.

## Bringing it up from nothing

The first deploy, in order (the plan's Task 8 has the detail and what each step found). Steps
that need a person: the sign-in, the Namecheap change, the CloudFront console and CircleCI's
settings.

1. **Credentials and reuse.** Sign in (above). Look for things to reuse: a `CDKToolkit` stack in
   us-east-1, hosted zones for the two domains, an IAM OIDC provider for
   `oidc.circleci.com/org/<organization id>`. IAM allows one provider per URL: if one exists, put
   its ARN in `infra/cdk.json` as `circleci_oidc_provider_arn` and the stack reuses it.
2. **CircleCI IDs.** Put the organization ID (Organization Settings) and project ID (Project
   Settings) in `infra/cdk.json` (`circleci_organization_id`, `circleci_project_id`). The deploy
   role trusts only that project.
3. **Bootstrap.** Once per account and Region, from a directory without a `cdk.json` (so the app
   isn't synthesized), with the CLI version the noxfile pins:
   `npx --yes aws-cdk@<version> bootstrap aws://<account>/us-east-1 --profile <profile>`.
4. **The zones.** `nox -s infra-deploy -- GlitchyGamesDnsZones --profile <profile>` (with
   `GLITCHYGAMES_AWS_ACCOUNT_ID` and `GLITCHY_SITE_BUDGET_EMAIL` set). Its outputs are each zone's four name servers; check a zone
   answers with `dig +short NS glitchy.games @<one of its servers>`.
5. **Namecheap.** Before switching, read each domain's records under Advanced DNS: the zones
   hold only the website's records, so anything still needed (mail, verifications) must be added
   to them first. Then Domain List → Manage → Nameservers → Custom DNS → the four servers, for
   each domain. Check: `dig +short NS glitchy.games` and `dig +short NS glitchygames.ai` show the
   `awsdns` servers (up to 48 hours for `.games` and `.ai`).
6. **Everything else.** `nox -s infra-diff -- --profile <profile>`, then
   `nox -s infra-deploy -- --profile <profile>`, with `GLITCHYGAMES_AWS_ACCOUNT_ID` and the real
   budget address set. The certificates
   validate through the zones, so this waits on step 5. Check: every stack `CREATE_COMPLETE`.
7. **Free plans.** CloudFront console → each distribution → Pricing plan → Free; Manage Plan →
   attach the `glitchy.games` zone to distribution 1 and the `glitchygames.ai` zone to
   distribution 2, keeping each distribution's own web ACL. Then `infra-diff` should show no
   distribution changes.
8. **Budget email.** Confirm the subscription email AWS Budgets sends.
9. **CircleCI.** Project Settings → Environment Variables: `SITE_DEPLOY_ROLE_ARN` = the deploy
   role stack's `DeployRoleArn` output. It names the AWS account, so it never goes in
   `.circleci/`'s configuration.
10. **Check it from outside** (below).

## The performance data stack

`GlitchyGamesPerformanceData` (`glitchy_site.performance_data_stack`) holds the engine's
performance data, apart from the website. Its parts:

- **The bucket.** Private, versioned and encrypted, with public access blocked and TLS required.
  Its name is generated by CloudFormation, so no name is written in this repository; the
  `PerformanceBucketName` output gives it. Old object versions expire after the lifecycle rule's
  days, and deleting the stack leaves the bucket (its removal policy is retain).
- **The read role, `glitchygames-performance-read`.** Lists the bucket and reads `replay-rows/*`
  and `history/*`. Output: `PerformanceReadRoleArn`.
- **The write role, `glitchygames-performance-write`.** Lists the bucket and writes
  `replay-rows/*`, and only with the `If-None-Match` header, so a row is written once and never
  replaced. It also reads `replay-rows/*` (and nothing else), so a retried upload can compare the
  stored row with its own. It cannot delete anything. Output: `PerformanceWriteRoleArn`.
- Both roles trust only this project's CircleCI jobs on `main`, through the same OIDC provider
  and trust rule as the site's deploy role.

The app refuses to synthesize unless the CLI's account equals `GLITCHYGAMES_AWS_ACCOUNT_ID`, which
it reads from the environment. This is the owner's step: IAM changes ask for approval, so run it
in your own terminal, not through an agent.

1. **The account ID.** Write `.envrc.local` in the repository root (git ignores it, and `.envrc`
   sources it last):

   ```bash
   export GLITCHYGAMES_AWS_ACCOUNT_ID=<account id>
   ```

   Run `direnv allow` if direnv asks.
2. **Review** (read-only), from the repository root (the `env -u` part drops stale keys that
   would beat the profile):

   ```bash
   env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_DEFAULT_REGION \
     GLITCHY_SITE_BUDGET_EMAIL=<address> direnv exec . \
     uv run nox -s infra-diff -- GlitchyGamesSiteDeployRole GlitchyGamesPerformanceData --profile <profile>
   ```

   Expect the deploy-role stack to change too: it gains the output that hands the performance
   stack the CircleCI provider, and its trust rule gains the refusal of a crafted branch
   (bugs/2026-12-13-circleci-trust-sub-wildcard-matches-crafted-branch.md).
3. **Deploy**, from the repository root:

   ```bash
   env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_DEFAULT_REGION \
     GLITCHY_SITE_BUDGET_EMAIL=<address> direnv exec . \
     uv run nox -s infra-deploy -- GlitchyGamesPerformanceData --profile <profile>
   ```

   This also deploys the stacks it depends on (`GlitchyGamesDnsZones`, `GlitchyGamesSite`,
   `GlitchyGamesSiteDeployRole`): expect no change to the first two, and the deploy-role stack's
   new output and tightened trust from step 2. Don't add `--exclusively` the first time: the
   performance stack reads that new output, so the deploy-role stack must be updated with it.
   Approve the IAM changes when the CDK asks.
4. **The bucket name.** Take the `PerformanceBucketName` output and add it to `.envrc.local`
   (`export GLITCHYGAMES_PERFORMANCE_BUCKET=<bucket name>`) and to the CircleCI context
   `glitchygames-performance` as `GLITCHYGAMES_PERFORMANCE_BUCKET`. Create the context first if it
   doesn't exist: CircleCI Organization Settings > Contexts > Create Context.
5. **The role ARNs.** In CircleCI, Project Settings, Environment Variables: `PERFORMANCE_READ_ROLE_ARN`
   = the `PerformanceReadRoleArn` output, and `PERFORMANCE_WRITE_ROLE_ARN` = the
   `PerformanceWriteRoleArn` output. They name the account, so they are project variables and
   never appear in `.circleci/`'s configuration.

Never write an account ID, bucket name or role ARN in a tracked file.

**Redeploying after a change to the stack.** Once the stack is deployed, a change to it (such as
the write role's read of `replay-rows/*`, decided 2026-12-13) reaches AWS only through another
diff and deploy. Run both in your own terminal, from the repository root, because the deploy
stops for a `y` when the change widens IAM permissions:

```bash
env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_DEFAULT_REGION \
  GLITCHY_SITE_BUDGET_EMAIL=<address> direnv exec . \
  uv run nox -s infra-diff -- GlitchyGamesPerformanceData --profile glitchygames
env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_DEFAULT_REGION \
  GLITCHY_SITE_BUDGET_EMAIL=<address> direnv exec . \
  uv run nox -s infra-deploy -- GlitchyGamesPerformanceData --profile glitchygames
```

The diff should show only the change you expect (for the 2026-12-13 change: one `s3:GetObject`
statement on `replay-rows/*` in the write role's policy). Approve it when the CDK asks. Until it
is deployed, CircleCI's write role still gets a 403 when it compares a stored row; the Mac's
profile is not affected.

## Publishing

A merge to `main` publishes: CircleCI's `deploy-site` job runs `nox -s site-publish` once
`test-website-aws-infrastructure` passes and the docs deploy (`deploy-docs`, which waits for no
job) has built the browser games. The owner, 2026-12-19: `deploy-site` waits for
`deploy-docs` and reuses its games build, so the games are built once per merge (by the docs
deploy, which holds the Pyodide toolchain and the wheel's cache) and handed over in the
workflow's workspace (`build/browser/site`). That reverses the owner's 2026-11-20 decision to
publish the two side by side, made when the site was `src/website` alone. `deploy-site`:

- moves to main's latest commit, and publishes only if the games were built from it; if main
  moved on since, it stops (successfully): the newer commit's own pipeline publishes it, so an
  older pipeline's deploy can't put an older site back;
- when `deploy-docs` found main's docs already published, built no games and said so
  (`website-handoff/docs-already-published` in the workspace), runs
  `python3 infra/src/glitchy_site/games_site.py --commit <commit>`. That reads the live games'
  stamp, `https://play.glitchy.games/games/site_build.json`, over plain HTTPS (public: no AWS
  access), and the job stops (successfully) only when it names that commit. Otherwise it fails,
  naming both commits and how to republish, so CI goes red rather than leave the site behind
  (the owner, 2026-12-19). Another commit's stamp, a malformed one or a 404 fail at once:
  `deploy-site` holds its serial-group lock, so the pipeline that published those docs has run
  its own `deploy-site` already, and waiting changes nothing. A 404 means no stamp at the origin
  (no games published yet, or a `--without-games` publish removed them): every publish
  invalidates `/*`, cached error answers included. Only a timeout, a lost connection or a 5xx is
  read again: 3 reads, 5 seconds apart, so a failing job holds the lock for under a minute and a
  half (each read may take up to 20 seconds);
- fails when the games are missing from the workspace otherwise.

**Rerunning a deploy.** "Rerun workflow from start" makes a new workspace: `deploy-docs` finds
the docs it published last time and builds no games, so `deploy-site` checks the live stamp: it
stops green if the site is that commit's, and fails otherwise (it cannot publish without
games). "Rerun from failed" (or "Rerun job" on `deploy-site`) keeps the failed run's workspace,
games included, and publishes them, if they are still main's latest commit's. So when
`deploy-site` fails with games in its workspace, use "Rerun from failed" on that pipeline; when
it fails on the live stamp, use it on the earlier pipeline that published the docs (the
failing one has no games to publish). To republish by hand, from a checkout of main at the
commit: `uv run python -m scripts.build_browser_bundle all`, then
`nox -s site-publish` (below).

`test-website-aws-infrastructure` runs `nox -s infra-test` on every branch. To publish by hand,
build the games, then run `site-publish` with your profile (above). It refuses unless HEAD is on
`origin/main` and the source has no uncommitted changes; `-- --allow-unmerged` publishes a
branch's preview on purpose, and `-- --dry-run` changes nothing.

**After merging the 2026-12-19 change, deploy `GlitchyGamesSite`** (the owner's step). Its
changes (the 404 error responses, and old versions kept 7 days rather than 30, the owner's
decision of 2026-12-19, with expired delete markers removed) reach AWS only through that deploy:
`infra-diff` then `infra-deploy` for that stack (no IAM change), as in the redeploy above. Until
then a missing file still shows S3's AccessDenied XML.

**A blocked visitor sees the 404 page.** CloudFront applies the distribution's custom error
responses to the 403 the web ACL answers a blocked request with (AWS documents this), so a
request from an address on the IP reputation list gets `404.html` with status 404, as a missing
file does. Accepted (2026-12-19): only listed addresses are blocked. When telling a block from a
missing file matters, read the web ACL's sampled requests; a distinct answer would need the
block rule's own custom response code (a 429, say), which the 403 mapping does not catch.

## Checking it's live

```bash
curl -sI https://play.glitchy.games/          # 200, text/html, strict-transport-security present
curl -sI https://play.glitchy.games/games/    # 200, the games' index
curl -sI https://play.glitchy.games/games/paddleslap/   # 200, a game's page
curl -s https://play.glitchy.games/games/site_build.json   # the commit the games were built from
curl -sI https://play.glitchy.games/nope      # 404, text/html (the site's 404 page)
curl -sI 'https://glitchy.games/x?y=1'        # 301, location: https://play.glitchy.games/x?y=1
curl -sI https://www.glitchy.games/           # 301 to https://play.glitchy.games/
curl -sI 'https://glitchygames.ai/x?y=1'      # 301, the path and query kept
curl -sI http://play.glitchy.games/           # 301 to https://
```

## Troubleshooting

| What you see | Why, and what to do |
|---|---|
| `KeyError: 'CDK_DEFAULT_ACCOUNT'` from `glitchy_site.app` | The CDK found no working credentials, usually stale keys exported in the shell beating `AWS_PROFILE`. Pass `--profile`, or unset the key variables; check with `aws sts get-caller-identity --profile <profile>`. |
| `current credentials could not be used to assume 'arn:aws:iam::...:role/cdk-...'` | The identity can't assume the bootstrap's roles (always the case for root). The CDK carries on with the identity's own credentials. |
| `Set GLITCHY_SITE_BUDGET_EMAIL ...` | Set it in the command; the app needs it to synthesize. |
| `GLITCHYGAMES_AWS_ACCOUNT_ID is not set ...` | Export it in `.envrc.local` and run through `direnv exec .`, or set it in the command; every CDK command needs it. |
| `The AWS CLI's account is not the one GLITCHYGAMES_AWS_ACCOUNT_ID names ...` | The profile signs in to another account: pass the glitchygames account's profile (`--profile glitchygames` on the owner's Mac). |
| A certificate stays "pending validation" | The name servers haven't switched yet (step 5). |
| `deploy-site` fails: `SITE_DEPLOY_ROLE_ARN is not set` | Step 9 isn't done. |
| `deploy-site` fails: `CIRCLE_OIDC_TOKEN_V2 is not set` | The project's OIDC tokens are off in CircleCI's Project Settings; the job signs in with that token. |
| `deploy-site` fails: `No browser games from deploy-docs` | `deploy-docs` passed without handing over `build/browser/site`; look at its last step (the workspace persist). |
| `Refused: Not publishing the games: ... was built from X, not Y` | The games site is another commit's: build it again (`uv run python -m scripts.build_browser_bundle all`), or publish `-- --without-games` on purpose. |
| `S3 could not delete N stale keys: ...` | `DeleteObjects` refused some keys (each named with its code). Every batch was tried, the new files are live and the distribution was invalidated; only the named stale keys remain. Fix the cause and publish again. |
| `This software has not been tested with node v...` | jsii (under the CDK's Python library) warns about Node versions newer than it tests. It works; Node 22 or 24 silences it. |
| Expired or missing credentials mid-deploy | `aws login --region us-east-1 --profile <profile>` again. |
