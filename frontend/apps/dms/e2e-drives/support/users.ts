// KAN-1010 criterion 1: a drive signs in as one of the test Betrieb's three users (KAN-962,
// ADR-310), with the password from the environment - a secret of the Claude Code environment and of
// Render's dms-staging, never in the repository. The addresses are scripts/seed_test_betrieb.py's.

export type DriveUser = 'manager' | 'seller' | 'technician'

const EMAIL_DOMAIN = 'testgarage.nexotec-staging.example'

export const USERS: Record<DriveUser, { email: string; passwordVariable: string; role: string }> = {
  manager: {
    email: `claude-geschaeftsfuehrer@${EMAIL_DOMAIN}`,
    passwordVariable: 'DMS_TEST_BETRIEB_MANAGER_PASSWORD',
    role: 'Geschäftsführer, Betriebs-Admin and service advisor',
  },
  seller: {
    email: `claude-verkauf@${EMAIL_DOMAIN}`,
    passwordVariable: 'DMS_TEST_BETRIEB_SELLER_PASSWORD',
    role: 'seller',
  },
  technician: {
    email: `claude-werkstatt@${EMAIL_DOMAIN}`,
    passwordVariable: 'DMS_TEST_BETRIEB_TECHNICIAN_PASSWORD',
    role: 'technician (the phone screens)',
  },
}

/** The user's password from the environment, or an Error naming the variable - never the value. */
export function passwordOf(user: DriveUser, env: Record<string, string | undefined>): string | Error {
  const variable = USERS[user].passwordVariable
  const value = env[variable]
  if (!value) {
    return new Error(
      `${variable} is not set: the drive signs in as the test Betrieb's ${user} with it ` +
        '(a secret of the Claude Code environment; README › Staging sign-in).',
    )
  }
  return value
}
