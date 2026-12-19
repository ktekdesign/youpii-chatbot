# Security checklist — UAT CI/CD & staging

Use before merging workflows to `uat`, before enabling Environment `staging`, and before any operator VPS deploy from a sensitive PR.

## CI (GitHub Actions)

- [ ] `uat-pr-ci.yml` has `permissions: contents: read` only
- [ ] PR CI jobs reference **no** `secrets.*` (prod or staging)
- [ ] `YOUPII_SSH_DISPATCHER_CUTOVER` forced to `0` in UAT workflows
- [ ] Isolation suite fails the PR (`run-isolation-tests.sh`)
- [ ] Runner asserts `/etc/youpii/use-ssh-dispatcher` and `allow-resolve-site` are **absent**
- [ ] No job SSHes to `167.86.66.11` (or any host) on unlabeled PR events
- [ ] Label `staging-smoke` does **not** enable the staging-VPS job
- [ ] `attempt_staging_vps` only via `workflow_dispatch` + Environment `staging`

## Secrets

- [ ] Staging secrets named `STAGING_*` only (not reused prod values)
- [ ] Production vault / `youpi-secret` / Telegram / ISPConfig prod creds **absent** from Environment `staging`
- [ ] Environment `staging` has required reviewers (GitHub Environments → Protection rules)
- [ ] Deploy keys scoped to staging host; rotate if leaked in logs (workflows must not `echo` secret values)

## Gates & production boundary

- [ ] CI never runs `touch` / `rm` on `use-ssh-dispatcher` or `allow-resolve-site`
- [ ] CI never sets `YOUPII_SSH_DISPATCHER_CUTOVER=1` on a host
- [ ] `garde_ssh` remains importable / default path when cutover OFF (covered by isolation tests)
- [ ] No workflow deploys to production or Environment `production`
- [ ] Shared VPS interim use is operator-only; prefer isolated staging + `/etc/youpii/STAGING_HOST`

## Branch protection (`uat`)

- [ ] Require **Unit tests**
- [ ] Require **SSH isolation critical tests**
- [ ] Require **UAT required checks**
- [ ] Dismiss stale approvals on new commits (recommended)
- [ ] Restrict who can push directly to `uat`

## Operator staging deploy (manual)

- [ ] Backup targets under `/root/youpii-*-bak-*` before copy
- [ ] Post-deploy: isolation E2E / gate inventory documented
- [ ] Confirm prod cutover still an explicit future decision (Option C doc)
- [ ] No neutralization of `garde_ssh`
