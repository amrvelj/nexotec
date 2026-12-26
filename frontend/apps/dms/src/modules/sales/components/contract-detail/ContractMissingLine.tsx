import { Fragment } from 'react'
import { Anchor, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'

/** One thing that keeps «Vertrag bestätigen» back, and the way to settle it. */
export interface ContractMissingItem {
  id: 'buyer' | 'doNotContact' | 'address' | 'vehicle' | 'price' | 'terms'
  /** Absent where this contract offers no way to settle it: then it is named, not a link. */
  onGo?: () => void
}

/**
 * KAN-1330 — what a pending contract still needs, on the page and all at once: until now it stood
 * only in the disabled button's hover text, one item at a time. Each item is a link to the place
 * that settles it. The contract is a record page, not a process, so this is a line under its
 * header and no process bar (ADR-378).
 */
export function ContractMissingLine({ items }: { items: ContractMissingItem[] }) {
  const { t } = useTranslation()
  if (items.length === 0) return null
  return (
    <Text size="sm" data-testid="contract-missing">
      {t('contractDetail.missing.title')}:{' '}
      {items.map((item, index) => (
        <Fragment key={item.id}>
          {index > 0 && ', '}
          {item.onGo ? (
            <Anchor component="button" type="button" inherit underline="always" onClick={item.onGo}>
              {t(`contractDetail.missing.${item.id}`)}
            </Anchor>
          ) : (
            t(`contractDetail.missing.${item.id}`)
          )}
        </Fragment>
      ))}
    </Text>
  )
}
