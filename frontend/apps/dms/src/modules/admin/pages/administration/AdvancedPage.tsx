import { useId, type ReactNode } from 'react'
import { Alert, Button, Progress, Stack, Text } from '@mantine/core'
import { ChevronRight, TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Badge, PageTitle, radius, slate, typography, useSetBreadcrumb } from '@nexotec/ui-kit'
import { ADVANCED_MENU, advancedSectionPath, entitledAdvancedGroups, type AdvancedSection } from '../../../../shared/administrationMenus'
import { useAdministeredDealership } from '../../../../shared/useAdministeredDealership'
import { useAdvancedOverview, type AdvancedOverview } from './useAdvancedOverview'
import './advancedCards.css'

/**
 * Verwaltung › Erweitert (KAN-910 criteria 21 to 23, D-A-43): what is set up once and rarely
 * changed, as one card per section under four headings; a card opens the section's page. A card
 * the Betrieb is not entitled to, and a heading left without one, is not shown. A section with
 * something open says so — «Offen» and what is missing — from the setup checklist and the status
 * page (`useAdvancedOverview`). Until the Betrieb is active, «Einrichtung» stands first at full
 * width with its progress and the button to go on (D-A-21).
 *
 * The table of sections: `shared/administrationMenus.ts`.
 */
export function AdvancedPage() {
  const { t } = useTranslation()
  useSetBreadcrumb([t('shell.nav.administration'), t(ADVANCED_MENU.labelKey)])
  const { dealershipId, entitlements, activated } = useAdministeredDealership()
  const overview = useAdvancedOverview(dealershipId)
  const groups = entitledAdvancedGroups(entitlements)
  const openCount = groups.flatMap((group) => group.sections).filter((section) => overview.open.has(section.id)).length

  return (
    <Stack gap="lg">
      <div>
        <PageTitle>{t(ADVANCED_MENU.labelKey)}</PageTitle>
        <Text c="dimmed" fz="sm">
          {t('advanced.subtitle')}
          {openCount > 0 && ` ${t('advanced.openSections', { count: openCount })}`}
        </Text>
      </div>
      {overview.incomplete && (
        <Alert color="yellow" variant="light" role="alert">
          {t('advanced.loadError')}
        </Alert>
      )}
      {groups.map((group) => (
        <section key={group.id} aria-label={t(`advanced.groups.${group.id}`)}>
          <h3
            style={{
              margin: '0 0 8px',
              fontSize: typography.microLabel.size,
              fontWeight: typography.microLabel.weight,
              letterSpacing: typography.microLabel.letterSpacing,
              textTransform: 'uppercase',
              color: slate[5],
            }}
          >
            {t(`advanced.groups.${group.id}`)}
          </h3>
          <ul className="advanced-cards">
            {group.sections.map((section) => {
              const pendingSetup = section.id === 'setup' && !activated
              return (
                <li key={section.id} data-wide={pendingSetup ? '' : undefined}>
                  {pendingSetup ? (
                    <PendingSetupCard section={section} progress={overview.progress} />
                  ) : (
                    <SectionCardLink section={section} open={overview.open.get(section.id)} />
                  )}
                </li>
              )
            })}
          </ul>
        </section>
      ))}
    </Stack>
  )
}

/** One section: icon, name, what it holds and what is still open there. */
function SectionCardLink({ section, open }: { section: AdvancedSection; open?: string[] }) {
  const { t } = useTranslation()
  const nameId = useId()
  const lineId = useId()
  return (
    <Link to={advancedSectionPath(section)} className="advanced-card" aria-labelledby={nameId} aria-describedby={lineId}>
      <SectionIcon section={section} />
      <span style={{ flex: 1, minWidth: 0 }}>
        <CardHeading
          nameId={nameId}
          name={t(section.labelKey)}
          badge={
            open ? (
              <Badge tone="warning" icon={<TriangleAlert size={12} aria-hidden="true" />}>
                {t('advanced.open')}
              </Badge>
            ) : section.id === 'setup' ? (
              <Badge tone="success" dot>
                {t('advanced.setup.active')}
              </Badge>
            ) : undefined
          }
        />
        <CardLine id={lineId}>{[t(`advanced.lines.${section.id}`), ...(open ?? [])].join(' ')}</CardLine>
      </span>
      <ChevronRight size={16} color={slate[4]} aria-hidden="true" style={{ flexShrink: 0, alignSelf: 'center' }} />
    </Link>
  )
}

/** «Einrichtung» of a Betrieb still being set up (criterion 23): the way on is a button. */
function PendingSetupCard({ section, progress }: { section: AdvancedSection; progress: AdvancedOverview['progress'] }) {
  const { t } = useTranslation()
  const nameId = useId()
  const done = progress && t('advanced.setup.progress', progress)
  return (
    <div className="advanced-card" role="group" aria-labelledby={nameId} style={{ alignItems: 'center', flexWrap: 'wrap' }}>
      <SectionIcon section={section} />
      <div style={{ flex: '1 1 260px', minWidth: 0 }}>
        <CardHeading nameId={nameId} name={t(section.labelKey)} />
        <CardLine>{t('advanced.setup.pendingLine')}</CardLine>
        {progress && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 8 }}>
            <Progress.Root size={6} radius="xl" w="100%" maw={360}>
              <Progress.Section value={progress.total === 0 ? 0 : (progress.done / progress.total) * 100} aria-labelledby={nameId} aria-valuetext={done} />
            </Progress.Root>
            <span style={{ flexShrink: 0, fontSize: typography.meta.size, color: slate[6] }}>{done}</span>
          </div>
        )}
      </div>
      <Button component={Link} to={advancedSectionPath(section)}>
        {t('advanced.setup.continue')}
      </Button>
    </div>
  )
}

function SectionIcon({ section }: { section: AdvancedSection }) {
  const Icon = section.icon
  return (
    <span
      aria-hidden="true"
      style={{
        flexShrink: 0,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        width: 36,
        height: 36,
        color: slate[6],
        background: slate[1],
        borderRadius: radius.md,
      }}
    >
      <Icon size={18} />
    </span>
  )
}

function CardHeading({ nameId, name, badge }: { nameId: string; name: string; badge?: ReactNode }) {
  return (
    <span style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
      <span id={nameId} style={{ fontSize: typography.bodyStrong.size, fontWeight: typography.bodyStrong.weight, color: slate[9] }}>
        {name}
      </span>
      {badge}
    </span>
  )
}

function CardLine({ id, children }: { id?: string; children: ReactNode }) {
  return (
    <span id={id} style={{ display: 'block', marginTop: 2, fontSize: typography.secondary.size, color: slate[5] }}>
      {children}
    </span>
  )
}
