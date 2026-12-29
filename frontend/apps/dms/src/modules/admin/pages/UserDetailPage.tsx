import { Alert, Stack, Text } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'
import { UserRound } from 'lucide-react'
import { Badge, DetailHeader, DetailTabs, useSetBreadcrumb } from '@nexotec/ui-kit'
import { api, ApiError } from '../../../api/client'
import type { UserAdminRead } from '../../../api/types'
import { PageLoading } from '../../../shared/PageLoading'
import { useAdministeredDealership } from '../../../shared/useAdministeredDealership'
import { useSearchParamsPatch } from '../../../shared/useSearchParamsPatch'
import { UserAvatar } from '../../../shared/UserAvatar'
import { UserAccessTab } from '../components/users/UserAccessTab'
import { useUserRowMenu } from '../components/users/useUserRowMenu'
import { USERS_PATH } from '../components/users/userPaths'
import { PersonWorkingTime } from '../components/workingTime/PersonWorkingTime'
import { personPatternsQuery } from '../components/workingTime/workingTimeQueries'
import { accessRoleLabel, displayUserStatus, userDisplayName, userStatusLabel, userStatusTone } from '../userOptions'

const isNotFound = (error: unknown) => error instanceof ApiError && error.status === 404

/**
 * Verwaltung › Betrieb › Benutzer › one user (KAN-1872; Z.10): the head with the list's row menu
 * (ADR-061), «Zugriff» and «Arbeitszeit» (`?tab=worktime`).
 *
 * Somebody of a sister Betrieb who works here too is no user of this one — `…/users/{id}` answers
 * 404 — but has working hours here. Then the page is their working time alone, under the name worktime
 * knows; only when it knows nobody either is there no such person.
 */
export function UserDetailPage() {
  const { t } = useTranslation()
  const { userId = '' } = useParams()
  const { dealershipId } = useAdministeredDealership()
  const [searchParams, patchUrl] = useSearchParamsPatch()
  const userQuery = useQuery({
    queryKey: ['users', dealershipId, userId],
    queryFn: () => api.get<UserAdminRead>(`/dealerships/${dealershipId}/users/${userId}`),
    enabled: dealershipId !== '' && userId !== '',
    retry: (count, error) => !(error instanceof ApiError) && count < 2,
  })
  const elsewhere = isNotFound(userQuery.error)
  const patterns = personPatternsQuery(dealershipId, userId)
  const member = useQuery({ ...patterns, enabled: patterns.enabled && elsewhere, retry: false })
  const menu = useUserRowMenu(dealershipId)

  const user = elsewhere ? undefined : userQuery.data
  const name = user ? userDisplayName(user) : elsewhere ? member.data?.userLabel : undefined
  // A page beneath a tab names itself: the menu's layout leaves its breadcrumb alone (KAN-910 criterion 16).
  useSetBreadcrumb([
    t('shell.nav.administration'),
    t('shell.nav.business'),
    { label: t('shell.nav.users'), href: USERS_PATH },
    ...(name ? [name] : []),
  ])

  if (name === undefined) {
    if (!userQuery.isError || (elsewhere && !member.isError)) return <PageLoading shape="record" />
    return (
      <Alert color="red" role="alert">
        {t(elsewhere && isNotFound(member.error) ? 'usersAdmin.detail.notFound' : 'usersAdmin.detail.loadError')}
      </Alert>
    )
  }

  const labels = { moreActions: t('common.moreActions') }
  const workingTimeTab = { id: 'worktime', label: t('usersAdmin.detail.tabs.workingTime') }
  if (!user) {
    return (
      <Stack gap="md">
        <DetailHeader
          entityMark={<UserRound size={28} />}
          title={name}
          businessKey=""
          line={
            <Text fz="sm" c="dimmed" mt={6}>
              {t('usersAdmin.detail.elsewhere')}
            </Text>
          }
          labels={labels}
        />
        <DetailTabs tabs={[workingTimeTab]} activeTab="worktime" onTabChange={() => {}} />
        <PersonWorkingTime dealershipId={dealershipId} userId={userId} cannotEnter={false} />
      </Stack>
    )
  }

  const tab = searchParams.get('tab') === 'worktime' ? 'worktime' : 'access'
  const status = displayUserStatus(user.status, user.invitationExpiresAt)
  const role = user.accessRoles.find((code) => code !== 'platform_admin')
  const superiorOf = menu.colleagues.data?.items.find((colleague) => colleague.id === user.lineManagerUserId)
  const superior = superiorOf ? userDisplayName(superiorOf) : null
  const groups = menu.groups(user)
  const edit = groups.edit?.find((action) => action.shortcut === 'edit')
  return (
    <Stack gap="md">
      <DetailHeader
        entityMark={
          user.hasPhoto ? (
            <UserAvatar photoPath={`/dealerships/${dealershipId}/users/${user.id}/photo`} hasPhoto version={user.version} name={name} size="lg" />
          ) : (
            <UserRound size={28} />
          )
        }
        title={name}
        businessKey={user.employeeNumber ?? ''}
        badges={
          <>
            {role && <Badge tone="purple">{accessRoleLabel(t, role)}</Badge>}
            {user.isDealerManager && <Badge tone="purple">{t('usersAdmin.managerBadge')}</Badge>}
            <Badge tone={userStatusTone(status)} dot>
              {userStatusLabel(t, status)}
            </Badge>
            {superior && <Badge tone="slate">{t('usersAdmin.detail.superior', { name: superior })}</Badge>}
          </>
        }
        // The row menu's own «Bearbeiten», with its state and reason.
        alternativeAction={edit}
        overflowActions={groups}
        labels={labels}
      />
      {menu.notices}
      <DetailTabs
        tabs={[{ id: 'access', label: t('usersAdmin.detail.tabs.access') }, workingTimeTab]}
        activeTab={tab}
        onTabChange={(next) => patchUrl({ tab: next === 'access' ? null : next })}
      />
      {tab === 'worktime' ? (
        <PersonWorkingTime
          dealershipId={dealershipId}
          userId={user.id}
          // Hours are entered for who is active or invited (platform's `is_active_user`).
          cannotEnter={user.status === 'suspended' || user.status === 'deactivated'}
        />
      ) : (
        <UserAccessTab user={user} superior={superior} locationName={(id) => menu.locations.data?.items.find((location) => location.id === id)?.name ?? '—'} />
      )}
      {menu.dialogs}
    </Stack>
  )
}
