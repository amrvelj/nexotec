import { useEffect } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { purple, radius, slate, typography } from '@nexotec/ui-kit'

export interface PageAnchor {
  /** The id of the section's element; the address's anchor. */
  id: string
  label: string
}

/**
 * «Auf dieser Seite» (KAN-910 criterion 25, artboard «Firmendaten»): the sections of a long page
 * as links to their anchors. The list is the caller's, who leaves out a section that is not
 * shown. It also brings the section an address names into view — once it is there, since the
 * sections come with their data, and again when an earlier one appears and moves it.
 */
export function OnThisPage({ anchors }: { anchors: PageAnchor[] }) {
  const { t } = useTranslation()
  const { hash, key, search } = useLocation()
  const target = hash.slice(1)
  const shown = anchors.map((anchor) => anchor.id).join(' ')

  useEffect(() => {
    if (target && shown.split(' ').includes(target)) document.getElementById(target)?.scrollIntoView?.({ block: 'start' })
  }, [target, shown, key])

  const current = anchors.some((anchor) => anchor.id === target) ? target : anchors[0]?.id
  return (
    <nav aria-label={t('advanced.onThisPage')}>
      <div
        aria-hidden="true"
        style={{
          padding: '0 10px 6px',
          fontSize: typography.microLabel.size,
          fontWeight: typography.microLabel.weight,
          letterSpacing: typography.microLabel.letterSpacing,
          textTransform: 'uppercase',
          color: slate[5],
        }}
      >
        {t('advanced.onThisPage')}
      </div>
      {anchors.map((anchor) => {
        const active = anchor.id === current
        return (
          <Link
            key={anchor.id}
            to={{ search, hash: anchor.id }}
            aria-current={active ? 'location' : undefined}
            style={{
              display: 'block',
              padding: '5px 10px',
              fontSize: 13,
              borderRadius: radius.sm,
              textDecoration: 'none',
              color: active ? purple[7] : slate[6],
              background: active ? purple[0] : undefined,
              fontWeight: active ? 600 : 400,
            }}
          >
            {anchor.label}
          </Link>
        )
      })}
    </nav>
  )
}
