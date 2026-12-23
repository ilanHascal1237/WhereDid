# Gameplay: who gets picked, and why

## The problem

> "i dont want there being just rando players no one is going to know."

Until now the only measure of fame was `experience` (pro seasons). Daily needed 7+ seasons, Endless Easy 8+, Medium 4+, Hard 1+. Seasons measure how long someone has been around, not whether anyone has heard of them, so the pool filled up with long-tenured backups, offensive linemen and special-teamers. A game about "where did *this guy* go to college?" only works when you know who this guy is.

## What ESPN gives us

The sync already calls `site.api.espn.com/.../teams/{id}/roster` for every team. I checked the live responses (December 2026) for fame signals:

| Signal | Where | Coverage | Used? |
| --- | --- | --- | --- |
| Position | roster `position.abbreviation` | all | **Yes**: NFL position factor |
| Experience (seasons) | roster `experience.years` | all | **Yes**, capped at 10 seasons so it can't carry a score alone |
| Salary history | roster `contracts[].salary`, `contract.salary` | most veterans; empty for some rookies and min-contract players | **Yes**: career-high salary, log-scaled. The best single proxy for "team thinks he's a star" |
| Starter / depth chart | `.../teams/{id}/depthcharts` (one extra request per team, 62 total) | all teams, both leagues | **Yes**: rank 0 = starter, rank 1 = backup |
| Jersey, debut year | roster `jersey`, `debutYear` | jersey: all; debutYear: mostly veterans | Stored for the UI, not scored |
| Headshot | roster `headshot.href` | basically every player | Not useful (no signal) |
| Injury / roster status | roster `injuries`, `status`, group `injuredReserveOrOut` | all | Not scored. IR stars should still count |
| Draft round/pick, stats, rankings | per-athlete endpoint `site.web.api.espn.com/apis/common/v3/.../athletes/{id}` (`displayDraft`, `statsSummary`) | all | **Not used yet**: one request per player (~2,600) would make the sync slow and fragile. Good follow-up for "notable" (recent #1 pick) and reveal facts |
| All-star / Pro Bowl / awards | not in the site API responses we use | none | No |

## Scoring model

Code: `backend/app/services/popularity.py`. Computed at sync time and stored on every player doc.

```
popularity = (starter pts + salary pts + experience pts) × position factor     (0–100)
```

| Component | Points | Rule |
| --- | --- | --- |
| Depth chart | 30 / 10 / 0 | 30 if first on any depth-chart slot (special teams counts only K, P, LS), 10 if second, else 0 |
| Salary | 0–40 | log-scaled career-high salary. NFL: $1M → 0, $45M → 40. NBA: $2M → 0, $50M → 40 |
| Experience | 0–30 | 3 per season, capped at 10 seasons |
| Position factor (NFL) | ×0.1–1.0 | QB 1.0 · RB/WR 0.95 · TE 0.9 · DE/LB 0.8 · CB/S/DT/DB 0.7 · FB 0.5 · OL (OT/G/C)/PK 0.45 · P 0.25 · LS 0.1 · any other position 0.6. NBA is always 1.0 |
| Curated household names | floor 90 | `backend/app/data/stars.json`, matched by name per league (case, punctuation and Jr./III ignored) |

Tiers: **star** ≥ 70 · **starter** ≥ 45 · **role** ≥ 20 · **deep** < 20.

Each doc also gets `fame_reasons` (e.g. `["Household name", "Starting QB", "Max-contract player", "12-year veteran"]`), `notable` (curated or a $40M+ season), `starter`, `depth_rank`, `max_salary`, `jersey` and `debut_year`.

If a team's depth-chart request fails during a sync, its players keep the `depth_rank` stored from the last good sync (and are re-scored with it), so one ESPN hiccup doesn't demote a whole roster to backups. A chart that loads but doesn't list a player still counts as "not on the chart".

Some example scores: Mahomes 100 (starting QB, $70M, 10 yrs), Kelce 81, T.J. Watt 80, a starting guard on a $27M deal 37 (role tier: playable on Hard, never Daily), a 12-year long snapper below 10 (deep).

Tier sizes on the December 2026 rosters (players with a college, practice squads excluded):

| League | Players | star | starter | role | deep |
| --- | --- | --- | --- | --- | --- |
| NBA | 467 | 114 | 98 | 93 | 162 |
| NFL | 2,095 | 140 | 336 | 724 | 895 |

The curated list exists for the cases the formula misses, mostly young stars on rookie deals (Cooper Flagg, Cade Cunningham, Anthony Edwards, and stars who happen to be listed as a backup on the current depth chart, like Lamar Jackson this week). Names that aren't on a current roster are ignored, so it's safe to leave retired names in. **Keep it short**: it's an override, not the model.

## Tiers per mode

| Mode | Tiers | Weighting (popularity^k) |
| --- | --- | --- |
| Daily (no difficulty: 4 guesses, 3 hints for everyone) | star | k = 1.0, deterministic from the date |
| Endless Easy | star | k = 2.0 (strong pull to the biggest names) |
| Endless Medium | star + starter | k = 1.5 |
| Endless Hard | star + starter + role | k = 0.75 (flatter, so it's actually hard) |
| (never) | deep | |

Other rules:

- **NBA/NFL split is unchanged.** Daily still picks the league from the date seed first, so NFL's 4× bigger roster doesn't dominate.
- **No repeat dailies.** A player used as the daily in the last 120 days is skipped (`DAILY_NO_REPEAT_DAYS`). If every star was used recently, repeats are allowed.
- **Graceful fallback.** If no player in the pool has a `tier` (data synced before this change), daily and endless fall back to the old experience rules. **A re-sync is needed to turn the new behaviour on.** The automatic weekly sync handles it, or run `python ./scripts/sync_players.py`.
- **Retired and released players drop out.** After a *complete* sync, ESPN players that no longer appear on any roster are flagged `active: false` and are never picked for Daily, Endless or Mascot rounds, or returned by player search. They aren't deleted, because `daily_challenges` stores player ids and past dailies must still show their player; college autocomplete still lists every college for the same reason. A returning player is re-activated by the next sync. Nothing is flagged if any team list or roster fetch failed, or if the sync found more than 20% fewer players than were active before (`MIN_COMPLETE_SYNC_RATIO` in `espn.py`).
- LS and P are still excluded outright, as before.
- Mascot mode is unchanged; it's about schools, not players.

All constants (`TIER_THRESHOLDS`, `DIFFICULTY_TIERS`, `DIFFICULTY_WEIGHT_EXPONENT`, position factors, salary scales) live at the top of `popularity.py`.

## API additions (additive only)

Every player payload (`/game/daily-challenge`, `/game/endless/next`, `/game/guess` once the round is won or lost, `/game/reveal/{id}?round_token=` for a finished round; see [round-tokens.md](round-tokens.md)) now also has:

| Field | When | Example |
| --- | --- | --- |
| `team` | always | `"Kansas City Chiefs"` |
| `position` | always | `"QB"` |
| `jersey` | always | `"15"` |
| `tier` | always | `"star"` (null before re-sync) |
| `experience` | reveal only | `10` |
| `popularity` | reveal only | `100` |
| `notable` | reveal only | `true` |
| `fameReasons` | reveal only | `["Household name", "Starting QB"]` |

Team, position and tier don't give away the college, so they're safe to show before the guess. They help the user place who the player is.

Hints are unchanged and already go from vague to specific (colors, then conference, then mascot). When the college is missing some of those, spelling hints fill in: first letter, word and letter counts, then last letter, so the Daily always has 3. The color hint's names come from `backend/app/services/colors.py`: an override table of official names comes first (Iowa "Black and Gold", Michigan "Maize and Blue"), then near-black reads Black and the rest goes to the nearest named color in the OKLab color space. The ESPN sync stores the result in `college_colors`. After changing the rules, run `backend/scripts/recolor_colleges.py` (a dry run unless `--write`) to rewrite stored players, including inactive ones the sync never touches. Player-context facts (team, position) don't narrow down the *college*, so they belong on the player card, not in the hint list.

## Proposed frontend UX changes (prioritized)

For the frontend agent. Everything here works with the current API unless marked **needs backend**. Status as of 2026-12-22 is noted at the start of each item.

1. **Richer player card before the guess.** *Not done:* `PlayerCard.tsx` shows only the headshot, name and league, and leaves the team out on purpose. Show headshot (`imageUrl`), `team`, `position` and `#jersey` under the name, e.g. "QB · #15 · Kansas City Chiefs". This is the biggest "oh, *that* guy" improvement and helps users recognize the player before they guess. Fields: `imageUrl`, `team`, `position`, `jersey`. Hide the line when the fields are null (pre-re-sync data).
2. **Satisfying reveal screen.** *Partly done:* the Daily result ticket (`ResultTicket.tsx`) shows the college logo and name, with player · team · class year; no headshot, and `fameReasons` isn't shown. After a win or loss, show the college logo (`collegeLogo`) and name (`college`) next to the headshot, plus a "Why this player" line built from `fameReasons` ("Starting QB · Max-contract player"). Fields: the final `/game/guess` response (won or lost, with a round token) → `college`, `collegeLogo`, `imageUrl`, `team`, `position`, `fameReasons`, `experience`.
3. **Progressive hint reveal in Daily.** *Done differently:* `HintReveal.tsx` reveals one hint per button press, on demand, rather than after each wrong guess. The Daily has since dropped its difficulties, and everyone gets 3 hints. The original proposal: all hints for the difficulty show at once. Instead, reveal one more hint after each wrong guess, up to the difficulty's cap: Easy starts with 1 and unlocks up to 3, Medium starts with 0–1 and unlocks up to 2. This makes each guess matter and stretches the round. Fields: `/game/hints/{id}?difficulty=` (already ordered vague → specific); slice on the client by wrong-guess count.
4. **Share card / emoji grid.** *Partly done:* `buildShareText` in `frontend/src/services/stats.ts` builds the text share, in a different format from the example (date, the trail with `N/M`, hints used, streak, and the site link; no league or tier). The image card isn't built. Wordle-style copy-to-clipboard: `WhereDid 2026-12-15 🏈 3/6 🟥🟥🟩` plus streak, no spoilers. Optionally add the tier badge ("⭐ Star") so harder days feel earned. Fields: `date`, `maxGuesses`, `player.league`, `player.tier`, local guess history. Phase 2: an image share card (headshot + logo, after the day ends) needs a server-rendered OG image (**needs backend**).
5. **Fame tier badge in Endless.** *Not done.* A small "⭐ Star / Starter / Role player" chip on each card, and scoring that rewards harder players (Role +3, Starter +2, Star +1) so Hard runs feel different. Fields: `player.tier`. Keep score rules client-side, or ask for a server-side multiplier later.
6. **"Did you know" on reveal.** *Not done.* One fact line: "10th NFL season", "Debuted 2017", "One of 3 Chiefs from Texas Tech" (the last one **needs backend**: a college/team count endpoint). Fields now: `experience`, `team`, `college`. Draft facts ("#10 overall pick, 2017") **need backend** (per-athlete `displayDraft`, see "What ESPN gives us").
7. **League/position-aware wrong-guess feedback.** *Not done* (the frontend has a reserved `close` guess state, but the backend doesn't send it). After a wrong guess, show "Not Alabama. Right conference!" when the guess shares the answer's conference. **Needs backend**: `/game/guess` would have to return a `sameConference` boolean for wrong guesses (additive).
8. **Daily recap streak calendar.** *Not done.* A small month grid of solved/failed days from localStorage. No API changes.

## Follow-ups (not built)

- Pull `displayDraft` from the per-athlete endpoint for curated and star-tier players only (~250 requests), to add a draft-based `notable` flag ("recent #1 pick") and draft-year facts on reveal.
- Optional `players` index on `(league, tier)` once the indexing work lands. The collection is ~2.6K docs, so this isn't urgent.
- Move `DIFFICULTIES[...]["min_experience"]` into "legacy fallback only" docs, or drop it after every deployment has re-synced.
