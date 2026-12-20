/**
 * "Install app" on Chrome, Edge and Samsung Internet (Android and desktop).
 * The browser fires beforeinstallprompt once, early, when the site meets
 * its install criteria (manifest + service worker); the event is kept so a
 * button can show the browser's own install dialog later. Safari has no
 * such event: iPhone players get written Add to Home Screen steps instead
 * (components/RemindersPanel.tsx).
 */

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>
}

let deferred: BeforeInstallPromptEvent | null = null
const listeners = new Set<() => void>()

export function listenForInstallPrompt() {
  if (typeof window === 'undefined') return
  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault() // no mini-infobar; our button asks instead
    deferred = e as BeforeInstallPromptEvent
    listeners.forEach((fn) => fn())
  })
  window.addEventListener('appinstalled', () => {
    deferred = null
    listeners.forEach((fn) => fn())
  })
}

export const canPromptInstall = () => deferred !== null

export function onInstallAvailabilityChange(fn: () => void): () => void {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

export async function promptInstall(): Promise<boolean> {
  const event = deferred
  if (!event) return false
  deferred = null
  await event.prompt()
  const choice = await event.userChoice
  listeners.forEach((fn) => fn())
  return choice.outcome === 'accepted'
}
