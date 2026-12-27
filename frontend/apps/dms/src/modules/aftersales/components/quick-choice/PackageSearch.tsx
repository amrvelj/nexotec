import { useEffect, type CSSProperties } from 'react'
import { Combobox, Group, Text, TextInput, useCombobox } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { purple, slate } from '@nexotec/ui-kit'
import type { ServicePackageRead } from '../../../../api/types'
import { entryName } from '../../../../shared/displayNames'
import { packageTimeText } from '../../../../shared/packageTime'
import { findPackages } from './findPackages'

/** The marked hit as drawn: the tint of a selected row under the texts' own colours. Mantine fills it with
 * the primary colour, on which neither the grey nor the purple can be read. */
const MARKED_HIT = {
  '--mantine-primary-color-filled': purple[0],
  '--mantine-color-white': slate[9],
} as CSSProperties

/**
 * «Anderes Paket suchen» (KAN-1667, criterion 13): searches the active packages already loaded, so it
 * asks the server nothing. The top hit is marked as soon as there is one and the Enter key puts it onto
 * the order; the arrow keys choose another, a click any. On Mantine's `Combobox` rather than its
 * `Autocomplete` (the form of a field with proposals from a loaded list), because the hits carry a line
 * of their own beneath them.
 */
export function PackageSearch({
  packages,
  quickChoice,
  isOnOrder,
  query,
  onQueryChange,
  onPick,
  held = false,
  autoFocus = false,
}: {
  packages: readonly ServicePackageRead[]
  quickChoice: readonly string[]
  isOnOrder: (pkg: ServicePackageRead) => boolean
  query: string
  onQueryChange: (query: string) => void
  onPick: (pkg: ServicePackageRead) => void
  /** While a change of the order is on its way: a hit shows that it waits, as the other buttons do. */
  held?: boolean
  autoFocus?: boolean
}) {
  const { t, i18n } = useTranslation()
  const combobox = useCombobox()
  const typed = query.trim() !== ''
  const hits = findPackages(packages, quickChoice, query, i18n.language)
  const hitIds = hits.map((pkg) => pkg.id).join()

  // The Enter key takes the top hit of what is typed now; none while the hits are held.
  useEffect(() => {
    if (hitIds === '' || held) combobox.resetSelectedOption()
    else combobox.selectFirstOption()
    // `combobox` is a stable store.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hitIds, query, held])

  return (
    <Combobox
      store={combobox}
      onOptionSubmit={(id) => {
        const pkg = hits.find((hit) => hit.id === id)
        if (pkg) onPick(pkg)
      }}
    >
      <Combobox.Target>
        <TextInput
          aria-label={t('quickChoice.find.label')}
          placeholder={t('quickChoice.find.placeholder')}
          value={query}
          autoComplete="off"
          autoFocus={autoFocus}
          onChange={(event) => {
            onQueryChange(event.currentTarget.value)
            combobox.openDropdown()
          }}
          onFocus={() => combobox.openDropdown()}
          onClick={() => combobox.openDropdown()}
          onBlur={() => combobox.closeDropdown()}
        />
      </Combobox.Target>
      <Combobox.Dropdown hidden={!typed}>
        <Combobox.Options aria-label={t('quickChoice.find.hits')} mah={320} style={{ ...MARKED_HIT, overflowY: 'auto' }}>
          {hits.map((pkg) => (
            <Combobox.Option key={pkg.id} value={pkg.id} disabled={held}>
              <Group justify="space-between" wrap="nowrap" gap="sm">
                <div style={{ minWidth: 0 }}>
                  <Text size="sm" fw={600}>
                    {entryName(pkg, i18n.language)}
                  </Text>
                  <Text size="xs" c={slate[6]}>
                    {[packageTimeText(t, pkg), quickChoice.includes(pkg.id) ? t('quickChoice.find.inQuickChoice') : null].filter(Boolean).join(' · ')}
                  </Text>
                </div>
                {isOnOrder(pkg) ? (
                  <Text size="sm" c={slate[6]} style={{ flexShrink: 0 }}>
                    {t('quickChoice.find.already')}
                  </Text>
                ) : (
                  <Text size="sm" fw={600} c={purple[7]} style={{ flexShrink: 0 }}>
                    + {t('quickChoice.find.add')}
                  </Text>
                )}
              </Group>
            </Combobox.Option>
          ))}
          {hits.length === 0 && <Combobox.Empty>{t('quickChoice.find.none')}</Combobox.Empty>}
        </Combobox.Options>
        {hits.length > 0 && (
          <Combobox.Footer>
            <Text size="xs" c="dimmed">
              {t('quickChoice.find.enter')}
            </Text>
          </Combobox.Footer>
        )}
      </Combobox.Dropdown>
    </Combobox>
  )
}
