// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { PresentationBoundary } from '@nexotec/ui-kit'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { CarPhotoThumbs } from './CarPhotoThumbs'

// KAN-1265 PR 14b (Anto, 27.12.2026, ruling xx): «Fotos» on «Übersicht» — the first four thumbnails, the count and
// «Alle Fotos», which opens «Fotos & Inserat»; with none, «Noch keine Fotos» and «Fotos hinzufügen». Read only.

const photos = (n: number) => Array.from({ length: n }, (_, i) => ({ id: `m-${i + 1}`, position: n - i, url: `https://img.example/${n - i}.jpg` }))

function renderThumbs(media: unknown, props: { onAdd?: () => void } = {}) {
  installFakeBackend([{ method: 'GET', match: /^\/inventory\/stock-items\/s1\/media$/, handler: () => media }])
  const onOpenAll = vi.fn()
  const thumbs = <CarPhotoThumbs stockItemId="s1" vehicleLabel="Skoda Kodiaq" onOpenAll={onOpenAll} onAdd={props.onAdd} />
  renderWithProviders(thumbs)
  return onOpenAll
}

describe('«Fotos» on «Übersicht» (KAN-1265 PR 14b)', () => {
  it('shows the first four by position, the count, and «Alle Fotos» opens the photos tab', async () => {
    const user = userEvent.setup()
    const onOpenAll = renderThumbs(photos(6))
    const card = await screen.findByTestId('car-photo-thumbs')
    const sources = [...card.querySelectorAll('img')].map((img) => img.getAttribute('src'))
    expect(sources).toEqual(['https://img.example/1.jpg', 'https://img.example/2.jpg', 'https://img.example/3.jpg', 'https://img.example/4.jpg'])
    expect(card).toHaveTextContent(i18n.t('stockDetail.hero.photoCount', { count: 6 }))
    await user.click(within(card).getByRole('button', { name: i18n.t('stockDetail.overview.photos.all') }))
    expect(onOpenAll).toHaveBeenCalledOnce()
  })

  it('says «Noch keine Fotos» with «Fotos hinzufügen» for a role that may publish', async () => {
    const user = userEvent.setup()
    const onAdd = vi.fn()
    renderThumbs([], { onAdd })
    const card = await screen.findByTestId('car-photo-thumbs')
    expect(card).toHaveTextContent(i18n.t('stockDetail.overview.photos.none'))
    expect(card.querySelectorAll('img')).toHaveLength(0)
    await user.click(within(card).getByRole('button', { name: i18n.t('stockDetail.overview.photos.add') }))
    expect(onAdd).toHaveBeenCalledOnce()
  })

  it('offers no «Fotos hinzufügen» to a role that may not publish', async () => {
    renderThumbs([])
    const card = await screen.findByTestId('car-photo-thumbs')
    expect(within(card).queryByRole('button', { name: i18n.t('stockDetail.overview.photos.add') })).toBeNull()
  })

  it('shows the customer no empty card (under the presentation boundary)', async () => {
    installFakeBackend([{ method: 'GET', match: /^\/inventory\/stock-items\/s1\/media$/, handler: () => [] }])
    // The staff's card and the customer's side by side, one read: once the staff's says «Noch keine Fotos»,
    // the customer's has the same answer and draws nothing.
    renderWithProviders(
      <>
        <div data-testid="staff">
          <CarPhotoThumbs stockItemId="s1" vehicleLabel="Skoda Kodiaq" onOpenAll={vi.fn()} />
        </div>
        <PresentationBoundary>
          <div data-testid="customer">
            <CarPhotoThumbs stockItemId="s1" vehicleLabel="Skoda Kodiaq" onOpenAll={vi.fn()} />
          </div>
        </PresentationBoundary>
      </>,
    )
    expect(await within(screen.getByTestId('staff')).findByText(i18n.t('stockDetail.overview.photos.none'))).toBeInTheDocument()
    expect(screen.getByTestId('customer')).toBeEmptyDOMElement()
  })
})
