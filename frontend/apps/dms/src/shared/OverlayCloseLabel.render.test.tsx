// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import { Drawer, MantineProvider, Modal } from '@mantine/core'
import { FormDialog } from '@nexotec/ui-kit'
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

describe('a dialog whose request nobody answers (KAN-1688)', () => {
  it('is held with its close button still named, then says so in the UI language and can be closed', () => {
    vi.useFakeTimers()
    try {
      mount(
        <FormDialog opened onClose={() => {}} title="Übergabe" onSubmit={() => {}} submitLabel="Speichern" cancelLabel="Abbrechen" submitting>
          x
        </FormDialog>,
      )
      expect(screen.getByRole('button', { name: 'Schliessen' })).toBeDisabled()
      act(() => void vi.advanceTimersByTime(30_000))
      expect(screen.getByRole('alert')).toHaveTextContent('Noch keine Antwort vom Server.')
      expect(screen.getByRole('button', { name: 'Schliessen' })).toBeEnabled()
      expect(screen.getByRole('button', { name: 'Abbrechen' })).toBeEnabled()
    } finally {
      vi.useRealTimers()
    }
  })
})
