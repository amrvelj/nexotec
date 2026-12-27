import { useCanWrite } from '../../../auth/useCanWrite'

/**
 * Whether the user may make a new valuation: it writes the valuation and, first, the configuration
 * its car is captured in (FR-C-14), so it takes both rights (KAN-1649), the two «+ Neu» ›
 * «Eintausch bewerten» asks (`layout/NewMenu.tsx`). «Neu bewerten» copies its predecessor without a
 * capture and asks `valuations` alone.
 */
export function useCanCreateValuation(): boolean {
  const writesValuations = useCanWrite('valuations')
  const writesConfigurations = useCanWrite('configurations')
  return writesValuations && writesConfigurations
}
