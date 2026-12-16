import { useEffect, useId, useMemo, useRef, useState } from 'react'
import {
  Alert,
  Button,
  Checkbox,
  FileInput,
  Group,
  Image,
  MultiSelect,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
} from '@mantine/core'
import { useQuery } from '@tanstack/react-query'
import { FormDialog } from '@nexotec/ui-kit'
import { useFieldHint } from '../../hooks/useFieldHint'
import { useTranslation } from 'react-i18next'
import { api, ApiError } from '../../api/client'
import type {
  AccessRole,
  LocationRead,
  StandardTextCategory,
  TextDelegationsRead,
  UserCreate,
  UserAdminRead,
  UserRole,
  UserUpdate,
} from '../../api/types'
import { useIdempotencyKey } from '../../hooks/useIdempotencyKey'
import { isEmailShaped } from '../../shared/emailShape'
import { useMissingFields } from '../../shared/useMissingFields'
import { fieldFormatText } from '../../utils/fieldRefusal'
import { UserConnectedAccountsSection } from './UserConnectedAccountsSection'
import { UserMembershipsSection } from './UserMembershipsSection'
import { UserAvatar } from './UserAvatar'
import {
  GRANTABLE_ACCESS_ROLES,
  TEXT_CATEGORY_VALUES,
  USER_ROLE_VALUES,
  accessRoleLabel,
  refusalText,
  textCategoryLabel,
  userDisplayName,
  userRoleLabel,
} from '../../userOptions'

export interface UserFormDialogProps {
  opened: boolean
  onClose: () => void
  dealershipId: string
  /** `null` invites a new person; a user edits that person. */
  user: UserAdminRead | null
  locations: LocationRead[]
  /** The Betrieb's people, for the line-manager picker. */
  colleagues: UserAdminRead[]
  /** The signed-in user: their own manager flag cannot be edited here. */
  selfId: string
  onSaved: (user: UserAdminRead) => void
  /** KAN-407: a sister-Betrieb access changed (saved at once, not with the form). */
  onMembershipsChanged?: () => void
}

interface FormValues {
  firstName: string
  lastName: string
  email: string
  phone: string
  directDial: string
  role: UserRole
  primaryAccessRole: AccessRole
  additionalAccessRoles: AccessRole[]
  isDealerManager: boolean
  department: string
  employeeNumber: string
  lineManagerUserId: string | null
  primaryLocationId: string | null
  additionalLocationIds: string[]
  salesAdvisorCode: string
  commissionRelevant: boolean
  validFrom: string
  validTo: string
  delegations: StandardTextCategory[]
}

const EMPTY: FormValues = {
  firstName: '',
  lastName: '',
  email: '',
  phone: '',
  directDial: '',
  role: 'sales',
  primaryAccessRole: 'sales',
  additionalAccessRoles: [],
  isDealerManager: false,
  department: '',
  employeeNumber: '',
  lineManagerUserId: null,
  primaryLocationId: null,
  additionalLocationIds: [],
  salesAdvisorCode: '',
  commissionRelevant: false,
  validFrom: '',
  validTo: '',
  delegations: [],
}

function fromUser(user: UserAdminRead): FormValues {
  const [primary, ...rest] = user.accessRoles.filter((r) => r !== 'platform_admin')
  return {
    firstName: user.firstName,
    lastName: user.lastName,
    email: user.email,
    phone: user.phone ?? '',
    directDial: user.directDial ?? '',
    role: user.role,
    primaryAccessRole: primary ?? 'sales',
    additionalAccessRoles: rest,
    isDealerManager: user.isDealerManager,
    department: user.department ?? '',
    employeeNumber: user.employeeNumber ?? '',
    lineManagerUserId: user.lineManagerUserId ?? null,
    primaryLocationId: user.primaryLocationId ?? null,
    additionalLocationIds: user.additionalLocationIds ?? [],
    salesAdvisorCode: user.salesAdvisorCode ?? '',
    commissionRelevant: user.commissionRelevant ?? false,
    validFrom: user.validFrom ?? '',
    validTo: user.validTo ?? '',
    delegations: [],
  }
}

const orNull = (value: string) => (value.trim() === '' ? null : value.trim())

/** KAN-1180 — the fields whose refusal is said beside the field, not above the form. */
type CheckedField = 'firstName' | 'lastName' | 'email' | 'phone'
const CHECKED_FIELDS: readonly CheckedField[] = ['firstName', 'lastName', 'email', 'phone']
/** The API's limit on a name (`UserCreate.first_name`/`last_name`, max_length=100). */
const NAME_MAX_LENGTH = 100

/** Every field of this form a schema 422 refused, with the error type pydantic named. */
function refusedFormFields(err: ApiError): { field: CheckedField; type: string }[] {
  const errors = (err.details as { errors?: unknown } | null)?.errors
  if (!Array.isArray(errors)) return []
  const found: { field: CheckedField; type: string }[] = []
  for (const entry of errors) {
    const { loc, type } = (entry ?? {}) as { loc?: unknown; type?: unknown }
    const last = Array.isArray(loc) && loc[0] === 'body' ? loc[loc.length - 1] : undefined
    if (typeof last === 'string' && (CHECKED_FIELDS as readonly string[]).includes(last) && !found.some((f) => f.field === last)) {
      found.push({ field: last as CheckedField, type: typeof type === 'string' ? type : '' })
    }
  }
  return found
}
const FORM_ID = 'user-form'

/**
 * KAN-200 — the one user form, for inviting and for editing (UI/UX
 * Specification § Forms: "the create form IS the edit form"; the ticket's
 * "edit drawer" is this dialog, the spec winning on presentation). Sections
 * follow the PRD's field table: identity · organisation · access ·
 * validity · commercial · signature. A manager's own flag is not editable
 * here (the last-manager rule would refuse it anyway, FR-A-13); the API
 * says so for a colleague who is the last one.
 */
export function UserFormDialog({ opened, onClose, dealershipId, user, locations, colleagues, selfId, onSaved, onMembershipsChanged }: UserFormDialogProps) {
  const { t } = useTranslation()
  const hint = useFieldHint()
  const managerHintId = useId()
  const [form, setForm] = useState<FormValues>(EMPTY)
  const [signatureFile, setSignatureFile] = useState<File | null>(null)
  const [removeSignature, setRemoveSignature] = useState(false)
  const [photoFile, setPhotoFile] = useState<File | null>(null)
  const [removePhoto, setRemovePhoto] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const idempotency = useIdempotencyKey()
  const editing = user !== null
  // KAN-407: a membership write saved from its section moves the user's
  // version on; the form's own writes check the newest one.
  const [userVersion, setUserVersion] = useState<number | null>(null)
  // KAN-1180 (ui-forms.md): the required fields and the e-mail's shape are
  // checked before anything is sent and said beside each field; the submit
  // stays enabled. A server 422 naming one of these fields lands there too.
  const emailEditable = !editing || user.status === 'invited'
  const missing = useMissingFields<CheckedField>({
    firstName: form.firstName.trim() ? undefined : t('usersAdmin.form.missing.firstName'),
    lastName: form.lastName.trim() ? undefined : t('usersAdmin.form.missing.lastName'),
    email: !emailEditable
      ? undefined
      : !form.email.trim()
        ? t('usersAdmin.form.missing.email')
        : isEmailShaped(form.email)
          ? undefined
          : fieldFormatText(t, 'emailAddress'),
    phone: undefined,
  })
  // The dialog is long: a refused field is focused (and so scrolled into view), the first in form order.
  const fieldRefs = useRef<Partial<Record<CheckedField, HTMLInputElement | null>>>({})
  const focusField = (field: CheckedField | undefined) => {
    if (field) requestAnimationFrame(() => fieldRefs.current[field]?.focus())
  }
  // A server refusal stays beside its field until that field's value changes.
  const [serverFieldErrors, setServerFieldErrors] = useState<Partial<Record<CheckedField, { value: string; text: string }>>>({})
  const fieldError = (field: CheckedField): string | undefined => {
    const server = serverFieldErrors[field]
    return missing.error(field) ?? (server && server.value === form[field] ? server.text : undefined)
  }

  const delegations = useQuery({
    queryKey: ['users', dealershipId, user?.id, 'text-delegations'],
    queryFn: () => api.get<TextDelegationsRead>(`/dealerships/${dealershipId}/users/${user!.id}/text-delegations`),
    enabled: opened && editing,
  })

  useEffect(() => {
    if (!opened) return
    setForm(user ? fromUser(user) : EMPTY)
    setSignatureFile(null)
    setRemoveSignature(false)
    setPhotoFile(null)
    setRemovePhoto(false)
    setError(null)
    setUserVersion(null)
    missing.reset()
    setServerFieldErrors({})
    idempotency.renew()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, user?.id])

  useEffect(() => {
    if (delegations.data) setForm((f) => ({ ...f, delegations: delegations.data.categories }))
  }, [delegations.data])

  const signatureUrl = useQuery({
    queryKey: ['users', dealershipId, user?.id, 'signature', user?.version],
    queryFn: () => api.getBlobUrl(`/dealerships/${dealershipId}/users/${user!.id}/signature`),
    enabled: opened && editing && Boolean(user?.hasSignatureImage),
  })

  const set = <K extends keyof FormValues>(key: K, value: FormValues[K]) => setForm((f) => ({ ...f, [key]: value }))

  // KAN-204: a deactivated site is offered only to a user who already holds it
  // (the API refuses a new assignment, `location_inactive`).
  const held = useMemo(() => new Set([user?.primaryLocationId, ...(user?.additionalLocationIds ?? [])].filter(Boolean)), [user])
  const locationOptions = useMemo(
    () => locations.filter((l) => l.isActive || held.has(l.id)).map((l) => ({ value: l.id, label: l.name })),
    [locations, held],
  )
  const colleagueOptions = useMemo(
    () => colleagues.filter((c) => c.id !== user?.id && c.status !== 'deactivated').map((c) => ({ value: c.id, label: userDisplayName(c) })),
    [colleagues, user?.id],
  )
  const additionalRoleOptions = GRANTABLE_ACCESS_ROLES.filter((r) => r !== form.primaryAccessRole)

  const say = (err: unknown) => {
    // KAN-1180: a schema 422 on a field of this form is said beside it (it
    // goes once the value is changed), never only in the alert above.
    // Each refused field gets the sentence for what was wrong with it; a name is said by its error
    // type (empty or too long), and a type this form has no sentence for goes to the alert above.
    const said: Partial<Record<CheckedField, { value: string; text: string }>> = {}
    for (const { field, type } of err instanceof ApiError && err.status === 422 ? refusedFormFields(err) : []) {
      const text =
        field === 'email'
          ? fieldFormatText(t, 'emailAddress')
          : field === 'phone'
            ? fieldFormatText(t, 'phoneE164')
            : type === 'string_too_long'
              ? t('usersAdmin.form.tooLong', { count: NAME_MAX_LENGTH })
              : type === 'string_too_short' || type === 'missing'
                ? t(`usersAdmin.form.missing.${field}`)
                : null
      if (text) said[field] = { value: form[field], text }
    }
    const saidFields = CHECKED_FIELDS.filter((field) => said[field])
    if (saidFields.length > 0) {
      setServerFieldErrors(said)
      focusField(saidFields[0])
      return
    }
    if (err instanceof ApiError && err.status === 409) setError(t('usersAdmin.form.conflict'))
    else if (err instanceof ApiError) setError(refusalText(t, err)) // the last-manager rule in the UI language; else a translated generic
    else setError(t('common.requestFailed'))
  }

  const submit = async () => {
    if (!missing.guard()) {
      focusField(CHECKED_FIELDS.find((field) => missing.problems[field] !== undefined))
      return
    }
    setSubmitting(true)
    setError(null)
    setServerFieldErrors({})
    const accessRoles: AccessRole[] = [form.primaryAccessRole, ...form.additionalAccessRoles.filter((r) => r !== form.primaryAccessRole)]
    try {
      let saved: UserAdminRead
      if (!editing) {
        const body: UserCreate = {
          firstName: form.firstName.trim(),
          lastName: form.lastName.trim(),
          email: form.email.trim(),
          phone: orNull(form.phone),
          directDial: orNull(form.directDial),
          role: form.role,
          accessRoles,
          isDealerManager: form.isDealerManager,
          department: orNull(form.department),
          employeeNumber: orNull(form.employeeNumber),
          lineManagerUserId: form.lineManagerUserId,
          primaryLocationId: form.primaryLocationId,
          additionalLocationIds: form.additionalLocationIds,
          salesAdvisorCode: orNull(form.salesAdvisorCode),
          commissionRelevant: form.commissionRelevant,
          validFrom: orNull(form.validFrom),
          validTo: orNull(form.validTo),
        }
        saved = await api.post<UserAdminRead>(`/dealerships/${dealershipId}/users`, body, idempotency.headers(body))
      } else {
        const before = fromUser(user)
        const patch: UserUpdate = {}
        if (form.firstName.trim() !== before.firstName) patch.firstName = form.firstName.trim()
        if (form.lastName.trim() !== before.lastName) patch.lastName = form.lastName.trim()
        if (form.email.trim() !== before.email) patch.email = form.email.trim()
        if (orNull(form.phone) !== orNull(before.phone)) patch.phone = orNull(form.phone)
        if (orNull(form.directDial) !== orNull(before.directDial)) patch.directDial = orNull(form.directDial)
        if (form.role !== before.role) patch.role = form.role
        const beforeRoles = [before.primaryAccessRole, ...before.additionalAccessRoles]
        if (accessRoles.join(',') !== beforeRoles.join(',')) patch.accessRoles = accessRoles
        if (form.isDealerManager !== before.isDealerManager) patch.isDealerManager = form.isDealerManager
        if (orNull(form.department) !== orNull(before.department)) patch.department = orNull(form.department)
        if (orNull(form.employeeNumber) !== orNull(before.employeeNumber)) patch.employeeNumber = orNull(form.employeeNumber)
        if (form.lineManagerUserId !== before.lineManagerUserId) patch.lineManagerUserId = form.lineManagerUserId
        if (form.primaryLocationId !== before.primaryLocationId) patch.primaryLocationId = form.primaryLocationId
        if (form.additionalLocationIds.join(',') !== before.additionalLocationIds.join(','))
          patch.additionalLocationIds = form.additionalLocationIds
        if (orNull(form.salesAdvisorCode) !== orNull(before.salesAdvisorCode)) patch.salesAdvisorCode = orNull(form.salesAdvisorCode)
        if (form.commissionRelevant !== before.commissionRelevant) patch.commissionRelevant = form.commissionRelevant
        if (orNull(form.validFrom) !== orNull(before.validFrom)) patch.validFrom = orNull(form.validFrom)
        if (orNull(form.validTo) !== orNull(before.validTo)) patch.validTo = orNull(form.validTo)
        saved =
          Object.keys(patch).length > 0
            ? await api.patch<UserAdminRead>(`/dealerships/${dealershipId}/users/${user.id}`, patch, { 'If-Match': String(userVersion ?? user.version) })
            : { ...user, version: userVersion ?? user.version }
      }
      // Delegations are a child collection with their own full-replacement PUT (KAN-199).
      const currentDelegations = delegations.data?.categories ?? []
      if (editing ? form.delegations.join(',') !== [...currentDelegations].join(',') : form.delegations.length > 0) {
        const result = await api.put<TextDelegationsRead>(
          `/dealerships/${dealershipId}/users/${saved.id}/text-delegations`,
          { categories: form.delegations },
          { 'If-Match': String(saved.version) },
        )
        saved = { ...saved, version: result.userVersion }
      }
      if (signatureFile) {
        saved = await api.putBinary<UserAdminRead>(
          `/dealerships/${dealershipId}/users/${saved.id}/signature`,
          signatureFile,
          signatureFile.type,
          { 'If-Match': String(saved.version) },
        )
      } else if (removeSignature && saved.hasSignatureImage) {
        saved = await api.delete<UserAdminRead>(`/dealerships/${dealershipId}/users/${saved.id}/signature`, { 'If-Match': String(saved.version) })
      }
      // KAN-401: the photo, like the signature, is the file itself with If-Match.
      if (photoFile) {
        saved = await api.putBinary<UserAdminRead>(`/dealerships/${dealershipId}/users/${saved.id}/photo`, photoFile, photoFile.type, {
          'If-Match': String(saved.version),
        })
      } else if (removePhoto && saved.hasPhoto) {
        saved = await api.delete<UserAdminRead>(`/dealerships/${dealershipId}/users/${saved.id}/photo`, { 'If-Match': String(saved.version) })
      }
      idempotency.renew()
      onSaved(saved)
    } catch (err) {
      say(err)
    } finally {
      setSubmitting(false)
    }
  }

  // The kit's one form dialog (ui.md: components come from the kit; UI/UX
  // Specification § Forms): its footer submits the form below, so Enter in
  // a field and the button do the same thing.
  return (
    <FormDialog
      opened={opened}
      onClose={onClose}
      title={editing ? t('usersAdmin.form.editTitle', { name: userDisplayName(user) }) : t('usersAdmin.form.inviteTitle')}
      size="lg"
      formId={FORM_ID}
      onSubmit={submit}
      submitLabel={editing ? t('common.save') : t('usersAdmin.form.invite')}
      cancelLabel={t('common.cancel')}
      submitting={submitting}
    >
      <form
        id={FORM_ID}
        onSubmit={(event) => {
          event.preventDefault()
          void submit()
        }}
        noValidate
      >
        <Stack gap="md">
          {error && (
            <Alert color="red" role="alert">
              {error}
            </Alert>
          )}

          <Text fw={600} size="sm">
            {t('usersAdmin.form.sections.identity')}
          </Text>
          <SimpleGrid cols={2}>
            <TextInput label={t('usersAdmin.fields.firstName')} value={form.firstName} onChange={(e) => set('firstName', e.currentTarget.value)} required maxLength={NAME_MAX_LENGTH} error={fieldError('firstName')} ref={(el) => { fieldRefs.current.firstName = el }} />
            <TextInput label={t('usersAdmin.fields.lastName')} value={form.lastName} onChange={(e) => set('lastName', e.currentTarget.value)} required maxLength={NAME_MAX_LENGTH} error={fieldError('lastName')} ref={(el) => { fieldRefs.current.lastName = el }} />
            <TextInput {...hint(t('usersAdmin.fields.email'), editing && user.status !== 'invited' ? t('usersAdmin.fields.emailLocked') : undefined)} type="email" value={form.email} onChange={(e) => set('email', e.currentTarget.value)} required disabled={!emailEditable} error={fieldError('email')} ref={(el) => { fieldRefs.current.email = el }} />
            <TextInput label={t('usersAdmin.fields.mobile')} value={form.phone} onChange={(e) => set('phone', e.currentTarget.value)} placeholder="+41 79 …" error={fieldError('phone')} ref={(el) => { fieldRefs.current.phone = el }} />
            <TextInput label={t('usersAdmin.fields.directDial')} value={form.directDial} onChange={(e) => set('directDial', e.currentTarget.value)} placeholder="+41 44 …" />
            <TextInput label={t('usersAdmin.fields.employeeNumber')} value={form.employeeNumber} onChange={(e) => set('employeeNumber', e.currentTarget.value)} />
          </SimpleGrid>
          <Group align="flex-end">
            {editing && user.hasPhoto && !removePhoto && (
              <>
                <UserAvatar
                  photoPath={`/dealerships/${dealershipId}/users/${user.id}/photo`}
                  hasPhoto
                  version={user.version}
                  name={userDisplayName(user)}
                  size="lg"
                />
                <Button variant="subtle" size="xs" color="red" onClick={() => setRemovePhoto(true)}>
                  {t('usersAdmin.fields.photoRemove')}
                </Button>
              </>
            )}
            <FileInput {...hint(t('usersAdmin.fields.photo'), t('usersAdmin.fields.photoHint'))}
              style={{ flex: 1 }}
              accept="image/png,image/jpeg"
              value={photoFile}
              onChange={(file) => {
                setPhotoFile(file)
                if (file) setRemovePhoto(false)
              }}
              clearable
            />
          </Group>

          <Text fw={600} size="sm">
            {t('usersAdmin.form.sections.organisation')}
          </Text>
          <SimpleGrid cols={2}>
            <Select
              label={t('usersAdmin.fields.jobTitle')}
              data={USER_ROLE_VALUES.map((r) => ({ value: r, label: userRoleLabel(t, r) }))}
              value={form.role}
              onChange={(value) => value && set('role', value as UserRole)}
              allowDeselect={false}
            />
            <TextInput label={t('usersAdmin.fields.department')} value={form.department} onChange={(e) => set('department', e.currentTarget.value)} />
            <Select
              label={t('usersAdmin.fields.lineManager')}
              data={colleagueOptions}
              value={form.lineManagerUserId}
              onChange={(value) => set('lineManagerUserId', value)}
              searchable
              clearable
              placeholder={t('usersAdmin.fields.none')}
            />
            <Select
              label={t('usersAdmin.fields.primaryLocation')}
              data={locationOptions}
              value={form.primaryLocationId}
              onChange={(value) => set('primaryLocationId', value)}
              clearable
              placeholder={locationOptions.length === 0 ? t('usersAdmin.fields.noLocationsYet') : t('usersAdmin.fields.none')}
              disabled={locationOptions.length === 0}
            />
            <MultiSelect
              label={t('usersAdmin.fields.additionalLocations')}
              data={locationOptions.filter((o) => o.value !== form.primaryLocationId)}
              value={form.additionalLocationIds}
              onChange={(value) => set('additionalLocationIds', value)}
              disabled={locationOptions.length === 0}
              placeholder={locationOptions.length === 0 ? t('usersAdmin.fields.noLocationsYet') : undefined}
            />
          </SimpleGrid>

          <Text fw={600} size="sm">
            {t('usersAdmin.form.sections.access')}
          </Text>
          <SimpleGrid cols={2}>
            <Select {...hint(t('usersAdmin.fields.primaryRole'), t('usersAdmin.fields.primaryRoleHint'))}
              data={GRANTABLE_ACCESS_ROLES.map((r) => ({ value: r, label: accessRoleLabel(t, r) }))}
              value={form.primaryAccessRole}
              onChange={(value) =>
                value &&
                setForm((f) => ({
                  ...f,
                  primaryAccessRole: value as AccessRole,
                  additionalAccessRoles: f.additionalAccessRoles.filter((r) => r !== value),
                }))
              }
              allowDeselect={false}
            />
            <Checkbox.Group
              label={t('usersAdmin.fields.alsoHasAccessTo')}
              value={form.additionalAccessRoles}
              onChange={(value) => set('additionalAccessRoles', value as AccessRole[])}
            >
              <Stack gap={4} mt={4}>
                {additionalRoleOptions.map((r) => (
                  <Checkbox key={r} value={r} label={accessRoleLabel(t, r)} />
                ))}
              </Stack>
            </Checkbox.Group>
          </SimpleGrid>
          <Switch
            {...hint(t('usersAdmin.fields.isDealerManager'), editing && user.id === selfId ? t('usersAdmin.fields.managerSelfHint') : t('usersAdmin.fields.managerHint'), { descriptionId: managerHintId })}
            checked={form.isDealerManager}
            onChange={(e) => set('isDealerManager', e.currentTarget.checked)}
            disabled={editing && user.id === selfId}
          />
          <Checkbox.Group {...hint(t('usersAdmin.fields.delegations'), t('usersAdmin.fields.delegationsHint'))}
            value={form.delegations}
            onChange={(value) => set('delegations', value as StandardTextCategory[])}
          >
            <Group gap="md" mt={4}>
              {TEXT_CATEGORY_VALUES.map((c) => (
                <Checkbox key={c} value={c} label={textCategoryLabel(t, c)} />
              ))}
            </Group>
          </Checkbox.Group>

          <Text fw={600} size="sm">
            {t('usersAdmin.form.sections.validity')}
          </Text>
          <SimpleGrid cols={2}>
            <TextInput label={t('usersAdmin.fields.validFrom')} type="date" value={form.validFrom} onChange={(e) => set('validFrom', e.currentTarget.value)} />
            <TextInput {...hint(t('usersAdmin.fields.validTo'), t('usersAdmin.fields.validToHint'))} type="date" value={form.validTo} onChange={(e) => set('validTo', e.currentTarget.value)} />
          </SimpleGrid>

          <Text fw={600} size="sm">
            {t('usersAdmin.form.sections.commercial')}
          </Text>
          <SimpleGrid cols={2}>
            <TextInput label={t('usersAdmin.fields.salesAdvisorCode')} value={form.salesAdvisorCode} onChange={(e) => set('salesAdvisorCode', e.currentTarget.value)} />
            <Checkbox mt={28} label={t('usersAdmin.fields.commissionRelevant')} checked={form.commissionRelevant} onChange={(e) => set('commissionRelevant', e.currentTarget.checked)} />
          </SimpleGrid>

          <Text fw={600} size="sm">
            {t('usersAdmin.form.sections.signature')}
          </Text>
          {editing && user.hasSignatureImage && !removeSignature && signatureUrl.data && (
            <Group align="flex-end">
              <Image src={signatureUrl.data} alt={t('usersAdmin.fields.signatureCurrent')} h={64} w="auto" fit="contain" />
              <Button variant="subtle" size="xs" color="red" onClick={() => setRemoveSignature(true)}>
                {t('usersAdmin.fields.signatureRemove')}
              </Button>
            </Group>
          )}
          <FileInput {...hint(t('usersAdmin.fields.signatureImage'), t('usersAdmin.fields.signatureHint'))}
            accept="image/png,image/jpeg"
            value={signatureFile}
            onChange={(file) => {
              setSignatureFile(file)
              if (file) setRemoveSignature(false)
            }}
            clearable
          />

          {editing && (
            <>
              <Text fw={600} size="sm">
                {t('usersAdmin.form.sections.memberships')}
              </Text>
              <UserMembershipsSection
                dealershipId={dealershipId}
                userId={user.id}
                onUserVersion={(version) => {
                  setUserVersion(version)
                  onMembershipsChanged?.()
                }}
              />
              <Text fw={600} size="sm">
                {t('usersAdmin.form.sections.connectedAccounts')}
              </Text>
              <UserConnectedAccountsSection dealershipId={dealershipId} userId={user.id} />
            </>
          )}
        </Stack>
      </form>
    </FormDialog>
  )
}
