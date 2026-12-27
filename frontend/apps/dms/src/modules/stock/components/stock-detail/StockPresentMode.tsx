// KAN-927 PR-3 (PRD-Stock FR-I-23; UI/UX Specification «Present mode»): the
// stock car full screen, for the moment the seller turns the monitor round.
// KAN-1265 PR 14b (Anto, 21.12.2026; rulings zz, aaa, bbb of 27.12.2026): the same three tabs as the page's
// «Kundenansicht» — `CarCustomerView` — full screen; its own tab, never the page's.
import { useState } from 'react'
import { Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { PresentMode } from '@nexotec/ui-kit'
import { CarCustomerView } from './CarCustomerView'
import type { CustomerTab } from './customerTabs'
import type { StockItemRead } from '../../../../api/types'

export interface StockPresentModeProps {
  /** The live record (FR-I-23: «a render of the live record, not a
   * snapshot»): the detail hands its own query's data, so a price changed a
   * minute ago is the price on the screen. */
  item: StockItemRead
  locale: string
  onExit: () => void
}

/**
 * What the customer sees: the car's name, the hero (photo, facts, the price with its discount), then
 * «Übersicht», «Fotos & Inserat» (the photos) and «Technik & Ausstattung».
 *
 * What is never rendered here, for any role (a presentation boundary, not a
 * permission one — ADR-049; the full detail is one «Beenden» away): cost,
 * purchase price, margin, supplier, notional input tax, the stock number,
 * the VIN and other internal references, the location, the Wagenbuch, valuations, the
 * configuration's note and its internal badges, the deals, the «Verlauf», the row menu.
 * `StockDetailPage.presentMode.render.test.tsx` asserts the absence of the rest.
 */
export function StockPresentMode({ item, locale, onExit }: StockPresentModeProps) {
  const { t } = useTranslation()
  const [tab, setTab] = useState<CustomerTab>('details')
  return (
    <PresentMode onExit={onExit} exitLabel={t('stockDetail.present.exit')}>
      <Stack gap="lg" p="xl" maw={1200} mx="auto" data-testid="stock-present-mode">
        <Text fw={700} style={{ fontSize: 30, lineHeight: 1.2 }}>
          {item.vehicleLabel}
        </Text>
        <CarCustomerView item={item} locale={locale} activeTab={tab} onTabChange={setTab} />
      </Stack>
    </PresentMode>
  )
}
