import { Alert, Button, Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'

/** An order that stays on screen though it could not be read again, with what is typed (KAN-1689): it says so
 * and offers to read it once more. */
export function OrderNotReadAgain({ loading, onReload }: { loading: boolean; onReload: () => void }) {
  const { t } = useTranslation()
  return (
    <Alert color="red" role="alert" title={t('serviceOrderPage.notReadAgain.title')} data-testid="order-not-read-again">
      <Stack gap="xs" align="flex-start">
        <span>{t('serviceOrderPage.notReadAgain.body')}</span>
        <Button size="xs" variant="default" loading={loading} onClick={onReload}>
          {t('serviceOrder.reload')}
        </Button>
      </Stack>
    </Alert>
  )
}
