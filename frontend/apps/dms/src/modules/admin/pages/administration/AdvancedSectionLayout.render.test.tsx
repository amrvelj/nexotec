// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { BreadcrumbProvider, type BreadcrumbSegment } from '@nexotec/ui-kit'
import { ADVANCED_SECTIONS, advancedSectionPath } from '../../../../shared/administrationMenus'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { AdvancedSectionLayout } from './AdvancedSectionLayout'

// KAN-910 criteria 24, 37 and 38 — the frame of a section of «Erweitert»: way back, title,
// subtitle, breadcrumb, in every language. Each section's real screen in it: the real app in
// shared/routes/RequireBetriebsAdmin.routes.render.test.tsx.

function renderSection(route: string) {
  installFakeBackend([])
  const crumbs: BreadcrumbSegment[][] = []
  renderWithProviders(
    <BreadcrumbProvider value={(segments) => crumbs.push(segments)}>
      <Routes>
        <Route path="/administration/advanced" element={<AdvancedSectionLayout />}>
          <Route path="*" element={<p>the section’s screen</p>} />
        </Route>
      </Routes>
    </BreadcrumbProvider>,
    { route },
  )
  return crumbs
}

describe('a section of «Erweitert» (criterion 24)', () => {
  it('stands under «← Erweitert» with its title, one subtitle and the breadcrumb', async () => {
    const crumbs = renderSection('/administration/advanced/company-data')
    expect(await screen.findByRole('heading', { level: 1, name: 'Firmendaten' })).toBeInTheDocument()
    expect(screen.getByText(/^Die rechtlichen und kaufmännischen Angaben Ihres Betriebs\./)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Erweitert' })).toHaveAttribute('href', '/administration/advanced')
    expect(screen.getByText('the section’s screen')).toBeInTheDocument()
    expect(crumbs.at(-1)).toEqual(['Verwaltung', { label: 'Erweitert', href: '/administration/advanced' }, 'Firmendaten'])
  })

  it.each(ADVANCED_SECTIONS.map((section) => [section.id, section] as const))('has a title and a subtitle for %s', async (_id, section) => {
    renderSection(advancedSectionPath(section))
    const title = await screen.findByRole('heading', { level: 1 })
    expect(title.textContent).not.toMatch(/MISSING|\./)
    expect(title.nextElementSibling?.textContent).toMatch(/\S/)
    expect(document.body.textContent).not.toMatch(/MISSING I18N KEY/)
  })
})
