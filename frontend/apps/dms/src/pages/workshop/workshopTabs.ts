/**
 * Verwaltung › Werkstatt (Dealer Administration, revision 1.3; KAN-910
 * criteria 13 and 14, built for this menu by KAN-963): the menu's tabs in
 * their order, one address per tab — a contract, stored notifications and the
 * setup checklist navigate to it. The whole menu belongs to the module
 * `aftersales` (`layout/navEntitlements.ts`); a tab appears when its screen
 * ships.
 */
export const WORKSHOP_PATH = '/administration/workshop'

export const WORKSHOP_TABS = [
  { id: 'labour-rates', labelKey: 'workshopAdmin.tabs.labourRates' },
  { id: 'service-catalogue', labelKey: 'workshopAdmin.tabs.serviceCatalogue' },
  { id: 'planner-resources', labelKey: 'workshopAdmin.tabs.plannerResources' },
  // KAN-963 — Parts' settings (slice 2, sections 4 and 5: S9 and S10).
  { id: 'article-groups', labelKey: 'workshopAdmin.tabs.articleGroups' },
  { id: 'parts', labelKey: 'workshopAdmin.tabs.parts' },
] as const

export type WorkshopTab = (typeof WORKSHOP_TABS)[number]['id']

export const workshopTabPath = (tab: WorkshopTab) => `${WORKSHOP_PATH}/${tab}`

/** The addresses the three screens had before they became tabs: they redirect for good. */
export const OLD_WORKSHOP_ADDRESSES: Record<string, WorkshopTab> = {
  '/administration/labour-rates': 'labour-rates',
  '/administration/service-catalogue': 'service-catalogue',
  '/administration/planner-resources': 'planner-resources',
}
