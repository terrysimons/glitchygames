# The CircleCI Trust Sub Wildcard Matches a Crafted Branch

- **Description**: Every role CircleCI assumes (the site's deploy role and the performance read
  and write roles, `infra/src/glitchy_site/deploy_role_stack.py`, `main_branch_jobs_principal`)
  trusted a token whose `sub` was `StringLike`
  `org/<org>/project/<project>/user/*/vcs-origin/github.com/terrysimons/glitchygames/vcs-ref/refs/heads/main`.
  A branch of this project named
  `x/vcs-origin/github.com/terrysimons/glitchygames/vcs-ref/refs/heads/main` gives the sub
  `org/<org>/project/<project>/user/<user>/vcs-origin/github.com/terrysimons/glitchygames/vcs-ref/refs/heads/x/vcs-origin/github.com/terrysimons/glitchygames/vcs-ref/refs/heads/main`,
  which the pattern matches: a job on that branch could assume a role meant for `main` only.
  Found in the final review of sub-plan 1 of performance data in S3.
- **Status**: Fixed (2026-12-13, `feature/performance-data-in-s3-1-infrastructure`); the AWS
  side changes only when the deploy-role and performance stacks are deployed.
- **Priority**: High (a trust boundary). Exposure: the deploy role has had the pattern since it
  first shipped (#117), so anyone able to push a branch to this project (or have CircleCI build
  one for it) could have published the site. Whether CircleCI gives fork pull-request builds an
  OIDC token at all is unverified, and so is whether such a build's `vcs-ref` could carry a
  branch name of the fork's choosing.
- **Root Cause**: IAM's `StringLike` `*` matches any run of characters, `/` included. The `*`
  standing for the user ID could therefore absorb `<user>/vcs-origin/.../vcs-ref/refs/heads/x`,
  and the fixed tail `/vcs-origin/<repository>/vcs-ref/refs/heads/main` then matched the end of
  the crafted branch name.
- **Test gap**: The trust tests pinned the condition's pattern string
  (`statement['Condition'] == {...}`) and never evaluated it against subjects: a pattern that
  reads right was taken as one that refuses everything else.
- **Defect class**: a trust `sub` pattern with a `*` that can absorb a later fixed segment.
  Property: for every role CircleCI assumes, evaluated as IAM evaluates it, only a sub naming
  this project, this repository and `refs/heads/main` exactly once is allowed.
- **Fix**: `main_branch_jobs_principal` adds `StringNotLike {issuer}:sub = */vcs-ref/*/vcs-ref/*`
  beside the `StringLike`: a genuine sub holds `/vcs-ref/` once, so any sub holding it twice is
  refused. The one shared function covers all three roles.
- **Invariant**: `infra/tests/test_glitchy_site_stacks.py`
  `test_every_circleci_role_trusts_only_main_branch_subjects` takes each of the three roles'
  synthesized trust conditions and evaluates them with an IAM wildcard evaluator
  (`iam_wildcard_matches`: `*` any run including `/`, `?` one character, everything else literal,
  through a regular expression rather than `fnmatch`, whose `[...]` sets IAM does not have;
  `trust_conditions_allow` fails on any operator it does not know). Subjects: the genuine main
  sub (allowed), the crafted branch, another branch, a pull-request ref (`refs/pull/1/head`),
  another project and another vcs-origin (all refused). It failed on the old code (the crafted
  case, on the deploy role first) and passes with the fix.
- **Sweep** (every IAM condition in `infra/src`):
  - `deploy_role_stack.py:86` `StringEquals` `aud` = the organization ID: exact, no wildcard;
    covered by the evaluator test.
  - `deploy_role_stack.py:87` `StringLike` `sub`: the defect; covered by the evaluator test.
  - `deploy_role_stack.py:91` `StringNotLike` `sub`: the fix; covered by the evaluator test.
  - `performance_data_stack.py:126` `Null` `s3:if-none-match` = `false`: not a string match;
    covered by `test_the_write_role_writes_rows_once_and_never_deletes` (pinned; no wildcard to
    evaluate).
  - Conditions CDK writes itself (the site bucket's origin access control policy,
    `AWS:SourceArn` `StringEquals`, and the buckets' `aws:SecureTransport` deny) carry no
    wildcard; not evaluated.
