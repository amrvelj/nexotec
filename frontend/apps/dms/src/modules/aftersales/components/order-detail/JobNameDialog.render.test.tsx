// @vitest-environment jsdom
import { beforeAll, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { JobNameDialog } from './OrderDialogs'

// KAN-950 (Anto, 2026-12-25, answer H1): «Gruppe hinzufügen» asks one thing, the «Bezeichnung» — the
// cursor in it, one grey example, Enter adds the group. «Umbenennen» is the same dialog.

const t = (key: string) => i18n.t(key)
const EXAMPLE = 'z. B. Bremsen hinten'
const MISSING = 'Geben Sie eine Bezeichnung ein.'

function open({ initialName = '', onSave = vi.fn(async () => undefined) }: { initialName?: string; onSave?: (name: string) => Promise<void> } = {}) {
  installFakeBackend([])
  const onClose = vi.fn()
  renderWithProviders(
    <JobNameDialog
      opened
      title={t(initialName ? 'serviceOrder.jobs.dialog.renameTitle' : 'serviceOrder.jobs.dialog.addTitle')}
      submitLabel={t(initialName ? 'common.save' : 'serviceOrder.jobs.dialog.add')}
      initialName={initialName}
      onClose={onClose}
      onSave={onSave}
      onReload={vi.fn()}
    />,
  )
  return { onSave, onClose }
}

const field = () => screen.findByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.jobs.dialog.name')) })

describe('the dialog of a group’s name (KAN-950)', () => {
  it('is one required field with the cursor in it and one grey example', async () => {
    open()
    const name = await field()
    expect(screen.getAllByRole('textbox')).toHaveLength(1)
    expect(name).toBeRequired()
    expect(name).toHaveAttribute('placeholder', EXAMPLE)
    expect(name).toHaveValue('')
    await waitFor(() => expect(name).toHaveFocus())
  })

  it('Enter adds the group, once', async () => {
    const user = userEvent.setup()
    const { onSave } = open()
    await user.type(await field(), 'Bremsen hinten{Enter}')
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
    expect(onSave).toHaveBeenCalledWith('Bremsen hinten')
  })

  it('the button adds it too, once', async () => {
    const user = userEvent.setup()
    const { onSave } = open()
    await user.type(await field(), 'Service')
    await user.click(screen.getByRole('button', { name: t('serviceOrder.jobs.dialog.add') }))
    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1))
    expect(onSave).toHaveBeenCalledWith('Service')
  })

  it.each(['', '   '])('Enter on an empty field («%s») asks for a «Bezeichnung» and sends nothing', async (typed) => {
    const user = userEvent.setup()
    const { onSave } = open()
    const name = await field()
    if (typed) await user.type(name, typed)
    await user.type(name, '{Enter}')
    expect(await screen.findByText(MISSING)).toBeInTheDocument()
    expect(onSave).not.toHaveBeenCalled()
    await user.type(name, 'R')
    expect(screen.queryByText(MISSING)).toBeNull()
  })

  it('«Umbenennen» holds the name, says the same when it is emptied, and Enter saves', async () => {
    const user = userEvent.setup()
    const { onSave } = open({ initialName: 'Jahresservice' })
    const name = await field()
    expect(name).toHaveValue('Jahresservice')
    await user.clear(name)
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: t('common.save') }))
    expect(await screen.findByText(MISSING)).toBeInTheDocument()
    expect(onSave).not.toHaveBeenCalled()
    await user.type(name, 'Bremsen vorne{Enter}')
    await waitFor(() => expect(onSave).toHaveBeenCalledWith('Bremsen vorne'))
  })
})

describe('the words in every language (KAN-950)', () => {
  beforeAll(async () => {
    for (const lng of ['fr', 'it', 'en']) await i18n.loadLanguages(lng)
  })

  it.each([
    ['de', EXAMPLE, MISSING],
    ['fr', 'p. ex. Freins arrière', 'Saisissez une désignation.'],
    ['it', 'p. es. Freni posteriori', 'Inserisca una denominazione.'],
    ['en', 'e.g. Rear brakes', 'Enter a name.'],
  ])('%s', (lng, example, missing) => {
    const words = i18n.getFixedT(lng)
    expect(words('serviceOrder.jobs.dialog.namePlaceholder')).toBe(example)
    expect(words('serviceOrder.jobs.dialog.nameMissing')).toBe(missing)
  })
})
