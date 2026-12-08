import { useMemo, type ReactNode } from 'react'
import { Drawer, MantineThemeProvider, Modal, type MantineThemeOverride } from '@mantine/core'
import { useTranslation } from 'react-i18next'

/**
 * KAN-946 — Mantine draws a dialog's close button as an icon with no name, so
 * «Neuer Auftrag», «Neuer Kontakt» or «Kontakt suchen» opened on a button a
 * screen reader announces as «button». Every dialog and drawer of the app now
 * names it «Schliessen» (`common.overlay.close`, in the UI language) by
 * default; a dialog that names its own close button keeps its name. The kit
 * ships no string, so the app adds this layer over the kit's theme
 * (`main.tsx`, and `test/renderWithProviders.tsx` as the app mounts it); it
 * follows a change of language.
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
  return <MantineThemeProvider theme={overrides}>{children}</MantineThemeProvider>
}
