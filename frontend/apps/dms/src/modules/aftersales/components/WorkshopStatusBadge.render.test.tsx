// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import type { WorkshopStatus } from '../../../api/types'
import { installFakeBackend } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { WorkshopStatusBadge } from './WorkshopStatusBadge'

// KAN-950: a browser tab opened before a deploy may read a status its version does not know. Without a
// tone the kit's Badge throws, and the whole page goes blank until it is reloaded.
describe('WorkshopStatusBadge', () => {
  it('draws a status its version does not know in grey, and the page around it stays', () => {
    installFakeBackend([])
    renderWithProviders(
      <>
        <p>the page</p>
        <WorkshopStatusBadge status="not_planned" />
        <WorkshopStatusBadge status={'a_later_status' as WorkshopStatus} />
      </>,
    )
    expect(screen.getByText('the page')).toBeInTheDocument()
    expect(screen.getByText(/a_later_status/).style.color).toBe(screen.getByText('Nicht eingeplant').style.color)
  })
})
