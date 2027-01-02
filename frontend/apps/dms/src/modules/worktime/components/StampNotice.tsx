import { Button, Group, List, Modal, Stack } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { submitShortcut, useHoldWhileSending } from '@nexotec/ui-kit'
import { api } from '../../../api/client'
import { RefusalAlert } from '../../../shared/RefusalAlert'
import { useSave } from '../../../shared/useSave'
import { worktimePath } from '../absenceQueries'

const LINES = ['recorded', 'noPlace', 'whoSees'] as const

/** What a stamp records (Z-RULE-5), said once, after the person's first «Kommen». «Verstanden» keeps that it was read;
 * closed any other way it comes again with the next «Kommen». */
export function StampNotice({ dealershipId, onClose }: { dealershipId: string; onClose: () => void }) {
  const { t } = useTranslation()
  const { refusal, reloadLabel, submitting, submit } = useSave('shell.stamp.times.failed')
  const held = useHoldWhileSending({ opened: true, submitting, onClose })
  const understood = () =>
    submit(async () => {
      await api.post(`${worktimePath(dealershipId)}/my-stamp/notice`)
      onClose()
    })
  return (
    <Modal opened onClose={held.close} closeButtonProps={held.closeButtonProps} title={t('shell.stamp.notice.title')} onKeyDown={submitShortcut(understood, submitting)}>
      <Stack gap="md">
        <List spacing="xs" fz="sm" pl="md" style={{ listStylePosition: 'outside' }}>
          {LINES.map((line) => (
            <List.Item key={line}>{t(`shell.stamp.notice.${line}`)}</List.Item>
          ))}
        </List>
        <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={held.close} />
        {held.noAnswer}
        <Group justify="flex-end">
          <Button data-autofocus loading={submitting} onClick={understood}>
            {t('shell.stamp.notice.understood')}
          </Button>
        </Group>
      </Stack>
    </Modal>
  )
}
