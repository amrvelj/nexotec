// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import { Drawer, MantineProvider, Modal } from '@mantine/core'
import i18n from '../i18n'
import { testTheme } from '../test/testTheme'
import { OverlayCloseLabel } from './OverlayCloseLabel'

// KAN-946 — «Neuer Auftrag», «Neuer Kontakt» and «Kontakt suchen» opened with
// the focus on a close button that had no name. Every dialog and drawer now
// names it in the UI language; a dialog that names its own keeps its name.

function mount(ui: React.ReactNode) {
  return render(
    <MantineProvider theme={testTheme}>
      <OverlayCloseLabel>{ui}</OverlayCloseLabel>
    </MantineProvider>,
  )
}

describe('every dialog names its close button (KAN-946)', () => {
  it('a dialog and a drawer that name nothing get «Schliessen»', () => {
    mount(
      <>
        <Modal opened onClose={() => {}} title="Neuer Auftrag">
          x
        </Modal>
        <Drawer opened onClose={() => {}} title="Spalten">
          y
        </Drawer>
      </>,
    )
    expect(screen.getAllByRole('button', { name: 'Schliessen' })).toHaveLength(2)
  })

  it('a dialog that names its own close button keeps that name', () => {
    mount(
      <Modal opened onClose={() => {}} title="Vorlage" closeButtonProps={{ 'aria-label': 'Editor schliessen' }}>
        x
      </Modal>,
    )
    expect(screen.getByRole('button', { name: 'Editor schliessen' })).toBeInTheDocument()
  })

  it('follows a change of the UI language', async () => {
    await i18n.loadLanguages('fr')
    mount(
      <Modal opened onClose={() => {}} title="Nouveau">
        x
      </Modal>,
    )
    try {
      await act(async () => {
        await i18n.changeLanguage('fr')
      })
      expect(screen.getByRole('button', { name: i18n.getFixedT('fr')('common.overlay.close') })).toBeInTheDocument()
    } finally {
      await act(async () => {
        await i18n.changeLanguage('de')
      })
    }
  })
})
