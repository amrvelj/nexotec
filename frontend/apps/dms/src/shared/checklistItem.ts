import type { TFunction } from 'i18next'

/** A setup-checklist item's words (KAN-214; KAN-805 PR-3; KAN-1336). Platform's own items
 * and the contributed ones live under `setup.items.<code>`. A setting of the settings store
 * is an item too, its code the setting's key (`planning.grid_minutes`, the only codes with a
 * dot): the guide says what to do and why in words of its own, `setup.settingItems.<code>`.
 * A setting this bundle has no words for yet (declared by a newer API) falls back to its
 * label and one shared sentence. */
export function isSettingItem(code: string): boolean {
  return code.includes('.')
}

/** The setting's name on its own screen, by which a refusal names it. */
export function settingLabel(t: TFunction, key: string): string {
  return t(`settings.keys.${key}.label`)
}

export function checklistItemTitle(t: TFunction, code: string): string {
  return isSettingItem(code)
    ? t([`setup.settingItems.${code}.title`, `settings.keys.${code}.label`])
    : t(`setup.items.${code}.title`)
}

export function checklistItemDescription(t: TFunction, code: string): string {
  return isSettingItem(code)
    ? t([`setup.settingItems.${code}.description`, 'setup.settingItem.description'])
    : t(`setup.items.${code}.description`)
}
