import { useState, type ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AuthProvider, useAuth } from '../auth/AuthContext'
import { userMirrorKey } from '../shared/persistedPreferenceStorage'

/** The fake backend's default user (`/auth/me` in fakeBackend.ts). */
export const TEST_USER_ID = 'user-1'

/** Where this browser keeps the default user's copy of a preference (KAN-1655): the key names whose it is. */
export const mirrorKey = (storageKey: string, userId = TEST_USER_ID) => userMirrorKey(storageKey, userId)

/** For a hook or component tested without `renderWithProviders`: draws its children once the user is known. */
export function SignedIn({ children }: { children: ReactNode }) {
  const [queryClient] = useState(() => new QueryClient())
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <OnceKnown>{children}</OnceKnown>
      </AuthProvider>
    </QueryClientProvider>
  )
}

function OnceKnown({ children }: { children: ReactNode }) {
  return useAuth().user ? <>{children}</> : null
}
