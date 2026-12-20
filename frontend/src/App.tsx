import { lazy, Suspense, useEffect, useState } from 'react'
import './App.css'
import GamePage from './pages/GamePage.tsx'
import EndlessPage from './pages/EndlessPage.tsx'
import MascotPage from './pages/MascotPage.tsx'
import OptionPicker, { Option } from './components/OptionPicker'
import InfoDialog, { InfoTab } from './components/InfoDialog'
import { BellIcon, HelpIcon, MoonIcon, StatsIcon, SunIcon } from './components/icons'
import { loadJSON, saveJSON } from './services/storage'
import { applyTheme, loadTheme, systemPrefersDark, ThemePreference } from './services/theme'
import { getPushConfig, syncReminders } from './services/push'
import { useAdminHash } from './pages/admin/useAdminHash' // admin
const AdminPage = lazy(() => import('./pages/admin/AdminPage')) // admin

type Mode = 'daily' | 'endless' | 'mascot'

const MODE_OPTIONS: Option<Mode>[] = [
  { value: 'daily', label: 'Daily' },
  { value: 'endless', label: 'Endless' },
  { value: 'mascot', label: 'Mascot' },
]

const SEEN_HELP_KEY = 'wheredid:seenHelp'

/**
 * A mode asked for in the URL (?mode=daily, which the reminder notification
 * opens), or null. The query string is then dropped from the address bar so
 * a later reload or share doesn't carry it.
 */
function modeFromUrl(): Mode | null {
  try {
    const params = new URLSearchParams(window.location.search)
    if (![...params.keys()].length) return null
    const requested = params.get('mode')
    window.history.replaceState(null, '', window.location.pathname + window.location.hash)
    return MODE_OPTIONS.some((o) => o.value === requested) ? (requested as Mode) : null
  } catch {
    return null
  }
}

function App() {
  const [mode, setMode] = useState<Mode>(() => {
    const fromUrl = modeFromUrl()
    if (fromUrl) saveJSON('wheredid:mode', fromUrl)
    return fromUrl ?? loadJSON<Mode>('wheredid:mode', 'daily')
  })
  // The server has push set up: show the bell and the Reminders tab.
  const [remindersAvailable, setRemindersAvailable] = useState(false)
  useEffect(() => {
    let live = true
    getPushConfig().then((c) => {
      if (live) setRemindersAvailable(c.enabled)
    })
    // Refresh the server's copy (time zone, rotated subscription) if on.
    syncReminders()
    return () => {
      live = false
    }
  }, [])
  const [theme, setTheme] = useState<ThemePreference>(loadTheme)
  // First visit: open How to play once.
  const [dialog, setDialog] = useState<InfoTab | null>(() =>
    loadJSON<boolean>(SEEN_HELP_KEY, false) ? null : 'help'
  )
  const [dialogTab, setDialogTab] = useState<InfoTab>('help')

  useEffect(() => {
    if (dialog) setDialogTab(dialog)
    if (dialog === 'help') saveJSON(SEEN_HELP_KEY, true)
  }, [dialog])
  const isAdmin = useAdminHash() // admin: owner-only view at #admin, not linked from the game

  const switchMode = (next: Mode) => {
    setMode(next)
    saveJSON('wheredid:mode', next)
    window.scrollTo({ top: 0 })
  }

  if (isAdmin) return <Suspense fallback={null}><AdminPage /></Suspense> // admin

  const changeTheme = (next: ThemePreference) => {
    setTheme(next)
    applyTheme(next)
  }

  const isDark = theme === 'dark' || (theme === 'system' && systemPrefersDark())

  return (
    <div className="app">
      <a className="skip-link" href="#game">
        Skip to game
      </a>
      <header className="app-header">
        <div className="app-title-row">
          <div className="header-actions start">
            <button
              type="button"
              className="icon-button"
              onClick={() => setDialog('help')}
              aria-label="How to play"
              title="How to play"
            >
              <HelpIcon />
            </button>
            {remindersAvailable && (
              <button
                type="button"
                className="icon-button"
                onClick={() => setDialog('reminders')}
                aria-label="Daily reminder"
                title="Daily reminder"
              >
                <BellIcon />
              </button>
            )}
          </div>
          <h1>WhereDid</h1>
          <div className="header-actions end">
            <button
              type="button"
              className="icon-button"
              onClick={() => changeTheme(isDark ? 'light' : 'dark')}
              aria-label={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
              title={isDark ? 'Light theme' : 'Dark theme'}
            >
              {isDark ? <SunIcon /> : <MoonIcon />}
            </button>
            <button
              type="button"
              className="icon-button"
              onClick={() => setDialog('stats')}
              aria-label="Stats"
              title="Stats"
            >
              <StatsIcon />
            </button>
          </div>
        </div>
        <OptionPicker label="Game mode" options={MODE_OPTIONS} value={mode} onChange={switchMode} />
      </header>
      <main id="game" className="app-main" tabIndex={-1}>
        {mode === 'daily' && (
          <GamePage
            onSwitchMode={switchMode}
            remindersAvailable={remindersAvailable}
            onOpenReminders={() => setDialog('reminders')}
          />
        )}
        {mode === 'endless' && <EndlessPage />}
        {mode === 'mascot' && <MascotPage />}
      </main>
      <footer className="app-footer">
        Player data from ESPN. Progress is saved in this browser.
      </footer>
      <InfoDialog
        open={dialog !== null}
        tab={dialogTab}
        onTabChange={setDialogTab}
        onClose={() => setDialog(null)}
        theme={theme}
        onThemeChange={changeTheme}
        remindersAvailable={remindersAvailable}
      />
    </div>
  )
}

export default App
