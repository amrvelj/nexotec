import { Fragment, type ReactNode } from 'react'
import { Alert, Button, Center, Loader, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { useCommissioning } from './useCommissioning'

/**
 * Around every Verwaltung screen (KAN-914): with a Betrieb chosen the screens wait for its modules and
 * its status — which tabs there are, and whether a change needs a reason, follow them. A Betrieb per
 * mount: what was typed for one is never saved to another.
 */
export function CommissioningGate({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const { chosen, entitlements, status, failed, retry } = useCommissioning()
  if (!chosen) return <Fragment key="own">{children}</Fragment>
  if (entitlements !== undefined && status !== undefined) return <Fragment key={chosen.id}>{children}</Fragment>
  if (!failed) {
    return (
      <Center h={240}>
        <Loader />
      </Center>
    )
  }
  return (
    <Alert color="red" role="alert">
      <Stack gap="sm" align="flex-start">
        <Text fz="sm">{t('shell.commissioning.loadError', { name: chosen.name })}</Text>
        <Button size="xs" variant="default" onClick={retry}>
          {t('common.retry')}
        </Button>
      </Stack>
    </Alert>
  )
}
