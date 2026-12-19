import { Alert, Text } from '@mantine/core'
import { Info, Plug, Unplug } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  DETAIL_NOTE_I18N_KEY,
  TYPE_APPROVAL_REQUIRED,
  hasNoteToShow,
  isProviderRefused,
  type CatalogueDetailName,
  type CatalogueDetailStateRead,
} from './detailState'

export interface DetailStateNoticeProps {
  detail: CatalogueDetailName
  state: CatalogueDetailStateRead
  /** The specification read's page-level flag. False: the configurator's one
   * banner (`ProviderConnectionBanner`) speaks for every detail, so this
   * renders nothing (KAN-1030). Required, so no tab can forget it. */
  hasProviderConnection: boolean
}

/**
 * KAN-211 / KAN-212 (ADR-123) — how a catalogue detail's load state reads on
 * screen, the same on every tab that shows a detail: «Nicht in Ihrem
 * Vertrag» when the provider's licence refused it, «derzeit nicht verfügbar»
 * when the request failed (the next open asks again), «noch nicht geladen»
 * when this Betrieb never asked, «Kein Typenschein» when tyres or the
 * energy label cannot be asked for a car without one (KAN-982). At a Betrieb
 * with no auto-i-dat connection it renders nothing at all: the page's one
 * banner says it for every detail (KAN-1030, Anto option B; it replaced
 * KAN-1013's per-detail line). A loaded detail renders nothing — unless
 * its note says the provider answered a coherent «nothing» (a key it no
 * longer lists, a request it refused with a 400/422 — KAN-598), which reads
 * as an information line. Every note is translated or left out: a failure's
 * class name never reaches the screen.
 */
export function DetailStateNotice({ detail, state, hasProviderConnection }: DetailStateNoticeProps) {
  const { t } = useTranslation()
  if (!hasProviderConnection) return null
  const noteKey = state.note != null ? DETAIL_NOTE_I18N_KEY[state.note] : undefined

  if (state.state === 'present') {
    if (!hasNoteToShow(state) || !noteKey) return null
    return (
      <Alert color="gray" icon={<Info size={16} />} data-testid={`detail-state-${detail}`} data-state="present">
        <Text size="sm">{t(noteKey)}</Text>
      </Alert>
    )
  }

  // KAN-982: a car with no Typenschein is never asked for tyres or the
  // energy label (ADR-251) — say that, not «noch nicht geladen».
  if (state.state === 'notLoaded' && state.note === TYPE_APPROVAL_REQUIRED) {
    return (
      <Alert
        color="gray"
        icon={<Info size={16} />}
        title={t('configurator.details.typeApprovalRequired.title')}
        data-testid={`detail-state-${detail}`}
        data-state="notLoaded"
        data-note={TYPE_APPROVAL_REQUIRED}
      >
        <Text size="sm">{t('configurator.details.typeApprovalRequired.body')}</Text>
      </Alert>
    )
  }

  const icon = state.state === 'notInContract' ? <Plug size={16} /> : state.state === 'unavailable' ? <Unplug size={16} /> : <Info size={16} />
  const color = state.state === 'notInContract' ? 'yellow' : state.state === 'unavailable' ? 'orange' : 'gray'
  // KAN-933: the provider's own 403 is its refusal, not a licence claim.
  const texts = isProviderRefused(state) ? 'refused' : state.state
  return (
    <Alert
      color={color}
      icon={icon}
      title={t(`configurator.details.${texts}.title`)}
      data-testid={`detail-state-${detail}`}
      data-state={state.state}
    >
      <Text size="sm">{t(`configurator.details.${texts}.body`)}</Text>
      {noteKey && (
        <Text size="xs" c="dimmed" mt={4}>
          {t(noteKey)}
        </Text>
      )}
    </Alert>
  )
}
