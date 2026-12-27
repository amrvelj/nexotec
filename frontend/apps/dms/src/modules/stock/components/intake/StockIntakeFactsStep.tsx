// KAN-1263 (Anto, 23.12.2026, answers 6, 7 and 10): the take-in's second step, «Angaben fürs
// Lager», after the configurator saved the configuration: what the Betrieb notes about the car it
// takes in. «Letzte MFK», «Vorbesitzer» and «Serviceheft lückenlos» for an Occasion only;
// «Standort» (optional, preselected when the Betrieb has exactly one) and «Interne Bemerkung» for
// every car. The step ends the take-in: «Ins Lager aufnehmen» is the bar's one act, and nothing
// here offers the purchase or publishing — both start on the car's page.
import { useEffect, useRef, type ReactNode } from 'react'
import { Alert, Anchor, Button, Checkbox, Group, Select, SimpleGrid, Stack, Text, TextInput, Title } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { StickyActionFooter, focusRefusedEntry, radius, semantic, spacing, typography } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { useAuth } from '../../../../auth/AuthContext'
import { useMissingFields } from '../../../../shared/useMissingFields'
import { todayLocalIsoDate } from '../../../../shared/format'
import { vehicleLabel } from '../../../vehicle'
import { MAX_INTERNAL_NOTE_LENGTH, isFutureMfkDate, previousOwnerCountOf } from '../../usedCarFactRules'
import type { ConfigurationRead, LocationList, StockItemCondition } from '../../../../api/types'
import { DateField } from '../../../../shared/DateField'

/** The step's fields as typed; the host keeps them, so «Zurück» to the configurator loses none. */
export interface IntakeFactsTyped {
  lastMfkDate: string
  previousOwners: string
  serviceBookComplete: boolean
  /** `undefined` until the user chose: the Betrieb's only location is then the one preselected. */
  locationId: string | null | undefined
  internalNote: string
}

export const NO_INTAKE_FACTS: IntakeFactsTyped = {
  lastMfkDate: '',
  previousOwners: '',
  serviceBookComplete: false,
  locationId: undefined,
  internalNote: '',
}

/** Whether the user entered anything in the step: a preselected «Standort» is no entry. */
export const hasIntakeFacts = (typed: IntakeFactsTyped): boolean =>
  (Object.keys(NO_INTAKE_FACTS) as (keyof IntakeFactsTyped)[]).some((key) => typed[key] !== NO_INTAKE_FACTS[key])

/** What «Ins Lager aufnehmen» sends beside the configuration. */
export interface IntakeFacts {
  locationId: string | null
  internalNote: string | null
  /** The three facts of an Occasion; absent for every other car. */
  usedCar?: { lastMfkDate: string | null; previousOwnerCount: number | null; serviceBookComplete: boolean | null }
}

/** Why the take-in was refused: the car the Betrieb already holds (shown as that car), or a sentence. */
export type IntakeRefusal = { heldAs: { stockItemId: string; stockNumber: string } } | { text: string }

/** The condition a configuration is taken in with: a factory order is new, a recorded car an Occasion. */
export function intakeConditionOf(configuration: ConfigurationRead): StockItemCondition {
  return configuration.mode === 'build' ? 'new' : 'used'
}

interface StockIntakeFactsStepProps {
  configuration: ConfigurationRead
  typed: IntakeFactsTyped
  onTyped: (typed: IntakeFactsTyped) => void
  /** Back to the configurator, which still holds the car as it was saved. */
  onBack: () => void
  onTakeIn: (facts: IntakeFacts) => void
  saving: boolean
  refusal: IntakeRefusal | null
  /** The take-in's one rule for a way out: asked first («Eingaben verwerfen?»), then `then` runs.
   * The layer's close button and Escape follow the same rule, by the take-in's one close guard. */
  leaveTo: (then: () => void) => void
  /** Leave the take-in for the car the Betrieb already holds. */
  onShowInStock: (stockItemId: string) => void
  onClose: () => void
}

export function StockIntakeFactsStep({
  configuration,
  typed,
  onTyped,
  onBack,
  onTakeIn,
  saving,
  refusal,
  leaveTo,
  onShowInStock,
  onClose,
}: StockIntakeFactsStepProps) {
  const { t } = useTranslation()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const used = intakeConditionOf(configuration) === 'used'

  // A role that may not read the Betrieb's locations is offered none: «Standort» is optional.
  const locations = useQuery({
    queryKey: ['dealerships', dealershipId, 'locations', 'active'],
    queryFn: () => api.get<LocationList>(`/dealerships/${dealershipId}/locations?active=true`),
    enabled: dealershipId !== '',
  })
  const activeLocations = locations.data?.items ?? []
  const locationId = typed.locationId !== undefined ? typed.locationId : activeLocations.length === 1 ? activeLocations[0].id : null

  const owners = previousOwnerCountOf(typed.previousOwners)
  const problems = {
    lastMfkDate: used && isFutureMfkDate(typed.lastMfkDate) ? t('apiRefusal.reasons.last_mfk_date_in_future') : undefined,
    previousOwners: used && owners === 'invalid' ? t('stockDetail.usedCar.previousOwnersInvalid') : undefined,
  }
  const missing = useMissingFields(problems)
  const open = [
    problems.lastMfkDate ? t('stockIntake.facts.missingMfk') : null,
    problems.previousOwners ? t('stockIntake.facts.missingOwners') : null,
  ].filter((words): words is string => words !== null)

  // The configuration is saved, but the car is in no stock until the last step: leaving here
  // throws the take-in away, so it is asked first (ADR-401), whatever was typed in this step.
  const leave = () => leaveTo(onClose)

  // The step opens on its first field, as a dialog does (KAN-946).
  const step = useRef<HTMLDivElement>(null)
  useEffect(() => {
    step.current?.querySelector<HTMLElement>('input')?.focus()
  }, [])

  const takeIn = () => {
    if (focusRefusedEntry(step.current) || !missing.guard() || owners === 'invalid') return
    onTakeIn({
      locationId,
      internalNote: typed.internalNote.trim() || null,
      ...(used
        ? {
            usedCar: {
              lastMfkDate: typed.lastMfkDate || null,
              previousOwnerCount: owners,
              // Unticked is «not known», never «Nein»: nobody said the book has gaps.
              serviceBookComplete: typed.serviceBookComplete ? true : null,
            },
          }
        : {}),
    })
  }
  const goToFirstOpen = () => {
    missing.guard()
    const field = problems.lastMfkDate ? 'lastMfkDate' : 'previousOwners'
    document.querySelector<HTMLElement>(`[data-intake-fact="${field}"]`)?.focus()
  }

  let refused: ReactNode = null
  if (refusal && 'heldAs' in refusal) {
    const { stockItemId, stockNumber } = refusal.heldAs
    refused = (
      <div
        role="alert"
        data-testid="stock-intake-held"
        style={{
          borderRadius: radius.lg,
          padding: `${spacing.sm} ${spacing.md}`,
          border: `1px solid ${semantic.warning.border}`,
          background: semantic.warning.surface,
          color: semantic.warning.ink,
          fontSize: typography.body.size,
        }}
      >
        {t('stockIntake.facts.alreadyInStock', { stockNumber })}{' '}
        <Anchor
          component={Link}
          to={`/stock/${stockItemId}`}
          size="sm"
          onClick={(event) => {
            event.preventDefault()
            leaveTo(() => onShowInStock(stockItemId))
          }}
        >
          {t('stockIntake.search.showInStock')}
        </Anchor>
      </div>
    )
  } else if (refusal) {
    refused = <Alert color="red">{refusal.text}</Alert>
  }

  return (
    <Stack ref={step} gap="lg" p="xl" maw={1100} mx="auto" w="100%" style={{ minHeight: '100%', flex: '1 1 auto' }}>
      <Group justify="space-between" align="flex-start" wrap="nowrap">
        <div>
          <Title order={3}>{t('stockIntake.facts.title')}</Title>
          <Text fw={600} mt={4}>
            {vehicleLabel([configuration.brandDisplayName, configuration.modelGroupName, configuration.variantName])}
          </Text>
        </div>
        <Text size="sm" c="dimmed" style={{ flex: '0 0 auto' }}>
          {t('stockIntake.savedWith')}
        </Text>
      </Group>

      {refused}

      {used && (
        <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="md" style={{ alignItems: 'end' }}>
          <DateField
            label={t('stockDetail.usedCar.lastMfk')}
            data-intake-fact="lastMfkDate"
            value={typed.lastMfkDate}
            max={todayLocalIsoDate()}
            error={missing.error('lastMfkDate')}
            onChange={(day) => onTyped({ ...typed, lastMfkDate: day })}
          />
          <TextInput
            label={t('stockDetail.usedCar.previousOwners')}
            data-intake-fact="previousOwners"
            value={typed.previousOwners}
            inputMode="numeric"
            autoComplete="off"
            error={missing.error('previousOwners')}
            onChange={(e) => onTyped({ ...typed, previousOwners: e.currentTarget.value })}
          />
          <Checkbox
            label={t('stockDetail.usedCar.serviceBook')}
            checked={typed.serviceBookComplete}
            onChange={(e) => onTyped({ ...typed, serviceBookComplete: e.currentTarget.checked })}
            // Level with the inputs beside it, as the board draws it.
            pb={8}
          />
        </SimpleGrid>
      )}

      {activeLocations.length > 0 && (
        <Select
          label={t('stockIntake.facts.location')}
          data={activeLocations.map((location) => ({ value: location.id, label: location.name }))}
          value={locationId}
          onChange={(next) => onTyped({ ...typed, locationId: next })}
          clearable
          maw={360}
          comboboxProps={{ withinPortal: true }}
        />
      )}

      <TextInput
        label={t('stockIntake.facts.internalNote')}
        placeholder={t(used ? 'stockIntake.facts.notePlaceholderUsed' : 'stockIntake.facts.notePlaceholderNew')}
        value={typed.internalNote}
        maxLength={MAX_INTERNAL_NOTE_LENGTH}
        onChange={(e) => onTyped({ ...typed, internalNote: e.currentTarget.value })}
      />

      <StickyActionFooter
        exitAction={
          <Button variant="subtle" onClick={leave} disabled={saving}>
            {t('common.cancel')}
          </Button>
        }
        backAction={{ label: t('stockIntake.back'), onClick: onBack }}
        mainAction={{
          label: t('stockIntake.takeIn'),
          notReady:
            open.length > 0
              ? {
                  words: t('stockIntake.facts.stillOpen', { fields: open.join(', ') }),
                  pressedWords: t('stockIntake.facts.missing', { fields: open.join(', ') }),
                }
              : null,
          readyWords: t('stockIntake.facts.ready'),
          onClick: takeIn,
          onNotReady: goToFirstOpen,
          loading: saving,
        }}
      />
    </Stack>
  )
}
