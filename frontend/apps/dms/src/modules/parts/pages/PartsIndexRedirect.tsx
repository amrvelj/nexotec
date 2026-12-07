import { Navigate } from 'react-router-dom'
import { partsTabPath } from '../partsOptions'

/** `/parts` opens the first tab that has shipped, the articles (KAN-963). */
export function PartsIndexRedirect() {
  return <Navigate to={partsTabPath('articles')} replace />
}
