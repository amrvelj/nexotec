import type { ReactNode } from 'react'
import { Alert, Button, Paper, Stack, Text, Title } from '@mantine/core'
import { Check } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { formatCurrencyChf, KeyValueRow } from '@nexotec/ui-kit'
import type { ConfigurationRead } from '../../../../api/types'
import { ConfigurationPaidExtras, hasPaidExtras } from '../../../vehicle'
import { providerText } from '../../../../utils/providerText'
import { apiRefusalText } from '../../../../utils/apiRefusal'
import type { PurchaseConfigurationChange } from './purchaseConfigurationChanges'

/** How the car came to the dealer: what the part says it is checked against (the board's three texts). */
export type PurchaseConfigurationOrigin = 'ordered' | 'tradeIn' | 'used'

interface PurchaseConfigurationPartProps {
  /** The car has a configuration (the item's `configurationId`). */
  hasConfiguration: boolean
  configuration: ConfigurationRead | null
  /** The configuration read failed: said, with a retry. */
  loadError: unknown
  onRetry: () => void
  origin: PurchaseConfigurationOrigin
  /** An ordered car's «Bestellt bei», named in the intro. */
  orderedFrom: string | null
  /** The car's list price, gross incl. MWST (ADR-057); not shown for a used car. */
  listPrice: string | null
  changes: PurchaseConfigurationChange[]
  /** The VIN field, when the purchase asks for one. */
  vinField: ReactNode
  confirmed: boolean
  onToggleConfirmed: () => void
  /** Shown under the toggle once an early «Einkauf buchen» found it unpressed. */
  confirmError: string | undefined
  /** «Konfiguration ändern»: today's configurator over the page. Omitted when the role may not. */
  onChange?: () => void
  /** Why «Konfiguration ändern» is not offered on this car (a contract reserves it). */
  changeDisabledReason?: string
  /** «Konfiguration zuordnen» on a car without one, where the row menu offers it. */
  onAttach?: () => void
}

/**
 * KAN-1265 PR 11 (ADR-380 (5); Anto, 25.12.2026, rulings y, z, aa): the purchase's part «Konfiguration
 * prüfen». The configuration as it stands, read-only — the exterior colour, what it costs on top of its
 * variant (the vehicle module's `ConfigurationPaidExtras`, the lines an offer itemises; one card shows a
 * configuration, KAN-10) and the list price — with «Konfiguration ändern», which opens today's configurator
 * over the page: its option rules and its save, audited by Vehicle with name and time (ruling y). What was
 * changed while the purchase is open is said under it (ruling z). The VIN is typed here. «Konfiguration
 * stimmt» is pressed before the car is booked, and any change takes it back (ruling aa); a car without a
 * configuration offers «Konfiguration zuordnen» and is booked without it.
 */
export function PurchaseConfigurationPart({
  hasConfiguration,
  configuration,
  loadError,
  onRetry,
  origin,
  orderedFrom,
  listPrice,
  changes,
  vinField,
  confirmed,
  onToggleConfirmed,
  confirmError,
  onChange,
  changeDisabledReason,
  onAttach,
}: PurchaseConfigurationPartProps) {
  const { t, i18n } = useTranslation()
  const key = (name: string) => `stockDetail.purchase.inPlace.configuration.${name}`

  const changeWords = changes
    .map((change) => {
      switch (change.kind) {
        case 'colour':
          return t(key('change.colour'), { from: change.from ?? '—', to: change.to ?? '—' })
        case 'added':
          return t(key('change.added'), { option: providerText(change.option.descriptions, i18n.language, change.option.description) })
        case 'removed':
          return t(key('change.removed'), { option: providerText(change.option.descriptions, i18n.language, change.option.description) })
        case 'vin':
          return t(key('change.vin'))
      }
    })
    .join(', ')

  // The colour with a surcharge is among the price lines; one without is said on its own.
  const colourPriced = (configuration?.priceLines ?? []).some((line) => line.kind === 'exterior_colour')
  const shownListPrice = origin === 'used' ? null : listPrice

  return (
    <Paper
      withBorder
      radius="lg"
      p="lg"
      data-purchase-part="configuration"
      tabIndex={-1}
      role="group"
      aria-label={t('stockDetail.purchase.inPlace.part.configuration')}
    >
      <Stack gap="md">
        <Title order={3} size="h4">
          {t(key('title'))}
        </Title>
        {!hasConfiguration ? (
          <Stack gap="xs" align="flex-start">
            <Text size="sm" c="dimmed">
              {t(key('none'))}
            </Text>
            {onAttach && (
              <Button variant="default" size="xs" onClick={onAttach}>
                {t('stockDetail.configuration.attach')}
              </Button>
            )}
          </Stack>
        ) : configuration == null ? (
          loadError ? (
            <Alert color="red" role="alert">
              <Stack gap="xs" align="flex-start">
                <span>{apiRefusalText(t, loadError, 'stockDetail.purchase.inPlace.configuration.loadError')}</span>
                <Button variant="default" size="xs" onClick={onRetry}>
                  {t(key('retry'))}
                </Button>
              </Stack>
            </Alert>
          ) : (
            <Text size="sm" c="dimmed">
              {t('common.loading')}
            </Text>
          )
        ) : (
          <Stack gap="sm" data-testid="purchase-configuration">
            <Text size="sm">
              {origin === 'ordered'
                ? orderedFrom
                  ? t(key('intro.orderedFrom'), { supplier: orderedFrom })
                  : t(key('intro.ordered'))
                : t(key(`intro.${origin}`))}
            </Text>
            {!colourPriced && (
              <KeyValueRow label={t(key('exteriorColour'))}>{configuration.exteriorColour ?? '—'}</KeyValueRow>
            )}
            <ConfigurationPaidExtras configuration={configuration} listPrice={shownListPrice} />
            {!hasPaidExtras(configuration) && shownListPrice != null && (
              <Text ta="right" fw={600} size="sm">
                {t('configurator.summary.listPriceInclVat', { price: formatCurrencyChf(Number(shownListPrice)) })}
              </Text>
            )}
            {onChange ? (
              <Button variant="default" size="xs" onClick={onChange} style={{ alignSelf: 'flex-start' }}>
                {t(key('change.open'))}
              </Button>
            ) : (
              changeDisabledReason && (
                <Stack gap={4} align="flex-start">
                  <Button variant="default" size="xs" disabled>
                    {t(key('change.open'))}
                  </Button>
                  <Text size="xs" c="dimmed">
                    {changeDisabledReason}
                  </Text>
                </Stack>
              )
            )}
          </Stack>
        )}
        {changes.length > 0 && (
          <Text size="sm" c="purple" data-testid="purchase-configuration-changes">
            {t(key(`changeNote.${origin}`), { changes: changeWords })}
          </Text>
        )}
        {vinField}
        {hasConfiguration && (
          <Stack gap={4} align="flex-start" data-purchase-field="configuration">
            <Button
              variant={confirmed ? 'light' : 'default'}
              color={confirmed ? 'green' : undefined}
              leftSection={confirmed ? <Check size={16} /> : undefined}
              aria-pressed={confirmed}
              disabled={configuration == null}
              onClick={onToggleConfirmed}
            >
              {t(key('confirm'))}
            </Button>
            {confirmError && (
              <Text size="xs" c="red">
                {confirmError}
              </Text>
            )}
          </Stack>
        )}
      </Stack>
    </Paper>
  )
}
