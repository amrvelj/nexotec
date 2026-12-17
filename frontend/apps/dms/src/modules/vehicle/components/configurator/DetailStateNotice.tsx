import { Alert, Text } from '@mantine/core'
import { Info, Plug, Unplug } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  DETAIL_NOTE_I18N_KEY,
  PROVIDER_CONNECTION_REQUIRED,
  TYPE_APPROVAL_REQUIRED,
  detailStateTextKey,
  hasNoteToShow,
  type CatalogueDetailName,
  type CatalogueDetailStateRead,
} from './detailState'

export interface DetailStateNoticeProps {
  detail: CatalogueDetailName
  state: CatalogueDetailStateRead
}

/**
 * KAN-211 / KAN-212 (ADR-123) — how a catalogue detail's load state reads on
 * screen, the same on every tab that shows a detail: «Abfrage vom Anbieter
 * abgelehnt» when the provider refused it with a 403, «Nicht in Ihrem
 * Vertrag» when the option is recorded as not granted and nothing was sent
 * (KAN-933), «derzeit nicht verfügbar»
 * when the request failed (the next open asks again), «noch nicht geladen»
 * when this Betrieb never asked, «Kein Typenschein» when tyres or the
 * energy label cannot be asked for a car without one (KAN-982), «Kein
 * auto-i-dat-Zugang» when they cannot be asked because the Betrieb has no
 * connection (KAN-1013). A loaded detail renders nothing — unless
 * its note says the provider answered a coherent «nothing» (a key it no
 * longer lists, a request it refused with a 400/422 — KAN-598), which reads
 * as an information line. Every note is translated or left out: a failure's
 * class name never reaches the screen.
 */
export function DetailStateNotice({ detail, state }: DetailStateNoticeProps) {
  const { t } = useTranslation()
  const noteKey = state.note != null ? DETAIL_NOTE_I18N_KEY[state.note] : undefined

  if (state.state === 'present') {
    if (!hasNoteToShow(state) || !noteKey) return null
    return (
      <Alert color="gray" icon={<Info size={16} />} data-testid={`detail-state-${detail}`} data-state="present">
        <Text size="sm">{t(noteKey)}</Text>
      </Alert>
    )
  }

  // KAN-1013: a Betrieb with no auto-i-dat connection — tyres and the energy
  // label come with one; nothing the dealer does to the car brings them.
  if (state.state === 'notLoaded' && state.note === PROVIDER_CONNECTION_REQUIRED) {
    return (
      <Alert
        color="gray"
        icon={<Plug size={16} />}
        title={t('configurator.details.providerConnectionRequired.title')}
        data-testid={`detail-state-${detail}`}
        data-state="notLoaded"
        data-note={PROVIDER_CONNECTION_REQUIRED}
      >
        <Text size="sm">{t('configurator.details.providerConnectionRequired.body')}</Text>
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
  // KAN-933: the provider's own 403 reads as its refusal, not as the contract's.
  const textKey = detailStateTextKey(state)
  return (
    <Alert
      color={color}
      icon={icon}
      title={t(`configurator.details.${textKey}.title`)}
      data-testid={`detail-state-${detail}`}
      data-state={state.state}
    >
      <Text size="sm">{t(`configurator.details.${textKey}.body`)}</Text>
      {noteKey && (
        <Text size="xs" c="dimmed" mt={4}>
          {t(noteKey)}
        </Text>
      )}
    </Alert>
  )
}
