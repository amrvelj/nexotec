import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useOverlay, PrimaryActionButton } from '@nexotec/ui-kit'
import { ConfiguratorOverlay } from '../../vehicle'
import { useOpenOnCreateRequest } from '../../../shared/createRequest'
import { useCanCreateValuation } from '../hooks/useCanCreateValuation'

/**
 * C-F (KAN-10, FR-C-14) — "From the Valuation list, New valuation": the
 * configurator opens as an overlay over the list (ADR-059), **`record` mode
 * only**. The captured configuration then travels to `/valuations/new`,
 * whose dialog opens prefilled with it. Not drawn for a role that may not make one (KAN-1649).
 */
export function NewValuationButton({ answersCreateRequest = false }: { answersCreateRequest?: boolean } = {}) {
  const { t } = useTranslation()
  const overlay = useOverlay()
  const navigate = useNavigate()
  const canCreate = useCanCreateValuation()

  const open = () =>
    overlay.push({
      key: 'configurator-new-valuation',
      content: (
        <ConfiguratorOverlay
          allowedModes={['record']}
          onCommitted={(configuration) => {
            overlay.pop()
            navigate('/valuations/new', { state: { configuration } })
          }}
          onClose={() => overlay.pop()}
        />
      ),
    })

  // KAN-1259: «+ Neu» › «Eintausch bewerten» opens this same flow on the list.
  // The list renders this button twice (header, empty state); the header's answers.
  useOpenOnCreateRequest(open, answersCreateRequest && canCreate)

  if (!canCreate) return null

  return <PrimaryActionButton onClick={open}>{t('valuationsList.newValuation')}</PrimaryActionButton>
}
