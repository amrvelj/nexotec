import { useAuth } from './AuthContext'
import { readsScreen, type ModuleScreen } from './moduleScreens'

/**
 * KAN-872 — whether this user reads a module's screen in the active Betrieb. A page of another
 * module asks it before it reads from there, links there or offers an action that would. False too
 * when the Betrieb does not hold the module (the session leaves it out). Presentation only: the
 * API's own gates stay the authority.
 */
export function useReadsScreen(screen: ModuleScreen): boolean {
  return readsScreen(useAuth().readableModules, screen)
}
