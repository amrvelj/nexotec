import { useEffect, useState } from 'react'
import { Alert, Anchor, Button, Card, FileButton, Group, Radio, Stack, Text, Title } from '@mantine/core'
import { Camera, Info, TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Navigate } from 'react-router-dom'
import { FormDialog, PhoneShell, PhoneSkeleton } from '@nexotec/ui-kit'
import { ApiError } from '../../../api/client'
import { useAuth } from '../../../auth/AuthContext'
import { formatDocumentTitle } from '../../../shared/documentTitle'
import { ProtectedRoute } from '../../../shared/routes/ProtectedRoute'
import { KeptSampleCard, megabytes } from '../handoverTrial/KeptSampleCard'
import { MAX_PART_BYTES } from '../handoverTrial/store'
import { SignatureField } from '../handoverTrial/SignatureField'
import { useHandoverTrial, type TrialProblem } from '../handoverTrial/useHandoverTrial'

const MAX_PHOTOS = 6
const STEPS = ['1', '2', '3', '4', '5']
// A start that hangs (bars, but no data) opens the page as one without reception does.
const PATIENCE_MS = 4000

/**
 * KAN-1777 (HO-14; ADR-408 (f)) — «Test: Übergabe ohne Empfang», a trial and no feature: does this
 * phone's browser keep an unsent handover? Reachable only by its address; removed once the result
 * is written.
 *
 * Every other screen needs the server to say who is signed in, so without reception the app only
 * ever shows the sign-in. This page asks once more: the server answers «signed out» → the sign-in,
 * as everywhere; no answer at all → the page opens with what the phone holds, and stays open when
 * the connection returns. What it sends then still needs the session.
 */
export function HandoverTrialPage() {
  const { t } = useTranslation()
  const { user, loading, entitlements, refresh } = useAuth()
  const [access, setAccess] = useState<'asking' | 'signedOut' | 'withoutSession'>('asking')
  useEffect(() => {
    if (user || access !== 'asking') return
    const slow = setTimeout(() => setAccess('withoutSession'), PATIENCE_MS)
    if (!loading) {
      refresh().catch((error: unknown) =>
        // Status 0 is no answer at all (`NoAnswerError`).
        setAccess(error instanceof ApiError && error.status >= 400 && error.status < 500 ? 'signedOut' : 'withoutSession'),
      )
    }
    return () => clearTimeout(slow)
  }, [user, loading, access, refresh])

  if (access === 'withoutSession') return <Trial />
  if (user && !entitlements.includes('sales')) return <Navigate to="/" replace />
  if (user || access === 'signedOut') {
    return (
      <ProtectedRoute shell="phone">
        <Trial />
      </ProtectedRoute>
    )
  }
  return <PhoneSkeleton label={t('common.loading')} />
}

function Trial() {
  const { t } = useTranslation()
  const trial = useHandoverTrial()
  const { samples, storage, steps, offlineReady, submitting, problem } = trial
  const [asked, setAsked] = useState(false)
  const [ended, setEnded] = useState(false)
  const shell = { title: t('handoverTrial.title'), documentTitle: formatDocumentTitle(t, t('handoverTrial.title')) }
  if (ended) {
    return (
      <PhoneShell {...shell}>
        <Text>{t('handoverTrial.end.done')}</Text>
      </PhoneShell>
    )
  }
  const lasting = storage?.lasting ?? 'unknown'
  return (
    <PhoneShell {...shell}>
      <Stack>
        <Text size="sm">{t('handoverTrial.intro')}</Text>
        <Alert color={offlineReady ? 'green' : 'yellow'} icon={<Info size={18} />}>
          {t(`handoverTrial.ready.${offlineReady ?? 'preparing'}`)}
        </Alert>
        {problem && <ProblemAlert problem={problem} />}
        <NewSample submitting={submitting} save={trial.save} />
        <Card withBorder>
          <Stack gap="sm">
            <Title order={3}>{t('handoverTrial.kept.title')}</Title>
            {samples?.length === 0 && <Text size="sm">{t('handoverTrial.kept.none')}</Text>}
            {samples?.map((sample) => <KeptSampleCard key={sample.id} sample={sample} />)}
            {storage && (
              <Text size="sm">
                {storage.used === undefined || storage.available === undefined
                  ? t('handoverTrial.kept.storageUnknown')
                  : t('handoverTrial.kept.storage', {
                      used: megabytes(storage.used), available: megabytes(storage.available),
                    })}{' '}
                {t(`handoverTrial.kept.lasting.${lasting}`)}
              </Text>
            )}
            <Button loading={submitting} onClick={() => void trial.send('button')}>{t('handoverTrial.send')}</Button>
          </Stack>
        </Card>
        <Card withBorder>
          <Stack>
            <Title order={3}>{t('handoverTrial.steps.title')}</Title>
            <Text size="sm">{t('handoverTrial.steps.hint')}</Text>
            {STEPS.map((step) => (
              <Radio.Group
                key={step}
                label={t(`handoverTrial.steps.${step}`)}
                value={step in steps ? (steps[step] ? 'yes' : 'no') : null}
                onChange={(value) => void trial.answer(step, value === 'yes')}
              >
                <Group mt="xs">
                  <Radio value="yes" disabled={!samples} label={t('handoverTrial.steps.yes')} />
                  <Radio value="no" disabled={!samples} label={t('handoverTrial.steps.no')} />
                </Group>
              </Radio.Group>
            ))}
            {trial.answersWaiting && <Text size="sm">{t('handoverTrial.steps.waiting')}</Text>}
          </Stack>
        </Card>
        <Button variant="default" onClick={() => setAsked(true)}>{t('handoverTrial.end.open')}</Button>
      </Stack>
      <FormDialog
        opened={asked}
        onClose={() => setAsked(false)}
        title={t('handoverTrial.end.open')}
        submitLabel={t('handoverTrial.end.confirm')}
        cancelLabel={t('common.cancel')}
        destructive
        submitting={submitting}
        onSubmit={async () => {
          if (await trial.end()) setEnded(true)
        }}
      >
        <Text size="sm">{t('handoverTrial.end.text')}</Text>
      </FormDialog>
    </PhoneShell>
  )
}

function ProblemAlert({ problem }: { problem: TrialProblem }) {
  const { t } = useTranslation()
  return (
    <Alert color="red" icon={<TriangleAlert size={18} />}>
      {t(`handoverTrial.problem.${problem.kind}`, { ...problem })}{' '}
      {problem.kind === 'signedOut' && <Anchor href="/login">{t('handoverTrial.problem.signIn')}</Anchor>}
    </Alert>
  )
}

function NewSample({
  submitting, save,
}: {
  submitting: boolean
  save: (photos: Blob[], buyer: Blob, seller: Blob) => Promise<boolean>
}) {
  const { t } = useTranslation()
  const [photos, setPhotos] = useState<Blob[]>([])
  const [buyer, setBuyer] = useState<Blob | null>(null)
  const [seller, setSeller] = useState<Blob | null>(null)
  const [missing, setMissing] = useState<'incomplete' | 'photoRefused' | null>(null)
  // A saved sample leaves empty fields behind for the next one.
  const [round, setRound] = useState(0)

  const addPhoto = async (file: File | null) => {
    if (!file) return
    if (file.size > MAX_PART_BYTES || photos.length === MAX_PHOTOS) return setMissing('photoRefused')
    // Its bytes at once: the file the camera hands over can be gone later.
    const photo = new Blob([await file.arrayBuffer()], { type: file.type })
    setMissing(null)
    setPhotos((taken) => [...taken, photo])
  }
  const submit = async () => {
    if (photos.length === 0 || !buyer || !seller) return setMissing('incomplete')
    setMissing(null)
    if (!(await save(photos, buyer, seller))) return
    setPhotos([])
    setBuyer(null)
    setSeller(null)
    setRound((before) => before + 1)
  }

  return (
    <Card withBorder>
      <Stack key={round}>
        <Title order={3}>{t('handoverTrial.create.title')}</Title>
        <Group justify="space-between">
          <Text size="sm">{t('handoverTrial.create.photos', { taken: photos.length, most: MAX_PHOTOS })}</Text>
          <FileButton accept="image/*" capture="environment" onChange={(file) => void addPhoto(file)}>
            {(props) => (
              <Button {...props} variant="default" leftSection={<Camera size={18} />}>
                {t('handoverTrial.create.photo')}
              </Button>
            )}
          </FileButton>
        </Group>
        <SignatureField label={t('handoverTrial.create.buyer')} onChange={setBuyer} />
        <SignatureField label={t('handoverTrial.create.seller')} onChange={setSeller} />
        {missing && <Text size="sm" c="red">{t(`handoverTrial.create.${missing}`)}</Text>}
        <Button loading={submitting} onClick={() => void submit()}>{t('handoverTrial.create.save')}</Button>
      </Stack>
    </Card>
  )
}
