import { Anchor, Card, Group, Stack, Text } from '@mantine/core'
import { AlertTriangle, PencilRuler } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatCurrencyChf, formatDateOnly, formatNumber } from '../../../../shared/format'
import { Badge as KitBadge, EmptyFieldLabel, FieldGrid, FoldableSection, SpecGrid, SpecValue, usePresentMode } from '@nexotec/ui-kit'
import type { ConfigurationRead } from '../../../../api/types'
import {
  CODED_FIELDS,
  CODED_REF_LIST_CODES,
  SPEC_REF_LIST_CODES,
  SPEC_SECTIONS,
  formatYearMonth,
  specFieldLabelKey,
  type SpecFieldDef,
  type SpecSectionId,
} from '../../configurationOptions'
import { SpecSheet } from './SpecSheet'
import { useReferenceLabelLookup } from '../../hooks/useReferenceLabelLookup'
import { UnmappedCodeValue } from '../UnmappedCodeValue'
import { providerText } from '../../../../shared/providerText'
import { axleLabel, rimLabel } from './wheelLabels'
import { vehicleLabelParts, withoutLeadingWords } from '../../vehicleLabels'

/** KAN-211 — the lists behind `exteriorColourType` / `interiorColourType`. */
const COLOUR_TYPE_LIST_CODES = ['colour_type', 'interior_colour_type']

export interface ConfigurationSummaryCardProps {
  configuration: ConfigurationRead
  /** The host decides what "open the configurator" does (re-open the
   * overlay, navigate, …). Omit to hide the affordance. */
  onOpenConfigurator?: () => void
  /** KAN-510 — the affordance's name where the host says what it does (the
   * stock detail's «Konfiguration bearbeiten»); «Konfigurator öffnen»
   * otherwise. */
  openConfiguratorLabel?: string
  /** KAN-459 — show the read-only technical data block (PRD-Stock FR-I-07
   * block 2): since KAN-923 the spec sheet, whose grid fits as many columns
   * as its width allows (each field at least ~200 px) — so the count no
   * longer matters, only that the block is shown. Omit for the compact
   * summary (configurator overlay, valuation dialog). */
  technicalDataColumns?: 1 | 2 | 3 | 4
  /** KAN-949 — the host's own facts already say the first registration and the mileage (the
   * stock detail's hero), so the card leaves them out: one fact once on a page, under one name. */
  hostShowsRegistrationAndMileage?: boolean
}

function formatSpecValue(field: SpecFieldDef, value: unknown): string {
  if (field.display === 'year') return String(value)
  if (field.display === 'yearMonth') return formatYearMonth(value as number | string) // `YYYYMM` → "03.2019"
  if (field.kind === 'int' || field.kind === 'decimal') {
    const n = formatNumber(Number(value), field.fractionDigits)
    return field.unit ? `${n} ${field.unit}` : n
  }
  return String(value)
}

/**
 * The **one** read-only rendering of a configuration — the offer
 * workspace, the stock item, the valuation and Vehicle 360 (C-F) all
 * render this exact component, never a copy. Takes a `ConfigurationRead`
 * and reads the labels of its five coded values (vehicle kind, fuel, body,
 * drive, transmission — KAN-260) from the shared cached lookup
 * (`useReferenceLabelLookup`), in the UI language: every card on a screen
 * shares one request per list, and a code without a label in that language
 * renders `⚠ <code>`, never the raw code silently. With the technical block
 * (KAN-459) it reads the spec block's reference lists the same way; it
 * fetches nothing else.
 */
export function ConfigurationSummaryCard({
  configuration,
  onOpenConfigurator,
  openConfiguratorLabel,
  technicalDataColumns,
  hostShowsRegistrationAndMileage = false,
}: ConfigurationSummaryCardProps) {
  const { t, i18n } = useTranslation()
  // KAN-927 (PRD-Stock FR-I-23): under PresentMode the customer is reading —
  // the advisor's note, the catalogue-match and mode badges and the way into
  // the configurator are not on the screen (a presentation boundary, not a
  // permission one).
  const presenting = usePresentMode()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const labels = useReferenceLabelLookup(CODED_REF_LIST_CODES)
  const showTechnical = technicalDataColumns != null
  const specLabels = useReferenceLabelLookup(showTechnical ? SPEC_REF_LIST_CODES : [])
  // KAN-211: the hand-named colour types read as labels beside the colour
  // («Deep Black · Metallic»); the lists are asked only when a type is set.
  const colourTypeLabels = useReferenceLabelLookup(
    configuration.exteriorColourType || configuration.interiorColourType ? COLOUR_TYPE_LIST_CODES : [],
  )
  const c = configuration
  const s = c.spec
  // Absent values are the kit's italic «Nicht angegeben» — never zero, never guessed (FR-I-07, KAN-1123).
  const notSet = <EmptyFieldLabel>{t('common.notSet')}</EmptyFieldLabel>

  // KAN-919: brand, model, variant and trim each once — auto-i's variant name often ends with the trim.
  const heroParts = vehicleLabelParts([c.brandDisplayName, c.modelGroupName, c.variantName, s.trimName])
  const colourLine = (colour: string | null, type: string | null, listCode: string): string | null => {
    const parts = [colour, type ? colourTypeLabels.label(listCode, type) : null].filter(Boolean)
    return parts.length ? parts.join(' · ') : null
  }
  const exteriorLine = colourLine(c.exteriorColour, c.exteriorColourType, 'colour_type')
  const interiorLine = colourLine(c.interiorColour, c.interiorColourType, 'interior_colour_type')
  const isManual = c.source === 'manual'
  // KAN-1604: an empty coded value the provider did send says so to the advisor; to the customer it is not set.
  const unmappedCodes = presenting ? undefined : c.unmappedCodes

  const specItems = [
    // With the technical block the coded fields are in its «Fahrzeugtyp» (KAN-923), once.
    ...(showTechnical
      ? []
      : CODED_FIELDS.map((f) => {
          const code = c[f.key]
          return {
            label: t(f.labelKey),
            value: code != null ? labels.label(f.listCode, code) : <UnmappedCodeValue codes={unmappedCodes} field={f.key} absent="—" />,
          }
        })),
    // With the technical block these three are in it, once.
    ...(showTechnical
      ? []
      : [
          { label: t('catalogueBrowse.columns.ps'), value: s.ps != null ? formatNumber(s.ps) : '—' },
          { label: t('catalogueBrowse.columns.displacementCcm'), value: s.displacementCcm != null ? formatNumber(s.displacementCcm) : '—' },
        ]),
    // KAN-1042: under PresentMode the host's own hero facts already show
    // the first registration and the mileage — once on the customer's screen;
    // KAN-949: on the advisor's too, where the host says it shows them.
    ...(presenting || hostShowsRegistrationAndMileage
      ? []
      : [
          { label: t('configurator.summary.firstRegistration'), value: c.firstRegistrationDate ? formatDateOnly(c.firstRegistrationDate, locale) : '—' },
          { label: t('configurator.summary.mileage'), value: c.mileageKm != null ? `${formatNumber(c.mileageKm)} km` : '—' },
        ]),
    ...(showTechnical ? [] : [{ label: t('configurator.summary.colour'), value: exteriorLine ?? '—' }]),
  ]

  const energyLabelLinks = (c.energyLabels ?? []).filter((label) => label.labelUrl)
  const catalogueWheels = (c.catalogueTyreSpecs ?? []).map((tyre) =>
    [
      tyre.size,
      rimLabel(t, tyre),
      tyre.isStandard ? t('configurator.wheels.standard') : '',
      axleLabel(t, tyre.axle),
      tyre.season ? t(`configurator.wheels.seasonLabel.${tyre.season}`) : '',
    ]
      .filter(Boolean)
      .join(' · '),
  )
  // A technical row the card can leave out: `absent` marks a value that is
  // not set. The advisor reads «Nicht angegeben» (FR-I-07: absent values are
  // said, never guessed); the customer, under PresentMode, reads only what is
  // set — a row without a value is left out, and a section left empty with it
  // (KAN-1042).
  type TechnicalItem = { label: string; value: ReactNode; absent?: boolean }
  const specRow = (f: SpecFieldDef): TechnicalItem => {
    const raw = s[f.key]
    // KAN-919: auto-i's Modelltyp starts with the brand the card already names.
    const value = f.key === 'modelTypeName' && typeof raw === 'string' ? withoutLeadingWords(c.brandDisplayName, raw) || raw : raw
    const absent = value == null || value === ''
    return {
      // KAN-923: the label names no unit; the value carries it («1'600 kg»).
      label: t(specFieldLabelKey(f.key as string)),
      value: absent ? <UnmappedCodeValue codes={unmappedCodes} field={f.key as string} absent={notSet} /> : f.kind === 'ref' ? specLabels.label(f.listCode!, String(value)) : formatSpecValue(f, value),
      absent,
    }
  }
  // KAN-547 / KAN-479 (Anto, option A): the Energieetikette with the year it
  // applied to (ADR-042), read from the variant's per-year ratings — not a
  // block field, so it is added to its section here, not in the registry.
  const energyLabelRows: TechnicalItem[] = [
    {
      label: t('configurator.spec.fields.energyLabel'),
      value: c.energyRating
        ? t('configurator.spec.energyLabelValue', { category: c.energyRating.category.toUpperCase(), year: c.energyRating.year })
        : notSet,
      absent: !c.energyRating,
    },
    // KAN-597 (Anto, 2026-11-11, option A): each gearbox's label as the
    // provider's PDF, beside the class — for the seller; no contact document
    // prints it.
    ...energyLabelLinks.map((label) => ({
      label: t('configurator.spec.energyLabelPdf'),
      value: (
        <Anchor href={label.labelUrl!} target="_blank" rel="noopener noreferrer" size="sm">
          {label.gearbox
            ? t('configurator.spec.energyLabelPdfGearbox', { gearbox: label.gearbox, category: label.category.toUpperCase() })
            : t('configurator.spec.energyLabelPdf')}
        </Anchor>
      ),
    })),
  ]
  // KAN-923: the same registry, the same sections as the configurator's form;
  // a read shows the spec block and the coded fields (the configuration's own
  // names, VIN, first registration and mileage are said by the card and its
  // host), and leaves the commercial list price out (KAN-459).
  const sheetRows: { id: SpecSectionId; items: TechnicalItem[] }[] = showTechnical
    ? SPEC_SECTIONS.map((section) => ({
        id: section.id,
        items: [
          ...section.fields.flatMap((field): TechnicalItem[] => {
            if (field.source === 'spec') return field.def.commercial ? [] : [specRow(field.def)]
            if (field.source === 'coded') {
              const def = CODED_FIELDS.find((f) => f.key === field.key)!
              const code = c[def.key]
              return [
                {
                  label: t(def.labelKey),
                  value: code != null ? labels.label(def.listCode, code) : <UnmappedCodeValue codes={unmappedCodes} field={def.key} absent={notSet} />,
                  absent: code == null,
                },
              ]
            }
            return []
          }),
          ...(section.id === 'consumption' ? energyLabelRows : []),
        ],
      }))
    : []
  const colourRows: TechnicalItem[] = showTechnical
    ? [
        { label: t('configurator.colour.exterior'), value: exteriorLine ?? notSet, absent: exteriorLine == null },
        { label: t('configurator.colour.interior'), value: interiorLine ?? notSet, absent: interiorLine == null },
        // KAN-596 (FR-C-08): the wheels the type approval allows, each
        // dimension beside its rim — what the workshop orders.
        ...(catalogueWheels.length > 0
          ? [
              {
                label: t('configurator.wheels.catalogue'),
                value: (
                  <Stack gap={2}>
                    {catalogueWheels.map((line, i) => (
                      <Text key={i} size="sm">
                        {line}
                      </Text>
                    ))}
                  </Stack>
                ),
              },
            ]
          : []),
      ]
    : []
  const shown = (items: TechnicalItem[]) => (presenting ? items.filter((item) => !item.absent) : items)
  const cellsOf = (items: TechnicalItem[]) => shown(items).map(({ label, value }, i) => <SpecValue key={`${label}-${i}`} label={label} value={value} />)
  const sheetSections = sheetRows.map((row) => ({ id: row.id, cells: cellsOf(row.items) }))
  const colourCells = cellsOf(colourRows)
  const hasTechnicalData = sheetSections.some((section) => section.cells.length > 0) || colourCells.length > 0

  return (
    <Card withBorder padding="lg" radius="md" data-testid="configuration-summary-card">
      <Stack gap="md">
        <Group justify="space-between" align="flex-start" wrap="nowrap">
          <Stack gap={4}>
            <Text fw={700} size="lg">
              {heroParts.join(' · ') || t('configurator.summary.untitled')}
            </Text>
            {!presenting && (
            <Group gap="xs" data-testid="configuration-internal-badges">
              {/* KAN-947: the kit's pills in the shared status vocabulary (§ Badges and Status), no
                  longer square upper-case Mantine badges. «Nicht verifiziert» blocks valuation and
                  publication, so it warns; a confirmed best match is a settled fact (slate); how the
                  car was configured and the mode are types (purple). */}
              {c.catalogueMatchStatus === 'unverified' && (
                <KitBadge tone="warning" icon={<AlertTriangle size={14} />}>
                  {t('configurator.badges.unverified')}
                </KitBadge>
              )}
              {c.catalogueMatchStatus === 'best_match_confirmed' && (
                <KitBadge tone="slate">{t('configurator.badges.bestMatchConfirmed')}</KitBadge>
              )}
              {isManual && (
                <KitBadge tone="purple" icon={<PencilRuler size={14} />}>
                  {t('configurator.badges.manual')}
                </KitBadge>
              )}
              <KitBadge tone="purple">{t(`configurator.mode.${c.mode}`)}</KitBadge>
            </Group>
            )}
          </Stack>
          {onOpenConfigurator && !presenting && (
            <Text
              component="button"
              type="button"
              onClick={onOpenConfigurator}
              c="grape"
              fw={600}
              size="sm"
              style={{ background: 'none', border: 'none', cursor: 'pointer' }}
            >
              {openConfiguratorLabel ?? t('configurator.summary.open')}
            </Text>
          )}
        </Group>

        {specItems.length > 0 && <SpecGrid items={specItems} columns={2} />}

        {/* KAN-1042: under PresentMode a block whose every section was left out goes with them. */}
        {showTechnical && hasTechnicalData && (
          <Stack gap="md" data-testid="configuration-technical-data">
            <Text fw={700} size="md">
              {t('configurator.summary.technicalData')}
            </Text>
            {/* KAN-923: the configurator's spec sheet, read-only — one component. */}
            <SpecSheet sections={sheetSections} />
            {colourCells.length > 0 && (
              <FoldableSection title={t('configurator.spec.groups.colours')} sectionId="colours">
                <FieldGrid>{colourCells}</FieldGrid>
              </FoldableSection>
            )}
          </Stack>
        )}

        {c.options.length > 0 && (
          <Stack gap={4}>
            <Text fw={600} size="sm">
              {t('configurator.summary.options')}
            </Text>
            {c.options.map((o) => (
              <Group key={o.id} justify="space-between">
                <Text size="sm">{providerText(o.descriptions, i18n.language, o.description)}</Text>
                {c.mode === 'build' && o.price != null && !o.isIncluded && (
                  <Text size="sm" c="dimmed">
                    {formatCurrencyChf(Number(o.price))}
                  </Text>
                )}
              </Group>
            ))}
          </Stack>
        )}

        {c.notes && !presenting && (
          <Text size="sm" c="dimmed">
            {c.notes}
          </Text>
        )}
      </Stack>
    </Card>
  )
}
