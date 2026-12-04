import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'

/**
 * KAN-924 — the browser tab names the screen and the product, in the UI
 * language: «Lagerbestand · Nexotec». The one formatter; the signed-in shells
 * hand it to the kit (`AppShell`'s and `PhoneShell`'s `documentTitle`, from the
 * breadcrumb's last segment), a screen outside them calls `useDocumentTitle`.
 * `index.html` says «Nexotec» until the app has painted.
 */
export function formatDocumentTitle(t: TFunction, page: string | null | undefined): string {
  return page ? t('shell.documentTitle', { page }) : t('shell.productName')
}

/** For a screen outside the signed-in shells (the sign-in, the legal pages). */
export function useDocumentTitle(page: string | null | undefined): void {
  const { t } = useTranslation()
  const title = formatDocumentTitle(t, page)
  useEffect(() => {
    document.title = title
  }, [title])
}
