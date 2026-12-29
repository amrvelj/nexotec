import type { SalesContractRegistrationPointRead, SalesContractRegistrationRead } from '../../../../api/types'

/** The key of a point's name; which paper «Fahrzeugpapier zur Einlösung» is, the car says. */
export function pointLabelKey(code: SalesContractRegistrationPointRead['code'], paper: SalesContractRegistrationRead['paper']): string {
  return code === 'papers_in' && paper ? `contractDetail.registration.paper.${paper}` : `contractDetail.registration.point.${code}`
}
