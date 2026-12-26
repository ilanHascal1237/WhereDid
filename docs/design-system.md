# WhereDid design system

The frontend has one visual identity: a **night-time stadium "field"** (deep pine, faint yard lines, a gold glow) with the game on a **cream "ticket"** card. Gold is the accent. Correct is grass green and wrong is brick red. This document covers the tokens that encode that look, the components built on them, their states, and the rules for changing either.

Source of truth: [`frontend/src/index.css`](../frontend/src/index.css). If this doc and the CSS disagree, the CSS wins. Fix the doc.

Reference mockups: [`docs/mockups/design-board.html`](mockups/design-board.html). Before and after screenshots from the UI pass (historical): [`images/ui-pass/`](../images/ui-pass). Current screenshots are in [`images/`](../images), as used in the README.

## Rules

1. **Components use tokens only.** No hex, `rgb()`, `px` sizes, font sizes, weights, radii or shadows in component CSS. If a value is missing, add a token to `index.css` first. Allowed raw values: border widths (1px, 1.5px, 2px), `0`, percentages, transforms, and media-query breakpoints (CSS can't read variables there).
2. **Palette tokens (`--palette-*`) are only referenced from `index.css`.** Components use semantic tokens (`--surface`, `--text`, `--success` and so on), so the dark theme works by re-pointing semantic tokens.
3. **One type scale and one spacing scale.** Pick the nearest step. Don't add an in-between size for one component.
4. **Color never carries meaning alone.** Correct and wrong rows also say "Correct" and "Wrong". Lives have an `aria-label`. The recent-days squares show the guess count or an X.
5. **Every interactive element has all five states:** default, hover, active, focus-visible and disabled. Inherit them from the base `button` or `.option-button` styles where you can.
6. **Respect reduced motion.** All animation goes through the shared keyframes in `index.css`, and the `prefers-reduced-motion` block switches it off globally.
7. **Phones first.** Everything has to work at 360px with no horizontal scroll. Tap targets are at least `--tap-target` (44px), except small pills (`--control-sm`, 36px). Inputs stay at `--text-base` (16px) or larger so iOS doesn't zoom.

## Tokens

### Color: the field (page)

The page is always dark. These tokens don't change with the theme.

| Token | Use |
| --- | --- |
| `--field`, `--field-dark` | Page gradient |
| `--field-line`, `--field-glow` | Yard lines, top glow |
| `--on-field`, `--on-field-soft`, `--on-field-faint` | Text on the field: wordmark, header, footer |
| `--field-control`, `--field-control-hover` | Translucent buttons on the field: mode picker, icon buttons |

### Color: the ticket (card)

Light is cream and dark is pine. Dark applies under `prefers-color-scheme: dark` unless the player forced light, or when `<html data-theme="dark">` is set.

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `--surface` | cream | pine | Card background |
| `--surface-sunken` | ink 4% | cream 4% | Inner panels (hints, guesses) |
| `--surface-raised` | cream | lighter pine | Popovers, photo frame |
| `--text`, `--text-soft`, `--text-faint` | ink / 72% / 45% | cream / 72% / 48% | Body, secondary, placeholder |
| `--border`, `--border-strong` | ink 10% / 18% | cream 10% / 20% | Hairlines, outline buttons |
| `--perforation`, `--perforation-strong` | | | Dashed ticket edge, tear line, locked hints, Show hint button |
| `--chip-bg`, `--chip-fg` | ink on gold text | gold on ink text | Chips, selected pills |
| `--pill-bg`, `--pill-fg` | | | Unselected pills |
| `--hover-tint`, `--highlight` | | | Hover wash, active suggestion, fresh hint, Show hint hover |
| `--input-bg`, `--input-border` | | | Text inputs |
| `--disabled-bg`, `--disabled-fg` | | | Disabled buttons |
| `--skeleton`, `--skeleton-shine` | | | Loading shimmer |

### Color: accent and feedback

| Token | Use |
| --- | --- |
| `--accent`, `--accent-hover`, `--accent-fg`, `--accent-soft` | Primary buttons, focus ring, underline marks |
| `--success`, `--success-text`, `--success-bg` | Correct panels, the "Solved" stamp, the copy toast |
| `--danger`, `--danger-text`, `--danger-bg` | Wrong panels, errors, the "Out of guesses" stamp, the streak |
| `--state-correct-bg/fg` | Anything with text on it for a correct guess: guess row, won day in Stats. Grass `#2f8249` with white, 4.8:1 |
| `--state-close-bg/fg` | Same, for a "close" guess. Reserved until the API reports it (for example, right conference) |
| `--state-wrong-bg/fg` | Same, for a wrong guess, and the inline error. Brick `#a8392f` with cream, 5.4:1 |
| `--state-correct-fill`, `--state-close-fill`, `--state-wrong-fill` | Text-free marks: guess pips and result-trail squares. Keep the brighter grass and brick so they still stand out on the dark card |
| `--empty-slot` | Dashed outline for an unused guess |
| `--scoreboard-bg/fg/value`, `--life`, `--life-lost` | The Endless and Mascot scoreboard, which stays dark in both themes |

### Type

Families: `--font-display` (Fraunces) for the wordmark, player names, answers and section titles. `--font-body` (Archivo) for UI and hints. `--font-mono` (JetBrains Mono) for numbers, labels, chips and countdowns.

| Token | Size | Use |
| --- | --- | --- |
| `--text-xs` | 12px | Chips, labels, stat captions |
| `--text-sm` | 14px | Help text, pills, hint rungs, guess rows |
| `--text-base` | 16px | Body, inputs, buttons |
| `--text-md` | 18px | Intro line, start button |
| `--text-lg` | 20px | Section titles, player name on phones |
| `--text-xl` | 24px | Player name, status titles, stat numbers |
| `--text-2xl-sm` | 32px | Answer, wordmark and mascot on phones |
| `--text-2xl` | 36px | Answer on the result ticket, mascot name |
| `--text-3xl` | 48px | Wordmark |

Weights: `--weight-regular` 400, `--weight-medium` 500, `--weight-semibold` 600, `--weight-bold` 700, `--weight-black` 900. Line heights: `--leading-none`, `--leading-tight`, `--leading-normal`. Tracking: `--tracking-tight`, `--tracking-normal`, `--tracking-wide`, `--tracking-wider` and `--tracking-widest` (stamp).

### Spacing, radius, elevation, motion

- **Spacing** (4px base, matching the design board): `--space-0` 2, `--space-1` 4, `--space-2` 8, `--space-3` 12, `--space-4` 16, `--space-5` 24, `--space-6` 32, `--space-7` 48, `--space-8` 72.
- **Radius:** `--radius-xs` 4 (stamp, pips), `--radius-sm` 6 (rows, rungs), `--radius-md` 10 (buttons, inputs, panels), `--radius-lg` 16 (cards, dialog), `--radius-pill`.
- **Elevation:** `--shadow-button` / `-hover` / `-active` (the "pressable" bottom edge), `--shadow-card`, `--shadow-popover` (`-up` when it opens upward on touch), `--shadow-photo`, `--shadow-inset` (scoreboard), `--shadow-title`, `--shadow-logo` (a `filter`), `--shadow-glow`, `--focus-outline`, `--focus-ring`, `--scrim`.
- **Motion:** `--ease-out`, `--ease-spring`, `--duration-fast` (0.15s), `--duration-base` (0.25s), `--duration-slow` (0.45s), `--duration-enter` (0.6s). Shared keyframes: `dropIn`, `growX`, `riseIn`, `cardIn`, `bounceIn`, `pulse`, `shake`, `pop`, `shimmer`.
- **Layout:** `--content-width` 600, `--tap-target` 44, `--control-sm` 36, plus component sizes (`--headshot-*`, `--logo-size`, `--logo-mark-size`, `--trail-size`, `--notch-size`, `--life-size`, `--dialog-*`, `--popover-max-h*`).

## Logo

A map pin wearing a graduation cap: "where" plus "college". The header draws it with `LogoMark.tsx` next to the live-text wordmark, sized by `--logo-mark-size` (1.2em, so it follows the wordmark). It's decorative (`aria-hidden`), because the name is beside it.

- **On dark:** cream pin, gold cap. **On light:** field-green pin, brick cap (gold is too faint on cream).
- **Small sizes:** the browser icon and avatar use a thicker tassel and a bigger hole than the full-size mark.
- **Source files:** [`images/logo/`](../images/logo) has the mark, the full logo, the square avatar (1024px), the link preview and the itch.io cover (630 x 500). Text in them is outlines, so they need no fonts.
- **Served files:** `frontend/public/` has `icon.svg`, `favicon-48.png`, `apple-touch-icon.png` and `og-image.png` (1200 x 630, for link previews). The addresses in `index.html` are absolute, because crawlers need that.

## Components and states

| Component | File | States and notes |
| --- | --- | --- |
| **Button (primary)** | base `button` in `index.css` | Hover lifts 1px with a deeper shadow. Active presses down. Focus-visible gets a gold outline. Disabled is flat and muted, with no lift. |
| **Button (secondary)** | `.button-secondary` | Transparent with a strong border. Hover gets a tint. Used for "Play Endless" and "Play Mascot". |
| **Button (ghost)** | `.button-ghost` | Underlined text, for low-emphasis inline actions. |
| **Skip button** | `.skip-button` | Secondary styling sized to match the Guess button. |
| **Icon button** | `.icon-button` (App.css) | Round 44px button on the field. Always has an `aria-label`. |
| **Segmented control** | `OptionPicker.tsx` | ARIA radio group with roving tabindex. Arrow keys, Home and End change the selection. Selected uses chip colors. Disabled is at 55% opacity (selected stays at 80% so the current choice is still readable). On the field it uses `--field-control` colors. |
| **Ticket card** | `.game-container` | Perforated dashed edge. Switches theme via semantic tokens. |
| **Player card** | `PlayerCard.tsx` | Headshot, falling back to initials if the image fails. Name, then a chip row. **Extension slots:** `badges` (for example, a fame-tier chip next to the league) and `details` (for example, team or position revealed after a guess). |
| **Chip** | `.chip` | Mono uppercase pill. Variants such as tiers should be modifier classes (`.chip.tier-star`) with new semantic tokens. |
| **Hint ladder** | `HintList.tsx` | Numbered rungs, in the API's vague-to-specific order. **States:** unlocked, `fresh` (newest, highlighted), `locked` (dashed and italic, with a `lockedLabel`). `revealed={n}` sets how many are open. `showLocked={false}` leaves locked hints out entirely instead of drawing placeholders. The ref points at the newest revealed rung, which is focusable (`tabIndex=-1`). |
| **Hint reveal** | `HintReveal.tsx` | Hints hidden until asked for (Daily and Endless). It wraps the ladder with `showLocked={false}` and adds a **Show hint button** (`.reveal-hint-button`): full width with a dashed border like a locked rung, the label on the left ("Show hint", then "Show next hint") and "N available" in mono on the right. **States:** default, hover (accent border plus `--highlight` wash), focus-visible (gold outline), active (press). The button is **hidden** once every hint is shown or the round is over (`canReveal={false}`). Each press reveals exactly one hint. The accessible name matches the visible text ("Show hint, 3 available", then "Show next hint, 2 available"), so voice control can target it. The new hint is announced in a polite live region ("Hint 2 of 3: …"). Focus stays on the button, or moves to the last hint when the button disappears. The header shows "1/3 shown". The caller owns the count: Daily persists it as `GameState.hintsRevealed` (old saves load as 0), and Endless resets it every round. Mascot doesn't use this, because its clues are the question and are always shown. Hints never cost points. The result ticket says how many were used beside the trail ("2 guesses, 1 hint", `.trail-note`), and the share text adds `· 💡N` only when N > 0. The share text always ends with the site's address (`window.location.origin`), so whoever receives it can play. |
| **Guess rows** | `GuessList.tsx` | Filled rows in the **correct**, **close** or **wrong** state, with a text label and an optional `note` on the right (for example, "Big East · right conference"). |
| **Guess pips** | `GuessSlots.tsx` | Diamonds: empty, wrong or correct. They pop when filled. The "N guesses left" text is a polite live region. |
| **College input** | `CollegeInput.tsx` | ARIA 1.2 combobox. **States:** default, hover (accent border), focus-visible (gold outline), busy (disabled with a spinner in the button), wrong (shake plus a danger border, triggered by `shakeKey`), duplicate (shake plus an inline notice, and the guess isn't spent), disabled. Suggestions open upward on touch devices. |
| **Status message** | `StatusMessage.tsx` | `won`, `lost` or `info` variants, with an optional logo and actions. `role="status"`. |
| **Result ticket** | `ResultTicket.tsx` + `.css` | Daily end-of-game stub (design board option A). It has a stamp, the answer, a sub line (player · team · class year, each only when present), a tear line, the trail with a note beside it ("2 guesses, 1 hint", or "no hints"), how everyone did, a "Your record" box (`.record`: streak, best streak and "18 of 21" solved), Copy result, the other modes and a countdown. The player's own numbers stay in that box, apart from everyone's. "How everyone did today" (`HowEveryoneDid.tsx`, `.everyone`; that name is its accessible label) shows from the first finisher, with the player's own result added when the server's cached counts miss it. Its headline and the smaller line under it come from `describeStanding`: someone did worse, "You beat 63% of players" / "612 players have finished today"; solved but beat nobody, "Everyone solved it today" / "8 of 9 players got it in 1 guess" (the commonest result; never "0%"); missed, "You're not the only one" / "138 of 612 players missed it today", or "You missed this one" / "8 of 9 players solved it today" for the only miss; first to finish, "You're the first to finish" / "Come back later to see how others did", with no bars. Otherwise one bar per guess count follows, labelled "1 guess", "2 guesses" and so on (at least as many as the board allows) plus Missed with its percent. On the Daily screen, `.community-stats` shows only "1,204 players today" until the board is finished, then "1,204 opened · 1,010 finished · 62% solved". Bars are scaled to the longest; the player's own bar is `--accent` and says "You", the rest are `--border-strong`. Each row has a visually hidden sentence ("2 guesses: 31% of players, including you"), and the bars grow in with the shared `growX` keyframes, which reduced motion switches off. `won` and `lost` change the stamp color. Use the `extra` slot for a "did you know" line later. |
| **Countdown** | `Countdown.tsx` | HH:MM:SS to the server's `nextResetAt`, falling back to midnight in the server's `timeZone` (`GAME_TZ`, default America/New_York). `role="timer"` with a coarse spoken label. |
| **Loading** | `LoadingState.tsx` | A skeleton shaped like the player card, plus a locked-rung label ("Pulling today's player…"). |
| **Error** | `ErrorState.tsx` | `offline`, `syncing` (gold, not red, because it's expected), `server`, `notFound` and `unknown`. Transient kinds retry on their own after a visible countdown. `role="alert"`. |
| **Inline error** | `.inline-error` | A failed guess submit. The guess isn't counted. |
| **Scoreboard** | `.scoreboard` (StreakGame) | Score (pops on change), diamond lives, best. Stays dark in both themes. |
| **Dialog** | `InfoDialog.tsx` + `.css` | Native `<dialog>`: focus trap, Escape and backdrop click close it. Has How to play and Stats tabs and the theme picker. |

## Theming

- `services/theme.ts` stores `system`, `light` or `dark` in `localStorage['wheredid:theme']`. An inline script in `index.html` applies it before first paint.
- The header icon flips between light and dark. The dialog footer also offers System.
- To restyle for dark, change the semantic tokens in **both** dark blocks in `index.css`: the media-query block and the `[data-theme='dark']` block. They are intentionally identical.

## Adding something new

1. Check whether an existing component fits. If it nearly does, add a prop or slot instead of forking it.
2. Need a new color? Add a semantic token with light and dark values (both dark blocks). Need a new size? Use the nearest scale step, and add a named layout token only for genuinely component-specific dimensions.
3. Write all five interactive states, check 360px, check dark, check keyboard-only, and run `npm run lint && npm test && npm run build` in `frontend/`.
