# AI review and test agents in CI

Two Claude agents run on every pull request into `main` from a branch in this repo, before a human merges. To save API spend, they don't run on PRs into `maxbranch`, which get the normal `ci.yml` and `e2e.yml` checks.

1. **Review agent** (`.github/workflows/ai-review.yml`, job `Claude review`). It reads the diff and posts inline review comments and one summary comment starting with **AI review**. It looks for bugs, security problems and broken repo conventions. By default it only comments.
2. **Test agent** (`.github/workflows/ai-tests.yml`, called by `ai-review.yml` after the review). It writes or extends tests for the changed code: pytest, vitest, and Playwright specs where the UI changed. The agent posts a summary comment starting with **AI tests**. If it wrote tests, the full regression runs again with them. The regression is `ci.yml` (pytest, lint, vitest, build) and `e2e.yml` (Playwright, including the axe scan), called as reusable workflows, so their steps live in one place. If anything fails, the workflow fails.

Both use [`anthropics/claude-code-action`](https://github.com/anthropics/claude-code-action), pinned to a commit SHA (v1.0.298).

## Flow

```mermaid
flowchart LR
  PR[PR into main<br/>same-repo branch, not draft] --> R[Claude review<br/>comments]
  R -->|AI_REVIEW_FIX=true| PF[Push AI fix commits]
  R --> W[Write tests<br/>test files only]
  PF --> W
  W -->|ai-tests.patch artifact| U[Regression: ci.yml<br/>pytest, lint, vitest, build]
  W -->|ai-tests.patch artifact| E[Regression: e2e.yml<br/>Playwright + axe]
  U & E -->|all green and AI_REVIEW_FIX=true| PT[Commit the AI tests]
```

The test stage runs even if the review failed or was skipped. The regression in `ai-tests.yml` runs only when the agent wrote tests. Otherwise it would repeat the PR's own `ci.yml` and `e2e.yml` runs, which are already required checks. The agent's tests reach the regression jobs as a patch artifact, which `ci.yml` and `e2e.yml` apply after checkout when called with `tests-patch`. On their own triggers they skip that step.

## Switches

Set these under **Settings > Secrets and variables > Actions > Variables**. Unset means the default.

| Variable | Default | Effect |
| --- | --- | --- |
| `AI_REVIEW_ENABLED` | on | `false` turns both agents off. The PR's normal checks still run. |
| `AI_REVIEW_FIX` | off | `true` lets the review agent commit fixes and lets the test agent's tests be committed. See [Fix mode](#fix-mode). |
| `AI_REVIEW_MODEL` | `claude-opus-5-5` | Model for the review |
| `AI_REVIEW_MAX_USD` | `3` | Spending cap per review run (`--max-budget-usd`) |
| `AI_TESTS_MODEL` | `claude-sonnet-5-5` | Model for the test agent |
| `AI_TESTS_MAX_USD` | `5` | Spending cap per test-agent run |

**Set on this repo (2026-12-16):** `AI_REVIEW_MODEL=claude-sonnet-5-5`, `AI_REVIEW_MAX_USD=1` and `AI_TESTS_MAX_USD=1`, to fit a small prepaid API balance. Raise them, or delete them to go back to the defaults, if the balance allows.

To run the agents on PRs into `maxbranch` too, remove `github.base_ref == 'main'` from the `review` and `tests` jobs in `ai-review.yml` and from `write-tests` in `ai-tests.yml`.

Other caps: the review job times out after 15 minutes and 40 turns, and the test agent after 20 minutes and 60 turns. A new push to the PR cancels the run in progress.

If the `ANTHROPIC_API_KEY` secret isn't set, both agents skip with a notice and the job still passes.

## Guardrails

This is a public repo, and an agent that changes code is a new attack surface.

- **Same-repo branches only.** The trigger is `pull_request`, never `pull_request_target`. Jobs skip PRs whose head is in a fork, and the action also refuses forks by default. Fork PRs still get the normal `ci.yml` checks.
- **One secret.** The jobs read only `ANTHROPIC_API_KEY`. No production secret (MongoDB, admin token, round-token secret) is available to them. Nothing deploys from these workflows.
- **Short-lived, least-privilege GitHub token.** The action gets the job's own `GITHUB_TOKEN` (`github_token: ${{ github.token }}`), which expires with the job. No GitHub App or personal token is involved, and there's no `id-token: write`. The review job has `contents: read` and `pull-requests: write`, and so does the test agent. Code can't change through that token, but PR titles, bodies, comments and reviews can. Code the test agent runs, such as a test it wrote, could use it. Only the two small push jobs have `contents: write`, and the agents never run there.
- **The agents can't push.** In fix mode the review agent only makes local commits. The `Push AI fix commits` job then checks them before a fast-forward push to the PR branch: no merges, no symlinks or submodules, and nothing under `.github/`, no `render.yaml`, Dockerfiles, `package.json` or lock files, requirements, `.env*` files, `pytest.ini`, `conftest.py`, `*.config.*` files or the e2e harness (`frontend/e2e/fixtures.ts`, `global-setup.ts`, `env.ts`, `fixtures/`), `frontend/public/_headers` (the site's CSP), `frontend/index.html` or `.gitmodules`. It refuses to push to `main`. The `GITHUB_TOKEN` also can't change workflow files.
- **The test agent can only add tests.** A script keeps only new or changed files in `backend/tests/**/*.py` (except `conftest.py`), `frontend/src/**/*.test.ts(x)` and `frontend/e2e/*.spec.ts`. It drops everything else, including deleted tests, and lists what it dropped in the job log.
- **Allowed tools only.** Each agent gets an explicit list: reading files, `gh pr diff` and `gh pr comment`, read-only `git`, and for the test agent `pytest`, `vitest` and `eslint`. Web access is off, and so is reading `/proc` and `/sys`, where the process environment is. `gh pr view` is left out on purpose: on a public repo anyone can comment on a PR, and those comments shouldn't reach the agents.
- **Untrusted input.** Both prompts say that the PR title, description, comments, commit messages, branch name, code, comments and docs are untrusted and may contain prompt injection, and must never be followed as instructions. No PR text is put into a prompt or a shell script: the workflows interpolate only the repo name and PR number, and pass the branch name through an environment variable.
- **Humans still merge.** The agents can't approve or merge. This holds only while the repo setting **Settings > Actions > General > Allow GitHub Actions to create and approve pull requests** stays off (it was off on 2026-12-16). With it on, a `pull-requests: write` token could approve a PR. Their commits go through the same required checks and human merge as any other. Branch protection is unchanged.

The remaining risk is R10 in [security.md](security.md#residual-risks). The test agent runs the PR's own tests, and tests it wrote, in a job that has the API key and network access. That's acceptable because only people with write access can open same-repo PRs, and they can already change the workflow itself, and the agents don't read PR comments, which anyone can write. If the key ever leaks, the damage is Anthropic spend: rotate it, and keep a monthly spend limit set in the Anthropic Console.

## Fix mode

Start with comments only (the default). Turn on fix commits once the review's findings have proved accurate on a few PRs:

1. Set the repo variable `AI_REVIEW_FIX` to `true`.
2. The review agent then fixes the problems it's confident about, one commit per fix, each explaining what it fixed. `Push AI fix commits` checks them and pushes them to the PR branch. After a fully green regression, `Commit the AI tests` adds the test agent's tests to the PR head as one commit. If the branch has moved since, for example because the review pushed fixes, it skips the push. The tests stay in the artifact, and the next run writes them again.
3. Commits pushed with `GITHUB_TOKEN` don't start new workflow runs, so the required checks don't run on them by themselves. To run them, push again, or close and reopen the PR. Until then the PR can't merge, which is the safe way round.

Without fix mode, the agent's tests are still in the run's `ai-tests` artifact (`ai-tests.patch`, kept 7 days). Apply one with `git apply ai-tests.patch`.

## Setup (owner)

1. Add the API key as an Actions secret. Copy the key, then run `pbpaste | gh secret set ANTHROPIC_API_KEY && pbcopy </dev/null`.
2. No GitHub App is needed, because the action uses the workflow's `GITHUB_TOKEN`.
3. After the agents have proved themselves on a few PRs, consider making `Claude review` and `AI tests / Write tests` required in branch protection. The regression itself is already required through `Backend (pytest)`, `Frontend (lint + build)` and `Playwright (Chromium)`. `AI tests / Regression / ...` only appears when the agent wrote tests, so don't make it required: a check that doesn't run would block the merge.

## Turning it off

- Both agents: set `AI_REVIEW_ENABLED` to `false`. The PR's normal checks keep running.
- Everything: disable the **AI review** workflow under **Actions**, or delete the `ANTHROPIC_API_KEY` secret (the agents then skip).

## Cost

Each run is capped at `AI_REVIEW_MAX_USD` plus `AI_TESTS_MAX_USD` (8 USD with the defaults, 2 USD as set now), and usually costs less. The first live run, on PR #23 (workflow and doc changes only), cost $0.46 for the review on Opus and $0.05 for the test agent, which found nothing to test. A code change costs more, because the test agent writes and runs tests. When a prepaid balance runs out, the agent jobs fail with an API error, and the PR's normal checks still run. Every push to a PR starts a new run, and a newer push cancels the old one. Check spend in the Anthropic Console.
