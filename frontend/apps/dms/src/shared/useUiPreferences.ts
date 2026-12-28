import { useTranslation } from 'react-i18next'
import { usePersistedPreference } from './usePersistedPreference'
import { UI_PREFERENCES_STORAGE_KEY } from './persistedPreferenceStorage'
import type { Density, UiLanguage } from '@nexotec/ui-kit'

const SCOPE = 'ui'
const STORAGE_KEY = UI_PREFERENCES_STORAGE_KEY

interface UiPreferencesPayload {
  schemaVersion: number
  sidebarCollapsed: boolean
  /** Absent until the user's own copy or the server names it: never stored as a guess. */
  uiLanguage?: UiLanguage
  density: Density
}

const DEFAULTS: UiPreferencesPayload = {
  schemaVersion: 1,
  sidebarCollapsed: false,
  density: 'default',
}

/**
 * Backs § User-Level Preference Persistence's `ui` scope
 * (sidebarCollapsed, uiLanguage, density — "persisted per user globally,
 * not per grid — a user who wants dense wants dense everywhere", FR-UI-03)
 * via GET/PUT /v1/me/preferences/ui. WP-6c: the debounce/mirror/never-
 * block mechanics this hook pioneered now live in the generic
 * `usePersistedPreference`, which this and `useGridPreferences` both use —
 * this file just supplies the `ui` scope's own shape and setter names.
 *
 * KAN-1655: whoever signs in here for the first time reads on in the language
 * the sign-in page spoke until the server's answer names theirs (KAN-104).
 */
export function useUiPreferences() {
  const { i18n } = useTranslation()
  const { value, update } = usePersistedPreference<UiPreferencesPayload>(SCOPE, STORAGE_KEY, DEFAULTS)

  return {
    sidebarCollapsed: value.sidebarCollapsed,
    uiLanguage: value.uiLanguage ?? (i18n.language as UiLanguage),
    density: value.density,
    setSidebarCollapsed: (sidebarCollapsed: boolean) => update({ sidebarCollapsed }),
    setUiLanguage: (uiLanguage: UiLanguage) => update({ uiLanguage }),
    setDensity: (density: Density) => update({ density }),
  }
}
