import React, { useState } from 'react'
import { BellIcon } from './icons'
import { loadJSON, saveJSON } from '../services/storage'
import { loadReminderSettings } from '../services/push'

export const NUDGE_DISMISSED_KEY = 'wheredid:reminderNudgeDismissed'

/**
 * One line under the Daily result: "Get a reminder when the next player is
 * up". Opens the Reminders tab (the switch, or Add to Home Screen steps on
 * iPhone). Hidden once reminders are on or the player says no thanks.
 */
const ReminderNudge: React.FC<{ onOpen: () => void }> = ({ onOpen }) => {
  const [hidden, setHidden] = useState(
    () => loadReminderSettings().on || loadJSON<boolean>(NUDGE_DISMISSED_KEY, false)
  )
  if (hidden) return null
  return (
    <div className="reminder-nudge">
      <span className="reminder-nudge-icon" aria-hidden="true">
        <BellIcon />
      </span>
      <span className="reminder-nudge-text">Want a nudge when the next player is up?</span>
      <span className="reminder-nudge-actions">
        <button type="button" className="button-secondary" onClick={onOpen}>
          Remind me
        </button>
        <button
          type="button"
          className="button-ghost"
          onClick={() => {
            saveJSON(NUDGE_DISMISSED_KEY, true)
            setHidden(true)
          }}
        >
          No thanks
        </button>
      </span>
    </div>
  )
}

export default ReminderNudge
