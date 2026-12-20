import React, { useEffect, useState } from 'react'
import { AddBoxIcon, IosShareIcon } from './icons'
import {
  currentSubscription,
  disableReminders,
  enableReminders,
  formatHour,
  HOURS,
  isIosSafari,
  loadReminderSettings,
  pushSupport,
  readBrowserEnv,
  saveReminderSettings,
  sendTestReminder,
  syncReminders,
} from '../services/push'
import { canPromptInstall, onInstallAvailabilityChange, promptInstall } from '../services/install'

type Status = 'checking' | 'off' | 'on' | 'denied'

/**
 * The Reminders tab: the daily reminder switch where the browser supports
 * web push, and Add to Home Screen steps on iPhone, where it only works
 * from the Home Screen app.
 */
const RemindersPanel: React.FC = () => {
  const [env] = useState(readBrowserEnv)
  const support = pushSupport(env)
  const [status, setStatus] = useState<Status>('checking')
  const [hour, setHour] = useState(() => loadReminderSettings().hour)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [installable, setInstallable] = useState(canPromptInstall)

  useEffect(() => onInstallAvailabilityChange(() => setInstallable(canPromptInstall())), [])

  useEffect(() => {
    if (support !== 'supported') return
    let live = true
    ;(async () => {
      const permission = Notification.permission
      const sub = permission === 'granted' ? await currentSubscription() : null
      if (!live) return
      if (permission === 'denied') setStatus('denied')
      else setStatus(sub && loadReminderSettings().on ? 'on' : 'off')
    })()
    return () => {
      live = false
    }
  }, [support])

  const toggle = async () => {
    setBusy(true)
    setNote(null)
    try {
      if (status === 'on') {
        await disableReminders()
        setStatus('off')
        setNote('Reminders are off.')
        return
      }
      const result = await enableReminders(hour)
      if (result === 'on') {
        setStatus('on')
        setNote(`You'll get a reminder at ${formatHour(hour)} on days you haven't played yet.`)
      } else if (result === 'denied') {
        setStatus('denied')
      } else if (result === 'dismissed') {
        setNote('No permission given, so reminders are still off.')
      } else if (result === 'unavailable') {
        setNote("Reminders aren't available right now. Try again later.")
      } else {
        setNote("Couldn't turn on reminders. Check your connection and try again.")
      }
    } finally {
      setBusy(false)
    }
  }

  const changeHour = async (next: number) => {
    setHour(next)
    const settings = loadReminderSettings()
    saveReminderSettings({ ...settings, hour: next })
    if (status === 'on') {
      await syncReminders()
      setNote(`Reminder time changed to ${formatHour(next)}.`)
    }
  }

  const test = async () => {
    setBusy(true)
    setNote(null)
    const ok = await sendTestReminder()
    setBusy(false)
    setNote(ok ? 'Test sent. It should arrive in a few seconds.' : "Couldn't send a test. Try again in a few minutes.")
  }

  const install = async () => {
    await promptInstall()
    setInstallable(canPromptInstall())
  }

  return (
    <div className="info-body reminders">
      <p>Get a notification when the new Daily is up, with your streak if you have one going. Days you've already played are skipped.</p>

      {support === 'ios-install' && (
        <>
          <h3>First, add WhereDid to your Home Screen</h3>
          <p>On iPhone and iPad, notifications only work from the Home Screen app.</p>
          <ol className="install-steps">
            <li>
              Tap the <strong>Share</strong> button{' '}
              <span className="inline-glyph" role="img" aria-label="Share icon">
                <IosShareIcon />
              </span>{' '}
              in Safari's toolbar.
            </li>
            <li>
              Scroll down and tap <strong>Add to Home Screen</strong>{' '}
              <span className="inline-glyph" role="img" aria-label="Add to Home Screen icon">
                <AddBoxIcon />
              </span>
              , then <strong>Add</strong>.
            </li>
            <li>Open WhereDid from your Home Screen.</li>
            <li>
              Tap the bell, then turn on <strong>Daily reminder</strong>.
            </li>
          </ol>
          {!isIosSafari(env.userAgent) && (
            <p className="reminder-note">Don't see Add to Home Screen? Open this page in Safari first.</p>
          )}
          <p className="reminder-note">
            The Home Screen app keeps its own progress, so your streak there starts fresh.
          </p>
        </>
      )}

      {support === 'ios-old' && (
        <p className="reminder-note">
          Notifications need iOS 16.4 or later. You can update in Settings, General, Software Update.
        </p>
      )}

      {support === 'unsupported' && (
        <p className="reminder-note">
          This browser can't send notifications. Chrome, Edge, Firefox and Safari can.
        </p>
      )}

      {support === 'supported' && status === 'denied' && (
        <p className="reminder-note" role="status">
          Notifications are blocked for WhereDid. Allow them in your browser's site settings (on
          iPhone: Settings, Notifications, WhereDid), then come back here.
        </p>
      )}

      {support === 'supported' && status !== 'denied' && (
        <>
          <div className="reminder-row">
            <span id="reminder-switch-label" className="reminder-label">
              Daily reminder
            </span>
            <button
              type="button"
              role="switch"
              className="switch"
              aria-checked={status === 'on'}
              aria-labelledby="reminder-switch-label"
              onClick={toggle}
              disabled={busy || status === 'checking'}
            >
              <span className="switch-thumb" aria-hidden="true" />
            </button>
          </div>
          <div className="reminder-row">
            <label htmlFor="reminder-hour" className="reminder-label">
              Remind me at
            </label>
            <select
              id="reminder-hour"
              value={hour}
              onChange={(e) => changeHour(Number(e.target.value))}
              disabled={busy}
            >
              {HOURS.map((h) => (
                <option key={h} value={h}>
                  {formatHour(h)}
                </option>
              ))}
            </select>
          </div>
          {status === 'on' && (
            <button type="button" className="button-secondary" onClick={test} disabled={busy}>
              Send a test notification
            </button>
          )}
        </>
      )}

      <p className="reminder-status" role="status" aria-live="polite">
        {note}
      </p>

      {installable && !env.standalone && (
        <>
          <h3>Install the app</h3>
          <p>Put WhereDid on your home screen or dock for one-tap access.</p>
          <button type="button" className="button-secondary" onClick={install}>
            Install WhereDid
          </button>
        </>
      )}
    </div>
  )
}

export default RemindersPanel
