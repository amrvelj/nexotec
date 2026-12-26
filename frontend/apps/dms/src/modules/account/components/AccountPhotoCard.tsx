import { useState } from 'react'
import { Alert, Button, Card, FileInput, Group, Stack, Text } from '@mantine/core'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../../api/client'
import { useAuth } from '../../../auth/AuthContext'
import type { MeRead } from '../../../api/types'
import { useFieldHint } from '../../../hooks/useFieldHint'
import { ME_KEY } from '../accountKeys'
import { apiRefusalText } from '../../../utils/apiRefusal'
import { useMissingFields } from '../../../shared/useMissingFields'
import { UserAvatar } from '../../../components/users/UserAvatar'

/**
 * KAN-401 — My account › Profile: the user's own photo, the same one the
 * manager sets on the Users screen (PNG or JPEG, at most 5 MiB, in the
 * object store). An upload or a removal stands on its own and moves the
 * record's version on; `onWritten` hands the new record to the profile
 * form, so its own save does not meet a stale version.
 */
export function AccountPhotoCard({ me, onWritten }: { me: MeRead; onWritten: (data: MeRead) => void }) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const queryClient = useQueryClient()
  const { refresh } = useAuth()
  const [file, setFile] = useState<File | null>(null)
  const [error, setError] = useState<string | null>(null)
  // KAN-868: «Hochladen» without a file says so beside the field and sends nothing.
  const missing = useMissingFields({ file: file ? undefined : t('common.fileMissing') })
  const done = (data: MeRead) => {
    queryClient.setQueryData(ME_KEY, data)
    onWritten(data)
    setError(null)
    setFile(null)
    missing.reset()
    // The session record carries `hasPhoto` and the version (KAN-401): re-read
    // it, so the sidebar's account card shows the new photo at once.
    void refresh().catch(() => undefined)
  }
  const fail = (err: unknown) => setError(apiRefusalText(t, err, 'account.photo.failed'))
  const upload = useMutation({
    mutationFn: (chosen: File) => api.putBinary<MeRead>('/me/photo', chosen, chosen.type, { 'If-Match': String(me.version) }),
    onSuccess: done,
    onError: fail,
  })
  const remove = useMutation({
    mutationFn: () => api.delete<MeRead>('/me/photo', { 'If-Match': String(me.version) }),
    onSuccess: done,
    onError: fail,
  })
  const name = `${me.firstName} ${me.lastName}`.trim()

  return (
    <Card withBorder radius="md" padding="lg">
      <Stack gap="md">
        <Text fw={600} size="sm">
          {t('account.photo.title')}
        </Text>
        {error && (
          <Alert color="red" role="alert">
            {error}
          </Alert>
        )}
        <Group align="flex-end">
          <UserAvatar photoPath="/me/photo" hasPhoto={me.hasPhoto ?? false} version={me.version} name={name} size="xl" />
          <FileInput {...hint(t('account.photo.choose'), t('account.photo.hint'))}
            style={{ flex: 1 }}
            accept="image/png,image/jpeg"
            value={file}
            onChange={setFile}
            error={missing.error('file')}
            clearable
          />
          <Button
            disabled={upload.isPending}
            loading={upload.isPending}
            onClick={() => {
              if (missing.guard() && file) upload.mutate(file)
            }}
          >
            {t('account.photo.upload')}
          </Button>
          {me.hasPhoto && (
            <Button variant="subtle" color="red" disabled={remove.isPending} onClick={() => remove.mutate()}>
              {t('account.photo.remove')}
            </Button>
          )}
        </Group>
      </Stack>
    </Card>
  )
}
