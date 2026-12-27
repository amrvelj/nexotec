import { useState, type ReactNode } from 'react'
import { Anchor, Button, Group, SimpleGrid, Stack, Text, Tooltip } from '@mantine/core'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { Badge, OverviewCard, slate } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { ServiceOrderPartiesUpdate, ServiceOrderRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateOnly, formatStammnummer } from '../../../../shared/format'
import { useOrderTurns } from '../../orderTurns'
import { clockDateTime } from '../../phone/workshopTime'
import { ContactChooseDialog } from '../ContactChooseDialog'
import { BillingTermsCard } from './BillingTermsCard'
import { RefusalAlert } from './RefusalAlert'
import { VinCorrectionDialog } from './VinCorrectionDialog'
import { VinEntryDialog } from './VinEntryDialog'

type PartyRole = 'contact' | 'invoiceRecipient' | 'driver'

const FIELD: Record<PartyRole, keyof ServiceOrderPartiesUpdate> = {
  contact: 'contactId',
  invoiceRecipient: 'invoiceRecipientContactId',
  driver: 'driverContactId',
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Group justify="space-between" wrap="nowrap" gap="md" py={4} style={{ borderBottom: `1px solid ${slate[1]}` }}>
      <Text size="sm" c="dimmed">
        {label}
      </Text>
      <Group gap="xs" wrap="nowrap">
        {children}
      </Group>
    </Group>
  )
}

/**
 * D3 «Übersicht» (KAN-810): the parties — ordering party, invoice recipient
 * and driver, each changeable by contact search (`PATCH`, If-Match; table 3.1:
 * refused once the order is frozen, a «Gesperrt» contact refused with its
 * reason) — the cost ceiling and the payment terms (KAN-1266), the vehicle
 * named by its plate, with its VIN (KAN-942) and its Stammnummer (KAN-950) on lines of their own, or
 * «VIN eintragen» while its VIN is missing (KAN-862), or «VIN korrigieren» where it was entered on this
 * order (KAN-935) — and the order's location, date and creation.
 */
export function OverviewTab({
  order,
  canWrite,
  frozen,
  onOrder,
  onReload,
}: {
  order: ServiceOrderRead
  canWrite: boolean
  frozen: boolean
  onOrder: (order: ServiceOrderRead) => void
  onReload: () => Promise<unknown>
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const turns = useOrderTurns()
  const [choosing, setChoosing] = useState<PartyRole | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [enteringVin, setEnteringVin] = useState(false)
  const [correctingVin, setCorrectingVin] = useState(false)
  const editable = canWrite && !frozen
  // A missing role hides the actions; a frozen order shows them disabled with the reason.
  const frozenReason = frozen ? t('serviceOrder.actions.frozen') : null

  // KAN-935 (ruling 234): a VIN entered here is corrected here — while the car is in the house and no
  // order of its stay is «Rechnungsbereit». The server judges it again, over every order of the car.
  const vinEnteredHere = Boolean(order.vehicleId && order.vehicleConfigurationId) && !order.vinMissing
  const readyForBilling = (order.stay?.orders ?? []).filter((held) => held.state === 'ready_for_billing')
  const correctionReason =
    frozenReason ??
    (!order.stay || order.stay.departedAt
      ? t('serviceOrder.vinCorrection.carNotHere')
      : readyForBilling.length > 0
        ? t('apiRefusal.reasons.service_order_vin_correction_ready_for_billing', {
            orderNumbers: readyForBilling.map((held) => held.orderNumber).join(', '),
          })
        : null)

  const roleLabel: Record<PartyRole, string> = {
    contact: t('serviceOrder.overview.contact'),
    invoiceRecipient: t('serviceOrder.overview.invoiceRecipient'),
    driver: t('serviceOrder.overview.driver'),
  }

  // KAN-1689: a change of the parties takes its turn among the page's; the button pressed shows it is being saved.
  const change = async (key: PartyRole | 'removeDriver', changes: ServiceOrderPartiesUpdate) => {
    setError(null)
    try {
      await turns.takeTurn(key, async () =>
        onOrder(await api.patch<ServiceOrderRead>(`/service-orders/${order.id}`, changes, { 'If-Match': String(order.version) })),
      )
    } catch (err) {
      setError(err)
    }
  }

  const changeButton = (role: PartyRole) =>
    canWrite ? (
      <Tooltip label={frozenReason} disabled={frozenReason === null}>
        <span>
          <Button
            size="compact-xs"
            variant="subtle"
            disabled={!editable || turns.pending}
            loading={turns.busy === role}
            onClick={() => setChoosing(role)}
            aria-label={t('serviceOrder.overview.changeTitle', { role: roleLabel[role] })}
          >
            {t('serviceOrder.overview.change')}
          </Button>
        </span>
      </Tooltip>
    ) : null

  return (
    <Stack gap="md">
      {error !== null && (
        <RefusalAlert
          error={error}
          fallbackKey="serviceOrder.saveError"
          onReload={() => {
            setError(null)
            void onReload()
          }}
          onDismiss={() => setError(null)}
        />
      )}
      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
        <OverviewCard title={t('serviceOrder.overview.parties')}>
          <Row label={roleLabel.contact}>
            <Text size="sm" fw={500} data-testid="party-contact">
              {order.contact.label}
            </Text>
            {changeButton('contact')}
          </Row>
          <Row label={roleLabel.invoiceRecipient}>
            <Text size="sm" fw={500} data-testid="party-invoiceRecipient">
              {order.invoiceRecipient.label}
            </Text>
            {changeButton('invoiceRecipient')}
          </Row>
          <Row label={roleLabel.driver}>
            <Text size="sm" fw={500} data-testid="party-driver" fs={order.driver ? undefined : 'italic'} c={order.driver ? undefined : 'dimmed'}>
              {order.driver?.label ?? t('common.notSet')}
            </Text>
            {changeButton('driver')}
            {canWrite && order.driver && (
              <Tooltip label={frozenReason} disabled={frozenReason === null}>
                <span>
                  <Button
                    size="compact-xs"
                    variant="subtle"
                    color="gray"
                    disabled={!editable || turns.pending}
                    loading={turns.busy === 'removeDriver'}
                    onClick={() => void change('removeDriver', { driverContactId: null })}
                  >
                    {t('serviceOrder.overview.removeDriver')}
                  </Button>
                </span>
              </Tooltip>
            )}
          </Row>
        </OverviewCard>
        {/* KAN-1266: beside the invoice recipient. */}
        <BillingTermsCard order={order} editable={editable} reloadOrder={onReload} />
        <OverviewCard title={t('serviceOrder.overview.vehicleCard')}>
          <Row label={t('serviceOrder.overview.vehicle')}>
            <Group gap={6} wrap="nowrap">
              {order.vehicleId ? (
                <Anchor component={Link} to={`/vehicles/${order.vehicleId}`} size="sm">
                  {order.vehicleLabel}
                </Anchor>
              ) : (
                // KAN-862: a car before its VIN has no vehicle record to open yet.
                <Text size="sm">{order.vehicleLabel}</Text>
              )}
              {/* The server's mark, as in the header (ADR-242). */}
              {order.vinMissing && <Badge tone="warning">{t('serviceOrders.vinMissing.badge')}</Badge>}
              {/* KAN-862 (criterion 3): the VIN is entered here; a frozen order shows why not. */}
              {order.vinMissing && canWrite && (
                <Tooltip label={frozenReason} disabled={frozenReason === null}>
                  <span>
                    <Button size="compact-xs" variant="subtle" disabled={!editable} onClick={() => setEnteringVin(true)}>
                      {t('serviceOrder.vin.enter')}
                    </Button>
                  </span>
                </Tooltip>
              )}
              {vinEnteredHere && canWrite && (
                <Tooltip label={correctionReason} disabled={correctionReason === null} multiline maw={320}>
                  <span>
                    <Button
                      size="compact-xs"
                      variant="subtle"
                      disabled={correctionReason !== null}
                      onClick={() => setCorrectingVin(true)}
                    >
                      {t('serviceOrder.vinCorrection.open')}
                    </Button>
                  </span>
                </Tooltip>
              )}
            </Group>
          </Row>
          {/* KAN-942: the car is named by its plate, so its VIN has a line of its own. */}
          {order.vehicleVin && (
            <Row label={t('serviceOrder.vin.field')}>
              <Text size="sm" ff="monospace" data-testid="overview-vin">
                {order.vehicleVin}
              </Text>
            </Row>
          )}
          {/* KAN-950 (Anto, 2026-11-13): the vehicle record's Stammnummer; a car before its VIN has no record. */}
          {order.vehicleId && (
            <Row label={t('serviceOrder.overview.stammnummer')}>
              {order.vehicleStammnummer ? (
                <Text size="sm" ff="monospace" data-testid="overview-stammnummer">
                  {formatStammnummer(order.vehicleStammnummer)}
                </Text>
              ) : (
                <Text size="sm" fs="italic" c="dimmed" data-testid="overview-stammnummer">
                  {t('common.notSet')}
                </Text>
              )}
            </Row>
          )}
        </OverviewCard>
        <OverviewCard title={t('serviceOrder.overview.orderCard')}>
          <Row label={t('serviceOrder.overview.orderNumber')}>
            <Text size="sm" ff="monospace">
              {order.orderNumber}
            </Text>
          </Row>
          <Row label={t('serviceOrder.overview.location')}>
            <Text size="sm">{order.locationLabel}</Text>
          </Row>
          <Row label={t('serviceOrder.overview.orderDate')}>
            <Text size="sm">{formatDateOnly(order.orderDate, locale)}</Text>
          </Row>
          <Row label={t('serviceOrder.overview.createdAt')}>
            <Text size="sm">{clockDateTime(order.createdAt, locale)}</Text>
          </Row>
        </OverviewCard>
      </SimpleGrid>

      {canWrite && order.vinMissing && (
        <VinEntryDialog
          opened={enteringVin}
          order={order}
          onClose={() => setEnteringVin(false)}
          onSaved={(updated) => {
            setEnteringVin(false)
            onOrder(updated)
          }}
          onReload={onReload}
        />
      )}
      {canWrite && vinEnteredHere && (
        <VinCorrectionDialog
          opened={correctingVin}
          order={order}
          onClose={() => setCorrectingVin(false)}
          onSaved={(updated) => {
            setCorrectingVin(false)
            onOrder(updated)
          }}
          onReload={onReload}
        />
      )}
      <ContactChooseDialog
        opened={choosing !== null}
        title={choosing ? t('serviceOrder.overview.changeTitle', { role: roleLabel[choosing] }) : ''}
        onClose={() => setChoosing(null)}
        onChosen={(chosen) => {
          const role = choosing
          setChoosing(null)
          if (role) {
            const changes: ServiceOrderPartiesUpdate = {}
            changes[FIELD[role]] = chosen.id
            void change(role, changes)
          }
        }}
      />
    </Stack>
  )
}
