import { useEffect, useMemo, useState, type Dispatch, type ReactNode, type SetStateAction } from 'react'
import { Checkbox, Group, MultiSelect, SegmentedControl, Select, Stack, TagsInput, Text, Textarea, TextInput } from '@mantine/core'
import { useDebouncedValue } from '@mantine/hooks'
import { useForm } from '@mantine/form'
import { useTranslation } from 'react-i18next'
import {
  ChfInput,
  FoldableSection,
  RepeatableRowGroup,
  Wizard,
  type RepeatableRowPatch,
  type RepeatableRowValue,
  type WizardStep,
} from '@nexotec/ui-kit'
import { useFieldHint } from '../../../shared/useFieldHint'
import { useCanWrite } from '../../../auth/useCanWrite'
import { api } from '../../../api/client'
import { useAuth } from '../../../auth/AuthContext'
import { useAdvisorOptions } from '../../../shared/useAdvisorOptions'
import {
  LANGUAGE_OPTIONS,
  translatedEmailTypeOptions,
  translatedGenderOptions,
  translatedLifecycleOptions,
  translatedPaymentTermsOptions,
  translatedPhoneTypeOptions,
  translatedPreferredChannelOptions,
  translatedSalutationOptions,
  translatedSourceOptions,
  translatedLegalFormOptions,
  translatedRoleOptions,
} from '../contactOptions'
import { SUPPORTED_LANGUAGES } from '../../../i18n'
import { AddressSearchField } from '../../../shared/address/AddressSearchField'
import { DuplicateWarningPanel } from './DuplicateWarningPanel'
import { ContactGroupsPicker } from './contact-detail/ContactGroupsField'
import { ContactPointFormatError, contactPointFormatFault, type ContactPointKind } from '../contactPointFormat'
import { contactPointRowLabels } from './contact-detail/contactPointRowLabels'
import { COMPACT_PHONE_INPUT_MIN_WIDTH, PhoneInput } from './PhoneInput'
import { useCountryOptions } from '../hooks/useCountryOptions'
import { useIdempotencyKey } from '../../../shared/useIdempotencyKey'
import type {
  ContactRole,
  ContactCreateInput,
  ContactDuplicateCandidate,
  ContactDuplicateCandidateList,
  ContactLifecycleStatus,
  ContactRead,
  ContactSource,
  ContactType,
  EmailType,
  Gender,
  Language,
  LegalForm,
  PaymentTerms,
  PhoneType,
  PreferredChannel,
  Salutation,
} from '../../../api/types'
import { fieldFormatText, refusalText } from '../../../shared/fieldRefusal'
import { ApiError } from '../../../api/client'
import { refusedBodyKey } from '../../../shared/apiRefusal'
import { DateField } from '../../../shared/DateField'

interface FormValues {
  language: Language
  salutation: Salutation | ''
  firstName: string
  lastName: string
  birthDate: string
  nationality: string
  companyName: string
  legalForm: LegalForm | ''
  taxId: string
  preferredChannel: PreferredChannel | ''
  lifecycleStatus: ContactLifecycleStatus
  source: ContactSource | ''
  marketingConsent: boolean
  noAdvertising: boolean
  hasAddress: boolean
  street: string
  line2: string
  houseNumber: string
  postalCode: string
  locality: string
  // ISO 3166-1 alpha-2, defaults to CH — validated against the `country`
  // reference list server-side (KAN-32).
  country: string
  // KAN-951 — the record's other fields, as Contact 360 edits them (the
  // create form is the edit form, UI/UX Specification § Shared forms).
  title: string
  gender: Gender
  website: string
  newsletter: boolean
  paymentTerms: PaymentTerms | ''
  creditLimit: string | number
  iban: string
  vatRegistered: boolean
  vatStatusConfirmed: boolean
  contactSince: string
  nextFollowUp: string
  tags: string[]
  contactGroups: string[]
  notes: string
}

const EMPTY_VALUES: FormValues = {
  language: 'de',
  salutation: '',
  firstName: '',
  lastName: '',
  birthDate: '',
  nationality: '',
  companyName: '',
  legalForm: '',
  taxId: '',
  preferredChannel: '',
  lifecycleStatus: 'prospect',
  source: '',
  marketingConsent: false,
  noAdvertising: false,
  hasAddress: false,
  street: '',
  line2: '',
  houseNumber: '',
  postalCode: '',
  locality: '',
  country: 'CH',
  title: '',
  gender: 'unspecified',
  website: '',
  newsletter: false,
  paymentTerms: '',
  creditLimit: '',
  iban: '',
  vatRegistered: false,
  vatStatusConfirmed: false,
  contactSince: '',
  nextFollowUp: '',
  tags: [],
  contactGroups: [],
  notes: '',
}

export interface ContactCreateFlowProps {
  onSuccess: (contact: ContactRead) => void;
  onCancel: () => void;
  /** Whether the request is on its way: the dialog around the form is held while it is (KAN-1700). */
  onSubmitting?: (submitting: boolean) => void;
  /** The type the form opens with (the user may still change it) — e.g. an
   * "Add business contact" entry point elsewhere in the app. */
  initialContactType?: ContactType;
  /** FR-04: "shows matches in a side panel with an 'open this contact
   * instead' action." Omit to hide the "Open instead" affordance (e.g.
   * an embedding context with nowhere sensible to navigate to). */
  onOpenExisting?: (contactId: string) => void;
  /** KAN-465: the roles the new contact starts with. The user may still
   * change them. A function presets them by the type chosen in step 1:
   * the car page's purchase gives a business «Lieferant» and a private person
   * no role (KAN-1262). */
  initialRoles?: ContactRole[] | ((contactType: ContactType) => ContactRole[]);
}

/** The body fields in front of «Weitere Angaben» (KAN-1308): a schema refusal whose top-level
 * field is any other (`addresses`, `iban`, `website`, …) opens the fold, so what it names is on screen. */
const FRONT_FIELDS = new Set([
  'contactType', 'salutation', 'firstName', 'lastName', 'companyName', 'legalForm', 'taxId', 'phones', 'emails', 'language', 'roles',
])

/**
 * KAN-1308 (Anto, 22.12.2026; FR-03): the new contact on one page. «Privatperson» / «Firma» is a
 * choice at its top (changing it keeps what was typed), then what is always needed — salutation and
 * name, or company, legal form and UID; phone and e-mail; correspondence language; roles — and every
 * other field of the record folded under «Weitere Angaben», in the order of Contact 360's cards.
 *
 * This is the reusable container, not a page: it owns the form's state, its validation and the
 * POST /contacts call, takes onSuccess / onCancel instead of navigating, and renders no page
 * chrome, so every door (the list, a picker, an offer, a valuation, a purchase, a workshop order)
 * opens the same form through `ContactCreateDialog`.
 */
export function ContactCreateFlow({ onSuccess, onCancel, onSubmitting, initialContactType, onOpenExisting, initialRoles }: ContactCreateFlowProps) {
  const { t, i18n } = useTranslation()
  const hint = useFieldHint()
  // One page: a single step, so the kit's wizard draws no step line (KAN-1308).
  const steps: WizardStep[] = [{ id: 'details', label: t('contactCreate.steps.details') }]
  const [moreOpen, setMoreOpen] = useState(false)
  const [contactType, setContactType] = useState<ContactType>(initialContactType ?? 'individual')
  // KAN-464: the roles the new contact holds — a customer unless the user
  // chooses otherwise; KAN-1280: none is allowed (a private seller). Without the customer role the contact
  // has no lifecycle status of its own (Q1), so the field is not offered.
  // Q3: a user who may not give the customer role (inventory) creates
  // suppliers — the contact option is shown, not selectable.
  const mayWriteCustomerRole = useCanWrite('contact_customer_role')
  // Until the user picks, the preset (by type, KAN-1262) applies; without one
  // the default follows the session (it may still be loading).
  const [chosenRoles, setRoles] = useState<ContactRole[] | null>(null)
  const presetRoles = typeof initialRoles === 'function' ? initialRoles(contactType) : initialRoles
  const roles: ContactRole[] = chosenRoles ?? presetRoles ?? (mayWriteCustomerRole ? ['customer'] : ['supplier'])
  const roleOptions = translatedRoleOptions(t).map((option) =>
    option.value === 'customer' && !mayWriteCustomerRole ? { ...option, disabled: true } : option,
  )
  const holdsCustomer = roles.includes('customer')
  // § ADR-067 — the same RepeatableRowGroup the detail screen uses, in
  // `create` mode: one primary per type-group, marking a new primary
  // unmarks the old in the same interaction, consent on the row. Held in
  // memory (no contact exists yet) and flushed with the create POST; the
  // per-mutation callbacks are the local-array equivalent of the detail
  // screen's PATCH calls.
  const [phones, setPhones] = useState<RepeatableRowValue[]>([])
  const [emails, setEmails] = useState<RepeatableRowValue[]>([])
  const phoneRowGroup = useMemo(() => controlledRowGroup(setPhones, 'phone'), [])
  const emailRowGroup = useMemo(() => controlledRowGroup(setEmails, 'email'), [])
  // KAN-951: a row's own «Speichern» refuses a value without the format, in
  // the row, in the sentence the API's refusal of that field is said in.
  const describeRowError = (err: unknown) =>
    err instanceof ContactPointFormatError ? fieldFormatText(t, err.field) : refusalText(t, err, 'contactDetail.errors.somethingWentWrong')
  // KAN-924: a value typed into an add row and not yet saved with that row's
  // «Speichern» still counts at «Kontakt erstellen» — it is sent with the
  // saved rows, as if the row had been saved.
  const [phoneDraft, setPhoneDraft] = useState<ContactPointDraft | null>(null)
  const [emailDraft, setEmailDraft] = useState<ContactPointDraft | null>(null)
  const phonesToSend = withDraft(phones, phoneDraft)
  const emailsToSend = withDraft(emails, emailDraft)
  // Shown beside the channel groups once a submit lacked both (KAN-924).
  const [contactPointMissing, setContactPointMissing] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  // Also said over when the form goes away with its answer: the dialog may stay mounted, closed.
  useEffect(() => {
    if (!submitting || !onSubmitting) return
    onSubmitting(true)
    return () => onSubmitting(false)
  }, [submitting, onSubmitting])
  const [error, setError] = useState<string | null>(null)
  const [duplicates, setDuplicates] = useState<ContactDuplicateCandidate[]>([])

  // Reused across retries of the same logical submit attempt (e.g. a
  // network error and a re-click of Submit) so the backend's idempotency
  // check — POST /contacts accepts an Idempotency-Key header — collapses
  // them into one contact instead of creating duplicates.
  const idempotencyKey = useIdempotencyKey()

  // FR-03 / FR-13: correspondence language is a CONTACT field, but it
  // pre-fills from the acting user's current UI language (and stays freely
  // overridable). It is never bound to i18n.language after this initial seed.
  // Take the base subtag so a region-tagged UI language ("fr-CH") still seeds
  // "fr" rather than silently falling back to "de".
  const uiBaseLanguage = i18n.language.split('-')[0]
  const initialLanguage: Language = (SUPPORTED_LANGUAGES as readonly string[]).includes(uiBaseLanguage)
    ? (uiBaseLanguage as Language)
    : 'de'
  const form = useForm<FormValues>({ initialValues: { ...EMPTY_VALUES, language: initialLanguage } })
  const { options: countryOptions } = useCountryOptions()
  // D-24: the advisor is the acting user unless the user picks another —
  // shown so, and left out of the POST until changed (the API then sets it).
  const currentUserId = useAuth().user?.id ?? null
  const { options: advisorOptions } = useAdvisorOptions()
  // KAN-1046 (D-24: nullable, clearable): `undefined` until the user touches
  // the field (the acting user is shown and the POST leaves it out), `null`
  // once cleared (the POST says «no advisor»), else the chosen user.
  const [chosenAdvisor, setChosenAdvisor] = useState<string | null | undefined>(undefined)
  const f = (key: string) => t(`contactDetail.overview.fields.${key}`)
  const section = (key: string) => (
    <Text size="sm" fw={600} mt="xs">
      {t(`contactDetail.overview.cards.${key}`)}
    </Text>
  )

  // FR-04: "While the user types name, email or phone in the create form,
  // the system queries a duplicate-check endpoint (debounced, per
  // keystroke)... never a blocking gate." The endpoint takes a single `q`
  // matched broadly server-side against name/company/email/phone, so one
  // debounced query is enough — priority order (name, then email, then
  // phone) picks whichever field is most likely to be the one the user is
  // currently filling in, per US-02's own example ("while I type a new
  // contact's name").
  const dedupeSignal =
    (contactType === 'individual' ? form.values.lastName : form.values.companyName).trim() ||
    emailsToSend[0]?.value.trim() ||
    phonesToSend[0]?.value.trim() ||
    ''
  const [debouncedDedupeSignal] = useDebouncedValue(dedupeSignal, 350)

  useEffect(() => {
    if (debouncedDedupeSignal.length < 2) {
      setDuplicates([])
      return
    }
    let cancelled = false
    api
      .get<ContactDuplicateCandidateList>(`/contacts/duplicate-check?q=${encodeURIComponent(debouncedDedupeSignal)}`)
      .then((res) => {
        if (!cancelled) setDuplicates(res.items)
      })
      .catch(() => {
        if (!cancelled) setDuplicates([])
      })
    return () => {
      cancelled = true
    }
  }, [debouncedDedupeSignal])

  const handleSubmit = async () => {
    const values = form.values
    setError(null)

    if (contactType === 'individual' && (!values.firstName.trim() || !values.lastName.trim())) {
      setError(t('contactCreate.validation.individualNameRequired'))
      return
    }
    if (contactType === 'business' && !values.companyName.trim()) {
      setError(t('contactCreate.validation.companyNameRequired'))
      return
    }
    const hasContactPoint = phonesToSend.length > 0 || emailsToSend.length > 0
    setContactPointMissing(!hasContactPoint)
    if (!hasContactPoint) {
      setError(t('contactCreate.validation.contactPointRequired'))
      return
    }
    // KAN-951: a row's value is checked again here — a row whose value was
    // changed after its «Speichern», or typed and never saved (KAN-924).
    const formatFault =
      phonesToSend.map((p) => contactPointFormatFault('phone', p.value)).find(Boolean) ??
      emailsToSend.map((e) => contactPointFormatFault('email', e.value)).find(Boolean)
    if (formatFault) {
      setError(fieldFormatText(t, formatFault))
      return
    }

    setSubmitting(true)
    try {
      const payload: ContactCreateInput = {
        contactType,
        language: values.language,
        // A company has no salutation (ADR-380 (13)); one typed before the type was changed is not sent.
        salutation: contactType === 'individual' ? values.salutation || null : null,
        preferredChannel: values.preferredChannel || null,
        phones: phonesToSend
          .map((p) => ({ phoneType: p.type as PhoneType, phoneE164: p.value, isPrimary: p.isPrimary, label: p.label ?? null })),
        emails: emailsToSend
          .map((e) => ({ emailType: e.type as EmailType, emailAddress: e.value, isPrimary: e.isPrimary, label: e.label ?? null })),
        // KAN-30: ContactCreate expects addresses: ContactAddressCreate[]
        // (ADR-067 child rows), never a flat `address` field.
        addresses: values.hasAddress
          ? [
              {
                addressType: 'domicile',
                addressStreet: values.street,
                addressLine2: values.line2 || null,
                addressHouseNumber: values.houseNumber,
                addressPostalCode: values.postalCode,
                addressLocality: values.locality,
                addressCountry: values.country || 'CH',
                isPrimary: true,
              },
            ]
          : [],
        roles,
        ...(holdsCustomer ? { lifecycleStatus: values.lifecycleStatus } : {}),
        ...(holdsCustomer && chosenAdvisor !== undefined ? { advisorId: chosenAdvisor } : {}),
        source: values.source || null,
        marketingConsent: values.marketingConsent,
        // KAN-1683: only the mark; the server stamps the day and who.
        ...(values.noAdvertising ? { noAdvertising: true } : {}),
        website: values.website.trim() || null,
        newsletter: values.newsletter,
        paymentTerms: values.paymentTerms || null,
        creditLimit: values.creditLimit === '' ? null : String(values.creditLimit),
        iban: values.iban.trim() || null,
        vatRegistered: values.vatRegistered,
        vatStatusConfirmed: values.vatStatusConfirmed,
        contactSince: values.contactSince || null,
        nextFollowUp: values.nextFollowUp || null,
        tags: values.tags,
        contactGroups: values.contactGroups,
        notes: values.notes.trim() || null,
        ...(contactType === 'individual'
          ? {
              firstName: values.firstName,
              lastName: values.lastName,
              title: values.title.trim() || null,
              gender: values.gender,
              birthDate: values.birthDate || null,
              nationality: values.nationality || null,
            }
          : { companyName: values.companyName, legalForm: values.legalForm || null, taxId: values.taxId || null }),
      }
      const created = await api.post<ContactRead>('/contacts', payload, idempotencyKey.headers())
      idempotencyKey.renew()
      onSuccess(created)
    } catch (err) {
      setError(refusalText(t, err, 'contactCreate.errors.createFailed'))
      // The refused field is under «Weitere Angaben»: open it, so the user sees what is named.
      const field = err instanceof ApiError ? refusedBodyKey(err) : null
      if (field && !FRONT_FIELDS.has(field)) setMoreOpen(true)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Wizard
      steps={steps}
      activeIndex={0}
      onBack={() => undefined}
      onNext={() => void handleSubmit()}
      onCancel={onCancel}
      nextLabel={t('contactCreate.actions.next')}
      backLabel={t('contactCreate.actions.back')}
      cancelLabel={t('contactCreate.actions.cancel')}
      submitLabel={t('contactCreate.actions.submit')}
      submitting={submitting}
      error={error}
    >
      <Stack gap="sm">
        {/* A choice, not a step: changing it keeps what was typed. */}
        <SegmentedControl
          aria-label={t('contactCreate.steps.type')}
          value={contactType}
          onChange={(next) => setContactType(next as ContactType)}
          data={[
            { value: 'individual', label: t('contactCreate.type.individual.label') },
            { value: 'business', label: t('contactCreate.type.business.label') },
          ]}
        />
        {contactType === 'individual' ? (
          <>
            {/* KAN-1206, ADR-380 (13): the salutation is the form's first field (a person's only;
                a company has none), wherever the form is opened from. */}
            <Select
              label={t('contactCreate.fields.salutation')}
              data={translatedSalutationOptions(t)}
              clearable
              data-autofocus
              {...form.getInputProps('salutation')}
            />
            <Group grow>
              <TextInput label={t('contactCreate.fields.firstName')} required {...form.getInputProps('firstName')} />
              <TextInput label={t('contactCreate.fields.lastName')} required {...form.getInputProps('lastName')} />
            </Group>
          </>
        ) : (
          <>
            <TextInput label={t('contactCreate.fields.companyName')} required data-autofocus {...form.getInputProps('companyName')} />
            <Group grow>
              <Select label={t('contactCreate.fields.legalForm')} data={translatedLegalFormOptions(t)} clearable {...form.getInputProps('legalForm')} />
              <TextInput label={t('contactCreate.fields.uid')} placeholder={t('contactCreate.placeholders.uid')} {...form.getInputProps('taxId')} />
            </Group>
          </>
        )}

        {section('contactPoints')}
        <ContactRowGroup
          label={t('contactDetail.contactPoints.phoneNumbers')}
          addLabel={t('contactDetail.contactPoints.addPhone')}
          typeOptions={translatedPhoneTypeOptions(t)}
          defaultType="mobile"
          rows={phones}
          handlers={phoneRowGroup}
          describeError={describeRowError}
          checkValue={(value) => contactPointValueFault('phone', value)}
          onDraftChange={setPhoneDraft}
          valueLabel={t('contactDetail.contactPoints.phoneValueColumn')}
          renderValueEditor={(value, onChange) => (
            // KAN-460 (option A): the dialog is too narrow for the full country select.
            <PhoneInput compact label={t('contactDetail.phoneInput.country')} value={value} onChange={onChange} />
          )}
          valueEditorMinWidth={COMPACT_PHONE_INPUT_MIN_WIDTH}
          t={t}
        />
        <ContactRowGroup
          label={t('contactDetail.contactPoints.emailAddresses')}
          addLabel={t('contactDetail.contactPoints.addEmail')}
          typeOptions={translatedEmailTypeOptions(t)}
          defaultType="personal"
          rows={emails}
          handlers={emailRowGroup}
          describeError={describeRowError}
          checkValue={(value) => contactPointValueFault('email', value)}
          onDraftChange={setEmailDraft}
          valueLabel={t('contactDetail.contactPoints.emailValueColumn')}
          renderValueEditor={(value, onChange, autoFocus, name) => (
            <TextInput size="xs" type="email" aria-label={name} value={value} autoFocus={autoFocus} onChange={(e) => onChange(e.currentTarget.value)} />
          )}
          // KAN-460: the phone group's width, so both groups share one column template and line up.
          valueEditorMinWidth={COMPACT_PHONE_INPUT_MIN_WIDTH}
          t={t}
        />
        {/* KAN-924: the rule is said at the field before the submit, and
            marked there once a submit lacked both. */}
        <Text
          size="xs"
          c={contactPointMissing && phonesToSend.length === 0 && emailsToSend.length === 0 ? 'red' : 'dimmed'}
          role={contactPointMissing && phonesToSend.length === 0 && emailsToSend.length === 0 ? 'alert' : undefined}
          data-testid="contact-point-rule"
        >
          {contactPointMissing && phonesToSend.length === 0 && emailsToSend.length === 0
            ? t('contactCreate.validation.contactPointRequired')
            : t('contactCreate.contactPointRule')}
        </Text>

        {onOpenExisting && <DuplicateWarningPanel candidates={duplicates} onOpenExisting={onOpenExisting} />}

        <Select {...hint(t('contactCreate.fields.correspondenceLanguage'), t('contactCreate.descriptions.correspondenceLanguage'))}
          data={LANGUAGE_OPTIONS}
          allowDeselect={false}
          required
          {...form.getInputProps('language')}
        />
        <MultiSelect
          label={t('contactCreate.fields.roles')}
          data={roleOptions}
          value={roles}
          onChange={(next) => setRoles(next as ContactRole[])}
          required
        />

        <FoldableSection title={t('contactCreate.moreDetails')} sectionId="contact-create-more" open={moreOpen} onOpenChange={setMoreOpen}>
          <Stack gap="sm">
            {contactType === 'individual' ? (
              <>
                {section('identity')}
                {/* FR-17 — free text, rendered after the salutation in the letter opening. */}
                <TextInput label={f('title')} {...form.getInputProps('title')} />
                <Group grow>
                  <DateField label={t('contactCreate.fields.birthDate')} {...form.getInputProps('birthDate')} value={form.values.birthDate} />
                  {/* KAN-32 — chosen from the `country` reference list, not typed. */}
                  <Select
                    label={t('contactCreate.fields.nationality')}
                    data={countryOptions}
                    searchable
                    clearable
                    comboboxProps={{ withinPortal: true }}
                    {...form.getInputProps('nationality')}
                  />
                </Group>
                {/* FR-17 — segmentation only, distinct from salutation, never inferred (D-22). */}
                <Select label={f('gender')} data={translatedGenderOptions(t)} allowDeselect={false} {...form.getInputProps('gender')} />
              </>
            ) : null}
            {section('status')}
            <Select label={t('contactCreate.fields.preferredChannel')} data={translatedPreferredChannelOptions(t)} clearable {...form.getInputProps('preferredChannel')} />
            {holdsCustomer && (
              <Select label={t('contactCreate.fields.lifecycleStatus')} data={translatedLifecycleOptions(t)} {...form.getInputProps('lifecycleStatus')} />
            )}
            <Select label={t('contactCreate.fields.source')} data={translatedSourceOptions(t)} clearable {...form.getInputProps('source')} />
            <Checkbox label={t('contactCreate.fields.marketingConsent')} {...form.getInputProps('marketingConsent', { type: 'checkbox' })} />
            <Checkbox label={f('noAdvertising')} {...form.getInputProps('noAdvertising', { type: 'checkbox' })} />

            {section('commercialStanding')}
            <Select label={f('paymentTerms')} data={translatedPaymentTermsOptions(t)} clearable {...form.getInputProps('paymentTerms')} />
            <Group grow>
              {/* Advisory only — surfaced, never enforced (FR-18 region 4). */}
              <ChfInput label={f('creditLimit')} min={0} {...form.getInputProps('creditLimit')} />
              <TextInput label={f('iban')} placeholder="CH93 0076 2011 6238 5295 7" {...form.getInputProps('iban')} />
            </Group>
            <Checkbox label={f('vatRegistered')} {...form.getInputProps('vatRegistered', { type: 'checkbox' })} />
            <Checkbox label={f('vatStatusConfirmed')} {...form.getInputProps('vatStatusConfirmed', { type: 'checkbox' })} />

            {section('relationship')}
            {/* KAN-464 (Q1): the advisor is the customer role's. */}
            {holdsCustomer && (
              <Select
                label={f('advisor')}
                data={advisorOptions}
                value={chosenAdvisor === undefined ? currentUserId : chosenAdvisor}
                onChange={(next) => setChosenAdvisor(next)}
                clearable
                clearButtonProps={{ 'aria-label': t('common.clear') }}
                searchable
                comboboxProps={{ withinPortal: true }}
              />
            )}
            <Group grow>
              <DateField label={f('contactSince')} {...form.getInputProps('contactSince')} value={form.values.contactSince} />
              <DateField label={f('nextFollowUp')} {...form.getInputProps('nextFollowUp')} value={form.values.nextFollowUp} />
            </Group>
            <TextInput label={f('website')} placeholder="https://" {...form.getInputProps('website')} />
            <Checkbox label={f('newsletter')} {...form.getInputProps('newsletter', { type: 'checkbox' })} />
            <ContactGroupsPicker
              label={f('contactGroups')}
              value={form.values.contactGroups}
              onChange={(next) => form.setFieldValue('contactGroups', next)}
              withLabel
            />
            <TagsInput label={f('tags')} comboboxProps={{ withinPortal: true }} {...form.getInputProps('tags')} />
            <Textarea label={f('notes')} autosize minRows={2} {...form.getInputProps('notes')} />

            {section('address')}
            <Checkbox label={t('contactCreate.fields.hasAddress')} {...form.getInputProps('hasAddress', { type: 'checkbox' })} />
            {form.values.hasAddress && (
              <Stack gap="sm">
                {/* KAN-37: fills the five fields below from a Google Places pick; every field stays editable, line 2 is never touched. */}
                <AddressSearchField
                  country={form.values.country || 'CH'}
                  onSelect={(address) =>
                    form.setValues({
                      street: address.street,
                      houseNumber: address.houseNumber,
                      postalCode: address.postalCode,
                      locality: address.locality,
                      country: address.country || form.values.country || 'CH',
                    })
                  }
                />
                <Group grow>
                  <TextInput label={t('contactCreate.fields.street')} {...form.getInputProps('street')} />
                  <TextInput label={t('contactCreate.fields.houseNumber')} {...form.getInputProps('houseNumber')} />
                </Group>
                <TextInput label={t('contactCreate.fields.line2')} {...form.getInputProps('line2')} />
                <Group grow>
                  <TextInput label={t('contactCreate.fields.postalCode')} {...form.getInputProps('postalCode')} />
                  <TextInput label={t('contactCreate.fields.locality')} {...form.getInputProps('locality')} />
                </Group>
                <Select
                  label={t('contactCreate.fields.country')}
                  data={countryOptions}
                  searchable
                  allowDeselect={false}
                  comboboxProps={{ withinPortal: true }}
                  {...form.getInputProps('country')}
                />
              </Stack>
            )}
          </Stack>
        </FoldableSection>
      </Stack>
    </Wizard>
  )
}

interface RowGroupHandlers {
  onCreate: (draft: { type: string; value: string }) => Promise<void>
  onUpdate: (id: string, patch: RepeatableRowPatch) => Promise<void>
  onDelete: (id: string) => Promise<void>
}

/**
 * The in-memory equivalent of the detail screen's PATCH-backed handlers:
 * a freshly added row of a type with no current primary becomes the
 * primary, and marking a new primary clears the previous one of the same
 * type in the same update — the exact ADR-067 invariant
 * `RepeatableRowGroup` delegates to its caller.
 */
interface ContactPointDraft {
  type: string
  value: string
}

/** The saved rows with a value, plus the add row's unsaved draft when it has
 * one (KAN-924) — primary when no saved row of its type is. */
function withDraft(rows: RepeatableRowValue[], draft: ContactPointDraft | null): RepeatableRowValue[] {
  const saved = rows.filter((r) => r.value.trim())
  if (!draft || !draft.value.trim()) return saved
  return [
    ...saved,
    {
      id: 'draft',
      type: draft.type,
      value: draft.value.trim(),
      label: null,
      isPrimary: !saved.some((r) => r.type === draft.type && r.isPrimary),
      consentGranted: false,
    },
  ]
}

/** KAN-1046: a saved row edited in place is judged in its row, by the rule its
 * «Speichern» applied when it was added (KAN-951). */
function contactPointValueFault(kind: ContactPointKind, value: string): ContactPointFormatError | null {
  const fault = contactPointFormatFault(kind, value)
  return fault ? new ContactPointFormatError(fault) : null
}

function controlledRowGroup(setRows: Dispatch<SetStateAction<RepeatableRowValue[]>>, kind: ContactPointKind): RowGroupHandlers {
  return {
    onCreate: async ({ type, value }) => {
      // KAN-951: the row is refused, in the row, as the API would refuse it.
      const fault = contactPointFormatFault(kind, value)
      if (fault) throw new ContactPointFormatError(fault)
      setRows((prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          type,
          value,
          label: null,
          isPrimary: !prev.some((r) => r.type === type),
          consentGranted: false,
        },
      ])
    },
    onUpdate: async (id, patch) => {
      setRows((prev) => {
        const merged = prev.map((r) => (r.id === id ? { ...r, ...patch } : r))
        if (patch.isPrimary) {
          const target = merged.find((r) => r.id === id)
          if (target) return merged.map((r) => (r.type === target.type ? { ...r, isPrimary: r.id === id } : r))
        }
        return merged
      })
    },
    onDelete: async (id) => {
      setRows((prev) => prev.filter((r) => r.id !== id))
    },
  }
}

function ContactRowGroup({
  label,
  valueLabel,
  addLabel,
  typeOptions,
  defaultType,
  rows,
  handlers,
  renderValueEditor,
  valueEditorMinWidth,
  onDraftChange,
  describeError,
  checkValue,
  t,
}: {
  label: string
  addLabel: string
  typeOptions: { value: string; label: string }[]
  defaultType: string
  rows: RepeatableRowValue[]
  handlers: RowGroupHandlers
  valueLabel: string
  renderValueEditor: (value: string, onChange: (v: string) => void, autoFocus: boolean, accessibleName: string) => ReactNode
  valueEditorMinWidth?: number
  onDraftChange: (draft: ContactPointDraft | null) => void
  describeError: (err: unknown) => string
  checkValue: (value: string) => ContactPointFormatError | null
  t: (key: string, options?: Record<string, unknown>) => string
}) {
  return (
    <Stack gap="xs">
      <Text size="sm" fw={600}>
        {label}
      </Text>
      <RepeatableRowGroup
        mode="create"
        label={label}
        valueLabel={valueLabel}
        addLabel={addLabel}
        formerLabel={t('contactDetail.contactPoints.former')}
        typeOptions={typeOptions}
        defaultType={defaultType}
        rows={rows}
        renderValueEditor={renderValueEditor}
        valueEditorMinWidth={valueEditorMinWidth}
        onCreate={handlers.onCreate}
        onUpdate={handlers.onUpdate}
        onDelete={handlers.onDelete}
        labels={contactPointRowLabels(t)}
        onDraftChange={onDraftChange}
        describeError={describeError}
        checkValue={checkValue}
      />
    </Stack>
  )
}
