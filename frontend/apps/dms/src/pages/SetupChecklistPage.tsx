import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Alert, Button, Group, Paper, Skeleton, Stack, Table, Text, Title } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Badge, FormDialog, PageTitle, useSetBreadcrumb } from '@nexotec/ui-kit'
import { api } from '../api/client'
import type { ActivationRead, CurrentLegalDocuments, LegalDocumentRead, SetupChecklistRead } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { LegalDocumentsToAccept } from '../components/setup/LegalDocumentsToAccept'
import { useAdministeredDealership } from '../shared/useAdministeredDealership'
import { apiRefusalText } from '../utils/apiRefusal'
import { useMissingFields } from '../shared/useMissingFields'
import { checklistItemDescription, checklistItemTitle } from '../utils/checklistItem'

export const setupChecklistKey = (dealershipId: string) => ['setup-checklist', dealershipId]

/**
 * Dealer Administration › Setup (KAN-214; D-A-21, FR-A-26, FR-A-34,
 * FR-A-39). The manager's first screen until «Betrieb aktivieren»: every
 * item that applies to the Betrieb's entitlements, derived from its own data
 * (never ticked here), what it blocks and a link to the screen that
 * completes it; then activation with the ToS / DPA acceptance and the
 * number-range freeze warning. After activation the same list shows which
 * prerequisite is broken, since only its own action is blocked then.
 *
 * KAN-1267 (ADR-380 (10); Anto, 2026-12-10, «Only what a document needs»):
 * activation waits only for the items marked `requiredForActivation` (VAT,
 * bank account, number ranges, a labour rate). Every other open item is a
 * reminder: «Kann warten» while the Betrieb is set up, listed with its link
 * above «Betrieb aktivieren» and, once active, under the notice; each says
 * what it blocks after activation, or that it blocks nothing.
 */
export function SetupChecklistPage() {
  const { t, i18n } = useTranslation()
  useSetBreadcrumb([t('shell.nav.administration'), t('setup.title')])
  const { dealershipId } = useAdministeredDealership()
  const [activating, setActivating] = useState(false)

  const checklist = useQuery({
    queryKey: [...setupChecklistKey(dealershipId), i18n.language],
    queryFn: () =>
      api.get<SetupChecklistRead>(`/dealerships/${dealershipId}/setup-checklist`, { 'Accept-Language': i18n.language }),
    enabled: dealershipId !== '',
  })
  const data = checklist.data
  const pending = data?.status === 'pending_onboarding'
  const reminders = (data?.items ?? []).filter((item) => !item.complete && !item.requiredForActivation)

  return (
    <Stack gap="md">
      <div>
        <PageTitle>{t('setup.title')}</PageTitle>
        <Text c="dimmed" fz="sm">
          {t('setup.subtitle')}
        </Text>
      </div>
      {checklist.isError && (
        <Alert color="red" role="alert">
          {apiRefusalText(t, checklist.error, 'setup.loadError')}
        </Alert>
      )}
      {checklist.isLoading && <Skeleton height={320} radius="md" />}
      {data && (
        <>
          <Alert color={pending ? 'yellow' : 'green'} variant="light">
            {pending ? t('setup.pendingNotice') : t('setup.activeNotice')}
          </Alert>
          {!pending && <OpenReminders items={reminders} />}
          <Paper withBorder radius="md">
            <Table striped aria-label={t('setup.itemsTitle')}>
              <Table.Tbody>
                {data.items.map((item) => (
                  <Table.Tr key={item.code}>
                    <Table.Td>
                      <Text fw={600}>{checklistItemTitle(t, item.code)}</Text>
                      <Text fz="sm" c="dimmed">
                        {checklistItemDescription(t, item.code)}
                      </Text>
                      <Text fz="xs" c="dimmed">
                        {pending && item.requiredForActivation
                          ? t('setup.blocks.activation')
                          : item.blocks
                            ? t(`setup.blocks.${item.blocks}`)
                            : item.refusesItsUse
                              ? t('setup.blocks.ownUse')
                              : t('setup.blocks.nothing')}
                      </Text>
                    </Table.Td>
                    <Table.Td w={120}>
                      {item.complete ? (
                        <Badge tone="success" dot>
                          {t('setup.complete')}
                        </Badge>
                      ) : pending && !item.requiredForActivation ? (
                        <Badge tone="informational" dot>
                          {t('setup.canWait')}
                        </Badge>
                      ) : (
                        <Badge tone="warning" dot>
                          {t('setup.missing')}
                        </Badge>
                      )}
                    </Table.Td>
                    <Table.Td w={110}>
                      <Button component={Link} to={item.link} size="xs" variant="subtle">
                        {t('setup.open')}
                      </Button>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Paper>
          {pending && (
            <Paper withBorder radius="md" p="md">
              <Stack gap="sm">
                <Title order={4}>{t('setup.legal.title')}</Title>
                <Text fz="sm">{t('setup.legal.intro')}</Text>
                {data.legalAcceptance.documents.length === 0 ? (
                  <Text fz="sm" c="dimmed">
                    {t('setup.legal.accepted')}
                  </Text>
                ) : (
                  <Group gap="xs">
                    <Text fz="sm">{t('setup.legal.due')}:</Text>
                    {data.legalAcceptance.documents.map((document) => (
                      <Badge key={document.id} tone="informational">
                        {`${t(`setup.documentTypes.${document.documentType}`)} · ${t('setup.legal.version', { version: document.version })}`}
                      </Badge>
                    ))}
                  </Group>
                )}
                {!data.legalDocumentsFinal && (
                  <Alert color="yellow" variant="light">
                    {t('setup.legal.notFinal')}
                  </Alert>
                )}
                <OpenReminders items={reminders} />
                <Group justify="flex-end">
                  {!data.readyForActivation && (
                    <Text fz="sm" c="dimmed">
                      {t('setup.activate.incomplete')}
                    </Text>
                  )}
                  <Button disabled={!data.readyForActivation || !data.legalDocumentsFinal} onClick={() => setActivating(true)}>
                    {t('setup.activate.button')}
                  </Button>
                </Group>
              </Stack>
            </Paper>
          )}
          <ActivationDialog
            opened={activating}
            onClose={() => setActivating(false)}
            dealershipId={dealershipId}
            checklist={data}
          />
        </>
      )}
    </Stack>
  )
}

/** KAN-1267: the open reminders, each with the link that completes it. */
function OpenReminders({ items }: { items: SetupChecklistRead['items'] }) {
  const { t } = useTranslation()
  if (items.length === 0) return null
  return (
    // A section, not an alert: a reminder is no urgent announcement.
    <Paper component="section" withBorder radius="md" p="sm" aria-label={t('setup.reminders.title')}>
      <Stack gap={4}>
        <Text fw={600} fz="sm">
          {t('setup.reminders.title')}
        </Text>
        <Text fz="sm">{t('setup.reminders.intro')}</Text>
        {items.map((item) => (
          <Group key={item.code} gap="xs" wrap="nowrap">
            <Text fz="sm" fw={600}>
              {checklistItemTitle(t, item.code)}
            </Text>
            <Button component={Link} to={item.link} size="compact-xs" variant="subtle">
              {t('setup.open')}
            </Button>
          </Group>
        ))}
      </Stack>
    </Paper>
  )
}

function ActivationDialog({
  opened,
  onClose,
  dealershipId,
  checklist,
}: {
  opened: boolean
  onClose: () => void
  dealershipId: string
  checklist: SetupChecklistRead
}) {
  const { t, i18n } = useTranslation()
  const { refresh } = useAuth()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [accepted, setAccepted] = useState<Record<string, boolean>>({})
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const dueTypes = new Set(checklist.legalAcceptance.documents.map((document) => document.documentType))
  const documents = useQuery({
    queryKey: ['legal-documents-current', i18n.language],
    queryFn: () => api.get<CurrentLegalDocuments>(`/legal-documents/current?language=${encodeURIComponent(i18n.language)}`),
    enabled: opened,
  })
  const toAccept: LegalDocumentRead[] = (documents.data?.items ?? []).filter((document) => dueTypes.has(document.documentType))
  // KAN-847 (Anto, 28.11: confirmation ticks too): the submit is never held back; an unticked
  // document says so beside its tick and nothing is sent. Documents still loading say that.
  const missing = useMissingFields<string>({
    documents: documents.data ? undefined : t('setup.activate.missing.documents'),
    ...Object.fromEntries(
      toAccept.map((document) => [
        document.id,
        accepted[document.id] ? undefined : t('setup.activate.missing.accept', { title: document.title }),
      ]),
    ),
  })
  const resetMissing = missing.reset
  useEffect(() => {
    if (opened) resetMissing()
  }, [opened, resetMissing])

  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      size="lg"
      title={t('setup.activate.title')}
      submitLabel={t('setup.activate.submit')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
      onSubmit={async () => {
        if (!missing.guard()) return
        setSubmitting(true)
        setError(null)
        try {
          for (const document of toAccept) {
            await api.post(`/dealerships/${dealershipId}/legal-acceptances`, { legalDocumentId: document.id })
          }
          await api.post<ActivationRead>(`/dealerships/${dealershipId}/activation`, undefined, {
            'If-Match': String(checklist.version),
          })
          await queryClient.invalidateQueries({ queryKey: setupChecklistKey(dealershipId) })
          await refresh()
          onClose()
          navigate('/')
        } catch (err) {
          setError(apiRefusalText(t, err, 'setup.activate.error'))
          void queryClient.invalidateQueries({ queryKey: setupChecklistKey(dealershipId) })
        } finally {
          setSubmitting(false)
        }
      }}
    >
      <Stack gap="md">
        {error && (
          <Alert color="red" role="alert">
            {error}
          </Alert>
        )}
        {documents.isError && (
          <Alert color="red" role="alert">
            {t('setup.activate.documentsError')}
          </Alert>
        )}
        {!documents.isError && missing.error('documents') && (
          <Text fz="sm" c="red">
            {missing.error('documents')}
          </Text>
        )}
        {toAccept.length > 0 && <Text fz="sm">{t('setup.activate.intro')}</Text>}
        <LegalDocumentsToAccept
          documents={toAccept}
          accepted={accepted}
          onToggle={(id, value) => setAccepted((current) => ({ ...current, [id]: value }))}
          errors={Object.fromEntries(toAccept.map((document) => [document.id, missing.error(document.id)]))}
        />
        <Alert color="yellow" variant="light">
          {t('setup.activate.freezeWarning')}
        </Alert>
      </Stack>
    </FormDialog>
  )
}
