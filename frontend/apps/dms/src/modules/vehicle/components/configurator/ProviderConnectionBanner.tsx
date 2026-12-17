import type { ReactNode } from 'react'
import { Alert, Anchor, Text } from '@mantine/core'
import { Plug } from 'lucide-react'
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useMayAdministerBetrieb } from '../../../../auth/administrationAccess'

/** Dealer Administration › Integrationen (A-RULE-0) — spelled here, as
 * `ListingTextSuggestion` does, so the configurator's chunk does not pull in the page. */
const INTEGRATIONS_PATH = '/administration/integrations'

/** The `<integrations>` tag of the banner's text (never `<link>`: an HTML void tag, which
 * `Trans` would leave empty): it hands this the translated word as children. */
function IntegrationsLink({ children }: { children?: ReactNode }) {
  return (
    <Anchor component={Link} to={INTEGRATIONS_PATH} fz="sm" data-testid="provider-connection-banner-link">
      {children}
    </Anchor>
  )
}

/**
 * KAN-1030 (Anto, 2026-12-15, option B) — the configurator's one notice at a
 * Betrieb with no enabled auto-i-dat connection (`hasProviderConnection` false
 * on the specification read): «Kein auto-i-dat-Zugang — Katalogdaten werden
 * für diesen Betrieb nicht geladen; Einrichtung unter Integrationen». It
 * stands for every detail, so their own lines go quiet (`DetailStateNotice`).
 * «Integrationen» is a link only for whom Verwaltung is shown — the active
 * Betrieb's Betriebs-Admin or platform staff (`useMayAdministerBetrieb`); for
 * everyone else it is the same word, unlinked (KAN-987: hidden otherwise).
 */
export function ProviderConnectionBanner() {
  const { t } = useTranslation()
  const mayAdminister = useMayAdministerBetrieb()
  const integrations = mayAdminister ? <IntegrationsLink /> : <span />
  return (
    <Alert
      color="gray"
      icon={<Plug size={16} />}
      title={t('configurator.noProviderConnection.title')}
      data-testid="provider-connection-banner"
    >
      <Text size="sm">
        <Trans i18nKey="configurator.noProviderConnection.body" components={{ integrations }} />
      </Text>
    </Alert>
  )
}
