// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useOverlay } from '@nexotec/ui-kit'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { CODED_REFERENCE_ROUTES, catalogueVariant, configurationRead } from '../../test/configuratorFixtures'
import type { ConfigurationRead } from '../../../../api/types'
import { ConfiguratorOverlay } from './ConfiguratorOverlay'

// KAN-1286 (Anto, 21.12.2026) — leaving the configurator with something typed asks «Eingaben
// verwerfen?»: from «Abbrechen», the overlay's close button and Escape alike. Nothing changed
// since it opened → it closes at once.

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () =>
        Array.from({ length: count }, (_, index) => ({
          index,
          key: index,
          start: index * size,
          size,
        })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const SAVED_VIN = 'WVWZZZ1KZAW000002'

function install() {
  installFakeBackend([
    {
      method: 'GET',
      match: /\/catalogue\/brands$/,
      handler: () => ({ items: [], state: 'ok' }),
    },
    {
      method: 'GET',
      match: /\/catalogue\/model-groups$/,
      handler: () => ({ items: [], state: 'ok' }),
    },
    {
      method: 'GET',
      match: /\/catalogue\/facets$/,
      handler: () => ({
        browseAvailable: true,
        state: 'ok',
        coded: {},
        numeric: {},
      }),
    },
    {
      method: 'GET',
      match: /\/catalogue\/variants$/,
      handler: () => ({
        items: [catalogueVariant()],
        nextCursor: null,
        total: 1,
        totalIsEstimate: false,
        browseAvailable: true,
      }),
    },
    {
      method: 'GET',
      match: /\/configurations\/cfg-1\/resync$/,
      handler: () => [],
    },
    { method: 'GET', match: /\/configurations\/vehicle-link/, handler: () => ({ __status: 404, body: { code: 'not_found' } }) },
    {
      method: 'PATCH',
      match: /\/configurations\/cfg-1(\/options)?$/,
      handler: () => configurationRead({ vin: SAVED_VIN, version: 2 }),
    },
    ...CODED_REFERENCE_ROUTES,
    {
      method: 'GET',
      match: /\/reference-data\//,
      handler: () => ({ items: [], nextCursor: null }),
    },
  ])
}

function Host({ existing, onClose }: { existing?: ConfigurationRead; onClose: () => void }) {
  const overlay = useOverlay()
  return (
    <button
      type="button"
      onClick={() =>
        overlay.push({
          key: 'cfg',
          content: (
            <ConfiguratorOverlay
              allowedModes={['build']}
              existing={existing}
              onCommitted={() => {}}
              onClose={() => {
                onClose()
                overlay.pop()
              }}
            />
          ),
        })
      }
    >
      open configurator
    </button>
  )
}

async function open(existing?: ConfigurationRead) {
  const user = userEvent.setup()
  install()
  const onClose = vi.fn()
  renderWithProviders(<Host existing={existing} onClose={onClose} />)
  await user.click(screen.getByRole('button', { name: 'open configurator' }))
  return { user, onClose }
}

const question = () =>
  screen.queryByRole('dialog', {
    name: i18n.t('common.discardQuestion.title'),
  })
const closeButton = () => screen.getByRole('button', { name: i18n.t('common.overlay.close') })
const cancel = () => screen.getByRole('button', { name: i18n.t('common.cancel') })
const vinField = () =>
  screen.getByRole('textbox', {
    name: (n) => n.startsWith(i18n.t('configurator.vehicleLink.vin')),
  })
const configuratorOpen = () => screen.queryByRole('button', { name: i18n.t('configurator.save') }) !== null

describe('ConfiguratorOverlay — «Eingaben verwerfen?» (KAN-1286)', () => {
  it('nothing changed since it opened: «Abbrechen» and the close button close at once', async () => {
    const { user, onClose } = await open(configurationRead())
    await screen.findByRole('button', { name: i18n.t('configurator.save') })
    await user.click(cancel())
    expect(question()).toBeNull()
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(configuratorOpen()).toBe(false)

    await user.click(screen.getByRole('button', { name: 'open configurator' }))
    await screen.findByRole('button', { name: i18n.t('configurator.save') })
    await user.click(closeButton())
    expect(question()).toBeNull()
    expect(configuratorOpen()).toBe(false)
  })

  it('a change asks from «Abbrechen», the close button and Escape; «Weiter bearbeiten» keeps it, «Verwerfen» closes', async () => {
    const { user, onClose } = await open(configurationRead())
    await screen.findByRole('button', { name: i18n.t('configurator.save') })
    await user.type(vinField(), 'X')

    await user.click(cancel())
    expect(
      await screen.findByRole('dialog', {
        name: i18n.t('common.discardQuestion.title'),
      }),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', {
        name: i18n.t('common.discardQuestion.keep'),
      }),
    )
    await waitFor(() => expect(question()).toBeNull())
    expect(vinField()).toHaveValue(`${configurationRead().vin ?? ''}X`)

    await user.click(closeButton())
    expect(
      await screen.findByRole('dialog', {
        name: i18n.t('common.discardQuestion.title'),
      }),
    ).toBeInTheDocument()
    await user.click(
      screen.getByRole('button', {
        name: i18n.t('common.discardQuestion.keep'),
      }),
    )
    await waitFor(() => expect(question()).toBeNull())

    await user.click(vinField())
    await user.keyboard('{Escape}')
    expect(
      await screen.findByRole('dialog', {
        name: i18n.t('common.discardQuestion.title'),
      }),
    ).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
    expect(configuratorOpen()).toBe(true)

    await user.click(
      screen.getByRole('button', {
        name: i18n.t('common.discardQuestion.discard'),
      }),
    )
    await waitFor(() => expect(configuratorOpen()).toBe(false))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('changed back to what it opened with: closes at once', async () => {
    const { user, onClose } = await open(configurationRead())
    await screen.findByRole('button', { name: i18n.t('configurator.save') })
    await user.type(vinField(), 'X')
    await user.type(vinField(), '{Backspace}')
    await user.click(cancel())
    expect(question()).toBeNull()
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('finding the car: a typed identification asks, an empty one closes at once', async () => {
    const { user, onClose } = await open()
    const idField = await screen.findByRole('textbox', {
      name: (n) => n.startsWith(i18n.t('configurator.find.idLabel')),
    })
    await user.click(cancel())
    expect(question()).toBeNull()
    expect(onClose).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'open configurator' }))
    await user.type(
      await screen.findByRole('textbox', {
        name: (n) => n.startsWith(i18n.t('configurator.find.idLabel')),
      }),
      'ZH 12345',
    )
    expect(idField).not.toBeInTheDocument()
    await user.click(cancel())
    expect(
      await screen.findByRole('dialog', {
        name: i18n.t('common.discardQuestion.title'),
      }),
    ).toBeInTheDocument()
    expect(onClose).toHaveBeenCalledTimes(1)
  })
  it('an identification typed in the first step still counts once it found the car (manual configuration)', async () => {
    const { user, onClose } = await open()
    await user.type(
      await screen.findByRole('textbox', { name: (n) => n.startsWith(i18n.t('configurator.find.idLabel')) }),
      'WVWZZZ1KZAW000001',
    )
    await user.click(screen.getByRole('button', { name: i18n.t('configurator.find.manual') }))
    await screen.findByText(i18n.t('configurator.spec.groups.vehicleType'))
    await user.click(cancel())
    expect(await screen.findByRole('dialog', { name: i18n.t('common.discardQuestion.title') })).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('nothing typed before «Manuell konfigurieren»: closes at once', async () => {
    const { user, onClose } = await open()
    await user.click(await screen.findByRole('button', { name: i18n.t('configurator.find.manual') }))
    await screen.findByText(i18n.t('configurator.spec.groups.vehicleType'))
    await user.click(cancel())
    expect(question()).toBeNull()
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('what was saved is no longer typed: after a save, «Abbrechen» closes at once', async () => {
    const { user, onClose } = await open(configurationRead())
    const save = await screen.findByRole('button', { name: i18n.t('configurator.save') })
    await user.clear(vinField())
    await user.type(vinField(), SAVED_VIN)
    await user.click(save)
    await waitFor(() => expect(save).not.toHaveAttribute('data-loading', 'true'))
    await waitFor(() => expect(screen.queryByText(i18n.t('configurator.saveError'))).toBeNull())
    await user.click(cancel())
    expect(question()).toBeNull()
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  // KAN-1045: a date still in its field, or one the field refuses, is typed too.
  describe('a date the configurator does not hold yet', () => {
    const firstRegistration = () => screen.findByLabelText(i18n.t('configurator.summary.firstRegistration'))
    const openUsedCar = async () => {
      const opened = await open(configurationRead({ mode: 'record', firstRegistrationDate: '2021-03-15' }))
      return { ...opened, field: await firstRegistration() }
    }

    it.each([
      ['a whole date', '16.04.2022'],
      ['a half-typed date', '16.04'],
    ])('%s: Escape asks, and «Weiter bearbeiten» keeps it', async (_, typed) => {
      const { user, field } = await openUsedCar()
      await user.clear(field)
      await user.type(field, typed)
      await user.keyboard('{Escape}')
      expect(await screen.findByRole('dialog', { name: i18n.t('common.discardQuestion.title') })).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: i18n.t('common.discardQuestion.keep') }))
      await waitFor(() => expect(question()).toBeNull())
      expect(field).toHaveValue(typed)
      expect(configuratorOpen()).toBe(true)
    })

    it.each([
      ['«Abbrechen»', cancel],
      ['the close button', closeButton],
    ])('a refused date: %s asks, and «Verwerfen» closes', async (_, wayOut) => {
      const { user, onClose, field } = await openUsedCar()
      await user.type(field, '{Backspace}')
      await user.click(wayOut())
      expect(field).toHaveAccessibleDescription(i18n.t('common.dateInput.invalid'))
      await user.click(await screen.findByRole('button', { name: i18n.t('common.discardQuestion.discard') }))
      await waitFor(() => expect(configuratorOpen()).toBe(false))
      expect(onClose).toHaveBeenCalledTimes(1)
    })

    it('the same date in other words is no change: Escape closes at once', async () => {
      const { user, field } = await openUsedCar()
      await user.clear(field)
      await user.type(field, '15.3.2021{Escape}')
      expect(question()).toBeNull()
      expect(configuratorOpen()).toBe(false)
    })
  })
})
