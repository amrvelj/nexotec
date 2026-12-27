import { Fragment } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { HintLine } from '@nexotec/ui-kit'
import type { AreaSettingRead } from '../../../../api/types'
import { BASE_VALUES_PATH } from '../../../../shared/settingScreens'
import { formatNumber } from '../../../../shared/format'
import { formatSettingValue, settingLabel } from '../settings/settingValue'
import { useSettingArea } from '../settings/useSettings'

/**
 * The Grundwerte a screen depends on, in one read-only line with the link «Grundwerte ändern»
 * (KAN-910 criterion 27, D-A-48): the Betrieb's values, and a note when a location has its own.
 * They are changed on Erweitert › Grundwerte only (`BaseValuesPage`).
 */
export function LabourBaseValuesLine({ dealershipId }: { dealershipId: string }) {
  const labour = useSettingArea(dealershipId, 'labour_rates')
  // The billing step belongs to the workshop order: another area, and no reason for this
  // screen to fail when it cannot be read. The line then leaves it out.
  const workshop = useSettingArea(dealershipId, 'aftersales')
  if (!labour.data) return null
  const settings = [...labour.data.settings, ...(workshop.data?.settings ?? [])]
  const find = (key: string) => settings.find((setting) => setting.declaration.key === key)
  const unit = find('labour_rates.time_unit')
  const inWorkUnits = unit?.dealership.value?.choice === 'work_units'
  return (
    <Line
      values={[
        { setting: find('labour_rates.rates_entered'), textKey: 'advanced.baseValues.ratesEntered' },
        // In hours — also when not set (`acts_as`) — the work units per hour say nothing.
        inWorkUnits
          ? { setting: find('labour_rates.work_units_per_hour'), textKey: 'advanced.baseValues.workUnits' }
          : { setting: unit, textKey: 'advanced.baseValues.timeUnit' },
        { setting: find('aftersales.billing_step_minutes'), textKey: 'advanced.baseValues.billingStep' },
      ]}
    />
  )
}

export function PlannerBaseValuesLine({ dealershipId }: { dealershipId: string }) {
  const planning = useSettingArea(dealershipId, 'planning')
  if (!planning.data) return null
  const find = (key: string) => planning.data.settings.find((setting) => setting.declaration.key === key)
  return (
    <Line
      values={[
        { setting: find('planning.grid_minutes'), textKey: 'advanced.baseValues.grid' },
        { setting: find('planning.slot_minutes'), textKey: 'advanced.baseValues.slot' },
      ]}
    />
  )
}

/** `setting` is undefined where the API does not return it: the line then leaves it out. */
function Line({ values }: { values: { setting: AreaSettingRead | undefined; textKey: string }[] }) {
  const { t } = useTranslation()
  const shown = values.flatMap(({ setting, textKey }) => (setting ? [{ setting, textKey }] : []))
  return (
    <HintLine href={BASE_VALUES_PATH} linkLabel={t('advanced.baseValues.change')} linkComponent={Link}>
      {shown.map(({ setting, textKey }, index) => (
        <Fragment key={textKey}>
          {index > 0 && ' · '}
          <BaseValue setting={setting} textKey={textKey} />
        </Fragment>
      ))}
      {shown.some(({ setting }) => setting.locations.some((slot) => slot.isSet)) && ` · ${t('advanced.baseValues.locationsDiffer')}`}
    </HintLine>
  )
}

/** One value in the words of its text, bold; «nicht angegeben» when the Betrieb set none. */
function BaseValue({ setting, textKey }: { setting: AreaSettingRead; textKey: string }) {
  const { t, i18n } = useTranslation()
  const { declaration, dealership } = setting
  const actsAs = declaration.whenNotSet === 'acts_as' ? declaration.actsAs : null
  const value = (dealership.isSet ? dealership.value : null) ?? actsAs
  return value ? (
    <Trans
      i18nKey={textKey}
      values={{ value: formatSettingValue(t, i18n.language, declaration, value), number: formatNumber(Number(value.number ?? 0)) }}
      components={{ b: <strong /> }}
    />
  ) : (
    <Trans i18nKey="advanced.baseValues.notSet" values={{ setting: settingLabel(t, declaration.key) }} components={{ b: <strong /> }} />
  )
}
