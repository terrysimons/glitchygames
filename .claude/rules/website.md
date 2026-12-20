---
paths:
  - "infra/**"
  - "src/website/**"
  - "docs/specs/2026-10-27-glitchy-games-website-design.md"
  - "plans/2026-10-28-glitchy-games-website-implementation.md"
---

# Website (`infra/`: https://play.glitchy.games)

Claude Code loads this rule when it reads or edits a file under `infra/` or `src/website/`, or the
website's design or plan (the `paths` above), so `CLAUDE.md` stays within its size limit
(`tests/test_claude_md.py`).

How to sign in, bring it up from nothing, deploy, publish, check it and troubleshoot:
`infra/README.md`. Design `docs/specs/2026-10-27-glitchy-games-website-design.md`, plan
`plans/2026-10-28-glitchy-games-website-implementation.md` (Task 8 records the first go-live).
Credentials: `aws login --profile <profile>`; pass `--profile <profile>` after `--` to
`infra-diff`/`infra-deploy` (keys exported in the shell beat `AWS_PROFILE`, and stale ones stop
the app with `KeyError: 'CDK_DEFAULT_ACCOUNT'`). `infra/` is its own uv project with
its own `uv.lock` (its own workspace root, not a member: the engine's lock never holds the CDK):
the CDK app (`glitchy_site.app`: stacks `GlitchyGamesDnsZones`, `GlitchyGamesSite`,
`GlitchyGamesAiRedirect`, `GlitchyGamesSiteDeployRole`, `GlitchyGamesBudget`, `GlitchyGamesPerformanceData` (the performance bucket and its read and write roles, `performance_data_stack`; deploy steps in the README), all us-east-1), the
viewer-request CloudFront Function both distributions run
(`glitchy_site/functions/redirect_to_play.js`: every host but play.glitchy.games gets a 301
there, path and query kept; directory URLs fetch their `index.html`) and the publisher
(`glitchy_site.publish`). Each distribution has its own Function and WAF web ACL
(`glitchy_site.hosting`): CloudFront's Free flat-rate plan requires both to be unshared, and
the web ACL can't be detached while the plan lasts. The deploy role trusts only CircleCI jobs
of this project on `main` (the OIDC token's `vcs-ref`). The site itself is `src/website/`
(for now its `index.html`, `404.html` and the Arcade mockup; listed in `unmeasured-paths`, so
editing it measures no replay), with the browser games (`build/browser/site`) at `/games/`:
`glitchy_site.games_site.compose_site` puts them there and refuses games that are missing,
unstamped, another commit's or short a game; its `games_site_problem` is the one check the docs
hook (`scripts/mkdocs_hooks.py`, which loads that file by path) runs too, so keep that module
standard-library only.

```bash
nox -s infra-test          # pytest infra/tests (CDK templates built with infra/cdk.json's feature flags) + node --test 'infra/tests/functions/**/*.test.mjs'
nox -s infra-diff -- --profile P     # cdk diff (needs AWS credentials, GLITCHYGAMES_AWS_ACCOUNT_ID and GLITCHY_SITE_BUDGET_EMAIL, never written in the repo)
nox -s infra-deploy -- --profile P   # cdk deploy --all (or `-- GlitchyGamesDnsZones --profile P` first); the owner's Mac only
nox -s site-publish        # src/website + build/browser/site at games/ (HEAD's games), only changed files; `-- --dry-run` changes nothing
                           # `-- --without-games` (deletes the games), `-- --upload-all` (after a header change)
                           # Refused off origin/main or with uncommitted source; `-- --allow-unmerged` previews a branch
# CircleCI: test-website-aws-infrastructure on every branch (cimg/python -node image); deploy-site after a merge to main
# (requires test-website-aws-infrastructure and deploy-docs, whose games build it reuses from the workspace: the owner, 2026-12-19,
# reversing 2026-11-20's side by side; each under its own lock), signing in with the job's OIDC token
# (the role's ARN is the CircleCI project environment variable SITE_DEPLOY_ROLE_ARN, kept out of the
# public config because it names the AWS account; no AWS keys are stored)
# When deploy-docs found the docs already published (no games), deploy-site runs
# `python3 infra/src/glitchy_site/games_site.py --commit C` (another reason it stays stdlib only):
# it reads https://play.glitchy.games/games/site_build.json (public HTTPS, no AWS) and passes only if
# it names C, else the job fails (owner, 2026-12-19). Its fix: "Rerun from failed" on the pipeline
# that published those docs (its workspace keeps its games); "Rerun workflow from start" re-checks
```
