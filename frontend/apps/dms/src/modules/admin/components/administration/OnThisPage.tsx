import { useEffect } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { PageAnchors } from '@nexotec/ui-kit'

/**
 * «Auf dieser Seite» (KAN-910 criterion 25, artboard «Firmendaten»): the sections of a long page
 * as links to their anchors (the kit's `PageAnchors`). The list is the caller's, who leaves out a
 * section that is not shown. It also brings the section an address names into view — once it is
 * there, since the sections come with their data, and again when an earlier one appears and moves it.
 */
export function OnThisPage({ sections }: { sections: { id: string; label: string }[] }) {
  const { t } = useTranslation()
  const { hash, key, search } = useLocation()
  const target = hash.slice(1)
  const shown = sections.map((section) => section.id).join(' ')

  useEffect(() => {
    if (target && shown.split(' ').includes(target)) document.getElementById(target)?.scrollIntoView?.({ block: 'start' })
  }, [target, shown, key])

  return (
    <PageAnchors
      label={t('advanced.onThisPage')}
      anchors={sections.map((section) => ({ ...section, href: `${search}#${section.id}` }))}
      activeId={sections.some((section) => section.id === target) ? target : sections[0]?.id}
      linkComponent={Link}
    />
  )
}
