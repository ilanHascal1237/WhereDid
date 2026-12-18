# CI pipeline

What runs in GitHub Actions, when, and what blocks a merge. For the overall release flow (feature branch → `maxbranch` → `main` → deploy), see [deployment-architecture.md](deployment-architecture.md#2-how-a-change-reaches-production). For the AI agents, see [ci-agents.md](ci-agents.md). For the test suites themselves, see [testing.md](testing.md).

## 1. What runs when

```mermaid
flowchart LR
    subgraph Events
        PRmax["PR into maxbranch<br/>(feature, Dependabot)"]
        Pushmax["Push to maxbranch<br/>(merged PR, admin commit)"]
        PRmain["PR into main<br/>(release)"]
        Label["ai-review label<br/>on a PR into main"]
        Pushmain["Push to main<br/>(merged release)"]
        Weekly["Weekly<br/>Mon 06:17 UTC"]
        Daily["Daily<br/>13:37 UTC"]
        Manual["By hand<br/>(Actions tab)"]
        ChecksDone["CI, CodeQL or Docker image<br/>finished on a main push"]
        RenderDone["Render deploy of main<br/>finished (GitHub deployment)"]
    end

    subgraph Workflows
        CI["CI<br/>ci.yml"]
        E2E["E2E<br/>e2e.yml"]
        CodeQL["CodeQL<br/>codeql.yml"]
        Docker["Docker image<br/>docker.yml"]
        AI["AI review<br/>ai-review.yml"]
        PagesGate["Pages deploy<br/>pages-deploy.yml"]
        Smoke["Smoke test<br/>smoke.yml<br/>(against production)"]
    end

    PRmax --> CI & E2E & CodeQL & Docker
    Pushmax --> CI & E2E & CodeQL & Docker
    PRmain --> CI & E2E & CodeQL & Docker
    PRmain -- "opened, reopened,<br/>ready for review" --> AI
    Label --> AI
    Pushmain --> CI & CodeQL & Docker
    Weekly --> CodeQL
    Manual --> E2E & Smoke & Docker & PagesGate
    Daily --> Smoke
    RenderDone --> Smoke
    ChecksDone --> PagesGate

    Pushmain --> Render["Render deploy<br/>after all checks pass"]
    Render -. "Render reports<br/>the deploy" .-> RenderDone
    PagesGate -- "required checks passed:<br/>deploy hook" --> Pages["Cloudflare Pages<br/>production deploy"]
```

| Event | CI | E2E | CodeQL | Docker image | AI review | Pages deploy | Smoke test |
| --- | --- | --- | --- | --- | --- | --- | --- |
| PR into `maxbranch` | ✓ | ✓ | ✓ | ✓ | | | |
| Push to `maxbranch` | ✓ | ✓ | ✓ | ✓ | | | |
| PR into `main` | ✓ | ✓ | ✓ | ✓ | once, when opened, reopened or marked ready | | |
| `ai-review` label added to a PR into `main` | | | | | ✓ | | |
| Push to `main` | ✓ | | ✓ | ✓ | | | |
| CI, CodeQL or Docker image finishes on a push to `main` | | | | | | ✓ (deploys once all required checks passed) | |
| Render finishes deploying `main` | | | | | | | ✓ (waits for Pages to serve the same commit) |
| Daily (13:37 UTC) | | | | | | | ✓ |
| Weekly (Monday 06:17 UTC) | | | ✓ | | | | |
| By hand | | ✓ | | ✓ | | ✓ | ✓ |

Pushes to feature branches start nothing until a PR is open. Cloudflare Pages also builds a preview of every branch, which shows as the `Cloudflare Pages` check. Production deploys of `main` go through `pages-deploy.yml` instead (section 6). Dependabot opens its PRs into `maxbranch`: pip, npm and the Docker base image weekly, and GitHub Actions monthly.

## 2. Jobs and required checks

The green boxes are **required checks**: `maxbranch` and `main` both need them green before a PR can merge. Everything else reports but doesn't block.

```mermaid
flowchart TB
    subgraph CI["CI (ci.yml)"]
        Backend["Backend (pytest)<br/>Python 3.15, MongoDB mocked"]
        Frontend["Frontend (lint + build)<br/>ESLint, Vitest, tsc + Vite build"]
        AuditPy["Audit (pip-audit)<br/>runtime requirements"]
        AuditNpm["Audit (npm)<br/>production deps block,<br/>dev deps report only"]
    end
    subgraph E2E["E2E (e2e.yml)"]
        PW["Playwright (Chromium)<br/>real API + MongoDB service,<br/>desktop and 360px phone, axe scan"]
    end
    subgraph CodeQL["CodeQL (codeql.yml)"]
        CQpy["Analyze (python)"]
        CQjs["Analyze (javascript-typescript)"]
    end
    subgraph Docker["Docker image (docker.yml)"]
        DBuild["Docker image (build)<br/>backend/Dockerfile, started like<br/>Render runs it, /health"]
        DScan["Docker image (scan)<br/>Trivy, report only"]
    end

    Backend & Frontend & PW & CQpy & CQjs & DBuild --> Merge{"PR can merge<br/>(a person merges)"}

    classDef required fill:#d4edda,stroke:#2e7d32,color:#1b3a1f
    classDef optional fill:#f3f3f3,stroke:#999,color:#333
    class Backend,Frontend,PW,CQpy,CQjs,DBuild required
    class AuditPy,AuditNpm,DScan optional
```

| Check | Workflow | Required | What it covers |
| --- | --- | --- | --- |
| `Backend (pytest)` | `ci.yml` | yes | Backend unit and API tests. No live database or network. |
| `Frontend (lint + build)` | `ci.yml` | yes | ESLint, Vitest unit tests and the production build |
| `Playwright (Chromium)` | `e2e.yml` | yes | Browser tests against the real API and a seeded MongoDB, plus the axe accessibility scan. The MongoDB service image comes from `public.ecr.aws/docker/library/mongo:7`, because Docker Hub rate-limits anonymous pulls from shared runners |
| `Analyze (python)` and `Analyze (javascript-typescript)` | `codeql.yml` | yes | CodeQL static security analysis |
| `Docker image (build)` | `docker.yml` | yes | Builds `backend/Dockerfile`, runs `pip check` in it, then starts it the way Render does (production mode, the image's own start command, non-root, read-only filesystem, stand-in secrets, no database) and checks that `/health` answers. The `python` base image is pulled through `mirror.gcr.io`, falling back to Docker Hub |
| `Docker image (scan)` | `docker.yml` | no | Trivy (pinned by digest, from `ghcr.io`) scans the built image, OS packages and Python packages, for HIGH and CRITICAL vulnerabilities that have a fix. Report only: the findings go to the run summary and a warning annotation |
| `Audit (pip-audit)` and `Audit (npm)` | `ci.yml` | no | Known-vulnerable dependencies. Optional, so a new upstream advisory doesn't block every merge. |
| `Claude review`, `AI tests / ...` | `ai-review.yml` | no | AI review, fixes and tests on PRs into `main` (section 3) |
| `Cloudflare Pages` | Cloudflare | no | Preview build of the branch |
| `Deploy site (Cloudflare Pages)` | `pages-deploy.yml` | no | Calls the Pages deploy hook once the required checks on a `main` commit pass (section 6). Not a PR check: its runs belong to the `maxbranch` head, so Render doesn't wait for them |
| `Smoke test (production)`, `Alert` | `smoke.yml` | no | Read-only checks of the live site and API after each deploy and daily (section 5). Not a PR check: it runs on `main` only |

After a release merges into `main`, the same checks run on the `main` commit, except Playwright. Render deploys the API only once they've all passed, so it never builds an image that failed `Docker image (build)` (`autoDeployTrigger: checksPass`). `pages-deploy.yml` holds back the site the same way (section 6).

## 3. The AI agents on a release PR

On a PR into `main` (in practice `maxbranch` → `main`), `ai-review.yml` runs these jobs. Arrows show the order. `ai-tests.yml` reuses the `ci.yml` and `e2e.yml` jobs from section 2 rather than copying their steps.

```mermaid
flowchart TB
    Start["PR into main opened, reopened, marked ready,<br/>or ai-review label added"] --> Changes & Review

    Changes["Changed files<br/>did source code change?"]
    Review["Claude review<br/>reads open threads and /ai requests,<br/>reviews the diff, fixes P0 to P3 in order,<br/>one local commit per fix"]

    Review -- "fix commits" --> PushFixes["Push AI fix commits<br/>checks the commits,<br/>pushes to a new ai-fix/... branch"]

    Changes -- "code changed" --> Tests
    PushFixes --> Tests
    subgraph Tests["AI tests (ai-tests.yml)"]
        Write["Write tests<br/>test files only"]
        Write -- "tests written" --> RegCI["Regression: ci.yml jobs<br/>with the new tests"]
        Write -- "tests written" --> RegE2E["Regression: e2e.yml job<br/>with the new tests"]
        RegCI & RegE2E -- "all green" --> PushTests["Commit the AI tests<br/>to the same ai-fix/... branch"]
    end

    Review & PushFixes & Tests --> Finish["Report AI fixes<br/>replies on threads, posts the<br/>'open a PR' link, removes the label"]

    Finish --> Owner["You open a PR from ai-fix/... into maxbranch.<br/>The required checks run, and you merge or close it."]
```

- **It runs once per PR,** plus once for each time you add the `ai-review` label. Pushes don't start it, so it can't loop.
- **It never pushes to `maxbranch` or `main`.** Fixes reach them only through a PR that you open and merge.
- **None of its checks are required.** The PR into `main` still needs the section 2 checks.

See [ci-agents.md](ci-agents.md) for the guardrails, switches and cost.

## 4. What the agents do, step by step

### Review-and-fix agent (`Claude review`)

One Claude session (Sonnet by default, capped at `AI_REVIEW_MAX_USD` and 60 turns). The workflow prepares its input and handles everything that needs write access. The agent only reads, edits and makes local commits.

```mermaid
flowchart TB
    subgraph Prep["Workflow, before the agent"]
        Fetch["Fetch the PR's review threads<br/>and comments (GraphQL)"]
        Filter["Keep only: open, current threads started by you,<br/>a collaborator or the AI review; replies by them;<br/>/ai requests since the last AI review.<br/>Drop threads it already answered."]
        Fetch --> Filter --> Feedback[".ai-review/feedback.json"]
    end

    subgraph Agent["Agent session"]
        Read["1. Read feedback.json"]
        Diff["2. Read the diff and nearby code,<br/>look for new bugs, security problems,<br/>broken conventions"]
        Rank["3. One list, ranked:<br/>P0 security, data loss, prod breakage<br/>P1 bugs<br/>P2 tests, docs, conventions<br/>P3 minor"]
        Next{"Next item<br/>(highest first)"}
        Check{"Real problem,<br/>allowed file?"}
        Fix["Smallest fix, plus a test if behaviour changes,<br/>then git commit straight away"]
        Decline["Mark declined,<br/>or leave open with a reason"]
        Log["Update .ai-review/results.json"]
        Done{"List done, or turns<br/>or budget used up?"}
        Inline["Inline [Pn] comment on each<br/>new finding it didn't fix"]
        Summary["Post the AI review summary:<br/>fixed (commit), declined (why), open"]

        Read --> Diff --> Rank --> Next --> Check
        Check -- "yes" --> Fix --> Log
        Check -- "no" --> Decline --> Log
        Log --> Done
        Done -- "no" --> Next
        Done -- "yes" --> Inline --> Summary
    end

    subgraph After["Workflow, after the agent"]
        Bundle["Bundle the local commits"]
        Verify["Push AI fix commits: no merges, no protected files,<br/>no symlinks; push to ai-fix/... only"]
        Reply["Report AI fixes: reply on each handled thread,<br/>post the 'open a PR' link, remove the label"]
        Bundle --> Verify --> Reply
    end

    Feedback --> Read
    Summary --> Bundle
```

The agent commits each fix as soon as it's made. If it reaches its budget or turn cap partway through, the fixes it finished are still pushed, and the rest are listed as open. Add the `ai-review` label to carry on.

### Test agent (`AI tests / Write tests`)

Runs only when the PR changes source code. One Claude session (Sonnet by default, capped at `AI_TESTS_MAX_USD` and 60 turns), with the backend and frontend dependencies installed, so it can run the tests it writes.

```mermaid
flowchart TB
    Diff["1. Read the diff,<br/>list changed behaviour with no test"]
    Kind{"What changed?"}
    Py["Backend: pytest in backend/tests/<br/>(MongoDB and network mocked)"]
    Vi["Frontend logic: Vitest<br/>next to the module"]
    Pw["UI: Playwright spec in frontend/e2e/<br/>(can't run here; runs in the regression)"]
    Run["2. Run the new pytest or Vitest tests, and lint them"]
    Pass{"Pass?"}
    Keep["Keep the test"]
    Bug{"Test wrong,<br/>or app wrong?"}
    FixTest["Fix the test"]
    Report["Drop the test,<br/>report the bug"]
    Comment["3. Post the AI tests comment:<br/>tests added, bugs found"]

    Diff --> Kind
    Kind --> Py & Vi & Pw
    Py & Vi --> Run --> Pass
    Pass -- "yes" --> Keep
    Pass -- "no" --> Bug
    Bug -- "test" --> FixTest --> Run
    Bug -- "app" --> Report
    Pw --> Keep
    Keep & Report --> Comment

    Comment --> Collect["Workflow: keep only test files<br/>(no conftest.py, no deletions)"]
    Collect --> Regression["Full regression with the new tests:<br/>ci.yml jobs + Playwright and axe"]
    Regression -- "all green" --> Commit["Commit the tests to the ai-fix/... branch"]
    Regression -- "anything fails" --> Fail["The AI tests check fails,<br/>nothing is committed"]
```

## 5. Post-deploy smoke test

`smoke.yml` checks the **live** production site and API, read-only, to catch what the test suites can't see: env vars, CORS, CSP and other deploy config. It's the automated part of [deploy.md](deploy.md#8-post-deploy-smoke-test) step 8.

```mermaid
sequenceDiagram
    participant GH as GitHub (main)
    participant R as Render
    participant P as Cloudflare Pages
    participant S as smoke.yml

    GH->>R: all checks passed (checksPass)
    GH->>P: all checks passed: pages-deploy.yml<br/>calls the deploy hook, Pages builds main
    R->>GH: deployment "main - wheredid-api": in_progress
    R->>GH: deployment status: success (new API live)
    GH->>S: deployment_status event
    loop every 20 s, up to 20 min
        S->>P: GET /version.json
        P-->>S: {"commit": "<sha>"}
    end
    Note over S: same commit, or a newer one on main
    S->>R: /health GET + HEAD, /ready, CORS preflights
    S->>P: GET / (headers), headless Chromium loads today's Daily
    S->>GH: on failure, open or comment on the alert issue.<br/>On the next pass, close it.
```

**When it runs.**

- **After each deploy.** Render reports every deploy of `main` to GitHub as a deployment in the `main - wheredid-api` environment. Its `success` status means the new API is live, and that event starts the workflow. A `failure` or `error` status fails the run at once, since production still runs the old version. It doesn't trigger on "push to `main`": Render deploys only once every check on the commit has passed, so a check that waited for the deploy would block it.
- **Daily at 13:37 UTC,** a cheap uptime and config check of whatever is live (expired settings, a broken daily, a paused database). GitHub turns off scheduled workflows after 60 days without repo activity.
- **By hand:** Actions > Smoke test > Run workflow (on `main`). Don't start it within a few minutes of merging into `main`: the run counts as a check on the newest `main` commit, and if production is broken at that moment, Render won't deploy that commit (the fix). The same applies, rarely, to the daily run.

**How it waits for the new version.** The API side needs no waiting, because Render's `success` status is the signal. For the site, the Pages build writes `version.json` (`{"commit": "<sha>"}`, from `CF_PAGES_COMMIT_SHA`; see `frontend/vite.config.ts`), and the workflow polls `https://wheredid.pages.dev/version.json` every 20 seconds, for up to 20 minutes, until it names the deployed commit. If it names a newer `main` commit, another merge came in, so it tests that one. If Pages never gets there, the run fails and points at the Pages build.

**What it checks** (`frontend/smoke/production.smoke.ts`, config `frontend/playwright.smoke.config.ts`, desktop Chromium, one test at a time):

| Check | Catches |
| --- | --- |
| `/health` answers GET and HEAD with 200, waiting up to 2.5 minutes for the free instance to wake | API down, or not waking |
| `/ready` is 200 with `status: ready`, `database: ok`, over 1,000 players, and today's game date in `America/New_York` | Atlas unreachable (`MONGODB_URL`), no player data, wrong `GAME_TZ` |
| CORS preflight: `https://wheredid.pages.dev` is allowed, another origin isn't | `FRONTEND_URL` wrong or too broad |
| The site serves the app with the exact CSP from this commit's `frontend/public/_headers`, its `connect-src` names the API, plus HSTS, `nosniff` and `X-Frame-Options` | `_headers` not deployed, CSP blocking the API |
| `version.json` names the expected commit | The site serves an old or wrong build |
| Headless Chromium loads today's Daily: the player's name shows, the guess box is enabled, every API call is 2xx, nothing goes to `localhost`, and there are no console errors, page errors or failed requests (CSP violations show up as console errors) | `VITE_API_URL`, CSP, CORS from the browser, broken bundle |

Only GET, HEAD and OPTIONS reach production: about 10 requests to the API, plus the page load. The page's one write, the `daily_start` analytics event (`POST /events`), is answered inside the browser, so smoke runs never count as players. The requests' user agent ends in `WhereDid-smoke-test`.

**Alerts.** A failed run emails the owner (GitHub's default; for the daily run, whoever last edited its `cron` line). The `Alert` job also opens an issue titled **Production smoke test is failing**, or comments on it if it's already open, and the next passing run closes it. It uses only the job's `GITHUB_TOKEN` with `issues: write`, no secrets. Traces of a failed run are in the `smoke-test-results` artifact.

**Run it locally** (read-only against production): `cd frontend && npm run test:smoke`. `SMOKE_SITE_URL` and `SMOKE_API_URL` point it at another deploy, and `SMOKE_EXPECT_COMMIT=<sha>` also requires that commit in `version.json`. Locally a missing `version.json` is skipped; the workflow requires it (`SMOKE_REQUIRE_VERSION=true`).

## 6. Gated Pages deploy

`pages-deploy.yml` deploys the production site only after the checks on the `main` commit pass, like Render's `checksPass`. Cloudflare Pages has automatic production deploys turned off and a deploy hook for `main`, whose URL is the `PAGES_DEPLOY_HOOK_URL` secret. Setup and the dashboard steps are in [deploy.md](deploy.md#gated-production-deploys).

```mermaid
flowchart TB
    Done["CI, CodeQL or Docker image<br/>finished on main<br/>(push or run by hand)"] --> Secret{"PAGES_DEPLOY_HOOK_URL<br/>set?"}
    Secret -- "no" --> NoSecret["Notice, exit.<br/>Pages deploys on its own<br/>until auto deploys are off"]
    Secret -- "yes" --> Head{"Commit still<br/>main's head?"}
    Head -- "no" --> Newer["Skip: the newer commit<br/>deploys after its own checks"]
    Head -- "yes" --> Checks{"Every check<br/>on the commit"}
    Checks -- "one failed" --> Failed["Skip: the site keeps<br/>the previous version"]
    Checks -- "some still running" --> Wait["Exit: a later run<br/>picks it up"]
    Checks -- "all passed" --> Last{"Did this workflow own<br/>the last check to finish?"}
    Last -- "no" --> Other["Exit: that workflow's<br/>run deploys"]
    Last -- "yes" --> Hook["POST to the deploy hook<br/>(3 tries, none after a timeout)"]
    Hook --> Build["Cloudflare builds main<br/>with the dashboard settings"]
    Build -. "version.json" .-> Smoke["smoke.yml waits for it"]
```

- **It waits for every check on the commit, the same rule as Render's `checksPass`.** That's every GitHub Actions check run on the `main` commit, the newest per name, except the smoke test and its alert (they run after the deploy). Each must end `success`, `skipped` or `neutral`. So a failed audit holds back the site as well as the API, and the site never ships ahead of an API that Render held back. `Backend (pytest)`, `Frontend (lint + build)`, `Analyze (python)`, `Analyze (javascript-typescript)` and `Docker image (build)` must also be present, so it doesn't deploy before their workflow has started. `Playwright (Chromium)` doesn't run on `main`. Every step of `Docker image (scan)` is `continue-on-error`, so the scan can't fail and hold back a deploy.
- **It calls the hook once per commit.** Several runs can see every check passed when workflows finish close together, so only the run started by the workflow that owns the last check to finish calls the hook. A workflow run by hand on `main` (for example Docker image > Run workflow after a flaky build) counts too, so it can deploy when it's the last to finish. A hook call that times out isn't retried, because Cloudflare may already be building.
- **It builds `main`'s head, not a fixed commit.** The hook takes no commit, so a push to `main` in the few seconds between the head check and the hook call would be built before its own checks finish. Releases are minutes apart, so this is accepted; `wrangler pages deploy` of a fixed build would close it. There's deliberately no `concurrency` group, because GitHub would cancel queued runs in it.
- **It runs from `maxbranch`.** `workflow_run` workflows use the default branch's copy of the file, and their runs are attached to the default branch's head commit. So the job doesn't show as a check on the `main` commit, and Render doesn't wait for it.
- **Permissions:** `checks: read` and `contents: read`. The secret only goes to `curl`, and the log never prints it.
- **By hand:** Actions > Pages deploy > Run workflow deploys `main`'s head if all its checks have passed. Use it after a failed hook call. After a failed check, prefer **Re-run failed jobs** on that run; its success starts this workflow again.

## Where to look when something fails

First check which step failed (`gh run view <run-id> --log-failed`). A failure in "Set up job" or "Initialize containers" is infrastructure, such as an image pull, and a re-run won't help while it lasts; see [testing.md](testing.md#when-a-ci-run-fails).

| Failed | Start with |
| --- | --- |
| `Backend (pytest)` | The job log. Run it locally with `cd backend && pytest -q`. |
| `Frontend (lint + build)` | The job log. Run it locally with `cd frontend && npm run lint && npm test && npm run build`. |
| `Playwright (Chromium)` | The `playwright-report` artifact on the run's summary page, with traces (see [testing.md](testing.md#debugging-a-failure)) |
| `Docker image (build)` | Which step failed: the build (a Dockerfile change, or a package without a Linux wheel for Python 3.15), `pip check`, or the start-up check (the container log is printed in that step) |
| `Docker image (scan)` | The run summary lists each finding and the version that fixes it. Usually a newer base image fixes OS packages (Dependabot proposes it weekly) and a lock update fixes Python packages |
| `Analyze (...)` | Security > Code scanning |
| `Audit (...)` | The job log, then [security.md](security.md) for the known exceptions |
| `Smoke test (production)` | Which step failed. "Stop if the Render deploy failed": the Render deploy log linked in the error. "Wait for Cloudflare Pages": the `Pages deploy` run for that commit (did it call the hook?), then the Pages build. "Run the smoke test": the test that failed names the problem, and the `smoke-test-results` artifact has traces. Then fix forward or roll back ([deploy.md](deploy.md#how-to-roll-back)). |
| `Deploy site (Cloudflare Pages)` | The job log names the checks it found. If the hook call failed, re-run the job or use Run workflow. If the job passed but nothing deployed, check the Pages project's **Deployments** list and its deploy hook (section 6) |
| `Claude review` or `AI tests / ...` | The job log. An API error usually means the prepaid balance is used up (see [ci-agents.md](ci-agents.md#cost)). |
