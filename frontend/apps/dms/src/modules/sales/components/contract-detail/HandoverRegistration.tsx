import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Alert, Anchor, Button, Divider, Group, Loader, Radio, Stack, Text } from '@mantine/core'
import { Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge, CounterTextarea } from '@nexotec/ui-kit'
import type { SalesContractRegistrationRead, SalesContractRegistrationUpdate } from '../../../../api/types'
import { ContactPickerDialog } from '../../../contact'
import { RegistrationPoint } from './RegistrationPoint'
import { SaveRefusal } from './SaveRefusal'
import { useContractRegistration, useRegistrationSave } from './useContractRegistration'

type Mode = SalesContractRegistrationRead['mode']
const MODES: Mode[] = ['garage', 'buyer', 'none']
const REMARK_MAX_LENGTH = 500

/**
 * KAN-1378 (HO-04; H-6, H-7, H-9, H-10): the block «Einlösung» in the region «Übergabe» — who
 * registers the car, the fixed points of that way, «Halter, falls abweichend» and a remark. Every
 * control saves on its own; an open point holds nothing. A car without its vehicle record takes no
 * point yet, and the note says so.
 */
export function HandoverRegistration({ contractId, canWrite }: { contractId: string; canWrite: boolean }) {
  const { t } = useTranslation()
  const noteId = useId()
  const { query, edit, savePoint } = useContractRegistration(contractId)
  const choice = useRegistrationSave<Mode>()
  const added = useRegistrationSave()
  const registration = query.data
  // «MFK hinzufügen» goes with what it did: the focus goes on to the point it added.
  const block = useRef<HTMLDivElement>(null)
  const addsMfk = useRef(false)
  const hasMfk = registration?.points.some((point) => point.code === 'mfk') ?? false
  useEffect(() => {
    if (hasMfk && addsMfk.current) block.current?.querySelector<HTMLElement>('[data-testid="registration-point-mfk"] input')?.focus()
    addsMfk.current = false
  }, [hasMfk])

  const title = (
    <Group gap="xs">
      <Text component="h4" fw={600} m={0}>
        {t('contractDetail.registration.title')}
      </Text>
      {registration?.open && <Badge tone="warning">{t('contractDetail.registration.papersOpen')}</Badge>}
    </Group>
  )
  if (!registration) {
    return (
      <Stack gap="xs" mt="md" data-testid="handover-registration">
        <Divider />
        {title}
        {query.isError ? (
          <Alert color="red" role="alert">
            {t('contractDetail.registration.loadFailed')}
          </Alert>
        ) : (
          <Loader size="sm" />
        )}
      </Stack>
    )
  }

  const { mode, points, vehicleKnown } = registration
  const change = (body: SalesContractRegistrationUpdate) => edit(registration.version ?? 0, body)
  const canAddMfk = canWrite && vehicleKnown && mode === 'garage' && !hasMfk

  return (
    <Stack ref={block} gap="md" mt="md" data-testid="handover-registration">
      <Divider />
      {title}
      {canWrite ? (
        <Radio.Group
          label={t('contractDetail.registration.who')}
          value={choice.chosen ?? mode}
          onChange={(value) => void choice.run(() => change({ mode: value as Mode }), value as Mode)}
        >
          <Group gap="md" mt={4}>
            {MODES.map((value) => (
              <Radio key={value} value={value} label={t(`contractDetail.registration.mode.${value}`)} />
            ))}
          </Group>
        </Radio.Group>
      ) : (
        <Text>{t(`contractDetail.registration.mode.${mode}`)}</Text>
      )}
      <SaveRefusal text={choice.error} onDismiss={choice.dismiss} />

      {mode === 'none' ? (
        <Text size="sm" c="dimmed">
          {t('contractDetail.registration.noneHint')}
        </Text>
      ) : (
        <>
          <RegistrationKeeper registration={registration} canWrite={canWrite} onChange={change} />
          {!vehicleKnown && (
            <Alert color="blue" id={noteId}>
              {t('contractDetail.registration.vehicleUnknown')}
            </Alert>
          )}
          {points.map((point) => (
            <RegistrationPoint
              key={point.code}
              point={point}
              registration={registration}
              canWrite={canWrite}
              blockedBy={vehicleKnown ? undefined : noteId}
              onSave={savePoint}
            />
          ))}
          {canAddMfk && (
            <Group>
              <Button
                variant="subtle"
                size="xs"
                leftSection={<Plus size={14} />}
                loading={added.saving}
                onClick={() =>
                  void added
                    .run(() => savePoint('mfk', 0, { state: 'open' }))
                    .then((saved) => {
                      addsMfk.current = saved
                    })
                }
              >
                {t('contractDetail.registration.addMfk')}
              </Button>
            </Group>
          )}
          <SaveRefusal text={added.error} onDismiss={added.dismiss} />
        </>
      )}
      <RegistrationRemark remark={registration.remark ?? ''} canWrite={canWrite} onChange={change} />
    </Stack>
  )
}

interface PartProps {
  canWrite: boolean
  onChange: (change: SalesContractRegistrationUpdate) => Promise<void>
}

/** «Halter, falls abweichend»: a contact, or nobody, and then the buyer keeps the car. */
function RegistrationKeeper({ registration, canWrite, onChange }: PartProps & { registration: SalesContractRegistrationRead }) {
  const { t } = useTranslation()
  const [picking, setPicking] = useState(false)
  const { saving, error, run, dismiss } = useRegistrationSave()
  const { keeperContactId, keeperLabel } = registration
  const choose = useRef<HTMLButtonElement>(null)
  return (
    <Stack gap={4} data-testid="registration-keeper">
      <Text size="sm" fw={500}>
        {t('contractDetail.registration.keeper')}
      </Text>
      <Group gap="sm">
        {keeperContactId ? (
          <Anchor component={Link} to={`/contacts/${keeperContactId}`}>
            {keeperLabel}
          </Anchor>
        ) : (
          <Text c="dimmed">{t('contractDetail.registration.keeperIsBuyer')}</Text>
        )}
        {canWrite && (
          <Button ref={choose} variant="default" size="xs" onClick={() => setPicking(true)}>
            {t(keeperContactId ? 'contractDetail.registration.keeperChange' : 'contractDetail.registration.keeperChoose')}
          </Button>
        )}
        {canWrite && keeperContactId && (
          <Button
            variant="subtle"
            size="xs"
            loading={saving}
            onClick={() => {
              // This button goes with the keeper.
              choose.current?.focus()
              void run(() => onChange({ keeperContactId: null }))
            }}
          >
            {t('contractDetail.registration.keeperRemove')}
          </Button>
        )}
      </Group>
      <SaveRefusal text={error} onDismiss={dismiss} />
      <ContactPickerDialog
        opened={picking}
        title={t('contractDetail.registration.keeperChoose')}
        inputLabel={t('contractDetail.registration.keeper')}
        onClose={() => setPicking(false)}
        onChosen={(contact) => {
          setPicking(false)
          void run(() => onChange({ keeperContactId: contact.id }))
        }}
      />
    </Stack>
  )
}

/** The remark: a note for the garage, no point of the list. */
function RegistrationRemark({ remark, canWrite, onChange }: PartProps & { remark: string }) {
  const { t } = useTranslation()
  const [draft, setDraft] = useState(remark)
  const [noChanges, setNoChanges] = useState(false)
  const { saving, error, run, dismiss } = useRegistrationSave()
  useEffect(() => setDraft(remark), [remark])
  if (!canWrite) {
    return remark ? (
      <Text>
        {t('contractDetail.registration.remark')}: {remark}
      </Text>
    ) : null
  }
  return (
    <Stack gap="xs" data-testid="registration-remark">
      <CounterTextarea
        label={t('contractDetail.registration.remark')}
        value={draft}
        maxLength={REMARK_MAX_LENGTH}
        onChange={(value) => {
          setNoChanges(false)
          setDraft(value.slice(0, REMARK_MAX_LENGTH))
        }}
      />
      <SaveRefusal text={error} onDismiss={dismiss} />
      <Group justify="flex-end" gap="sm">
        {noChanges && (
          <Text c="dimmed" fz="sm" role="status">
            {t('common.noChanges')}
          </Text>
        )}
        <Button
          variant="default"
          loading={saving}
          aria-label={t('contractDetail.registration.saveFor', { point: t('contractDetail.registration.remark') })}
          onClick={() => {
            if (draft.trim() === remark) return setNoChanges(true)
            void run(() => onChange({ remark: draft.trim() || null }))
          }}
        >
          {t('common.save')}
        </Button>
      </Group>
    </Stack>
  )
}
