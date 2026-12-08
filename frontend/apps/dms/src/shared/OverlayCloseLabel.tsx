import { useMemo, type ReactNode } from 'react'
import { Drawer, MantineThemeProvider, Modal, type MantineThemeOverride } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { DialogInitialFocus } from '@nexotec/ui-kit'

/**
 * KAN-946 — Mantine draws a dialog's close button as an icon with no name, so
 * «Neuer Auftrag», «Neuer Kontakt» or «Kontakt suchen» opened on a button a
 * screen reader announces as «button». Every dialog and drawer of the app now
 * names it «Schliessen» (`common.overlay.close`, in the UI language) by
 * default; a dialog that names its own close button keeps its name. The kit
 * ships no string, so the app adds this layer over the kit's theme
 * (`main.tsx`, and `test/renderWithProviders.tsx` as the app mounts it); it
 * follows a change of language.
 *
 * KAN-946 (2) — and every dialog and drawer opens on its first field, never
 * on that close button: the kit's `DialogInitialFocus`, mounted here once.
 */
export function OverlayCloseLabel({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const close = t('common.overlay.close')
  const overrides = useMemo<MantineThemeOverride>(
    () => ({
      components: {
        Modal: Modal.extend({ defaultProps: { closeButtonProps: { 'aria-label': close } } }),
        Drawer: Drawer.extend({ defaultProps: { closeButtonProps: { 'aria-label': close } } }),
      },
    }),
    [close],
  )
  return (
    <MantineThemeProvider theme={overrides}>
      <DialogInitialFocus />
      {children}
    </MantineThemeProvider>
  )
}
