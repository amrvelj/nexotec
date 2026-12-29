import { useCallback, useState } from 'react'
import { Alert } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import type { RowMenuGroups } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../../api/client'
import type { LocationList, OwnershipTransfersRead, UserAdminRead, UserDeactivatedRead, UserPage, UserUpdate } from '../../../../api/types'
import { useAuth } from '../../../../auth/AuthContext'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { closeOnly } from '../../../../shared/closeOnly'
import { formatDateOnly, todayLocalIsoDate } from '../../../../shared/format'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { ownedGroupLabel, refusalText, userDisplayName } from '../../userOptions'
import { workingTimeKey } from '../workingTime/workingTimeQueries'
import { UserDeactivateDialog } from './UserDeactivateDialog'
import { UserFormDialog } from './UserFormDialog'
import { buildUserRowMenu } from './userRowMenu'

export const USERS_PATH = '/administration/business/users'
export const userPath = (userId: string) => `${USERS_PATH}/${userId}`

/**
 * What can be done to a user, with the dialogs it opens and what is said about it (ADR-061): the
 * Users list and the user's own page both run it. `enabled` false: the list is refused, so the
 * pickers' data is not asked for either.
 */
export function useUserRowMenu(dealershipId: string, { enabled = true }: { enabled?: boolean } = {}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const { user: me } = useAuth()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [actionError, setActionError] = useState<string | null>(null)
  const [actionNotice, setActionNotice] = useState<string | null>(null)
  const [form, setForm] = useState<{ user: UserAdminRead | null } | null>(null) // without a user: an invitation
  // The reassignment dialog: deactivating a user, or handing over what a
  // (deactivated) user still owns — the retry after a module failed.
  const [reassigning, setReassigning] = useState<{ user: UserAdminRead; mode: 'deactivate' | 'transfer' } | null>(null)
  const resendKey = useIdempotencyKey()

  // The pickers' data: the Betrieb's sites and its people (line manager,
  // the receivers of a leaver's records).
  const locations = useQuery({
    queryKey: ['users', dealershipId, 'locations'],
    queryFn: () => api.get<LocationList>(`/dealerships/${dealershipId}/locations`),
    enabled: dealershipId !== '' && enabled,
  })
  const colleagues = useQuery({
    queryKey: ['users', dealershipId, 'colleagues'],
    // Every person of the Betrieb, page by page: the line-manager picker and
    // the receivers of a leaver's records must not stop at the first page.
    queryFn: async () => {
      const items: UserAdminRead[] = []
      let cursor: string | null = null
      do {
        const page: UserPage = await api.get<UserPage>(
          `/dealerships/${dealershipId}/users?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`,
        )
        items.push(...page.items)
        cursor = page.nextCursor ?? null
      } while (cursor)
      return { items }
    },
    enabled: dealershipId !== '' && enabled,
  })

  // The working time too: a person's location decides which fixed breaks are taken off.
  const invalidate = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ['users', dealershipId] }),
      queryClient.invalidateQueries({ queryKey: workingTimeKey(dealershipId) }),
    ])

  const say = (err: unknown, fallbackKey: string) => {
    // A refusal with a reason code (the last-manager rule) in the UI language;
    // one without says the action failed in the action's own words (KAN-437).
    setActionError(refusalText(t, err, fallbackKey))
    if (err instanceof ApiError && err.status === 409) void invalidate()
  }

  const resendInvitation = async (user: UserAdminRead) => {
    setActionError(null)
    try {
      const path = `/dealerships/${dealershipId}/users/${user.id}/invitations`
      await api.post(path, undefined, resendKey.headers([path]))
      resendKey.renew()
      await invalidate()
    } catch (err) {
      say(err, 'usersAdmin.actions.resendFailed')
    }
  }

  const setStatus = async (user: UserAdminRead, status: 'active' | 'suspended') => {
    setActionError(null)
    try {
      // A reactivation after a termination brings the employment back too, and
      // one after an expired window clears it — the nightly job would otherwise
      // deactivate the person again that night (KAN-200 lifecycle).
      const expired = user.validTo !== null && user.validTo !== undefined && user.validTo < todayLocalIsoDate()
      const body: UserUpdate =
        status === 'active'
          ? {
              status,
              ...(user.employmentStatus === 'terminated' ? { employmentStatus: 'active' as const } : {}),
              ...(expired ? { validTo: null } : {}),
            }
          : { status }
      await api.patch<UserAdminRead>(`/dealerships/${dealershipId}/users/${user.id}`, body, { 'If-Match': String(user.version) })
      // FR-A-12: an end date is never dropped silently — the manager is told,
      // and sets the new one in the edit dialog.
      if (status === 'active' && expired) setActionNotice(t('usersAdmin.actions.validToCleared', { name: userDisplayName(user), date: formatDateOnly(user.validTo!, locale) }))
      await invalidate()
    } catch (err) {
      say(err, 'usersAdmin.actions.statusFailed')
    }
  }

  const onReassigned = async (result: UserDeactivatedRead | OwnershipTransfersRead, mode: 'deactivate' | 'transfer') => {
    setReassigning(closeOnly(reassigning))
    // A module that failed leaves its records with the person: said here, with
    // the retry at hand (the row menu's hand-over). The reason is a stable
    // code (`module_failed`, or the module's own refusal), never an exception.
    if (result.failed && result.failed.length > 0) {
      const groups = result.failed
        .map((f) => `${ownedGroupLabel(t, f.module, f.group)} (${t([`usersAdmin.failureReason.${f.reason}`, 'usersAdmin.failureReason.module_failed'])})`)
        .join('; ')
      setActionError(t(mode === 'deactivate' ? 'usersAdmin.actions.handOverFailedAfterDeactivation' : 'usersAdmin.actions.handOverFailed', { groups }))
    }
    await invalidate()
  }

  const edit = useCallback((user: UserAdminRead) => setForm({ user }), [])

  const groups = (user: UserAdminRead): RowMenuGroups =>
    buildUserRowMenu(
      t,
      user,
      {
        onOpen: () => navigate(userPath(user.id)),
        onEdit: () => edit(user),
        onResendInvitation: () => void resendInvitation(user),
        onSuspend: () => void setStatus(user, 'suspended'),
        onReactivate: () => void setStatus(user, 'active'),
        onHandOver: () => setReassigning({ user, mode: 'transfer' }),
        onDeactivate: () => setReassigning({ user, mode: 'deactivate' }),
      },
      { isSelf: user.id === me?.id },
    )

  const notices = (
    <>
      {actionError && (
        <Alert color="red" role="alert" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setActionError(null)}>
          {actionError}
        </Alert>
      )}
      {actionNotice && (
        <Alert color="yellow" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setActionNotice(null)}>
          {actionNotice}
        </Alert>
      )}
    </>
  )

  const dialogs = (
    <>
      <UserFormDialog
        opened={form !== null}
        onClose={() => setForm(closeOnly(form))}
        dealershipId={dealershipId}
        user={form?.user ?? null}
        locations={locations.data?.items ?? []}
        colleagues={colleagues.data?.items ?? []}
        selfId={me?.id ?? ''}
        onSaved={() => {
          setForm(closeOnly(form))
          void invalidate()
        }}
        onMembershipsChanged={() => void invalidate()}
      />
      <UserDeactivateDialog
        opened={reassigning !== null}
        onClose={() => setReassigning(closeOnly(reassigning))}
        dealershipId={dealershipId}
        user={reassigning?.user ?? null}
        mode={reassigning?.mode ?? 'deactivate'}
        colleagues={colleagues.data?.items ?? []}
        onDone={(result) => void onReassigned(result, reassigning?.mode ?? 'deactivate')}
      />
    </>
  )

  return { locations, colleagues, groups, edit, invite: () => setForm({ user: null }), notices, dialogs }
}
