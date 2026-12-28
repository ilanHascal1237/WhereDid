# Deployment architecture: today and as it scales

Diagrams of how WhereDid is deployed now (about 1K daily players) and how it would grow toward 50–100K. The reasoning, numbers and triggers are in [hosting.md](hosting.md#when-to-scale-up), and the work items are in [backlog.md](backlog.md) under "Scaling". The first diagram describes the live system; the later ones are plans, so update them when a phase actually ships.

- [1. Today: free stack](#1-today-free-stack)
- [2. How a change reaches production](#2-how-a-change-reaches-production)
- [3. Phase 1: paid instance and in-memory cache](#3-phase-1-paid-instance-and-in-memory-cache-5-10k-players)
- [4. Phase 2: several instances](#4-phase-2-several-instances-25k-players)
- [5. Daily-challenge request, today and from phase 1](#5-daily-challenge-request-today-and-from-phase-1)
- [6. When to move between phases](#6-when-to-move-between-phases)

## 1. Today: free stack

Live since 2026-12-15. Cost: $0/month.

```mermaid
flowchart LR
    Browser["Player's browser<br/>React app<br/>streaks in localStorage"]
    Pages["Cloudflare Pages<br/>wheredid.pages.dev<br/>static build"]
    Pinger["UptimeRobot<br/>pings /health"]
    ESPN["ESPN site API<br/>rosters, colleges"]
    CDN["ESPN image CDN<br/>headshots, logos"]

    subgraph Render["Render free: 0.1 CPU, 512 MB, sleeps after 15 idle min"]
        Edge["Render edge (Cloudflare)<br/>sets CF-Connecting-IP"]
        subgraph Proc["One uvicorn worker (FastAPI)"]
            Routes["/game, /players,<br/>/events, /admin"]
            Mem["In-process state<br/>rate limits, college and Endless caches,<br/>Daily player counts (60 s),<br/>admin logs and traces"]
            Sync["ESPN sync loop<br/>checks every 6 h,<br/>syncs if over 7 days old"]
            Queue["Analytics queue<br/>batched writes"]
        end
        Edge --> Routes
    end

    subgraph Atlas["MongoDB Atlas M0: 512 MB, ~100 ops/s, no backups"]
        Players[("players")]
        Daily[("daily_challenges")]
        Events[("events<br/>TTL 30-90 days")]
        Meta[("analytics_meta<br/>only if ANALYTICS_SALT unset")]
        SavedTraces[("traces<br/>errors, slow, jobs; TTL 14 days")]
    end

    Browser -- "site files" --> Pages
    Browser -- "API calls, HTTPS" --> Edge
    Browser -- "images" --> CDN
    Pinger -. "keep-alive" .-> Edge
    Routes <--> Players
    Routes <--> Daily
    Routes -- "POST /events" --> Queue
    Queue --> Events
    Routes -- "admin reports,<br/>Daily player counts" --> Events
    Routes -- "saved traces" --> SavedTraces
    Sync -- "fetch" --> ESPN
    Sync -- "upsert" --> Players
```

Weak points: the keep-alive pinger is load-bearing, a restart wipes the in-process state, and M0's operation limit is the first ceiling.

## 2. How a change reaches production

Work starts on a short-lived feature branch cut from `maxbranch`, the integration branch, and reaches production through two PRs. `main` is protected: a PR with `Backend (pytest)`, `Frontend (lint + build)`, both CodeQL analyses, `Playwright (Chromium)` and `Docker image (build)` green, no force-pushes or deletion, and no exemption for admins. `maxbranch` is not protected (since 2026-12-26), so the same checks run on its PRs but waiting for them is a convention. Every push to `maxbranch` also runs CI and Playwright, which catches PRs that pass alone but break together, and direct pushes that skipped the PR.

Everything deploys from `main`, and only after the checks on the `main` commit pass. Render waits for every GitHub check (`autoDeployTrigger: checksPass` in `render.yaml`). Cloudflare Pages has automatic production deploys turned off; `pages-deploy.yml` calls its deploy hook once every check on the commit has passed.

```mermaid
flowchart LR
    Feat["Feature branch<br/>from maxbranch"] --> PR1["PR into maxbranch"]
    PR1 --> Checks1["GitHub checks<br/>pytest, lint, Vitest, build,<br/>CodeQL, audits, Playwright"]
    Checks1 -- "merge" --> Int["maxbranch<br/>(integration)"]
    Int --> PR["PR into main"]
    PR --> Checks["Same checks again,<br/>plus AI review and test agents"]
    Checks -- "merge" --> Main["main"]
    Main --> CI2["CI, CodeQL, Docker image<br/>on the main commit<br/>(no Playwright)"]
    CI2 -- "all pass" --> RenderDeploy["Render builds<br/>backend/Dockerfile"]
    CI2 -- "all pass" --> Gate["pages-deploy.yml<br/>calls the Pages deploy hook"]
    Gate --> PagesBuild["Cloudflare Pages build<br/>needs VITE_API_URL"]
    CI2 -- "any fail" --> Skip["Render and Pages<br/>skip the deploy"]
    PagesBuild --> Site["wheredid.pages.dev"]
    RenderDeploy --> API["wheredid-api.onrender.com"]
    API -- "deploy succeeded" --> Smoke["Smoke test (smoke.yml)<br/>waits for Pages to serve the commit,<br/>then checks site + API read-only"]
    Site -. "version.json" .-> Smoke
    Smoke -- "fails" --> Alert["Email + 'Production smoke test<br/>is failing' issue"]
```

After Render's deploy succeeds, `smoke.yml` waits until the site's `version.json` names the same commit, then checks the live site and API, and alerts on failure. It also runs daily. See [ci.md](ci.md#5-post-deploy-smoke-test).

[ci.md](ci.md) shows which workflows and checks run on each event, and what the AI agents do on a release PR.

Since 2026-12-18 (release #49), Pages no longer deploys `main` on its own: automatic production deploys are off, and `pages-deploy.yml` calls the deploy hook once the checks on the `main` commit pass ([deploy.md](deploy.md#gated-production-deploys)).

## 3. Phase 1: paid instance and in-memory cache (~5-10K players)

Cost: about $7-15/month. Same shape as today, with two changes: Render Starter (0.5 CPU, never sleeps, so no pinger is needed for uptime) and the active players, colleges and each date's daily pick held in memory, so the hot path barely touches Atlas.

```mermaid
flowchart LR
    Browser["Player's browser"]
    Pages["Cloudflare Pages"]
    ESPN["ESPN site API"]
    Monitor["UptimeRobot<br/>alerting only"]

    subgraph Render["Render Starter: 0.5 CPU, always on"]
        subgraph Proc["One uvicorn worker (FastAPI)"]
            Routes["Routes"]
            Cache["NEW: in-memory cache<br/>~2,600 players, ~260 colleges,<br/>daily pick per date<br/>refreshed after sync and on a TTL"]
            Mem["Rate limits, admin logs"]
            Sync["ESPN sync loop"]
            Queue["Analytics queue<br/>caps sized to traffic"]
        end
    end

    subgraph Atlas["Atlas M0, or Flex if storage or ops/s run short"]
        Players[("players")]
        Daily[("daily_challenges")]
        Events[("events")]
    end

    Browser --> Pages
    Browser --> Routes
    Monitor -. "/health, /ready" .-> Routes
    Routes --> Cache
    Cache -- "cache miss or refresh" --> Players
    Cache -- "first request of the day" --> Daily
    Queue --> Events
    Sync --> ESPN
    Sync --> Players
    Sync -. "refresh" .-> Cache
```

## 4. Phase 2: several instances (~25K+ players)

Cost: about $50-100/month. Everything that blocks a second instance moves out of the web process: the sync becomes a cron job, rate limiting moves to the Cloudflare edge, and caches refresh on a TTL instead of waiting to be told about a sync. Round tokens are already stateless (HMAC-signed), so any instance can check any guess.

```mermaid
flowchart LR
    Browser["Player's browser"]
    Pages["Cloudflare Pages"]
    ESPN["ESPN site API"]

    subgraph CF["Cloudflare, custom API domain"]
        WAF["WAF rate-limit rules<br/>replace in-process limits"]
    end

    subgraph Render["Render: 2-3 Starter or Standard instances"]
        LB["Render load balancer"]
        API1["API instance 1<br/>in-memory cache, TTL refresh"]
        API2["API instance 2<br/>in-memory cache, TTL refresh"]
        API3["API instance 3<br/>in-memory cache, TTL refresh"]
        Cron["Render Cron Job<br/>scripts/sync_players.py<br/>weekly"]
        LB --> API1
        LB --> API2
        LB --> API3
    end

    subgraph Atlas["Atlas Flex, then M10 (backups, SLA)"]
        Players[("players")]
        Daily[("daily_challenges")]
        Events[("events")]
    end

    OTel["Hosted logs and traces<br/>optional, via the OTel hook"]

    Browser --> Pages
    Browser --> WAF --> LB
    API1 & API2 & API3 --> Players
    API1 & API2 & API3 --> Daily
    API1 & API2 & API3 --> Events
    API1 & API2 & API3 -.-> OTel
    Cron --> ESPN
    Cron --> Players
```

Web instances run with `AUTO_SYNC=false`. Two instances creating the same day's pick is already safe: the unique index on `daily_challenges (kind, date)` plus an upsert means only one pick is stored.

## 5. Daily-challenge request, today and from phase 1

Today each `GET /game/daily-challenge` does two Atlas reads. From phase 1, only the first request of the day (per instance) does.

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as API
    participant C as In-memory cache (phase 1)
    participant M as Atlas

    rect rgba(128, 128, 128, 0.12)
    Note over B,M: Today: every request
    B->>A: GET /game/daily-challenge
    A->>M: find daily_challenges (kind, date)
    M-->>A: player_id
    A->>M: find player by id
    M-->>A: player
    A-->>B: player + signed roundToken
    end

    rect rgba(128, 128, 128, 0.12)
    Note over B,M: Phase 1: first request of the day
    B->>A: GET /game/daily-challenge
    A->>C: daily pick for date?
    C-->>A: miss
    A->>M: find or create the day's pick
    M-->>A: player_id
    A->>C: store pick, player already cached
    A-->>B: player + signed roundToken
    end

    rect rgba(128, 128, 128, 0.12)
    Note over B,M: Phase 1: every later request
    B->>A: GET /game/daily-challenge
    A->>C: daily pick for date?
    C-->>A: player
    A-->>B: player + signed roundToken
    end
```

## 6. When to move between phases

```mermaid
flowchart TD
    P0["Today: free stack<br/>$0/month"]
    P0b["Render Starter<br/>~$7/month"]
    P1["Phase 1: in-memory cache,<br/>analytics caps sized<br/>~$7-15/month"]
    P2["Phase 2: cron sync, edge rate limits,<br/>2-3 instances, Atlas Flex or M10<br/>~$50-100/month"]

    P0 -- "real users arrive" --> P0b
    P0b -- "~5-10K daily players,<br/>Atlas near ~100 ops/s,<br/>or analytics events dropped" --> P1
    P1 -- "~25K+ daily players,<br/>or CPU steadily over 70%" --> P2
```

Fully static hosting is deliberately left out: it would ship the answers to the browser and undo the round-token anti-cheat work (see [hosting.md](hosting.md#when-to-scale-up)).
