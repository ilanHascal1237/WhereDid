# State Transition Diagrams

## Daily mode ([GamePage.tsx](../frontend/src/pages/GamePage.tsx))

One round per day. Progress (guesses, revealed hints, round token, result) is persisted to `localStorage` under `wheredid:daily:<date>`. A saved game for the browser's date is shown straight away, but the challenge is always fetched again; the server's date decides which game applies.

```mermaid
stateDiagram-v2
    state "Loading (spinner)" as Loading
    state "Refreshing (saved board shown)" as Refreshing

    [*] --> Restoring: mount

    Restoring --> Loading: no saved game for local date
    Restoring --> Refreshing: saved game found, challenge refetched quietly

    Refreshing --> Playing: server date in progress or new board
    Refreshing --> Won: server date already won
    Refreshing --> Lost: server date already lost

    Loading --> Playing: challenge + hints fetched, or saved game resumed
    Loading --> Won: finished game saved for server date
    Loading --> Lost: finished game saved for server date
    Loading --> Error: request failed

    Error --> Loading: "Try again" clicked (or auto retry)

    Playing --> Playing: "Show hint" clicked, or wrong guess with guesses left
    Playing --> Loading: difficulty changed (only before any guess)
    Playing --> Won: correct guess
    Playing --> Lost: last guess wrong, answer revealed

    Won --> Playing: countdown hits nextResetAt, new day loaded quietly
    Lost --> Playing: countdown hits nextResetAt, new day loaded quietly

    note right of Refreshing
        if the quiet fetch fails,
        the saved board stays
        and no error is shown
    end note

    note left of Won
        streak and dailyResults saved.
        If the answer is missing, it is
        fetched with GET /game/reveal,
        with a "Retry" button on failure
    end note
```

Notes:

- A guess that fails to send shows an inline error and is not counted; the round stays in Playing.
- At rollover (`handleNewPuzzle`) the page keeps asking for about five minutes until the server returns a new date, since the device clock may be ahead of the server.

## Endless & Mascot modes ([StreakGame.tsx](../frontend/src/components/StreakGame.tsx))

Shared rapid-fire loop: one guess per round, 3 lives, used by both `EndlessPage` and `MascotPage` with different `fetchRound`/`checkGuess` implementations. `phase` is one of idle, loading, playing, feedback, over. A failed round fetch sets a separate `error` value; while it is set, `ErrorState` is shown instead of the phase's screen.

```mermaid
stateDiagram-v2
    state "Loading + error (ErrorState)" as LoadError

    [*] --> Idle

    Idle --> Idle: league/difficulty changed (best score refreshed)
    Idle --> Loading: "Start" clicked

    Loading --> Playing: round fetched
    Loading --> LoadError: fetch failed

    LoadError --> Loading: "Try again" clicked (or auto retry)
    LoadError --> Idle: settings changed

    Playing --> Playing: "Show hint" clicked (Endless only)
    Playing --> Feedback: guess submitted or skipped (correct is score++, else lives--)

    Feedback --> Loading: "Next" clicked, lives > 0
    Feedback --> Over: "See results" clicked, lives == 0

    Over --> Loading: "Play again" clicked
    Over --> Idle: settings changed

    note right of Feedback
        best score is written to
        localStorage immediately
        when beaten, not on Over
    end note
```

Notes:

- Endless hints start hidden and are revealed one at a time with "Show hint" (`HintReveal`). Mascot clues are always shown.
- A guess that fails to send shows an inline error and stays in Playing.
- When the last life is lost, the run's end is sent to `POST /events` (`endless_end` or `mascot_end`).
