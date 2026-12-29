import { useTranslation } from 'react-i18next'
import { category, radius, slate, white } from '@nexotec/ui-kit'
import type { WorktimeAbsenceLabelRead } from '../../../api/types'
import { entryName } from '../../../shared/displayNames'

/** The colour is needed by the chip only. */
type Label = Pick<WorktimeAbsenceLabelRead, 'name' | 'nameTranslations'> & Partial<Pick<WorktimeAbsenceLabelRead, 'colour'>>

/**
 * What an absence is called, and the one place that draws it (KAN-1873, Z-D-11). The server says what
 * this reader may know: a label without a name reads «Abwesend» in grey, and nothing here says that
 * there is more to it. Approved is a filled chip, anything else a dashed one. `plain`: the words alone,
 * inside a sentence.
 */
export function AbsenceLabel({ label, approved = true, plain = false }: { label: Label; approved?: boolean; plain?: boolean }) {
  const { t, i18n } = useTranslation()
  const known = label.name !== null
  const text = known ? entryName({ name: label.name!, nameTranslations: label.nameTranslations ?? {} }, i18n.language) : t('worktime.away')
  if (plain) return <>{text}</>
  const colour = known && label.colour ? category[label.colour] : category.grey
  return (
    <span
      style={{
        display: 'inline-block',
        maxWidth: '100%',
        padding: '2px 8px',
        borderRadius: radius.sm,
        fontSize: 13,
        fontWeight: 600,
        color: known ? slate[9] : slate[6],
        overflowWrap: 'break-word',
        ...(approved
          ? { background: `color-mix(in srgb, ${colour} 14%, ${white})`, borderLeft: `4px solid ${colour}` }
          : { borderWidth: 1, borderStyle: 'dashed', borderColor: colour }),
      }}
    >
      {text}
    </span>
  )
}
