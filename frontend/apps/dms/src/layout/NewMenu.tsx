import { Fragment } from 'react'
import { Button, Menu } from '@mantine/core'
import { Plus } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useCanWrite } from '../auth/useCanWrite'
import { CREATE_REQUEST_STATE } from '../shared/createRequest'

interface NewChoice {
  key: string
  to: string
  /** A flow that lives on its list is opened there through the router state. */
  onList?: boolean
  module?: string
  allowed: boolean
}

interface NewGroup {
  key: string
  choices: NewChoice[]
}

/**
 * KAN-1259 (ADR-380 (1); Anto, 2026-12-10): «+ Neu» in the top bar opens
 * grouped choices — Verkauf (Offerte, Eintausch bewerten), Fahrzeuge und
 * Kontakte (Lagerfahrzeug, Kontakt; the ticket's «Kunden» is «Kontakte» under
 * ADR-210), Arbeit (Werkstattauftrag). Each opens the
 * same create flow as the button on its list. A choice is left out for a role
 * without its write row or a Betrieb without its module, a group without a
 * choice left too, and the button itself when nothing is left. «Aufgabe» is
 * left out: Nexotec has no task module yet (criterion 4). Mantine's menu closes
 * on a choice, on Escape and on a click outside, and moves with the arrow keys.
 * The «N» key stays the screen's own primary action (KAN-946).
 */
export function NewMenu({ entitlements }: { entitlements: readonly string[] }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const canWriteOffers = useCanWrite('sales_offers')
  const canWriteValuations = useCanWrite('valuations')
  const canWriteStock = useCanWrite('stock_items')
  const canWriteConfigurations = useCanWrite('configurations')
  const canWriteContacts = useCanWrite('contacts')
  const canWriteOrders = useCanWrite('service_orders')

  const groups: NewGroup[] = [
    {
      key: 'sales',
      choices: [
        { key: 'offer', to: '/sales/offers/new', module: 'sales', allowed: canWriteOffers },
        { key: 'valuation', to: '/valuations', onList: true, module: 'sales', allowed: canWriteValuations && canWriteConfigurations },
      ],
    },
    {
      key: 'vehiclesAndContacts',
      choices: [
        { key: 'stockVehicle', to: '/stock', onList: true, module: 'sales', allowed: canWriteStock && canWriteConfigurations },
        { key: 'contact', to: '/contacts/new', allowed: canWriteContacts },
      ],
    },
    {
      key: 'work',
      choices: [{ key: 'serviceOrder', to: '/aftersales', onList: true, module: 'aftersales', allowed: canWriteOrders }],
    },
  ]
    .map((group) => ({
      ...group,
      choices: group.choices.filter((c) => c.allowed && (c.module === undefined || entitlements.includes(c.module))),
    }))
    .filter((group) => group.choices.length > 0)

  if (groups.length === 0) return null
  return (
    <Menu position="bottom-end" shadow="md" width={240} withinPortal>
      <Menu.Target>
        <Button size="sm" leftSection={<Plus size={16} aria-hidden />}>
          {t('shell.newMenu.button')}
        </Button>
      </Menu.Target>
      <Menu.Dropdown aria-label={t('shell.newMenu.label')}>
        {groups.map((group, index) => (
          <Fragment key={group.key}>
            {index > 0 && <Menu.Divider />}
            <Menu.Label>{t(`shell.newMenu.groups.${group.key}`)}</Menu.Label>
            {group.choices.map((choice) => (
              <Menu.Item
                key={choice.key}
                onClick={() => navigate(choice.to, choice.onList ? { state: CREATE_REQUEST_STATE } : undefined)}
              >
                {t(`shell.newMenu.choices.${choice.key}`)}
              </Menu.Item>
            ))}
          </Fragment>
        ))}
      </Menu.Dropdown>
    </Menu>
  )
}
