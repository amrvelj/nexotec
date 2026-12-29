import type { ReactNode } from 'react'
import { Card, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { FieldGrid, SpecValue } from '@nexotec/ui-kit'
import type { UserAdminRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatDateOnly, formatDateTime } from '../../../../shared/format'
import { accessRoleLabel, accessRoleSummary, employmentStatusLabel, userRoleLabel } from '../../userOptions'

/**
 * A user's tab «Zugriff» (KAN-1872): what the user may do here, who they are and where they work, read
 * only. All of it is changed in the one user form («Bearbeiten» in the header).
 */
export function UserAccessTab({
  user,
  locationName,
  superior,
}: {
  user: UserAdminRead
  locationName: (id: string | null | undefined) => string
  superior: string | null
}) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [primary, ...additional] = user.accessRoles.filter((role) => role !== 'platform_admin')
  const day = (value: string | null | undefined) => (value ? formatDateOnly(value, locale) : null)
  const section = (title: string, facts: [string, ReactNode][], note?: string) => (
    <Card withBorder radius="md" padding="lg" component="section" aria-label={title}>
      <Text component="h2" fw={600} fz="lg" m={0} mb="md">
        {title}
      </Text>
      <FieldGrid>
        {facts.map(([label, value]) => (
          <SpecValue key={label} label={label} value={value || '—'} />
        ))}
      </FieldGrid>
      {note && (
        <Text fz="sm" c="dimmed" mt="md">
          {note}
        </Text>
      )}
    </Card>
  )
  const role = (code: (typeof user.accessRoles)[number]) => (
    <div key={code}>
      {accessRoleLabel(t, code)}
      <Text fz="xs" c="dimmed">
        {accessRoleSummary(t, code)}
      </Text>
    </div>
  )

  const alsoRoles = additional.length > 0 && <Stack gap="xs">{additional.map(role)}</Stack>

  return (
    <Stack gap="md">
      {section(
        t('usersAdmin.form.sections.access'),
        [
          [t('usersAdmin.fields.primaryRole'), primary && role(primary)],
          [t('usersAdmin.fields.alsoHasAccessTo'), alsoRoles],
          [t('usersAdmin.columns.manager'), t(user.isDealerManager ? 'common.yes' : 'common.no')],
          [t('usersAdmin.columns.otherDealerships'), user.otherDealershipNames?.join(', ')],
          [t('usersAdmin.columns.validFrom'), day(user.validFrom)],
          [t('usersAdmin.columns.validTo'), day(user.validTo)],
          [t('usersAdmin.columns.lastLogin'), user.lastLoginAt && formatDateTime(user.lastLoginAt, locale)],
        ],
        t('usersAdmin.accessRoleReadNote'),
      )}
      {section(t('usersAdmin.form.sections.organisation'), [
        [t('usersAdmin.columns.jobTitle'), userRoleLabel(t, user.role)],
        [t('usersAdmin.columns.department'), user.department],
        [t('usersAdmin.columns.lineManager'), superior],
        [t('usersAdmin.columns.employmentStatus'), employmentStatusLabel(t, user.employmentStatus)],
        [t('usersAdmin.columns.primaryLocation'), user.primaryLocationId && locationName(user.primaryLocationId)],
        [t('usersAdmin.columns.additionalLocations'), (user.additionalLocationIds ?? []).map(locationName).join(', ')],
        [t('usersAdmin.columns.employeeNumber'), user.employeeNumber],
      ])}
      {section(t('usersAdmin.detail.contact'), [
        [t('usersAdmin.columns.email'), user.email],
        [t('usersAdmin.columns.mobile'), user.phone],
        [t('usersAdmin.columns.directDial'), user.directDial],
      ])}
    </Stack>
  )
}
