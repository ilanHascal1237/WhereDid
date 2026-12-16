# Docs

**Start with [backlog.md](backlog.md)**: everything still outstanding, including the CI/CD improvements and the go-live steps.

Diagrams reflect the current code, not a target design — update them alongside the code they describe.

- [architecture.md](architecture.md) — system container diagram + backend module layering
- [state-diagrams.md](state-diagrams.md) — Daily mode and Endless/Mascot (`StreakGame`) state machines
- [sequence-diagrams.md](sequence-diagrams.md) — daily guess flow, endless/mascot round flow, ESPN background sync
- [hosting.md](hosting.md) — hosting proposal for ~1K users: options compared, recommended setup, deployment checklist (a plan, not the current deployment)
- [deployment-architecture.md](deployment-architecture.md) — diagrams of the live deployment, the deploy pipeline, and the planned phase 1 and phase 2 architectures for scaling to 50–100K players
- [round-tokens.md](round-tokens.md) — signed round tokens that keep the answer hidden until a round is over
- [deploy.md](deploy.md) — step-by-step go-live runbook (Atlas, Render, Cloudflare Pages, UptimeRobot), as actually done
- [backups.md](backups.md) — mongodump exports of the production database: setup, schedule, restore
- [data-migration.md](data-migration.md) — what to carry over when the Render plan, the backend host, the database or the frontend domain changes
- [security.md](security.md) — threat model, controls, attack-pass findings, residual risks and the owner's security checklist
- [testing.md](testing.md) — unit tests and the Playwright end-to-end suite: running it, seed data, debugging with the trace viewer
