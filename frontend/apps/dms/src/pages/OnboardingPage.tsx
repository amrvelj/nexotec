import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Checkbox, Group, MultiSelect, Paper, Radio, Select, SimpleGrid, Stack, Table, Text, TextInput } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { CheckCircle2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { PageTitle, Picker, Wizard, useSetBreadcrumb } from '@nexotec/ui-kit'
import { api } from '../api/client'
import type { AccessRole, DealerGroupOptionList, FranchiseType, OnboardingRequest, OnboardingResult, UserRole } from '../api/types'
import { useListOptions } from '../components/business/useListOptions'
import { CANTON_OPTIONS } from '../shared/cantons'
import { FRANCHISE_TYPES } from '../businessOptions'
import { GRANTABLE_ACCESS_ROLES, USER_ROLE_VALUES, accessRoleLabel, userRoleLabel } from '../userOptions'
import { apiRefusalText } from '../utils/apiRefusal'
import { useMissingFields } from '../shared/useMissingFields'
import { useDiscardQuestion } from '../shared/useDiscardQuestion'

/** The module entitlements Nexotec licenses (D-A-04; `ModuleCode`). */
export const ONBOARDING_MODULES = ['sales', 'aftersales', 'parts', 'finance', 'reporting'] as const
type ModuleCode = (typeof ONBOARDING_MODULES)[number]

/** KAN-652: the group step asks the server for one page of groups whose
 * name holds what the user typed — never the whole table. */
export const GROUP_PAGE_SIZE = 20

interface Form {
  groupMode: 'new' | 'existing'
  newGroupName: string
  dealerGroupId: string | null
  /** The picked group's name, kept for the review step: the search list
   * changes as the user types, so the name is not looked up there again. */
  dealerGroupName: string
  legalName: string
  tradeName: string
  franchiseType: string | null
  legalForm: string | null
  uid: string
  street: string
  houseNumber: string
  postalCode: string
  locality: string
  canton: string | null
  phone: string
  modules: ModuleCode[]
  firstName: string
  lastName: string
  email: string
  role: UserRole | null
  accessRoles: AccessRole[]
}

const EMPTY: Form = {
  groupMode: 'new',
  newGroupName: '',
  dealerGroupId: null,
  dealerGroupName: '',
  legalName: '',
  tradeName: '',
  franchiseType: null,
  legalForm: null,
  uid: '',
  street: '',
  houseNumber: '',
  postalCode: '',
  locality: '',
  canton: null,
  phone: '',
  modules: ['sales'],
  firstName: '',
  lastName: '',
  email: '',
  role: null,
  accessRoles: [],
}

const filled = (value: string | null) => value !== null && value.trim() !== ''

/** The wizard's required fields, each said beside itself when «Weiter» finds it empty. */
type OnboardingField =
  | 'newGroupName'
  | 'group'
  | 'legalName'
  | 'franchiseType'
  | 'uid'
  | 'phone'
  | 'street'
  | 'houseNumber'
  | 'postalCode'
  | 'locality'
  | 'canton'
  | 'firstName'
  | 'lastName'
  | 'email'
  | 'role'
  | 'accessRoles'

/** The step each required field is on (0 group, 1 legal entity, 3 first manager). */
const FIELD_STEP: Record<OnboardingField, number> = {
  newGroupName: 0,
  group: 0,
  legalName: 1,
  franchiseType: 1,
  uid: 1,
  phone: 1,
  street: 1,
  houseNumber: 1,
  postalCode: 1,
  locality: 1,
  canton: 1,
  firstName: 3,
  lastName: 3,
  email: 3,
  role: 3,
  accessRoles: 3,
}

/**
 * Platform Administration › Onboarding (KAN-210; Dealer Administration
 * D-A-06, FR-A-24/25): Nexotec staff onboard a Betrieb in five steps —
 * group, legal entity, modules, first manager, review — and one atomic
 * `POST /v1/platform/onboarding`. Nexotec sets nothing commercial: no VAT
 * rate, no bank account; the manager configures those in Dealer
 * Administration after accepting the invitation. Staff-only at the API, the
 * boundary (A-RULE-7); its entry is in the «Nexotec» group, platform staff's only (KAN-910, D-A-45).
 */
export function OnboardingPage() {
  const { t } = useTranslation()
  useSetBreadcrumb([t('shell.nav.administration'), t('onboarding.title')])
  const [step, setStep] = useState(0)
  const [form, setForm] = useState<Form>(EMPTY)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<OnboardingResult | null>(null)
  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((current) => ({ ...current, [key]: value }))

  const [groupSearch, setGroupSearch] = useState('')
  const [debouncedGroupSearch] = useDebouncedValue(groupSearch.trim(), 250)
  const groups = useQuery({
    queryKey: ['platform-dealer-groups', debouncedGroupSearch],
    queryFn: () =>
      api.get<DealerGroupOptionList>(
        `/platform/dealer-groups?${new URLSearchParams({ q: debouncedGroupSearch, limit: String(GROUP_PAGE_SIZE) })}`,
      ),
    enabled: form.groupMode === 'existing',
    placeholderData: keepPreviousData,
  })
  const groupRows = useMemo(() => (groups.data?.items ?? []).map((g) => ({ id: g.id, label: g.name })), [groups.data])
  const legalForms = useListOptions('legal_form')

  const steps = useMemo(
    () => [
      { id: 'group', label: t('onboarding.steps.group') },
      { id: 'legal', label: t('onboarding.steps.legal') },
      { id: 'modules', label: t('onboarding.steps.modules') },
      { id: 'manager', label: t('onboarding.steps.manager') },
      { id: 'review', label: t('onboarding.steps.review') },
    ],
    [t]
  )

  // KAN-868 (Anto, 29.11.2026): «Weiter» is never held back; it says beside each field what the
  // step still needs and stays on the step. Only the active step's fields count there.
  const fieldOk: Record<OnboardingField, boolean> = {
    newGroupName: form.groupMode !== 'new' || filled(form.newGroupName),
    group: form.groupMode !== 'existing' || form.dealerGroupId !== null,
    legalName: filled(form.legalName),
    franchiseType: filled(form.franchiseType),
    uid: filled(form.uid),
    phone: filled(form.phone),
    street: filled(form.street),
    houseNumber: filled(form.houseNumber),
    postalCode: filled(form.postalCode),
    locality: filled(form.locality),
    canton: filled(form.canton),
    firstName: filled(form.firstName),
    lastName: filled(form.lastName),
    email: filled(form.email),
    role: filled(form.role),
    accessRoles: form.accessRoles.length > 0,
  }
  const fields = Object.keys(FIELD_STEP) as OnboardingField[]
  const missing = useMissingFields<OnboardingField>(
    Object.fromEntries(
      fields.map((field) => [field, step === FIELD_STEP[field] && !fieldOk[field] ? t(`onboarding.missing.${field}`) : undefined]),
    ) as Record<OnboardingField, string | undefined>,
  )
  const resetMissing = missing.reset
  const next = () => {
    if (!missing.guard()) return
    resetMissing()
    if (step === steps.length - 1) void submit()
    else setStep((s) => s + 1)
  }

  // ADR-378, KAN-1208 (Anto, 21.12.2026): «Betrieb aufnehmen» sits in the process bar on every
  // step, pale until every step is complete; pressed early the bar names the steps still open and
  // the page goes to the first of them, which says beside each field what it needs.
  const openSteps = [...new Set(fields.filter((field) => !fieldOk[field]).map((field) => FIELD_STEP[field]))].sort((a, b) => a - b)
  const openStepNames = openSteps.map((index) => steps[index].label).join(', ')
  const [guardStep, setGuardStep] = useState<number | null>(null)
  useEffect(() => {
    if (guardStep === null || guardStep !== step) return
    setGuardStep(null)
    missing.guard()
  }, [guardStep, step, missing])
  const goToFirstOpenStep = () => {
    if (openSteps.length === 0) return
    setStep(openSteps[0])
    setGuardStep(openSteps[0])
  }

  const discard = useDiscardQuestion(JSON.stringify(form) !== JSON.stringify(EMPTY) || groupSearch.trim() !== '')

  const submit = async () => {
    setSubmitting(true)
    setError(null)
    try {
      // Every step's required fields are filled: «Weiter» checked each step it left, and the bar's
      // «Betrieb aufnehmen» calls this only once nothing is open on any step (`openSteps`).
      const body: OnboardingRequest = {
        group: form.groupMode === 'new' ? { newGroupName: form.newGroupName.trim() } : { dealerGroupId: form.dealerGroupId ?? '' },
        legalEntity: {
          legalName: form.legalName.trim(),
          tradeName: form.tradeName.trim() || null,
          franchiseType: form.franchiseType as FranchiseType,
          legalForm: form.legalForm,
          uid: form.uid.trim(),
          address: {
            street: form.street.trim(),
            houseNumber: form.houseNumber.trim(),
            postalCode: form.postalCode.trim(),
            locality: form.locality.trim(),
            canton: form.canton ?? '',
          },
          // E.164 at the API: «+41 44 123 45 67» as typed is sent as +41441234567.
          phone: form.phone.replace(/[\s\-/().]/g, ''),
        },
        entitlements: form.modules,
        manager: {
          firstName: form.firstName.trim(),
          lastName: form.lastName.trim(),
          email: form.email.trim(),
          role: form.role as UserRole,
          accessRoles: form.accessRoles,
        },
      }
      setResult(await api.post<OnboardingResult>('/platform/onboarding', body))
    } catch (err) {
      setError(apiRefusalText(t, err, 'onboarding.errors.generic'))
    } finally {
      setSubmitting(false)
    }
  }

  if (result) {
    return (
      <Stack gap="md" data-testid="onboarding-success">
        <PageTitle>{t('onboarding.title')}</PageTitle>
        <Alert color="green" icon={<CheckCircle2 size={20} />} title={t('onboarding.success.title', { name: form.legalName })}>
          <Stack gap={4}>
            <Text size="sm">{t('onboarding.success.pending')}</Text>
            <Text size="sm">
              {result.invitationDelivered
                ? t('onboarding.success.invited', { email: result.managerEmail })
                : t('onboarding.success.invitationFailed', { email: result.managerEmail })}
            </Text>
            <Text size="sm">{t('onboarding.success.nextSteps')}</Text>
          </Stack>
        </Alert>
        <Group>
          <Button
            variant="light"
            onClick={() => {
              setResult(null)
              setForm(EMPTY)
              setGroupSearch('')
              setStep(0)
            }}
          >
            {t('onboarding.success.another')}
          </Button>
        </Group>
      </Stack>
    )
  }

  const groupName =
    form.groupMode === 'new' ? form.newGroupName : form.dealerGroupName || '—'
  const reviewRows: [string, string][] = [
    [t('onboarding.review.group'), groupName],
    [t('business.legal.legalName'), form.legalName],
    [t('business.legal.uid'), form.uid],
    [t('onboarding.review.seat'), [`${form.street} ${form.houseNumber}`.trim(), `${form.postalCode} ${form.locality}`, form.canton ?? ''].filter(Boolean).join(', ')],
    [t('onboarding.steps.modules'), form.modules.length ? form.modules.map((m) => t(`onboarding.modules.${m}`)).join(', ') : t('onboarding.review.noModules')],
    [t('onboarding.review.manager'), `${form.firstName} ${form.lastName} · ${form.email}`],
  ]

  return (
    // ADR-378: a process page is a column filling the window, so the bar sits at its bottom.
    <Stack gap="md" style={{ minHeight: '100%' }}>
      <div>
        <PageTitle>{t('onboarding.title')}</PageTitle>
        <Text c="dimmed" fz="sm">
          {t('onboarding.subtitle')}
        </Text>
      </div>
      {discard.question}
      <Paper withBorder p="lg" radius="md" style={{ flex: '1 1 auto', display: 'flex', flexDirection: 'column' }}>
        <Wizard
          steps={steps}
          activeIndex={step}
          onBack={() => {
            resetMissing()
            setStep((s) => Math.max(0, s - 1))
          }}
          onNext={next}
          // KAN-1286 (Anto, 21.12.2026): «Neu beginnen» asks «Eingaben verwerfen?» when something was
          // typed, and once confirmed still only clears the form and returns to the first step.
          onCancel={() =>
            discard.leave(() => {
              resetMissing()
              setForm(EMPTY)
              setGroupSearch('')
              setStep(0)
              setError(null)
            })
          }
          nextLabel={t('onboarding.actions.next')}
          backLabel={t('onboarding.actions.back')}
          cancelLabel={t('onboarding.actions.reset')}
          submitLabel={t('onboarding.actions.submit')}
          submitting={submitting}
          error={error}
          process={{
            notReady:
              openSteps.length > 0
                ? {
                    words: t('onboarding.processBar.stillOpen', { steps: openStepNames }),
                    pressedWords: t('onboarding.processBar.missing', { steps: openStepNames }),
                  }
                : null,
            onSubmit: () => void submit(),
            onNotReady: goToFirstOpenStep,
          }}
        >
          {step === 0 && (
            <Stack gap="sm">
              <Radio.Group value={form.groupMode} onChange={(v) => set('groupMode', v as Form['groupMode'])} label={t('onboarding.group.mode')}>
                <Group mt="xs">
                  <Radio value="new" label={t('onboarding.group.new')} />
                  <Radio value="existing" label={t('onboarding.group.existing')} />
                </Group>
              </Radio.Group>
              {form.groupMode === 'new' ? (
                <TextInput
                  label={t('onboarding.group.newName')}
                  value={form.newGroupName}
                  onChange={(e) => set('newGroupName', e.currentTarget.value)}
                  error={missing.error('newGroupName')}
                  required
                />
              ) : (
                <Stack gap={4}>
                  <Text size="sm" fw={500} id="onboarding-group-pick">
                    {t('onboarding.group.pick')}
                  </Text>
                  {form.dealerGroupId ? (
                    <Group gap="sm" data-testid="onboarding-picked-group">
                      <Text>{form.dealerGroupName}</Text>
                      <Button
                        variant="subtle"
                        size="xs"
                        onClick={() => setForm((current) => ({ ...current, dealerGroupId: null, dealerGroupName: '' }))}
                      >
                        {t('onboarding.group.change')}
                      </Button>
                    </Group>
                  ) : (
                    // KAN-652: the server searches; the picker shows its page as it came.
                    <Picker
                      rows={groupRows}
                      query={groupSearch}
                      onQueryChange={setGroupSearch}
                      onSelect={(row) => setForm((current) => ({ ...current, dealerGroupId: row.id, dealerGroupName: row.label }))}
                      placeholder={t('onboarding.group.searchPlaceholder')}
                      inputLabel={t('onboarding.group.pick')}
                      loading={groups.isPending}
                      emptyLabel={t('common.noMatches')}
                      autoFocus={false}
                    />
                  )}
                  {missing.error('group') && (
                    <Text size="xs" c="red" role="alert">
                      {missing.error('group')}
                    </Text>
                  )}
                </Stack>
              )}
            </Stack>
          )}
          {step === 1 && (
            <Stack gap="sm">
              <SimpleGrid cols={{ base: 1, sm: 2 }}>
                <TextInput label={t('business.legal.legalName')} value={form.legalName} onChange={(e) => set('legalName', e.currentTarget.value)} error={missing.error('legalName')} required />
                <TextInput label={t('business.legal.tradeName')} value={form.tradeName} onChange={(e) => set('tradeName', e.currentTarget.value)} />
                <Select
                  label={t('business.legal.legalForm')}
                  data={legalForms.options}
                  value={form.legalForm}
                  onChange={(v) => set('legalForm', v)}
                  clearable
                />
                <Select
                  label={t('business.legal.franchiseType')}
                  data={FRANCHISE_TYPES.map((v) => ({ value: v, label: t(`business.legal.franchiseTypes.${v}`) }))}
                  value={form.franchiseType}
                  onChange={(v) => set('franchiseType', v)}
                  error={missing.error('franchiseType')}
                  required
                />
                <TextInput label={t('business.legal.uid')} placeholder="CHE-123.456.789" value={form.uid} onChange={(e) => set('uid', e.currentTarget.value)} error={missing.error('uid')} required />
                <TextInput label={t('business.addresses.phone')} placeholder="+41 44 123 45 67" value={form.phone} onChange={(e) => set('phone', e.currentTarget.value)} error={missing.error('phone')} required />
              </SimpleGrid>
              <Text fw={500} fz="sm">
                {t('onboarding.legal.seat')}
              </Text>
              <SimpleGrid cols={{ base: 2, sm: 4 }}>
                <TextInput label={t('business.addresses.street')} value={form.street} onChange={(e) => set('street', e.currentTarget.value)} error={missing.error('street')} required />
                <TextInput label={t('business.addresses.houseNumber')} value={form.houseNumber} onChange={(e) => set('houseNumber', e.currentTarget.value)} error={missing.error('houseNumber')} required />
                <TextInput label={t('business.addresses.postalCode')} value={form.postalCode} onChange={(e) => set('postalCode', e.currentTarget.value)} error={missing.error('postalCode')} required />
                <TextInput label={t('business.addresses.locality')} value={form.locality} onChange={(e) => set('locality', e.currentTarget.value)} error={missing.error('locality')} required />
                <Select label={t('business.addresses.canton')} data={CANTON_OPTIONS} value={form.canton} onChange={(v) => set('canton', v)} searchable error={missing.error('canton')} required />
              </SimpleGrid>
            </Stack>
          )}
          {step === 2 && (
            <Stack gap="xs">
              <Text fz="sm" c="dimmed">
                {t('onboarding.modulesHint')}
              </Text>
              {ONBOARDING_MODULES.map((module) => (
                <Checkbox
                  key={module}
                  label={t(`onboarding.modules.${module}`)}
                  checked={form.modules.includes(module)}
                  onChange={(e) =>
                    set('modules', e.currentTarget.checked ? [...form.modules, module] : form.modules.filter((m) => m !== module))
                  }
                />
              ))}
            </Stack>
          )}
          {step === 3 && (
            <SimpleGrid cols={{ base: 1, sm: 2 }}>
              <TextInput label={t('usersAdmin.fields.firstName')} value={form.firstName} onChange={(e) => set('firstName', e.currentTarget.value)} error={missing.error('firstName')} required />
              <TextInput label={t('usersAdmin.fields.lastName')} value={form.lastName} onChange={(e) => set('lastName', e.currentTarget.value)} error={missing.error('lastName')} required />
              <TextInput label={t('usersAdmin.fields.email')} type="email" value={form.email} onChange={(e) => set('email', e.currentTarget.value)} error={missing.error('email')} required />
              <Select
                label={t('usersAdmin.fields.jobTitle')}
                data={USER_ROLE_VALUES.map((r) => ({ value: r, label: userRoleLabel(t, r) }))}
                value={form.role}
                onChange={(v) => set('role', v as UserRole | null)}
                error={missing.error('role')}
                required
              />
              <MultiSelect
                label={t('usersAdmin.fields.primaryRole')}
                data={GRANTABLE_ACCESS_ROLES.map((r) => ({ value: r, label: accessRoleLabel(t, r) }))}
                value={form.accessRoles}
                onChange={(v) => set('accessRoles', v as AccessRole[])}
                error={missing.error('accessRoles')}
                required
              />
              <Text fz="sm" c="dimmed" style={{ alignSelf: 'end' }}>
                {t('onboarding.manager.hint')}
              </Text>
            </SimpleGrid>
          )}
          {step === 4 && (
            <Stack gap="sm">
              <Table>
                <Table.Tbody>
                  {reviewRows.map(([label, value]) => (
                    <Table.Tr key={label}>
                      {/* On a narrow window the name gives way to the entry, and a long e-mail address wraps. */}
                      <Table.Th w={{ base: '40%', sm: 220 }}>{label}</Table.Th>
                      <Table.Td style={{ overflowWrap: 'anywhere' }}>{value}</Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
              <Text fz="sm" c="dimmed">
                {t('onboarding.review.nothingCommercial')}
              </Text>
            </Stack>
          )}
        </Wizard>
      </Paper>
    </Stack>
  )
}
