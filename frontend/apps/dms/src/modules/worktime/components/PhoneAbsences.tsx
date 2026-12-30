import { Alert, Button, Card, Group, Skeleton, Stack, Text, Title, UnstyledButton } from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { slate } from '@nexotec/ui-kit'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { apiRefusalText } from '../../../shared/apiRefusal'
import { personAbsencesQuery } from '../absenceQueries'
import { periodText } from '../period'
import { AbsenceLabel } from './AbsenceLabel'
import { AbsenceStateBadge } from './AbsenceStateBadge'

/** «Meine Absenzen» on the phone (Z.13): the same list as `MyAbsences`, one under the other. A row opens the
 * absence, where it is changed or taken back. */
export function PhoneAbsences({ dealershipId, userId }: { dealershipId: string; userId: string }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const list = useQuery(personAbsencesQuery(dealershipId, userId))
  const title = t('worktime.mine.title')
  return (
    <Card withBorder radius="md" padding="md" component="section" aria-label={title}>
      <Title order={2} size="h5" c="dimmed" tt="uppercase" mb="xs">
        {title}
      </Title>
      {list.isLoading && <Skeleton height={120} />}
      {list.isError && (
        <Alert color="red" role="alert">
          <Stack gap="xs" align="flex-start">
            {apiRefusalText(t, list.error, 'worktime.loadError')}
            <Button size="sm" variant="default" onClick={() => void list.refetch()}>
              {t('common.retry')}
            </Button>
          </Stack>
        </Alert>
      )}
      {list.data?.items.length === 0 && <Text c="dimmed">{t('worktime.mine.empty')}</Text>}
      <Stack component="ul" gap={0} m={0} p={0} style={{ listStyle: 'none' }}>
        {list.data?.items.map((absence, index) => (
          <li key={absence.id}>
            <UnstyledButton
              component={Link}
              to={`?absence=${absence.id}`}
              display="block"
              py="sm"
              mih={44}
              style={index > 0 ? { borderTop: `1px solid ${slate[2]}` } : undefined}
            >
              <Group justify="space-between" gap="xs">
                <AbsenceLabel label={absence.category} approved={absence.state === 'approved'} />
                <Group gap={4}>
                  <AbsenceStateBadge absence={absence} />
                </Group>
              </Group>
              <Text fz="sm" c="dimmed" mt={4}>
                {periodText(t, absence, locale)}
                {absence.days !== null && ` · ${t('worktime.phone.dayCount', { count: Number(absence.days) })}`}
              </Text>
            </UnstyledButton>
          </li>
        ))}
      </Stack>
    </Card>
  )
}
