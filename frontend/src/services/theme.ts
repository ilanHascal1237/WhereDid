import { loadJSON, saveJSON } from './storage'

export type ThemePreference = 'system' | 'light' | 'dark'

const KEY = 'wheredid:theme'

export const loadTheme = (): ThemePreference => loadJSON<ThemePreference>(KEY, 'system')

/**
 * 'system' removes the attribute so the prefers-color-scheme rule in
 * index.css decides; 'light' / 'dark' pin it. index.html applies the saved
 * value before first paint to avoid a flash.
 */
export function applyTheme(pref: ThemePreference) {
  const root = document.documentElement
  if (pref === 'system') root.removeAttribute('data-theme')
  else root.setAttribute('data-theme', pref)
  saveJSON(KEY, pref)
}

export const systemPrefersDark = () =>
  typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches
