import React, { useState } from 'react'
import { Player } from '../types'

interface PlayerCardProps {
  player: Player | null
  // Extension slots, so later features (fame-tier badge, team revealed after
  // a guess, etc.) can be added without changing this component's layout.
  // `badges` renders in the chip row next to the league tag; `details`
  // renders under it.
  badges?: React.ReactNode
  details?: React.ReactNode
}

/**
 * Headshot, name and league for the mystery player. Team is intentionally
 * not shown. Falls back to initials if the headshot is missing or fails.
 */
const PlayerCard: React.FC<PlayerCardProps> = ({ player, badges, details }) => {
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  if (!player) return null
  const showImage = player.imageUrl && failedSrc !== player.imageUrl
  const initials = player.name
    .split(/\s+/)
    .map((p) => p[0])
    .join('')
    .slice(0, 2)
    .toUpperCase()

  return (
    <div className="player-card">
      {showImage ? (
        <img
          className="player-headshot"
          src={player.imageUrl}
          alt=""
          onError={() => setFailedSrc(player.imageUrl ?? null)}
        />
      ) : (
        <div className="player-headshot player-headshot-fallback" aria-hidden="true">
          {initials}
        </div>
      )}
      <h2 className="player-name">{player.name}</h2>
      <div className="chip-row">
        {player.league && <span className="chip">{player.league}</span>}
        {badges}
      </div>
      {details}
    </div>
  )
}

export default PlayerCard
