# Docs

**Start with [backlog.md](backlog.md)**: everything still outstanding, including the CI/CD improvements and the go-live steps. What each release shipped, with revert notes, is in [CHANGELOG.md](../CHANGELOG.md).

The code diagrams (architecture, state, sequence) reflect the current code; update them alongside the code they describe. The later phases in deployment-architecture.md are plans and say so.

- [architecture.md](architecture.md) — system container diagram + backend module layering
- [state-diagrams.md](state-diagrams.md) — Daily mode and Endless/Mascot (`StreakGame`) state machines
- [sequence-diagrams.md](sequence-diagrams.md) — daily guess flow, endless/mascot round flow, ESPN background sync
- [hosting.md](hosting.md) — why the live $0 stack was chosen (options compared), environment variables, and when to scale up toward 50–100K players
- [deployment-architecture.md](deployment-architecture.md) — diagrams of the live deployment, the deploy pipeline, and the planned phase 1 and phase 2 architectures
- [round-tokens.md](round-tokens.md) — signed round tokens that keep the answer hidden until a round is over
- [deploy.md](deploy.md) — step-by-step go-live runbook (Atlas, Render, Cloudflare Pages, UptimeRobot), as actually done
- [backups.md](backups.md) — mongodump exports of the production database: setup, schedule, restore
- [data-migration.md](data-migration.md) — what to carry over when the Render plan, the backend host, the database or the frontend domain changes
- [security.md](security.md) — threat model, controls, attack-pass findings, residual risks and the owner's security checklist
- [ci.md](ci.md) — CI diagrams: what runs on which event, the required checks, and what the AI agents do step by step
- [testing.md](testing.md) — unit tests and the Playwright end-to-end suite: running it, seed data, debugging with the trace viewer, and regenerating the README screenshots
- [ci-agents.md](ci-agents.md) — the AI review-and-fix and test agents on PRs into main: when they run, where fixes go, guardrails, switches, cost and turning them off
- [observability.md](observability.md) — the owner-only admin view, request logs, metrics, traces and gameplay analytics
- [push-notifications.md](push-notifications.md) — opt-in daily reminder push: the plan, how it works, owner setup (VAPID keys, scheduler token) and what to try on real phones
- [gameplay.md](gameplay.md) — popularity score, tiers and how each mode picks players
- [design-system.md](design-system.md) — colors, type, spacing and components used by the frontend
