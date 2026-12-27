// KAN-1263 (ADR-380 (5); Anto, 22./23.12.2026): «Fahrzeug aufnehmen» starts with a search — the
// stock host's own first step of the configurator, drawn from the configurator's parts. «Neuwagen»
// is today's way (brand, then the catalogue's own search; a Typenschein into the identification
// field). «Occasion» is one field for VIN, Kontrollschild or Stammnummer: while the user types it
// searches our own data only (the Betrieb's stock and the vehicle register); auto-i-dat is asked
// once a whole VIN or Stammnummer stands in the field, a Kontrollschild only on Enter or
// «Identifizieren» — and never for a whole identifier of a car the Betrieb already holds: our own
// data answers first, that car is shown as the amber card, and nothing is identified, picked or
// started under it (review of KAN-1263; the create's 409 stays the safety net).
// A held car found by name or part of an identifier is a plain line with the way to it — no
// warning: the user may be taking in another car of that name (Anto, 23.12.2026, answer 11).
// Finding the car is no act of its own: the bar carries the way out only.
import { useRef, useState } from 'react'
import { Alert, Anchor, Button, Group, Stack, Text, Title } from '@mantine/core'
import { PencilRuler } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { StickyActionFooter, purple, radius, semantic, slate, spacing, typography, useOverlay, white } from '@nexotec/ui-kit'
import { CatalogueBrowseGrid, IdentificationPanel, type ConfiguratorFindPhaseProps, type IdentificationGate } from '../../../vehicle'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDate, formatDateOnly, formatStammnummer } from '../../../../shared/format'
import { normalisedVin } from '../../../../shared/vin'
import { INTAKE_SEARCH_MIN_LENGTH, useIntakeSearch, type IntakeHeldCar, type IntakeRegisterHit, type IntakeSearch } from './useIntakeSearch'

type Mode = ConfiguratorFindPhaseProps['mode']

/** The take-in's own words for the two modes (the configurator's «Gebrauchtwagen» stays its own). */
const KIND_KEY: Record<Mode, string> = { build: 'stockIntake.kind.new', record: 'stockIntake.kind.used' }

export function StockIntakeFindPhase({
  allowedModes,
  mode,
  setMode,
  error,
  startFromIdentification,
  onReuse,
  setVinInput,
  identificationPrefill,
  startManual,
  startFromVariant,
  onClose,
  leaveTo,
}: ConfiguratorFindPhaseProps) {
  const { t } = useTranslation()
  const overlay = useOverlay()
  const navigate = useNavigate()

  // The Occasion search's text, as the panel holds it: our own data is asked about it here, so
  // its answer can gate what the panel looks up.
  const [query, setQuery] = useState(identificationPrefill)
  const typed = (next: string) => {
    setQuery(next)
    setVinInput(next)
  }
  const search = useIntakeSearch(mode === 'record' ? query : '')
  const text = query.trim()
  // auto-i-dat is asked only once our own data has answered for exactly this text, and never for
  // a whole identifier of a car the Betrieb holds. A text too short to search is asked as typed.
  const gate: IdentificationGate =
    text.length < INTAKE_SEARCH_MIN_LENGTH ? 'go' : search.settled && search.term === text ? (search.namedCarIsHeld ? 'refuse' : 'go') : 'wait'
  // A new configuration takes the whole VIN in the field with it (by hand or from the catalogue),
  // so neither is offered while that text names a car the Betrieb holds — only its amber card —
  // nor while our own data has not yet answered for a whole VIN; both return as the text changes
  // or the answer is «not held». They stay mounted, so the catalogue keeps what was chosen in it.
  const noNewConfiguration = mode === 'record' && (gate === 'refuse' || (gate === 'wait' && normalisedVin(query) !== null))

  const pickKind = (next: Mode) => {
    if (next === mode) return
    // The other kind starts with an empty field (the panel remounts): nothing typed rides along.
    typed(identificationPrefill)
    setMode(next)
  }
  const showInStock = (stockItemId: string) =>
    leaveTo(() => {
      overlay.pop()
      navigate(`/stock/${stockItemId}`)
    })

  return (
    <Stack gap="lg" p="xl" maw={1100} mx="auto" w="100%" style={{ minHeight: '100%', flex: '1 1 auto' }}>
      <Group justify="space-between" align="flex-start" wrap="nowrap">
        <div>
          <Title order={3}>{t('stockIntake.title')}</Title>
          <Text size="sm" c="dimmed" mt={4}>
            {t('stockIntake.intro')}
          </Text>
        </div>
        <Text size="sm" c="dimmed" style={{ flex: '0 0 auto' }}>
          {t('stockIntake.savedWith')}
        </Text>
      </Group>

      {allowedModes.length > 1 && (
        <Group gap="xs" role="group" aria-label={t('stockIntake.kind.label')}>
          {allowedModes.map((kind) =>
            kind === mode ? (
              <Button key={kind} variant="light" radius="xl" size="sm" aria-pressed="true" onClick={() => pickKind(kind)}>
                {t(KIND_KEY[kind])}
              </Button>
            ) : (
              <Button key={kind} variant="default" radius="xl" size="sm" aria-pressed="false" onClick={() => pickKind(kind)}>
                {t(KIND_KEY[kind])}
              </Button>
            ),
          )}
        </Group>
      )}

      {error && <Alert color="red">{error}</Alert>}

      {mode === 'record' ? (
        <IdentificationPanel
          key="record"
          allowedModes={allowedModes}
          onStart={startFromIdentification}
          onReuse={onReuse}
          onQueryChange={typed}
          initialQuery={identificationPrefill}
          labels={{
            label: t('stockIntake.search.label'),
            placeholder: t('stockIntake.search.placeholder'),
            hint: t('stockIntake.search.hint'),
          }}
          autoIdentifyWhole
          gate={gate}
          underInput={(panel) => (
            <IntakeHits query={panel.query} latest={search} answered={panel.answered} onPick={(hit) => panel.identify(hit.vin)} onShowInStock={showInStock} />
          )}
        />
      ) : (
        <IdentificationPanel
          key="build"
          allowedModes={allowedModes}
          onStart={startFromIdentification}
          onReuse={onReuse}
          onQueryChange={typed}
          initialQuery={identificationPrefill}
        />
      )}

      <div data-testid="stock-intake-new-configuration" style={{ display: noNewConfiguration ? 'none' : 'contents' }}>
        {startManual && (
          <Group>
            <Button variant="light" leftSection={<PencilRuler size={16} />} onClick={startManual}>
              {t('configurator.find.manual')}
            </Button>
          </Group>
        )}

        <Text fw={600} size="sm">
          {t('configurator.find.browse')}
        </Text>
        <CatalogueBrowseGrid mode={mode} onSelectVariant={startFromVariant} />
      </div>

      <StickyActionFooter
        exitAction={
          <Button variant="subtle" onClick={onClose}>
            {t('common.cancel')}
          </Button>
        }
      />
    </Stack>
  )
}

const CARD = { borderRadius: radius.lg, padding: `${spacing.sm} ${spacing.md}`, display: 'flex', flexDirection: 'column', gap: 4 } as const

/** The hits from our own data under the search field: cars of the register to pick, and the cars
 * the Betrieb already holds, each named with the way to it. */
function IntakeHits({
  query,
  latest,
  answered,
  onPick,
  onShowInStock,
}: {
  query: string
  /** Our own data's answer for the text in the field, or still on its way. */
  latest: IntakeSearch
  /** auto-i-dat's answer is shown or on its way: «nothing found» is then its to say. */
  answered: boolean
  onPick: (hit: IntakeRegisterHit) => void
  onShowInStock: (stockItemId: string) => void
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  // While the next text is asked, the last answer stays (no list that blinks at every key); it is
  // named by the text it answers.
  const shown = useRef(latest)
  if (latest.settled) shown.current = latest
  const search = shown.current
  if (query.trim().length < INTAKE_SEARCH_MIN_LENGTH || !search.settled) return null

  const count = search.held.length + search.hits.length
  if (count === 0) {
    if (answered) return null
    return (
      // Plain words, never the warning's amber: that is for the very car named (answer 11).
      <Text role="status" size="sm" c="dimmed">
        {t('stockIntake.search.noHits')}
      </Text>
    )
  }
  const picked = normalisedVin(query)
  return (
    <Stack gap="xs">
      <Text size="xs" fw={600} c="dimmed" tt="uppercase">
        {t('stockIntake.search.hits', { count })}
      </Text>
      <div role="list" aria-label={t('stockIntake.search.hitsLabel')} style={{ display: 'flex', flexDirection: 'column', gap: spacing.sm }}>
        {search.held.map((car) => (
          <HeldCar key={car.stockItemId} car={car} locale={locale} onShow={onShowInStock} />
        ))}
        {search.hits.map((hit) => {
          const pressed = picked !== null && picked === hit.vin
          return (
            <div key={hit.id} role="listitem">
              <button
                type="button"
                aria-pressed={pressed}
                onClick={() => onPick(hit)}
                style={{
                  ...CARD,
                  width: '100%',
                  alignItems: 'flex-start',
                  textAlign: 'left',
                  cursor: 'pointer',
                  font: 'inherit',
                  color: slate[9],
                  background: pressed ? purple[0] : white,
                  border: `1px solid ${pressed ? purple[6] : slate[2]}`,
                }}
              >
                <span style={{ fontWeight: 600 }}>{hit.name}</span>
                <span style={{ fontSize: typography.meta.size, color: slate[5] }}>
                  {[
                    hit.firstRegistrationDate
                      ? t('stockIntake.search.firstRegistration', { value: formatDateOnly(hit.firstRegistrationDate, locale) })
                      : null,
                    t('stockIntake.search.vin', { vin: hit.vin }),
                    hit.plate,
                    hit.stammnummer ? t('stockIntake.search.stammnummer', { value: formatStammnummer(hit.stammnummer) }) : null,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
              </button>
            </div>
          )
        })}
      </div>
    </Stack>
  )
}

function HeldCar({ car, locale, onShow }: { car: IntakeHeldCar; locale: string; onShow: (stockItemId: string) => void }) {
  const { t } = useTranslation()
  // The warning only for the very car the typed identifier names; else a plain line (answer 11).
  return (
    <div
      role="listitem"
      data-testid={car.named ? 'stock-intake-held' : 'stock-intake-in-stock'}
      style={
        car.named
          ? { ...CARD, border: `1px solid ${semantic.warning.border}`, background: semantic.warning.surface }
          : { ...CARD, border: `1px solid ${slate[2]}`, background: white, color: slate[9] }
      }
    >
      <span style={{ fontWeight: 600 }}>{car.name}</span>
      <span style={car.named ? { fontSize: typography.body.size, color: semantic.warning.ink } : { fontSize: typography.meta.size, color: slate[5] }}>
        {car.named
          ? t('stockIntake.search.held', { stockNumber: car.stockNumber, date: formatDate(car.createdAt, locale) })
          : t('stockIntake.search.inStock', { stockNumber: car.stockNumber })}{' '}
        <Anchor
          component={Link}
          to={`/stock/${car.stockItemId}`}
          size="sm"
          onClick={(event) => {
            // The take-in is left by its own rule (asked first when something was typed).
            event.preventDefault()
            onShow(car.stockItemId)
          }}
        >
          {t('stockIntake.search.showInStock')}
        </Anchor>
      </span>
    </div>
  )
}
