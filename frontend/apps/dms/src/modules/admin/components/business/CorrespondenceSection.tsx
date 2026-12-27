import { useCallback } from 'react'
import { Select } from '@mantine/core'
import { Languages } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { DealershipRead, DealershipUpdate } from '../../../../api/types'
import { useFieldHint } from '../../../../shared/useFieldHint'
import { LANGUAGE_OPTIONS } from '../../../../i18n/languageEndonyms'
import { SectionCard } from './SectionCard'
import { useDealershipPatch } from './useDealershipPatch'
import { useRecordForm } from './useRecordForm'

type Language = DealershipRead['defaultCorrespondenceLanguage']

interface Form {
  language: Language
}

const toForm = (d: DealershipRead): Form => ({ language: d.defaultCorrespondenceLanguage })

/**
 * Adresse und Kontakt › Correspondence (KAN-841; Anto, 2026-11-27, option A): the
 * Betrieb's correspondence language, set here only. Documents, standard texts
 * and a contact without a language of their own follow it, and the planner's
 * starting-set entries that are still samples are renamed into it.
 */
export function CorrespondenceSection({ dealership }: { dealership: DealershipRead }) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const { form, set, dirty, markSaved, loaded } = useRecordForm(dealership, useCallback(toForm, []))
  const patch = useDealershipPatch(dealership.id)
  const changes: DealershipUpdate =
    form.language !== loaded.defaultCorrespondenceLanguage ? { defaultCorrespondenceLanguage: form.language } : {}

  return (
    <SectionCard
      title={t('business.correspondence.title')}
      icon={<Languages size={20} />}
      onSave={() => patch.save({ changes, version: loaded.version }, { onSuccess: (updated) => markSaved(updated) })}
      dirty={dirty && Object.keys(changes).length > 0}
      saving={patch.saving}
      error={patch.error}
      onDismissError={patch.clearError}
      saved={patch.saved}
    >
      <Select
        {...hint(t('business.correspondence.language'), t('business.correspondence.languageHint'))}
        // A correspondence language names itself, as a contact's does (KAN-343).
        data={LANGUAGE_OPTIONS}
        value={form.language}
        onChange={(value) => value && set('language', value as Language)}
        allowDeselect={false}
        maw={320}
      />
    </SectionCard>
  )
}
