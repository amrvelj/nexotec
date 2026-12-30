import { useTranslation } from 'react-i18next'
import { Badge, type BadgeTone } from '@nexotec/ui-kit'
import type { WorktimeAbsenceRead } from '../../../api/types'

const TONES: Record<WorktimeAbsenceRead['state'], BadgeTone> = {
  requested: 'warning',
  approved: 'success',
  refused: 'destructive',
  withdrawn: 'slate',
}

/** Where an absence stands (Z.04), and that a change of it waits for a decision. */
export function AbsenceStateBadge({ absence }: { absence: WorktimeAbsenceRead }) {
  const { t } = useTranslation()
  return (
    <>
      <Badge tone={TONES[absence.state]} dot={absence.state === 'approved'}>
        {t(`worktime.state.${absence.state}`)}
      </Badge>
      {absence.openChange && (
        <Badge tone="warning">{t(absence.openChange.period ? 'worktime.state.changeAsked' : 'worktime.state.cancellationAsked')}</Badge>
      )}
    </>
  )
}
