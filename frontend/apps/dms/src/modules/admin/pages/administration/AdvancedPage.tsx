import type { ReactNode } from 'react'
import type { TFunction } from 'i18next'
import { Alert, Stack, Text } from '@mantine/core'
import { TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Badge, PageTitle, SectionCards, useSetBreadcrumb, type SectionCard } from '@nexotec/ui-kit'
import { ADVANCED_MENU, advancedSectionPath, entitledAdvancedGroups, type AdvancedSection } from '../../../../shared/administrationMenus'
import { useAdministeredDealership } from '../../../../shared/useAdministeredDealership'
import { useAdvancedOverview, type AdvancedOverview } from './useAdvancedOverview'

/**
 * Verwaltung › Erweitert (KAN-910 criteria 21 to 23, D-A-43): what is set up once and rarely
 * changed, as one card per section under four headings; a card opens the section's page. A card
 * the Betrieb is not entitled to, and a heading left without one, is not shown. A section with
 * something open says so — «Offen» and what is missing — from the setup checklist and the status
 * page (`useAdvancedOverview`). Until the Betrieb is active, «Einrichtung» stands first at full
 * width with its progress and the button to go on (D-A-21).
 *
 * The table of sections: `shared/administrationMenus.ts`; the cards are the kit's `SectionCards`.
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
        <SectionCards
          key={group.id}
          heading={t(`advanced.groups.${group.id}`)}
          cards={group.sections.map((section) => cardOf(section, { t, overview, activated }))}
          linkComponent={Link}
        />
      ))}
    </Stack>
  )
}

/** One section as the kit's card: its name, what it holds, and what is still open there. */
function cardOf(section: AdvancedSection, { t, overview, activated }: { t: TFunction; overview: AdvancedOverview; activated: boolean }): SectionCard {
  const Icon = section.icon
  const card = { id: section.id, href: advancedSectionPath(section), icon: <Icon size={18} />, name: t(section.labelKey) }
  if (section.id === 'setup' && !activated) {
    // Criterion 23: the way on is a button.
    const { progress } = overview
    return {
      ...card,
      line: t('advanced.setup.pendingLine'),
      next: { actionLabel: t('advanced.setup.continue'), progress: progress ? { ...progress, label: t('advanced.setup.progress', progress) } : undefined },
    }
  }
  const open = overview.open.get(section.id)
  return { ...card, line: [t(`advanced.lines.${section.id}`), ...(open ?? [])].join(' '), badge: badgeOf(section, open !== undefined, t) }
}

function badgeOf(section: AdvancedSection, open: boolean, t: TFunction): ReactNode {
  if (open) {
    return (
      <Badge tone="warning" icon={<TriangleAlert size={12} aria-hidden="true" />}>
        {t('advanced.open')}
      </Badge>
    )
  }
  return section.id === 'setup' ? (
    <Badge tone="success" dot>
      {t('advanced.setup.active')}
    </Badge>
  ) : undefined
}
