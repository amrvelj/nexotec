let userId: string | null = null

/** Said by `AuthContext` alone, before the new session is drawn. */
export function setSignedInUser(id: string | null): void {
  userId = id
}

/**
 * Whose cookie a request sent now travels with (KAN-1655). `useAuth()` says who a component was drawn for; one
 * that is just being taken down still holds the user before.
 */
export const signedInUserId = (): string | null => userId
