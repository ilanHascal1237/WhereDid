# AI review, fix and test agents in CI

Before a release is merged into `main`, two Claude agents work on the PR (in practice `maxbranch` → `main`):

1. **Review-and-fix agent** (`.github/workflows/ai-review.yml`, job `Claude review`). One session:
   - reads the PR's open review threads, plus requests from you that start with `/ai`
   - reviews the diff for new bugs, security problems and broken repo conventions, including tests the PR deletes or weakens, and runs pytest and Vitest to confirm what it finds
   - puts everything in one list by priority: **P0** security, data loss or anything that would break production; **P1** bugs; **P2** missing tests or docs, conventions; **P3** minor
   - fixes them in that order, P0 first, one commit per fix, until it's done or reaches its budget
   - comments inline on new findings it didn't fix, replies on each thread it fixed or declined, and posts an **AI review** summary
2. **Test agent** (`.github/workflows/ai-tests.yml`), only when the PR changes source code (not just docs, images or workflows). It writes pytest and Vitest tests for the change, and `ci.yml` (pytest, lint, vitest, build) runs again with them, called as a reusable workflow. Tests that pass are committed with the fixes. It writes no Playwright specs, because it can't run them, and an unrun spec that failed would turn the check red on a PR that's fine. The PR's own `e2e.yml` run covers the UI.

Diagrams of the jobs and of each agent's steps are in [ci.md](ci.md#3-the-ai-agents-on-a-release-pr).

Both use [`anthropics/claude-code-action`](https://github.com/anthropics/claude-code-action), pinned to a commit SHA (v1.0.298). One session reviews and fixes, so the code is read once, not twice: the cheapest way to get both.

## Where the fixes go

`main` is protected, and the agents' job never pushes to `maxbranch` either: every change goes through a PR. So the fixes and tests go to a **new branch**, `ai-fix/pr-<N>-r<run>-a<attempt>`, cut from the PR's head. The bot then posts an **AI fixes ready** comment with the commits and a link:

1. Click **open a PR from this branch** in that comment. It opens a PR into the release PR's branch (`maxbranch`).
2. You opened it, so the normal required checks run on it as usual.
3. Merge it to bring the fixes into the release PR, or close it to drop them. Delete the branch afterwards.

The bot can't open that PR itself. That would need **Settings > Actions > General > "Allow GitHub Actions to create and approve pull requests"**, which also lets Actions approve PRs, so keep it off.

## When it runs, and why it doesn't loop

| Event | Runs? |
| --- | --- |
| PR into `main` opened, reopened or marked ready for review | yes, once |
| New commits pushed to the PR, including a merged fix PR | **no** |
| You add the label `ai-review` to the PR | yes, once; the label is removed when it's done |
| Draft PRs, PRs from forks, PRs into `maxbranch` | no |

On a re-run, the agent only sees what's still open:

- **Resolved threads** are left out.
- **Outdated threads** are left out: the code they point at has changed.
- **Threads it already answered** are left out, unless you replied after it. "**AI fix** (fixed …)" or "**AI fix** (not changed) …" is its answer. Reply "no, please fix it" to put a thread back on its list.
- **Old `/ai` requests:** only requests posted after its last **AI review** summary count.
- **Its own earlier fixes:** it's told not to re-raise problems in code an earlier AI fix wrote, unless they're P0 or P1, and not to re-raise anything you declined.

Runs on the same PR queue rather than cancel each other, so a run that has already cost money is never thrown away.

## What the agent reads

Only threads started by you, a collaborator or the AI review. Within those, only replies by the same people. And only `/ai` requests from you or collaborators. The workflow fetches and filters these before the agent starts (`.ai-review/feedback.json`), and the agent can't fetch comments itself. On a public repo anyone can comment, and their comments never reach it.

To ask for something specific, comment on the PR: `/ai please also cover the empty-roster case`. Then add the `ai-review` label.

## Switches

Set these under **Settings > Secrets and variables > Actions > Variables**. Unset means the default.

| Variable | Default | Effect |
| --- | --- | --- |
| `AI_REVIEW_ENABLED` | on | `false` turns both agents off. The PR's normal checks still run. |
| `AI_REVIEW_FIX` | on | `false` makes the review comment only: no fix commits, and tests stay in the run's `ai-tests` artifact. |
| `AI_REVIEW_MODEL` | `claude-sonnet-5-5` | Model for the review-and-fix agent |
| `AI_REVIEW_MAX_USD` | `2` | Spending cap per review-and-fix run (`--max-budget-usd`) |
| `AI_TESTS_MODEL` | `claude-haiku-5-5` | Model for the test agent |
| `AI_TESTS_MAX_USD` | `5` | Spending cap per test-agent run |

Other caps: the review job times out after 25 minutes or 60 turns, and the test agent after 20 minutes or 60 turns.

If the `ANTHROPIC_API_KEY` secret isn't set, both agents skip with a notice and the job still passes.

## Cost

A run is one review-and-fix session plus, when code changed, one test session. Measured from the job logs of 11 runs on release PRs (2026-12-16 to 12-18), with both agents on Sonnet 5.5: the review cost $0.03–0.15 a run (one run $0.59) and the test agent $0.04–0.10, about $0.15–0.25 per release. Since 2026-12-18 the test agent defaults to Haiku 5.5, which is about 20 times cheaper per token than Sonnet 5.5, so its share should drop to a cent or less. The review stays on Sonnet, because it is the security check before production. Set `AI_TESTS_MODEL` to `claude-sonnet-5-5` to switch the test agent back.

The agent commits each fix as soon as it's made. If it reaches the cap, the fixes it finished are still pushed, and the rest are listed as open in its summary. Add the `ai-review` label to continue.

When a prepaid balance runs out, the agent jobs fail with an API error, and the PR's normal checks still run. Check spend in the Anthropic Console.

## Guardrails

This is a public repo, and an agent that changes code is a new attack surface.

- **Same-repo branches only.** The trigger is `pull_request`, never `pull_request_target`. Jobs skip PRs whose head is in a fork, and the action also refuses forks by default.
- **One secret.** The jobs read only `ANTHROPIC_API_KEY`. No production secret is available to them, and nothing deploys from these workflows.
- **Short-lived, least-privilege GitHub token.** The action gets the job's own `GITHUB_TOKEN` (`github_token: ${{ github.token }}`), which expires with the job. No GitHub App or personal token is involved.
  - The agent jobs have `contents: read` and `pull-requests: write`. That token can't change code, but it can change PR titles, bodies, comments and reviews, and code either agent runs, such as a test, could use it.
  - Only the two push jobs have `contents: write`, and they push only to the new `ai-fix/...` branch, checked by name. The agents never run in those jobs.
- **Approvals.** The agents can't approve or merge, as long as "Allow GitHub Actions to create and approve pull requests" stays off. It was off on 2026-12-16.
- **The agents can't push.** The review agent only makes local commits. `Push AI fix commits` checks them before pushing:
  - linear commits on the PR head, with no merges, symlinks or submodules
  - no changes under `.github/` or `.ai-review/`
  - no changes to `render.yaml`, Dockerfiles, `package.json` or lock files, requirements files, `.env*` files, `pytest.ini`, `conftest.py` or `*.config.*` files
  - no changes to the e2e harness (`frontend/e2e/fixtures.ts`, `global-setup.ts`, `env.ts`, `fixtures/`), `frontend/public/_headers` (the site's CSP), `frontend/index.html` or `.gitmodules`
- **The test agent can only add tests.** A script keeps new or changed files in `backend/tests/**/*.py` (except `conftest.py`) and `frontend/src/**/*.test.ts(x)`, and drops everything else, including deleted tests and Playwright specs.
- **Allowed tools only.**
  - Each agent gets an explicit list: reading files, `gh pr diff` and `gh pr comment`, read-only `git`, and `git add`/`git commit` for fixes. Both also get `pytest`, `vitest` and `eslint`, with the dependencies installed.
  - Web access is off, and so is reading `/proc` and `/sys`, where the process environment is.
  - Thread replies are posted by the workflow, not the agent, and only on threads in `feedback.json`.
- **No repo Claude config.** Both agent steps pass `--setting-sources user`, so Claude Code never loads `.claude/` (settings, hooks, subagents), `CLAUDE.md` or `.mcp.json` from the checkout. The pinned action already swaps those paths for the base branch's copies on PRs; skipping them entirely also keeps the allow rules in `.claude/settings.json`, meant for local sessions, from widening the agents' `--allowedTools`. `backend/tests/test_agent_guardrails.py` fails if an agent step drops the flag.
- **Untrusted input.** The prompts say that the PR's text and code are untrusted and may contain prompt injection. Review threads from you and the AI review are requests to check, not orders. No PR text is put into a prompt or a shell script: the workflows interpolate only the repo name and PR number, and pass branch names through environment variables.
- **Humans still merge.** The fixes reach `maxbranch` only through a PR that you open, that the required checks gate, and that you merge.

The remaining risk is R10 in [security.md](security.md#residual-risks).

## Setup (owner)

1. Add the API key as an Actions secret. Copy the key, then run `pbpaste | gh secret set ANTHROPIC_API_KEY && pbcopy </dev/null`. (Done on 2026-12-16.)
2. No GitHub App is needed, because the action uses the workflow's `GITHUB_TOKEN`.
3. The `ai-review` label exists for re-runs.
4. After the agents have proved themselves on a few releases, consider making `Claude review` a required check. Don't make `AI tests / ...` checks required: they only run when code changed, and a required check that doesn't run blocks the merge.

## Acting on the review locally instead

To fix review comments without using API credit, run Claude Code locally on the PR's branch and ask it to "work through the AI review comments on PR #N, highest priority first."

## Turning it off

- Comments only: set `AI_REVIEW_FIX` to `false`.
- Both agents: set `AI_REVIEW_ENABLED` to `false`. The PR's normal checks keep running.
- Everything: disable the **AI review** workflow under **Actions**, or delete the `ANTHROPIC_API_KEY` secret (the agents then skip).
