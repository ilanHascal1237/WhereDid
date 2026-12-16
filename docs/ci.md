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
        Manual["By hand<br/>(Actions tab)"]
    end

    subgraph Workflows
        CI["CI<br/>ci.yml"]
        E2E["E2E<br/>e2e.yml"]
        CodeQL["CodeQL<br/>codeql.yml"]
        AI["AI review<br/>ai-review.yml"]
    end

    PRmax --> CI & E2E & CodeQL
    Pushmax --> CI & E2E & CodeQL
    PRmain --> CI & E2E & CodeQL
    PRmain -- "opened, reopened,<br/>ready for review" --> AI
    Label --> AI
    Pushmain --> CI & CodeQL
    Weekly --> CodeQL
    Manual --> E2E

    Pushmain --> Deploy["Deploy<br/>Render after all checks pass,<br/>Cloudflare Pages on every push"]
```

| Event | CI | E2E | CodeQL | AI review |
| --- | --- | --- | --- | --- |
| PR into `maxbranch` | ✓ | ✓ | ✓ | |
| Push to `maxbranch` | ✓ | ✓ | ✓ | |
| PR into `main` | ✓ | ✓ | ✓ | once, when opened, reopened or marked ready |
| `ai-review` label added to a PR into `main` | | | | ✓ |
| Push to `main` | ✓ | | ✓ | |
| Weekly (Monday 06:17 UTC) | | | ✓ | |
| By hand | | ✓ | | |

Pushes to feature branches start nothing until a PR is open. Cloudflare Pages also builds a preview of every branch, which shows as the `Cloudflare Pages` check. Dependabot opens its PRs into `maxbranch`: pip, npm and the Docker base image weekly, and GitHub Actions monthly.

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

    Backend & Frontend & PW & CQpy & CQjs --> Merge{"PR can merge<br/>(a person merges)"}

    classDef required fill:#d4edda,stroke:#2e7d32,color:#1b3a1f
    classDef optional fill:#f3f3f3,stroke:#999,color:#333
    class Backend,Frontend,PW,CQpy,CQjs required
    class AuditPy,AuditNpm optional
```

| Check | Workflow | Required | What it covers |
| --- | --- | --- | --- |
| `Backend (pytest)` | `ci.yml` | yes | Backend unit and API tests. No live database or network. |
| `Frontend (lint + build)` | `ci.yml` | yes | ESLint, Vitest unit tests and the production build |
| `Playwright (Chromium)` | `e2e.yml` | yes | Browser tests against the real API and a seeded MongoDB, plus the axe accessibility scan. The MongoDB service image comes from `public.ecr.aws/docker/library/mongo:7`, because Docker Hub rate-limits anonymous pulls from shared runners |
| `Analyze (python)` and `Analyze (javascript-typescript)` | `codeql.yml` | yes | CodeQL static security analysis |
| `Audit (pip-audit)` and `Audit (npm)` | `ci.yml` | no | Known-vulnerable dependencies. Optional, so a new upstream advisory doesn't block every merge. |
| `Claude review`, `AI tests / ...` | `ai-review.yml` | no | AI review, fixes and tests on PRs into `main` (section 3) |
| `Cloudflare Pages` | Cloudflare | no | Preview build of the branch |

After a release merges into `main`, the same checks run on the `main` commit, except Playwright. Render deploys the API only once they've all passed (`autoDeployTrigger: checksPass`). Pages deploys on every push to `main` without waiting.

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

## Where to look when something fails

First check which step failed (`gh run view <run-id> --log-failed`). A failure in "Set up job" or "Initialize containers" is infrastructure, such as an image pull, and a re-run won't help while it lasts; see [testing.md](testing.md#when-a-ci-run-fails).

| Failed | Start with |
| --- | --- |
| `Backend (pytest)` | The job log. Run it locally with `cd backend && pytest -q`. |
| `Frontend (lint + build)` | The job log. Run it locally with `cd frontend && npm run lint && npm test && npm run build`. |
| `Playwright (Chromium)` | The `playwright-report` artifact on the run's summary page, with traces (see [testing.md](testing.md#debugging-a-failure)) |
| `Analyze (...)` | Security > Code scanning |
| `Audit (...)` | The job log, then [security.md](security.md) for the known exceptions |
| `Claude review` or `AI tests / ...` | The job log. An API error usually means the prepaid balance is used up (see [ci-agents.md](ci-agents.md#cost)). |
