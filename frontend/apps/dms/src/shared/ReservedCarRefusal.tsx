import { Anchor } from '@mantine/core'
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ApiError } from '../api/client'
import { useReadsScreen } from '../auth/useReadsScreen'
import { apiRefusalText } from './apiRefusal'

interface ReservedCarRefusalProps {
  error: unknown
  fallbackKey: string
  /** The screen's own sentence for a car another contract holds: `{{contractNumber}}`, and the same key
   * with `_unnamed` for a contract whose number is not known. */
  reservedKey?: string
}

/** A refused write of a contract in words (KAN-1588; Anto, 24.12.2026). When another contract holds the
 * car, its number opens that contract for a role that may read contracts; every other refusal is said as
 * anywhere else. */
export function ReservedCarRefusal({ error, fallbackKey, reservedKey = 'apiRefusal.reasons.vehicle_reserved' }: ReservedCarRefusalProps) {
  const { t } = useTranslation()
  const readsSales = useReadsScreen('/sales')
  const { reason, reservedByContractId: id, reservedByContractNumber: number } = (error instanceof ApiError && error.details) || {}
  if (reason !== 'vehicle_reserved') return <>{apiRefusalText(t, error, fallbackKey)}</>
  if (typeof number !== 'string') return <>{t(reservedKey, { context: 'unnamed' })}</>
  if (typeof id !== 'string' || !readsSales) return <>{t(reservedKey, { contractNumber: number })}</>
  return (
    <Trans
      i18nKey={reservedKey}
      values={{ contractNumber: `<holder>${number}</holder>` }}
      components={{ holder: <Anchor component={Link} to={`/sales/contracts/${id}`} inherit underline="always" /> }}
    />
  )
}
