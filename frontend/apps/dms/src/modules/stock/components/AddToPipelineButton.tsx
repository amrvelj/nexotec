import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useOverlay, PrimaryActionButton } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../api/client'
import { ConfiguratorOverlay, HostCommitError } from '../../vehicle'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import { useOpenOnCreateRequest } from '../../../shared/createRequest'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { StockIntakeFindPhase } from './intake/StockIntakeFindPhase'
import {
  NO_INTAKE_FACTS,
  hasIntakeFacts,
  StockIntakeFactsStep,
  intakeConditionOf,
  type IntakeFacts,
  type IntakeFactsTyped,
  type IntakeRefusal,
} from './intake/StockIntakeFactsStep'
import type { ConfigurationRead, StockItemCreateRequest, StockItemRead } from '../../../api/types'

/**
 * FR-C-13 — «Fahrzeug aufnehmen», the Stock list's one intake (KAN-463,
 * Anto 2026-10-26: the hand-typed form is gone; every stock vehicle enters
 * through the configurator, and the API refuses a car without its
 * configuration). The car lands in the pipeline; its purchase booking puts
 * it on stock with its VIN (ADR-103, KAN-446). The only
 * host where **both** modes are reachable: `build` for a factory order,
 * `record` for a car being bought in. Keeping `record` here is what makes
 * the offer workspace's build-only rule safe — a used car bought but not
 * yet received is this pipeline item, and the offer's Path A finds it.
 *
 * KAN-1263 (ADR-380 (5); Anto, 22./23.12.2026): the take-in is a search first
 * (`StockIntakeFindPhase`), then today's configurator for the details, then a
 * second step for what the Betrieb notes about the car (`StockIntakeFactsStep`)
 * — and it ends on the car's page. It never goes on into the purchase or
 * publishing: both start on the car itself.
 */
export function AddToPipelineButton({ answersCreateRequest = false }: { answersCreateRequest?: boolean } = {}) {
  const { t } = useTranslation()
  const overlay = useOverlay()
  const navigate = useNavigate()

  const open = () => {
    overlay.push({
      key: 'configurator-add-to-pipeline',
      content: (
        <StockIntake
          onClose={() => overlay.pop()}
          onShowCar={(stockItemId) => {
            overlay.pop()
            navigate(`/stock/${stockItemId}`)
          }}
        />
      ),
    })
  }

  // KAN-1259: «+ Neu» › «Lagerfahrzeug» opens this same intake on the list.
  // The list renders this button twice (header, empty state); the header's answers.
  useOpenOnCreateRequest(open, answersCreateRequest)

  return (
    <PrimaryActionButton onClick={open}>{t('stockList.newStockItem')}</PrimaryActionButton>
  )
}

/** One take-in, from the search to the car's page; mounted afresh on every opening. */
function StockIntake({ onClose, onShowCar }: { onClose: () => void; onShowCar: (stockItemId: string) => void }) {
  const { t } = useTranslation()
  // KAN-266: one key per pipeline item. A create retried after a failure (a
  // response lost on the way back) keeps its key and the server replays the
  // item it created, where a key minted per request added the car twice. A
  // changed request, and every new opening, gets a key of its own.
  const idempotency = useIdempotencyKey()
  // The configuration the configurator saved; with it the take-in is at its second step.
  const [configuration, setConfiguration] = useState<ConfigurationRead | null>(null)
  const [atFacts, setAtFacts] = useState(false)
  const [typed, setTyped] = useState<IntakeFactsTyped>(NO_INTAKE_FACTS)
  const [saving, setSaving] = useState(false)
  const [refusal, setRefusal] = useState<IntakeRefusal | null>(null)

  const toFacts = async (saved: ConfigurationRead) => {
    // Another car than the one the facts were typed for starts with none.
    if (saved.id !== configuration?.id) setTyped(NO_INTAKE_FACTS)
    setRefusal(null)
    setConfiguration(saved)
    // KAN-955 (Anto, 15.12.2026): a stock car needs brand and model. Said here, where the missing
    // one is typed; the server refuses the same (422). The variant is optional.
    if (!saved.brandDisplayName?.trim() || !saved.modelGroupName?.trim()) {
      throw new HostCommitError(t('apiRefusal.reasons.configuration_needs_brand_and_model'))
    }
    setAtFacts(true)
  }

  const takeIn = async (configuration: ConfigurationRead, facts: IntakeFacts) => {
    // ADR-117 (2), KAN-556: no vehicleLabel — the server names the car by
    // its configuration's label and keeps that name in step with it. No `vin`
    // either: the configuration carries it, and the server refuses a car the
    // Betrieb already holds by that VIN (KAN-1263, 409 `vin_already_in_stock`).
    const body: StockItemCreateRequest = {
      condition: intakeConditionOf(configuration),
      configurationId: configuration.id,
      firstRegistrationDate: configuration.firstRegistrationDate,
      odometerKm: configuration.mileageKm,
      locationId: facts.locationId,
      internalNote: facts.internalNote,
      ...facts.usedCar,
    }
    setSaving(true)
    setRefusal(null)
    try {
      const item = await api.post<StockItemRead>('/inventory/stock-items', body, idempotency.headers(body))
      idempotency.renew()
      onShowCar(item.id)
    } catch (err) {
      const details = err instanceof ApiError ? err.details : null
      setRefusal(
        details?.reason === 'vin_already_in_stock' && typeof details.stockItemId === 'string'
          ? { heldAs: { stockItemId: details.stockItemId, stockNumber: String(details.stockNumber ?? '') } }
          : { text: apiRefusalText(t, err, 'stockList.addToPipelineError') },
      )
    } finally {
      setSaving(false)
    }
  }

  return (
    // The configurator stays mounted under the second step (`hostStep`), so «Zurück» finds the car
    // as it was saved and a further «Weiter» corrects that configuration, never a second one.
    // ADR-401: once a configuration is saved the car is still in no stock, so every way out asks
    // first, in both steps (`unsavedAtHost`) — the configurator stays the layer's one close guard
    // (✕, Escape) and asks the one question; the second step leaves through its `leaveTo`.
    <ConfiguratorOverlay
      allowedModes={['build', 'record']}
      findPhase={StockIntakeFindPhase}
      commitLabel={t('stockIntake.next')}
      onCommitted={toFacts}
      unsavedAtHost={configuration !== null}
      // KAN-1296: «Zurück zur Auswahl» leads to another car — the facts typed for this one are asked about.
      hostEntries={{ typed: hasIntakeFacts(typed), discard: () => setTyped(NO_INTAKE_FACTS) }}
      hostStep={
        atFacts && configuration
          ? (leaveTo) => (
              <StockIntakeFactsStep
                configuration={configuration}
                typed={typed}
                onTyped={setTyped}
                onBack={() => setAtFacts(false)}
                onTakeIn={(facts) => void takeIn(configuration, facts)}
                saving={saving}
                refusal={refusal}
                leaveTo={leaveTo}
                onShowInStock={onShowCar}
                onClose={onClose}
              />
            )
          : null
      }
      onClose={onClose}
    />
  )
}
