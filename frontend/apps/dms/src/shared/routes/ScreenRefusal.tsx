import type { ReactNode } from 'react'
import { Box, Button, Stack, Text } from '@mantine/core'
import { ShieldAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { PageTitle, slate } from '@nexotec/ui-kit'

/** The one page a user sees at an address he may not open (KAN-910, KAN-872): what it is, who can
 * change it, and the way to the Dashboard — never an empty screen, never a silent redirect.
 * `whom`: the people to ask, where the page knows them (KAN-914). `actions`: other ways on than the Dashboard,
 * where that is no way out (KAN-1706). */
export function ScreenRefusal({
  title,
  body,
  whom,
  actions,
  testId,
}: {
  title: string
  body: string
  whom?: ReactNode
  actions?: ReactNode
  testId: string
}) {
  const { t } = useTranslation()
  return (
    <Stack align="center" gap="sm" py={64} maw={520} mx="auto" ta="center" data-testid={testId}>
      <ShieldAlert size={28} color={slate[4]} aria-hidden="true" />
      <PageTitle>{title}</PageTitle>
      <Text c="dimmed" size="sm">
        {body}
      </Text>
      {whom}
      <Box mt="sm">
        {actions ?? (
          <Button component={Link} to="/">
            {t('shell.administrationRefusal.toDashboard')}
          </Button>
        )}
      </Box>
    </Stack>
  )
}
