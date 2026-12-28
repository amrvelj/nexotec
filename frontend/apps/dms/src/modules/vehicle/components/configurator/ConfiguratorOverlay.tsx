import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  Alert,
  Button,
  CloseButton,
  Group,
  Loader,
  Stack,
  Text,
  TextInput,
  Textarea,
  Title,
} from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { Info } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { DetailTabs, focusRefusedEntry, hasOpenEntry, StickyActionFooter } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import { ConfigurationSummaryCard } from './ConfigurationSummaryCard'
import { OptionsTab } from './OptionsTab'
import { ColourWheelsTab } from './ColourWheelsTab'
import { ImagesTab } from './ImagesTab'
import { DetailStateNotice } from './DetailStateNotice'
import { ProviderConnectionBanner } from './ProviderConnectionBanner'
import type { IdentifiedStart } from './IdentificationPanel'
import { vehicleLabel } from '../../vehicleLabels'
import { ConfigurationResyncPanel } from './ConfigurationResyncPanel'
import { ConfiguratorFindPhase } from './ConfiguratorFindPhase'
import { CodedSelect, ProviderCodedField } from './ConfiguratorCodedFields'
import { FullRowCell, SpecSheet, type SpecSheetContent } from './SpecSheet'
import { SpecFieldInput } from './ConfiguratorSpecFields'
import { HostCommitError, saveRefusalText } from './hostCommitError'
import {
  draftFromRead,
  withResyncApplied,
  draftFromVariant,
  draftText,
  emptyManualDraft,
  finalOptionsPayload,
  fullSpec,
  pickSpec,
  previewRead,
  withCatalogueValues,
  withObserved,
  type Draft,
  type Phase,
  type Section,
} from './configuratorDraft'
import {
  codedValueRetiredOf,
  refLabelOf,
  specRefOptionsOf,
  specRefRetiredOf,
  specRefWillBeSent,
} from './configuratorFieldRules'
import { withFeaturesCorrected, withOptionToggled, withOptionsSelected } from './configuratorOptions'
import type { ConfiguratorOverlayProps } from './configuratorOverlayProps'
import { useCodedFieldValues, useReferenceLabels } from './useConfiguratorReferenceData'
import { useOpenedCatalogueValues } from './useOpenedCatalogueValues'
import { LABEL_FIELD, resolveLanguage } from '../../../../shared/useReferenceValueOptions'
import { noAnswerText } from '../../../../shared/apiRefusal'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { isChassisNumber, normalisedVin, normalisedVinOrChassisNumber, vinRefusalKey } from '../../../../shared/vin'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { MileageField } from '../../../../shared/MileageField'
import { useMileageCheck } from '../../../../shared/useMileageCheck'
import { useLastKnownMileage } from '../../../../shared/useLastKnownMileage'
import { mileageKm } from '../../../../shared/mileage'
import { useDiscardQuestion } from '../../../../shared/useDiscardQuestion'
import {
  ALL_SPEC_FIELDS,
  CODED_FIELDS,
  SPEC_SECTIONS,
  specFieldLabelKey,
  type CodedFieldKey,
  type ConfiguratorMode,
  type SpecSheetField,
} from '../../configurationOptions'
import type {
  CatalogueOptionRead,
  CatalogueSpecificationRead,
  CatalogueVariantRead,
  ConfigurationRead,
  ConfigurationVehicleLinkRead,
  VehicleMdmRead,
  VehicleSpecBlockRead,
} from '../../../../api/types'
import { DateField } from '../../../../shared/DateField'

export type { ConfiguratorOverlayProps, HostOwnedVin } from './configuratorOverlayProps'

// KAN-245 — the spec block's reference fields (engine cycle, vehicle class,
// valuation classification, emission standard, consumption norm).
const SPEC_REF_FIELDS = ALL_SPEC_FIELDS.filter((f) => f.kind === 'ref')

const ALL_MODES: ConfiguratorMode[] = ['build', 'record']

/** The coded fields a manual configuration still needs (Anto, 2026-10-12); a provider one's are
 * the catalogue's and never missing. */
const missingCodedFieldsOf = (draft: Draft) =>
  draft.source === 'manual' ? CODED_FIELDS.filter((f) => draft.coded[f.key] == null) : []

/**
 * The two-phase configurator (ADR-059 overlay, ADR-068 entity). Phase 1
 * gates phase 2 (options can't be offered before a car is known); nothing
 * inside phase 2 is sequenced — **not a wizard**. One component, both
 * modes. No standalone route: a host renders this inside an
 * `OverlayProvider` layer (C-F wires the real hosts).
 */
export function ConfiguratorOverlay({
  allowedModes = ALL_MODES,
  allowManual = true,
  initialMode,
  existing = null,
  initialVin = '',
  knownVehicleId = null,
  onCommitted,
  hostOwnsVin,
  skipConfigurator,
  findPhase: FindPhase = ConfiguratorFindPhase,
  commitLabel,
  unsavedAtHost = false,
  hostEntries,
  hostStep,
  onClose,
}: ConfiguratorOverlayProps) {
  const { t, i18n } = useTranslation()
  const hint = useFieldHint()
  const [phase, setPhase] = useState<Phase>(existing ? 'configure' : 'find')
  const [mode, setMode] = useState<ConfiguratorMode>(
    existing?.mode ?? (initialMode && allowedModes.includes(initialMode) ? initialMode : allowedModes[0]),
  )
  const [section, setSection] = useState<Section>('specification')
  const pageRef = useRef<HTMLDivElement>(null)
  const [draft, setDraft] = useState<Draft | null>(existing ? draftFromRead(existing) : null)
  const [vinInput, setVinInput] = useState(initialVin)
  // The host's VIN prefills the first car only; Back starts the next one empty.
  const [identificationPrefill, setIdentificationPrefill] = useState(initialVin)
  const [configurationId, setConfigurationId] = useState<string | null>(existing?.id ?? null)
  const [resyncOpen, setResyncOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // The page is long and the refusal stands at its top: a save refused from further down brings it into view.
  const errorRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (error) errorRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
  }, [error])
  // KAN-1286 (Anto, 21.12.2026): leaving with something typed asks «Eingaben verwerfen?». Typed means:
  // in the first step, an identification the host did not prefill; while configuring, a draft that
  // differs from the one configuring began with, or last saved — and an identification typed in
  // the first step still counts once it found the car, until a save (review of KAN-1286).
  const [savedDraft, setSavedDraft] = useState<Draft | null>(() => (existing ? draftFromRead(existing) : null))
  const savedDraftText = useMemo(() => draftText(savedDraft), [savedDraft])
  const [identificationTyped, setIdentificationTyped] = useState(false)
  const findTyped = vinInput.trim() !== '' && vinInput.trim() !== identificationPrefill.trim()
  const draftRef = useRef(draft)
  draftRef.current = draft
  const findTypedRef = useRef(findTyped)
  findTypedRef.current = findTyped
  const enteredPhase = useRef(phase)
  useEffect(() => {
    if (enteredPhase.current === phase) return
    enteredPhase.current = phase
    if (phase === 'configure') {
      setSavedDraft(draftRef.current)
      setIdentificationTyped(findTypedRef.current)
    }
  }, [phase])
  // KAN-950 (Anto, 2026-12-03): a `record` configuration's mileage is typed into the shared
  // mileage field — a «-» or a decimal refused there, and below the mileage this configuration
  // was last saved with sent only once confirmed.
  const [savedMileage, setSavedMileage] = useState<number | null>(existing?.mileageKm ?? null)
  const setMileageText = useCallback((text: string) => setDraft((prev) => (prev ? { ...prev, mileageKm: text } : prev)), [])
  // The VIN the server holds for this configuration (KAN-338, see save()).
  const [savedVin, setSavedVin] = useState<string | null>(existing?.vin ?? null)
  // KAN-340: the vehicle-mdm record the saved configuration is linked to —
  // the server's answer, which follows the VIN (KAN-326). It is named as its
  // own detail header names it: the vehicle number (`vehicleLabel`, rule 2's
  // label) and its VIN, read from the record itself.
  const [linkedVehicle, setLinkedVehicle] = useState<{ id: string; label: string | null } | null>(
    existing?.vehicleId ? { id: existing.vehicleId, label: existing.vehicleLabel } : null,
  )
  // KAN-1090: the record the save will link is known before the save. A VIN the save sends
  // (a new configuration's, or one typed over the stored one) links the record the server's own
  // rule names for it — asked here (`GET /configurations/vehicle-link`, which names no plate). A VIN the save leaves as stored, or
  // hands to its host (KAN-557: a correction of the same car), keeps the link the server gave.
  const hostKeepsVin = hostOwnsVin != null && configurationId !== null
  const typedVin = draft ? normalisedVin(draft.vin) : null
  const vinUnchanged = draft === null || draft.vin === (savedVin ?? '') || (typedVin !== null && typedVin === savedVin)
  const linkFollowsTypedVin = !hostKeepsVin && !vinUnchanged
  const typedVinRecord = useQuery({
    queryKey: ['configuration-vehicle-link', typedVin],
    queryFn: () => api.get<ConfigurationVehicleLinkRead>(`/configurations/vehicle-link?vin=${encodeURIComponent(typedVin!)}`),
    // Only where a mileage is checked, and only when the host does not name the record itself.
    enabled: mode === 'record' && knownVehicleId == null && linkFollowsTypedVin && typedVin !== null,
    retry: false, // a 404 is «no record carries it», not a failure
  })
  const recordToSave = linkFollowsTypedVin ? (typedVin !== null ? (typedVinRecord.data?.vehicleId ?? null) : null) : (linkedVehicle?.id ?? null)
  // A host that names the car's record (KAN-950) wins: the configuration is about that car.
  const lastKnownMileage = useLastKnownMileage(knownVehicleId ?? recordToSave, savedMileage)
  const mileageCheck = useMileageCheck(draft?.mileageKm ?? '', setMileageText, lastKnownMileage)
  // KAN-557: the VIN field's own refusal when the host owns the VIN.
  const [vinError, setVinError] = useState<string | null>(null)
  // KAN-266: the first save's POST carries one key per submission, so a
  // retry after a failure (a response lost on the way back) gets the
  // configuration it created instead of a second one. A draft changed after
  // that failure is another request and gets a new key. The overlay mounts
  // afresh on every opening.
  const createKey = useIdempotencyKey()

  const refLabels = useReferenceLabels()
  const codedValues = useCodedFieldValues()

  const startFromVariant = (variant: CatalogueVariantRead) => {
    const d = draftFromVariant(variant)
    // An input that matched nothing is kept as the VIN when it is one — by
    // the API's own rule (KAN-338), so a save never sends a VIN it refuses.
    const typed = normalisedVin(vinInput)
    if (typed) d.vin = typed
    setDraft(d)
    setPhase('configure')
  }

  const startManual = () => {
    const d = emptyManualDraft()
    // As above: kept only when the API would accept it (KAN-338).
    const typed = normalisedVin(vinInput)
    if (typed) d.vin = typed
    setDraft(d)
    setPhase('configure')
  }

  // KAN-261 — Back from phase 2 starts a genuinely new configuration. Once
  // the first save has happened, `configurationId` would otherwise turn the
  // next car's save into a PATCH of the configuration already saved (one
  // record describing two cars, FR-C-11). The saved one stays as it is;
  // only this overlay session lets go of it. Back is disabled while a save
  // is in flight: its result would otherwise put the old id back. The typed
  // identification input goes too — the panel remounts empty, and a stale
  // VIN must not ride into the next car's draft.
  const backToFind = () => {
    setConfigurationId(null)
    setVinInput('')
    setIdentificationPrefill('')
    setCurrentVersion(0)
    setDraft(null)
    setResyncOpen(false)
    setSection('specification')
    setError(null)
    hostEntries?.discard()
    setPhase('find')
  }

  const startFromIdentification = (start: IdentifiedStart) => {
    setDraft(withObserved(draftFromVariant(start.variant), start))
    setPhase('configure')
  }

  // KAN-335 — stable setters: the memoised spec groups and coded selects
  // below re-render only when their own values change.
  const setSpecField = useCallback((key: keyof VehicleSpecBlockRead, value: number | string | null) => {
    setDraft((prev) => {
      if (!prev) return prev
      const overridden = new Set(prev.overridden)
      if (prev.source === 'provider') overridden.add(key as string)
      return { ...prev, spec: { ...prev.spec, [key]: value === '' ? null : value }, overridden }
    })
  }, [])

  // `allowDeselect={false}`: a pick never comes back null.
  const setCodedField = useCallback((key: CodedFieldKey, value: string) => {
    setDraft((prev) => (prev ? { ...prev, coded: { ...prev.coded, [key]: value } } : prev))
  }, [])

  // KAN-43 (C-E) — the catalogue's own options/colours/tyres/images for
  // this variant. Never fetched for a manual configuration (no variant to
  // ask about) — see OptionsTab's own "no catalogue data" state.
  const specQuery = useQuery({
    queryKey: ['catalogue-variant-specification', draft?.catalogueVariantId],
    queryFn: () => api.get<CatalogueSpecificationRead>(`/catalogue/variants/${draft!.catalogueVariantId}/specification`),
    enabled: draft?.catalogueVariantId != null,
    // KAN-211 (ADR-123): opening the car is what loads its details at the
    // provider, so this read is asked once per open — no refetch on window
    // focus (that would re-ask an «unavailable» detail on every tab switch,
    // a billed request) and no retry (a failure is a state, not an error).
    refetchOnWindowFocus: false,
    retry: false,
  })

  // KAN-1316: the car's full data, stored by the opening above, in the draft and in what it is compared
  // with — values that arrived are not «typed». A saved configuration keeps its own (FR-C-16).
  const catalogueLoading = useOpenedCatalogueValues(
    phase === 'configure' && configurationId === null ? (draft?.catalogueVariantId ?? null) : null,
    specQuery.isFetching ? 0 : Math.max(specQuery.dataUpdatedAt, specQuery.errorUpdatedAt),
    (variant) => {
      const fill = (prev: Draft | null) => (prev ? withCatalogueValues(prev, variant) : prev)
      setDraft(fill)
      setSavedDraft(fill)
    },
  )

  // What a tick, a package or a feature correction makes of the draft: `configuratorOptions.ts`.
  const changeOptions = (change: (prev: Draft) => Draft) => setDraft((prev) => (prev ? change(prev) : prev))
  const handleOptionToggle = (option: CatalogueOptionRead) => changeOptions((prev) => withOptionToggled(prev, option))
  const handleAddPackageContents = (options: CatalogueOptionRead[]) =>
    changeOptions((prev) => withOptionsSelected(prev, options))
  const handleUpdateFeatures = (variantOptionId: string, features: string[]) =>
    changeOptions((prev) => withFeaturesCorrected(prev, variantOptionId, features, specQuery.data?.options ?? []))

  // The rules behind these labels and flags are the pure functions in
  // `configuratorFieldRules.ts` (KAN-335), shared by the memoised fields and save().
  const optionGroupLabel = (code: string) => refLabelOf(refLabels.data, 'option_group', code)
  // KAN-980: the Options tab's groups follow the list's order («Pakete» first).
  const optionGroupOrder = (refLabels.data?.option_group ?? []).map((r) => r.valueCode)
  const equipmentFeatureLabel = (code: string) => refLabelOf(refLabels.data, 'equipment_feature', code)
  // A picker offers active values only — the full list is for labelling
  // what is already stored.
  const equipmentFeatureOptions = (refLabels.data?.equipment_feature ?? [])
    .filter((r) => r.active)
    .map((r) => ({ value: r.valueCode, label: r.label }))
  // KAN-211 — the colour types the advisor names by hand (`ColourWheelsTab`).
  // A retired stored value stays visible, disabled, labelled (KAN-96's pattern).
  const colourTypeOptionsOf = (listCode: string, current: string) => ({
    options: specRefOptionsOf(refLabels.data, listCode, current || null),
    isError: refLabels.data !== undefined && refLabels.data[listCode] === null,
  })
  const exteriorColourTypeOptions = colourTypeOptionsOf('colour_type', draft?.exteriorColourType ?? '')
  const interiorColourTypeOptions = colourTypeOptionsOf('interior_colour_type', draft?.interiorColourType ?? '')
  const codedLabelField = LABEL_FIELD[resolveLanguage(i18n.language)]

  // The values a save would send that their list has retired (Anto, 2026-10-07: every save uses
  // current list values), each with where it is edited — the process bar names them too (KAN-1208).
  const retiredFieldsOf = (d: Draft): { label: string; section: Section; selector: string | null }[] => [
    ...(d.source === 'manual'
      ? CODED_FIELDS.filter((f) => codedValueRetiredOf(codedValues.data, f.listCode, d.coded[f.key])).map((f) => ({
          label: t(f.labelKey),
          section: 'specification' as Section,
          selector: `[data-coded-field="${f.key}"]`,
        }))
      : []),
    ...SPEC_REF_FIELDS.filter(
      (f) =>
        specRefWillBeSent(d.source, d.overridden, f.key as string) &&
        specRefRetiredOf(refLabels.data, f.listCode!, (d.spec[f.key] as string) ?? null),
    ).map((f) => ({
      label: t(specFieldLabelKey(f.key as string)),
      section: 'specification' as Section,
      selector: `[data-spec-field="${f.key as string}"]`,
    })),
    // KAN-211: the colour types are always sent and refused when retired, like the rest.
    ...(specRefRetiredOf(refLabels.data, 'colour_type', d.exteriorColourType || null)
      ? [{ label: t('configurator.colour.exteriorType'), section: 'colour' as Section, selector: null }]
      : []),
    ...(specRefRetiredOf(refLabels.data, 'interior_colour_type', d.interiorColourType || null)
      ? [{ label: t('configurator.colour.interiorType'), section: 'colour' as Section, selector: null }]
      : []),
  ]

  // KAN-557: on a saved configuration whose host owns the VIN, an emptied VIN or a changed one
  // that is no VIN (or, for a pre-1981 car, no chassis number) is refused before anything is sent:
  // the refusal the VIN field shows, else null. The process bar counts it too (KAN-1208).
  const hostVinRefusalOf = (d: Draft): string | null => {
    const vinOwner = hostOwnsVin && configurationId !== null ? hostOwnsVin : null
    if (!vinOwner || vinOwner.readOnlyReason) return null
    if (d.vin.trim() === '' && savedVin) return vinOwner.clearRefused
    const normaliseForHost = isChassisNumber(savedVin) ? normalisedVinOrChassisNumber : normalisedVin
    const unchanged = d.vin === (savedVin ?? '') || normaliseForHost(d.vin) === (savedVin ?? null)
    if (!unchanged && d.vin.trim() !== '' && normaliseForHost(d.vin) === null) {
      return t(isChassisNumber(savedVin) ? 'stockDetail.vinCorrection.invalidChassisNumber' : 'common.invalidVin')
    }
    return null
  }

  const save = async () => {
    if (!draft || focusRefusedEntry(pageRef.current)) return // an unreadable date (KAN-1045)
    if (mode === 'record' && !mileageCheck.guard()) {
      setSection('specification') // where the field says why
      return
    }
    // Anto, 2026-10-12 — a manual configuration needs all five coded fields; the API refuses a
    // create without them (422 `coded_fields_required`), so nothing is sent until they are picked.
    // The process bar names them and does not call save() before (KAN-1208).
    if (missingCodedFieldsOf(draft).length > 0) return
    const retired = retiredFieldsOf(draft).map((f) => f.label)
    if (retired.length > 0) {
      setError(t('configurator.spec.retiredSaveError', { fields: retired.join(', ') }))
      return
    }
    // KAN-557: on a saved configuration whose host owns the VIN, the VIN
    // never rides in the PATCH. A changed one goes to the host after the
    // saves below; an emptied or invalid one is refused here, nothing sent.
    const vinOwner = hostOwnsVin && configurationId !== null ? hostOwnsVin : null
    let vinForHost: string | null = null
    if (vinOwner && !vinOwner.readOnlyReason) {
      // KAN-535: a pre-1981 car bought under its chassis number takes a
      // corrected chassis number (or its real VIN) through the host too.
      const refusal = hostVinRefusalOf(draft)
      if (refusal !== null) {
        setVinError(refusal)
        setSection('specification') // where the field is
        return
      }
      const normaliseForHost = isChassisNumber(savedVin) ? normalisedVinOrChassisNumber : normalisedVin
      const unchanged = draft.vin === (savedVin ?? '') || normaliseForHost(draft.vin) === (savedVin ?? null)
      if (!unchanged && draft.vin.trim() !== '') vinForHost = normaliseForHost(draft.vin)
    }
    setVinError(null)
    setSaving(true)
    setError(null)
    try {
      // KAN-247 — a cleared field goes out as null, which the API reads as
      // "clear it"; a field left out is left alone.
      const specPayload = draft.source === 'provider'
        ? pickSpec(draft.spec, draft.overridden)
        : fullSpec(draft.spec)

      // KAN-338: the API refuses a malformed VIN (422). A configuration saved
      // before that rule may hold one — so an unchanged, malformed stored VIN
      // is left out of the PATCH (left as stored) instead of blocking every
      // save that does not touch it; the VIN field (KAN-340) corrects or
      // clears it. An empty VIN still goes out as null, which clears it and
      // the vehicle link (KAN-247, KAN-326).
      const keepStoredVin =
        configurationId !== null && draft.vin !== '' && draft.vin === savedVin && normalisedVin(draft.vin) === null
      const body: Record<string, unknown> = {
        mode,
        ...(keepStoredVin || vinOwner ? {} : { vin: draft.vin || null }),
        firstRegistrationDate: draft.firstRegistrationDate || null,
        mileageKm: mileageKm(draft.mileageKm),
        exteriorColour: draft.exteriorColour || null,
        interiorColour: draft.interiorColour || null,
        exteriorColourType: draft.exteriorColourType || null,
        interiorColourType: draft.interiorColourType || null,
        // KAN-43 (C-E) / FR-C-07, FR-C-08 — a surcharge only means anything
        // in build mode (a new-vehicle price build-up); record mode never
        // shows the inputs (see the 'colour' section below), so nothing
        // here forces record-mode drafts to carry a stray non-null value.
        exteriorColourSurcharge: draft.exteriorColourSurcharge || null,
        interiorColourSurcharge: draft.interiorColourSurcharge || null,
        wheels: draft.wheels || null,
        wheelsSurcharge: draft.wheelsSurcharge || null,
        notes: draft.notes || null,
        licencePlate: draft.licencePlate || null,
        stammnummer: draft.stammnummer || null,
        typeApprovalNumber: draft.typeApprovalNumber || null,
        // KAN-96 — only a manual configuration sends its coded fields; a
        // provider one's come from the catalogue and are not the advisor's.
        ...(draft.source === 'manual' ? draft.coded : {}),
      }

      let config: ConfigurationRead
      const isFirstSave = configurationId === null
      if (isFirstSave) {
        const createBody = {
          ...body,
          source: draft.source,
          matchMethod: draft.matchMethod ?? (draft.source === 'provider' ? 'catalogue_browse' : 'manual'),
          catalogueVariantId: draft.catalogueVariantId,
          confirmedBestMatchCode: draft.confirmedBestMatchCode,
          brandDisplayName: draft.brandDisplayName || null,
          modelGroupName: draft.modelGroupName || null,
          variantName: draft.variantName || null,
          spec: specPayload,
        }
        config = await api.post<ConfigurationRead>('/configurations', createBody, createKey.headers(createBody))
        createKey.renew()
        setConfigurationId(config.id)
      } else {
        config = await api.patch<ConfigurationRead>(
          `/configurations/${configurationId}`,
          {
            ...body,
            // The make / model / variant names are the advisor's only on a
            // manual configuration (the only one that shows them) — and,
            // like every other field, cleared when emptied (KAN-247).
            ...(draft.source === 'manual'
              ? {
                  brandDisplayName: draft.brandDisplayName || null,
                  modelGroupName: draft.modelGroupName || null,
                  variantName: draft.variantName || null,
                }
              : {}),
            spec: specPayload,
          },
          { 'If-Match': String(currentVersion) },
        )
      }
      // Recorded immediately — the options PATCH below is a second, separate
      // call, and if it fails after this one already succeeded, the local
      // version must still match what the server actually holds. Leaving
      // this until after both calls would strand `currentVersion` behind
      // the server on a partial failure, and the very next save would send
      // a stale If-Match and 409 forever.
      setCurrentVersion(config.version)
      setSavedVin(config.vin)
      setSavedMileage(config.mileageKm ?? null)
      mileageCheck.reset()
      setLinkedVehicle(config.vehicleId ? { id: config.vehicleId, label: config.vehicleLabel } : null)

      // Options ride a separate PATCH (C-C's own endpoint, unchanged by
      // this ticket) — skipped on a brand-new configuration that never had
      // an option touched (nothing to say yet), and skipped whenever the
      // catalogue specification itself hasn't actually loaded (a manual
      // configuration correctly has no spec at all; a provider one with a
      // spec that's merely still loading, or failed to load, must NOT
      // resend an authoritative empty list — that would silently wipe out
      // every included/standard option the fetch just hasn't told us about
      // yet). Every later save with a loaded spec resends the full current
      // set, even empty, so removing every option and saving again
      // actually clears them server-side.
      const canSyncOptions = draft.catalogueVariantId == null || specQuery.data != null
      const optionsPayload = finalOptionsPayload(draft, specQuery.data)
      if (canSyncOptions && (!isFirstSave || optionsPayload.length > 0)) {
        try {
          config = await api.patch<ConfigurationRead>(
            `/configurations/${config.id}/options`,
            { options: optionsPayload },
            { 'If-Match': String(config.version) },
          )
          setCurrentVersion(config.version)
        } catch (err) {
          setError(noAnswerText(t, err) ?? t('configurator.saveOptionsError'))
          return
        }
      }

      // What was sent, with the VIN the host's correction wrote, is what is now saved.
      let sentDraft: Draft = draft
      if (vinForHost !== null && vinOwner) {
        // The host's correction rewrites the configuration too (its VIN and
        // version): read it back before committing, so a later save sends
        // the version the server holds.
        await vinOwner.correctVin(vinForHost)
        config = await api.get<ConfigurationRead>(`/configurations/${config.id}`)
        setCurrentVersion(config.version)
        setSavedVin(config.vin)
        setLinkedVehicle(config.vehicleId ? { id: config.vehicleId, label: config.vehicleLabel } : null)
        setDraft((current) => (current ? { ...current, vin: config.vin ?? '' } : current))
        sentDraft = { ...draft, vin: config.vin ?? '' }
      }

      // What is saved is no longer «typed»: leaving now asks nothing.
      setSavedDraft(sentDraft)
      setIdentificationTyped(false)
      await onCommitted(config)
    } catch (err) {
      // KAN-351 — a VIN the API refuses is said in the overlay's error, in
      // the user's language.
      const vinRefusal = vinRefusalKey(err)
      if (vinRefusal) setError(t(vinRefusal))
      else setError(err instanceof HostCommitError ? err.message : saveRefusalText(t, err))
    } finally {
      setSaving(false)
    }
  }

  const [currentVersion, setCurrentVersion] = useState(existing?.version ?? 0)
  const linkedVehicleQuery = useQuery({
    queryKey: ['vehicle-mdm', linkedVehicle?.id],
    queryFn: () => api.get<VehicleMdmRead>(`/vehicle-mdm/${linkedVehicle?.id}`),
    enabled: linkedVehicle != null,
    retry: false,
  })

  const readModel: ConfigurationRead | null = useMemo(() => {
    if (!draft) return null
    return previewRead(draft, mode, specQuery.data)
  }, [draft, mode, specQuery.data])

  const typed =
    phase === 'find' || draft === null ? findTyped : identificationTyped || draftText(draft) !== savedDraftText
  // A host that still holds something unsaved (KAN-1263), or what was typed in its own step (KAN-1296),
  // is asked about on every way out, too (KAN-1644): leaving would throw the host's entries away as well.
  const discard = useDiscardQuestion(typed || Boolean(hostEntries?.typed) || unsavedAtHost, onClose, pageRef)
  const leave = () => discard.leave(onClose)
  // KAN-1296 (Anto, 24.12.2026): Back empties the draft too, so it asks the same question — about
  // typed values only, a date still in its field included (KAN-1045): it is no way out, so a saved
  // configuration (`unsavedAtHost`) is no reason to ask.
  const goBack = () =>
    typed || hostEntries?.typed || hasOpenEntry(pageRef.current) ? discard.leave(backToFind) : backToFind()
  // A host with a step of its own (KAN-1263): the configurator hides under the step instead of
  // unmounting, and the question is drawn beside both — outside what is hidden.
  const step = hostStep?.(discard.leave) ?? null
  const inlineQuestion = hostStep === undefined ? discard.question : null
  const framed = (content: ReactNode) =>
    hostStep === undefined ? (
      content
    ) : (
      <>
        <div style={{ display: step === null ? 'contents' : 'none' }}>{content}</div>
        {step}
        {discard.question}
      </>
    )

  // -- Phase 1 -----------------------------------------------------------
  if (phase === 'find' || draft === null) {
    return framed(
      <>
        <FindPhase
          allowedModes={allowedModes}
          mode={mode}
          setMode={setMode}
          error={error}
          startFromIdentification={startFromIdentification}
          onReuse={(configuration) => {
            setError(null)
            Promise.resolve(onCommitted(configuration)).catch((err: unknown) =>
              setError(err instanceof HostCommitError ? err.message : (noAnswerText(t, err) ?? t('configurator.saveError'))),
            )
          }}
          setVinInput={setVinInput}
          identificationPrefill={identificationPrefill}
          startManual={allowManual ? startManual : undefined}
          startFromVariant={startFromVariant}
          onClose={leave}
          leaveTo={discard.leave}
          skipConfigurator={skipConfigurator}
        />
        {inlineQuestion}
      </>,
    )
  }

  // -- Phase 2 -----------------------------------------------------------
  const hostVin = hostOwnsVin && configurationId !== null ? hostOwnsVin : null

  // KAN-923 — every field of the form in its section of the one registry
  // (`SPEC_SECTIONS`); a field this configuration does not offer (a provider
  // configuration's names, a `build` car's mileage) has no cell.
  const sheetCell = (field: SpecSheetField): ReactNode => {
    if (field.source === 'spec') {
      const key = field.def.key as string
      return (
        <SpecFieldInput
          key={key} field={field.def}
          value={draft.spec[field.def.key]}
          unmappedCodes={draft.unmappedCodes}
          marked={draft.overridden.has(key)}
          source={draft.source}
          refLabels={refLabels.data}
          onSpecChange={setSpecField}
        />
      )
    }
    if (field.source === 'coded') {
      const def = CODED_FIELDS.find((f) => f.key === field.key)!
      return draft.source === 'manual' ? (
        <CodedSelect
          key={def.key}
          field={def}
          value={draft.coded[def.key]}
          codedValues={codedValues.data}
          labelField={codedLabelField}
          onPick={setCodedField}
        />
      ) : (
        <ProviderCodedField key={def.key} field={def} code={draft.coded[def.key]} unmappedCodes={draft.unmappedCodes} />
      )
    }
    switch (field.key) {
      case 'brandDisplayName':
      case 'modelGroupName':
      case 'variantName': {
        if (draft.source !== 'manual') return null
        const labelKey = {
          brandDisplayName: 'catalogueBrowse.columns.brand',
          modelGroupName: 'catalogueBrowse.columns.modelGroup',
          variantName: 'catalogueBrowse.columns.variant',
        }[field.key]
        const nameKey = field.key
        return (
          <TextInput
            key={nameKey}
            label={t(labelKey)}
            value={draft[nameKey] ?? ''}
            onChange={(e) => setDraft({ ...draft, [nameKey]: e.currentTarget.value })}
          />
        )
      }
      case 'vin':
        // KAN-340 (FR-C-11, FR-C-16): the VIN is the advisor's to correct or
        // clear. A cleared VIN goes out as null (KAN-247) and, on a saved
        // configuration, drops the vehicle link with it (KAN-326).
        return [
          <TextInput
            key="vin"
            // KAN-1208: the process bar's early press focuses it while the host refuses the VIN.
            data-configurator-vin=""
            {...hint(
              t('configurator.vehicleLink.vin'),
              hostVin ? (hostVin.readOnlyReason ?? hostVin.hint) : t('configurator.vehicleLink.vinHint'),
            )}
            value={draft.vin}
            readOnly={Boolean(hostVin?.readOnlyReason)}
            error={vinError}
            onChange={(e) => {
              setDraft({ ...draft, vin: e.currentTarget.value })
              if (vinError) setVinError(null)
            }}
            rightSection={
              // A VIN the host owns is never cleared here (KAN-557).
              draft.vin !== '' && !hostVin ? (
                <CloseButton
                  size="sm"
                  aria-label={t('configurator.vehicleLink.clearVin')}
                  onClick={() => setDraft({ ...draft, vin: '' })}
                />
              ) : null
            }
          />,
          configurationId !== null ? (
            <Stack key="linked-vehicle" gap={2} data-testid="configurator-linked-vehicle">
              <Text size="sm" fw={500}>
                {t('configurator.vehicleLink.linkedVehicle')}
              </Text>
              {linkedVehicle ? (
                <>
                  {/* UI/UX Specification, Typography: mono is mandatory for identifiers. */}
                  {linkedVehicleQuery.data?.vehicleNumber ?? linkedVehicle.label ? (
                    <Text size="sm" ff="monospace">
                      {linkedVehicleQuery.data?.vehicleNumber ?? linkedVehicle.label}
                    </Text>
                  ) : (
                    <Text size="sm" c="dimmed">
                      {t('configurator.vehicleLink.unknownVehicle')}
                    </Text>
                  )}
                  {linkedVehicleQuery.data?.vin && (
                    <Text size="xs" c="dimmed" ff="monospace">
                      {linkedVehicleQuery.data.vin}
                    </Text>
                  )}
                </>
              ) : (
                <Text size="sm" c="dimmed">
                  {t('configurator.vehicleLink.noVehicle')}
                </Text>
              )}
            </Stack>
          ) : null,
        ]
      case 'firstRegistrationDate':
        return mode === 'record' ? (
          <DateField
            key="firstRegistrationDate"
            label={t('configurator.summary.firstRegistration')}
            value={draft.firstRegistrationDate}
            onChange={(day) => setDraft({ ...draft, firstRegistrationDate: day })}
          />
        ) : null
      case 'mileageKm':
        return mode === 'record' ? (
          // KAN-1208: the process bar's early press goes here while the mileage is held.
          <div key="mileageKm" data-configurator-part="mileage">
            <MileageField label={t('configurator.summary.mileage')} {...mileageCheck.field} />
          </div>
        ) : null
    }
  }
  const specSheetSections: SpecSheetContent[] = SPEC_SECTIONS.map((section) => {
    const cells = section.fields.flatMap((field) => {
      const cell = sheetCell(field)
      return (Array.isArray(cell) ? cell : [cell]).filter((c) => c != null)
    })
    // A provider configuration's coded values are the catalogue's (Anto,
    // 2026-10-12): said once, at the head of the section that shows them.
    if (section.id === 'vehicleType' && draft.source === 'provider') {
      cells.unshift(
        <FullRowCell key="coded-locked">
          <Text size="xs" c="dimmed">
            {t('configurator.spec.codedLocked')}
          </Text>
        </FullRowCell>,
      )
    }
    return { id: section.id, cells }
  })

  // ADR-378 (2), KAN-1208: the save is pale until it would go through, never disabled: a mileage
  // the field refuses or that is lower and not confirmed, the coded fields a manual configuration
  // still needs, a retired list value, a VIN the host refuses — in the order save() checks them.
  // The bar says which in words (grey, then red after an early press: «Noch offen: …» / «Es fehlt
  // noch: …», and a retired value in the words save() always used) and takes the user to the first.
  type Blocker = { label: string; section: Section; selector: string | null; mileage?: true; vinRefusal?: string }
  const hostVinRefusal = hostVinRefusalOf(draft)
  const retiredBlockers: Blocker[] = retiredFieldsOf(draft)
  const openBlockers: Blocker[] = [
    ...(mode === 'record' && mileageCheck.blocked
      ? [{ label: t('configurator.summary.mileage'), section: 'specification' as Section, selector: '[data-configurator-part="mileage"] input', mileage: true as const }]
      : []),
    ...missingCodedFieldsOf(draft).map((f) => ({
      label: t(f.labelKey),
      section: 'specification' as Section,
      selector: `[data-coded-field="${f.key}"]`,
    })),
    ...(hostVinRefusal !== null
      ? [{ label: t('configurator.vehicleLink.vin'), section: 'specification' as Section, selector: '[data-configurator-vin]', vinRefusal: hostVinRefusal }]
      : []),
  ]
  // The first to go to, in save()'s order: mileage, coded fields, retired values, the VIN.
  const vinBlocker = openBlockers.find((b) => b.vinRefusal !== undefined)
  const blockers: Blocker[] = [...openBlockers.filter((b) => b !== vinBlocker), ...retiredBlockers, ...(vinBlocker ? [vinBlocker] : [])]
  const openWords = openBlockers.map((b) => b.label).join(', ')
  const retiredWords = retiredBlockers.length
    ? t('configurator.spec.retiredSaveError', { fields: retiredBlockers.map((b) => b.label).join(', ') })
    : ''
  const barWords = (openKey: 'stillOpen' | 'missing') =>
    [openWords ? t(`configurator.processBar.${openKey}`, { fields: openWords }) : '', retiredWords].filter(Boolean).join(' ')
  const goToFirstBlocker = () => {
    const first = blockers[0]
    if (!first) return
    setSection(first.section)
    // The mileage field says why itself once its check was asked for.
    if (first.mileage) mileageCheck.guard()
    if (first.vinRefusal !== undefined) setVinError(first.vinRefusal)
    const selector = first.selector
    if (!selector) return
    // The part may only now be mounted: look for the field once it is.
    requestAnimationFrame(() => {
      const field = document.querySelector<HTMLElement>(selector)
      field?.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
      field?.focus({ preventScroll: true })
    })
  }

  return framed(
    // ADR-378: the page is a column filling the window, so the process bar sits at its bottom.
    <Stack ref={pageRef} gap="md" p="xl" style={{ minHeight: '100%', flex: '1 1 auto' }}>
      <Group justify="space-between">
        <Title order={3}>
          {/* KAN-917: the configuration's own label — brand, model, variant — as the saved car is named;
              KAN-975: through vehicleLabel, so a variant name that repeats the model says it once. */}
          {vehicleLabel([draft.brandDisplayName, draft.modelGroupName, draft.variantName]) ||
            t('configurator.configure.title')}
        </Title>
        <Group gap="xs">
          {catalogueLoading && (
            <Group gap={6} role="status">
              <Loader size="xs" />
              <Text size="sm" c="dimmed">
                {t('configurator.spec.loadingCatalogue')}
              </Text>
            </Group>
          )}
          {configurationId && draft.catalogueVariantId && (
            <Button variant="default" size="xs" onClick={() => setResyncOpen(true)}>
              {t('configurator.resync.open')}
            </Button>
          )}
          {!existing && (
            <Button variant="subtle" size="xs" onClick={goBack} disabled={saving}>
              {t('configurator.configure.back')}
            </Button>
          )}
        </Group>
      </Group>

      {configurationId && resyncOpen && (
        <ConfigurationResyncPanel
          configurationId={configurationId}
          version={currentVersion}
          onClose={() => setResyncOpen(false)}
          onApplied={(config, ticked) => {
            // KAN-1703: only the ticked fields and the version come from the answer; what the
            // advisor typed and has not saved stays in the form, and still counts as unsaved.
            setDraft((current) => (current ? withResyncApplied(current, savedDraft, config, ticked) : draftFromRead(config)))
            setSavedDraft(draftFromRead(config))
            setCurrentVersion(config.version)
            setResyncOpen(false)
          }}
        />
      )}

      {/* KAN-1030 (Anto, option B): one notice for the page at a Betrieb with no
          auto-i-dat connection; every detail's own line goes quiet under it. */}
      {specQuery.data?.hasProviderConnection === false && <ProviderConnectionBanner />}

      <DetailTabs
        tabs={[
          { id: 'specification', label: t('configurator.sections.specification') },
          { id: 'options', label: t('configurator.sections.options') },
          { id: 'colour', label: t('configurator.sections.colour') },
          { id: 'images', label: t('configurator.sections.images') },
          { id: 'summary', label: t('configurator.sections.summary') },
        ]}
        activeTab={section}
        onTabChange={(id) => focusRefusedEntry(pageRef.current) || setSection(id as Section)}
      />

      {error && (
        <Alert ref={errorRef} color="red">
          {error}
        </Alert>
      )}

      {section === 'specification' && (
        <Stack gap="lg">
          {draft.source === 'manual' && (
            <Alert color="gray" icon={<Info size={16} />}>
              {t('configurator.find.unverifiedNote')}
            </Alert>
          )}
          {/* KAN-923 (Anto, 2026-12-08, option 1): the spec sheet in its six named,
              foldable sections — the same component the stock page reads it in. */}
          <SpecSheet sections={specSheetSections} testId="configurator-spec-sheet" />
        </Stack>
      )}

      {section === 'options' && (
        <OptionsTab
          spec={specQuery.data}
          isLoading={specQuery.isLoading}
          isError={specQuery.isError}
          isManual={draft.catalogueVariantId == null}
          mode={mode}
          selected={draft.selectedOptions}
          onToggle={handleOptionToggle}
          onAddPackageContents={handleAddPackageContents}
          onUpdateFeatures={handleUpdateFeatures}
          optionGroupLabel={optionGroupLabel}
          optionGroupOrder={optionGroupOrder}
          equipmentFeatureLabel={equipmentFeatureLabel}
          equipmentFeatureOptions={equipmentFeatureOptions}
        />
      )}

      {section === 'colour' && (
        <ColourWheelsTab
          spec={specQuery.data}
          mode={mode}
          exteriorColour={draft.exteriorColour}
          interiorColour={draft.interiorColour}
          exteriorColourType={draft.exteriorColourType}
          interiorColourType={draft.interiorColourType}
          exteriorColourTypeOptions={exteriorColourTypeOptions}
          interiorColourTypeOptions={interiorColourTypeOptions}
          exteriorColourSurcharge={draft.exteriorColourSurcharge}
          interiorColourSurcharge={draft.interiorColourSurcharge}
          wheels={draft.wheels}
          wheelsSurcharge={draft.wheelsSurcharge}
          onChange={(patch) => setDraft({ ...draft, ...patch })}
        />
      )}

      {section === 'images' && (
        <ImagesTab spec={specQuery.data} isLoading={specQuery.isLoading} isManual={draft.catalogueVariantId == null} />
      )}

      {section === 'summary' && readModel && (
        <Stack gap="md">
          <Textarea
            label={t('configurator.summary.notesLabel')}
            value={draft.notes}
            onChange={(e) => setDraft({ ...draft, notes: e.currentTarget.value })}
            autosize
            minRows={2}
          />
          {/* KAN-211 / KAN-212: the Energieetikette's load state, where the label is
           * read — nothing for a plain loaded label, the reason when the gearboxes
           * disagree on the class (`energy_label_ambiguous`). */}
          {specQuery.data && (
            <DetailStateNotice
              detail="energyLabel"
              state={specQuery.data.details.energyLabel}
              hasProviderConnection={specQuery.data.hasProviderConnection}
            />
          )}
          <ConfigurationSummaryCard configuration={readModel} />
        </Stack>
      )}

      {inlineQuestion}
      <StickyActionFooter
        // ADR-378 (1): the way out. Nothing is kept until the save, so it is «Abbrechen», which
        // asks before it discards what was typed, as the overlay's own close does (KAN-1286).
        exitAction={
          <Button variant="subtle" onClick={leave} disabled={saving}>
            {t('common.cancel')}
          </Button>
        }
        mainAction={{
          label: commitLabel ?? (configurationId ? t('configurator.save') : t('configurator.saveNew')),
          notReady: blockers.length > 0 ? { words: barWords('stillOpen'), pressedWords: barWords('missing') } : null,
          onClick: () => void save(),
          onNotReady: goToFirstBlocker,
          loading: saving,
        }}
      />
    </Stack>,
  )
}
