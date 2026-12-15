import React, { useState } from 'react'
import { gameService } from '../services/gameService'
import { Difficulty, League, Player } from '../types'
import StreakGame, { STARTING_LIVES } from '../components/StreakGame'
import PlayerCard from '../components/PlayerCard'
import OptionPicker, { DIFFICULTY_OPTIONS, Option } from '../components/OptionPicker'
import { loadJSON, saveJSON } from '../services/storage'
import { bestScoreKey } from '../services/stats'
import './GamePage.css'

const LEAGUE_OPTIONS: Option<League>[] = [
  { value: 'all', label: 'NBA + NFL' },
  { value: 'NBA', label: 'NBA' },
  { value: 'NFL', label: 'NFL' },
]

const EndlessPage: React.FC = () => {
  const [league, setLeague] = useState<League>(loadJSON<League>('wheredid:endless:league', 'all'))
  const [difficulty, setDifficulty] = useState<Difficulty>(
    loadJSON<Difficulty>('wheredid:endless:difficulty', 'medium')
  )

  const settings = (
    <div className="settings-panel">
      <p className="mode-intro">
        Guess the college for as many players as you can. One guess each, and
        you have {STARTING_LIVES} lives.
      </p>
      <OptionPicker
        label="League"
        options={LEAGUE_OPTIONS}
        value={league}
        onChange={(v) => {
          setLeague(v)
          saveJSON('wheredid:endless:league', v)
        }}
      />
      <OptionPicker
        label="Difficulty"
        options={DIFFICULTY_OPTIONS}
        value={difficulty}
        onChange={(v) => {
          setDifficulty(v)
          saveJSON('wheredid:endless:difficulty', v)
        }}
      />
      <p className="settings-help">
        Easy: veterans, up to 3 hints · Medium: up to 2 · Hard: anyone, 1. Hints stay
        hidden until you ask.
      </p>
    </div>
  )

  return (
    <div className="game-page">
      <div className="game-container">
        <StreakGame
          hintMode="reveal"
          bestScoreKey={bestScoreKey.endless(league, difficulty)}
          loadingLabel="Finding a player…"
          settings={settings}
          fetchRound={async (seenIds) => {
            const round = await gameService.getEndlessPlayer(league, difficulty, seenIds)
            return {
              id: round.player.id,
              prompt: <PlayerCard player={round.player} />,
              hints: round.hints,
              token: round.roundToken,
            }
          }}
          checkGuess={async (round, guess) => {
            let correct = false
            let player: Player | null = null
            // With a round token a skip is an empty guess, which ends the
            // single-guess round and returns the answer. An older backend
            // (no token) needs the separate reveal call instead.
            if (guess || round.token) {
              const result = await gameService.submitGuess(
                round.id,
                guess || '',
                difficulty,
                round.token
              )
              correct = result.correct && !!guess
              player = result.player || null
            }
            player = player || (await gameService.revealAnswer(round.id))
            return {
              correct,
              logo: player.collegeLogo,
              answer: (
                <>
                  {player.name} went to <strong>{player.college}</strong>
                </>
              ),
            }
          }}
        />
      </div>
    </div>
  )
}

export default EndlessPage
