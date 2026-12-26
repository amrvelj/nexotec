// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import { ContactCreateFlow } from './ContactCreateFlow'
import { OverviewTab } from './contact-detail/OverviewTab'

// KAN-1045 (Anto, 2026-12-15, question 1: A): «Geburtsdatum» was the browser's own date input, in
// «Neuer Kontakt» and on Contact 360. It is the kit's: typed dd.MM.yyyy in every language, with a
// calendar in the app's language, whatever the browser speaks.

const label = () => i18n.t('contactCreate.fields.birthDate')
const shownLabel = () => i18n.t('contactDetail.overview.fields.dateOfBirth')

afterEach(async () => {
  await i18n.changeLanguage('de')
})

async function openCreate(user: ReturnType<typeof userEvent.setup>) {
  const backend = installFakeBackend([
    { match: /^\/contacts\/duplicate-check$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) },
    { match: /^\/dealerships\/dealership-1\/contact-groups$/, handler: () => ({ items: [] }) },
    { method: 'POST', match: /^\/contacts$/, handler: (req) => ({ id: 'new-1', ...(req.body as object) }) },
  ])
  const { container } = renderWithProviders(<ContactCreateFlow onSuccess={() => {}} onCancel={() => {}} />)
  await user.click(await screen.findByRole('button', { name: i18n.t('contactCreate.moreDetails') }))
  await user.type(container.querySelector<HTMLInputElement>('input[data-path="firstName"]')!, 'Anna')
  await user.type(container.querySelector<HTMLInputElement>('input[data-path="lastName"]')!, 'Meier')
  const emails = screen.getAllByText(i18n.t('contactDetail.contactPoints.emailAddresses'))[0].parentElement as HTMLElement
  await user.click(within(emails).getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addEmail'), 'i') }))
  await user.type(within(emails).getByRole('textbox', { name: i18n.t('contactDetail.contactPoints.emailValueColumn') }), 'anna@example.ch')
  return { backend, submit: () => screen.getByText(i18n.t('contactCreate.actions.submit')).closest('button') as HTMLButtonElement }
}

describe('«Geburtsdatum» in «Neuer Kontakt» (KAN-1045)', () => {
  it.each([
    ['de', 'TT.MM.JJJJ', 'Mai 1980', 'Donnerstag, 1. Mai 1980'],
    ['fr', 'JJ.MM.AAAA', 'mai 1980', 'jeudi 1 mai 1980'],
    ['it', 'GG.MM.AAAA', 'maggio 1980', 'giovedì 1 maggio 1980'],
    ['en', 'DD.MM.YYYY', 'May 1980', 'Thursday 1 May 1980'],
  ])('is typed as a day and sent as the API takes it, with a calendar in the app’s language (%s)', async (lng, placeholder, month, day) => {
    await i18n.changeLanguage(lng)
    const user = userEvent.setup()
    const { backend, submit } = await openCreate(user)
    const field = screen.getByLabelText(label())
    expect(field).toHaveAttribute('placeholder', placeholder)
    await user.type(field, '1.5.1980{ArrowDown}')
    const calendar = await screen.findByRole('dialog', { name: i18n.t('common.dateInput.calendar') })
    expect(within(calendar).getByText(month)).toBeInTheDocument()
    expect(await within(calendar).findByRole('button', { name: day })).toHaveAttribute('aria-pressed', 'true')
    await user.keyboard('{Escape}')
    expect(field).toHaveValue('01.05.1980')

    await user.click(submit())
    await waitFor(() => expect(backend.callsTo(/^\/contacts$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/^\/contacts$/, 'POST')[0].body).toMatchObject({ birthDate: '1980-05-01' })
  })

  it('refuses a day that does not exist, unfolds its section and sends nothing', async () => {
    const user = userEvent.setup()
    const { backend, submit } = await openCreate(user)
    const field = screen.getByLabelText(label())
    await user.type(field, '31.02.1980')
    await user.click(screen.getByRole('button', { name: i18n.t('contactCreate.moreDetails') }))
    expect(field).not.toBeVisible()
    await user.click(submit())
    expect(field).toBeVisible()
    expect(field).toHaveFocus()
    expect(screen.getByText(i18n.t('common.dateInput.invalid'))).toBeInTheDocument()
    expect(backend.callsTo(/^\/contacts$/, 'POST')).toHaveLength(0)
  })
})

describe('the birth date on Contact 360 (KAN-1045)', () => {
  const edit = async () => screen.findByRole('button', { name: i18n.t('common.editField', { field: shownLabel() }) })

  async function open() {
    installFakeBackend([{ match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [] }) }])
    const save = vi.fn().mockResolvedValue(undefined)
    renderWithProviders(
      <OverviewTab
        contact={contact({ birthDate: '1980-05-01' })}
        phones={[]}
        emails={[]}
        onSaveField={save}
        isConflict={() => false}
        onReload={vi.fn()}
        onSaveAddress={save}
        onCreatePhone={save}
        onUpdatePhone={save}
        onDeletePhone={save}
        onCreateEmail={save}
        onUpdateEmail={save}
        onDeleteEmail={save}
        countryOptions={[]}
        locale="de-CH"
      />,
    )
    const user = userEvent.setup()
    await user.click(await edit())
    return { user, save, field: screen.getByRole('textbox', { name: shownLabel() }) }
  }

  it('is edited as a day and saved with Enter, once', async () => {
    const { user, save, field } = await open()
    expect(field).toHaveValue('01.05.1980')
    await user.clear(field)
    await user.type(field, '02.06.1981')
    expect(save).not.toHaveBeenCalled()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(save).toHaveBeenCalledWith({ birthDate: '1981-06-02' }))
    expect(save).toHaveBeenCalledTimes(1)
  })

  it('a day that does not exist stays in the open field, refused, and saves nothing', async () => {
    const { user, save, field } = await open()
    await user.clear(field)
    await user.type(field, '31.02.1981')
    await user.tab()
    expect(field).toHaveValue('31.02.1981')
    expect(screen.getByRole('alert')).toHaveTextContent(i18n.t('common.dateInput.invalid'))
    expect(save).not.toHaveBeenCalled()
  })

  it('an emptied field is saved as none', async () => {
    const { user, save, field } = await open()
    await user.clear(field)
    await user.keyboard('{Enter}')
    await waitFor(() => expect(save).toHaveBeenCalledWith({ birthDate: null }))
  })
})
