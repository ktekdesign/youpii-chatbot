# Staging + CI/CD for branch `uat`

**Date :** 2026-12-19 (America/Sao_Paulo)  
**Repo :** https://github.com/ktekdesign/youpii-chatbot  
**Scope :** PR gates for `uat`, documented staging smoke — **no production deploy**, **no prod gate lift**, **no `garde_ssh` neutralization**.

---

## 1. Architecture choice (least risk)

| Option | Description | Risk |
|--------|-------------|------|
| **A — Reuse current VPS** (`root@167.86.66.11` / `srv1`) as staging | Same host as live traffic; staging E2E already proven here | **High** if CI auto-deploys or touches gates shared with prod |
| **B — Isolated staging env** (separate VM / namespace + `STAGING_*` secrets) | Full parity without sharing prod filesystem/secrets | **Lowest** long-term |
| **C — Hybrid (chosen)** | GitHub Actions for all PR tests (no VPS). Manual / `workflow_dispatch` smoke only. Optional read-only staging VPS check via Environment `staging` + `STAGING_*` secrets. Operator-owned code deploy to VPS. | **Lowest for CI**; interim VPS reuse allowed for operator E2E only |

**Decision: C (hybrid), prefer B when a second host exists.**

Rationale:

- PR CI must never hold production vault material (`/run/youpii/secrets`, `youpi-secret`, prod Telegram/Sentry/ISPConfig).
- Prod cutover flags (`/etc/youpii/use-ssh-dispatcher`, `/etc/youpii/allow-resolve-site`) stay **operator-owned**. CI reports them read-only; it never `touch`/`rm` them.
- Automated deploy onto the shared Contabo VPS would couple every PR to live risk → rejected.
- Docker simulation on the runner (`scripts/ci/simulate-vps-deploy.sh`) covers runtime hardening without a real host.

### Secrets model

| Class | Where | Used by |
|-------|--------|---------|
| None | PR CI (`uat-pr-ci.yml`) | pytest only |
| `STAGING_*` only | GitHub Environment **`staging`** | Optional `uat-staging-smoke` VPS job |
| Production | Environment **`production`** (if used later) | **Never** referenced by UAT workflows |

Recommended staging secret names (create in Environment `staging`):

- `STAGING_SSH_HOST`
- `STAGING_SSH_USER`
- `STAGING_SSH_KEY` (deploy key or dedicated staging user; not the prod break-glass key if avoidable)

Do **not** copy production credential values into staging. Prefer distinct ISPConfig/DB/Telegram fixtures when an isolated host exists.

On an isolated staging host, create marker file `/etc/youpii/STAGING_HOST` (empty, root-owned) so operators and CI can distinguish it from prod.

---

## 2. Branch `uat`

`uat` did **not** exist on origin when this work started. It was created from the isolation tip:

- Tip: `d544e19` — `security: add site.prepare as second gated business handler`
- Includes merged isolation work (PRs #10–#12 lineage + follow-ons) that was ahead of remote `main` at creation time.

If you need to recreate:

```bash
git fetch origin
git checkout -B uat <isolation-tip-sha>
git push -u origin uat
```

Protect `uat` in GitHub: require status checks **Unit tests**, **SSH isolation critical tests**, **UAT required checks** from workflow `UAT PR CI`.

---

## 3. Workflows

| File | Trigger | What it does | VPS / secrets |
|------|---------|--------------|---------------|
| `.github/workflows/uat-pr-ci.yml` | PR → `uat`, push → `uat` | Full pytest + critical isolation suite; composite gate job | **None** |
| `.github/workflows/uat-staging-smoke.yml` | `workflow_dispatch` **or** PR label `staging-smoke` | Re-run tests + Docker sim; optional read-only staging VPS check | `STAGING_*` only if `attempt_staging_vps=true` |
| `.github/workflows/ci.yml` | PR/push → `main` (unchanged) | Existing main CI | None |

Critical isolation paths (fail PR if any fail): `scripts/ci/run-isolation-tests.sh`.

---

## 4. How to trigger staging deploy + smoke (sensitive PRs)

### A. Automatic (every PR into `uat`)

Open/update a PR with base **`uat`**. Workflow **UAT PR CI** runs. No deploy.

### B. Extra smoke without VPS (label)

1. On the PR targeting `uat`, add label **`staging-smoke`** (create the label once in the repo).
2. Workflow **UAT staging smoke** re-runs unit + isolation tests and Docker simulation.
3. Label path **never** SSHes to a VPS (by design).

### C. Operator smoke with staging VPS (manual)

1. Actions → **UAT staging smoke** → **Run workflow**.
2. Set:
   - `ref` = PR head SHA or branch
   - `run_docker_sim` = true
   - `attempt_staging_vps` = true
3. Requires GitHub Environment **`staging`** with reviewers (recommended) and `STAGING_*` secrets.
4. Job performs **read-only** gate inventory via `scripts/ci/staging-vps-gate-check.sh`. It does **not** rsync code or flip gates.

### D. Actual code deploy to staging host (manual, chris-pc / operator)

Not automated by these workflows. Follow existing staging E2E docs (e.g. Option 2 / cutover staging) with backups under `/root/youpii-*-bak-*`. After deploy:

- Confirm CI did not introduce prod secret wiring.
- Leave prod cutover decisions to Option C cutover doc — do not lift gates from CI.

### E. Production

**Out of scope.** No workflow in this change deploys production or sets `YOUPII_SSH_DISPATCHER_CUTOVER=1` / touches prod gate files.

---

## 5. Local verification (Linux / CI parity)

```bash
python -m pip install -e ".[dev]"
bash scripts/ci/run-isolation-tests.sh
python -m pytest -q
```

Windows hosts may fail collection on `O_CLOEXEC` (principal transport). UAT CI uses `ubuntu-latest` — that is the source of truth.

---

## 6. Related docs

- Security checklist: `docs/security/staging-cicd-checklist.md`
- Prod cutover (docs only, gates OFF by policy): project store `docs/prod-cutover-option-c.md`
- Prior staging E2E on `167.86.66.11`: project store `docs/ssh-cutover-staging-e2e.md`, `docs/resolve-site-unix-map-staging.md`
