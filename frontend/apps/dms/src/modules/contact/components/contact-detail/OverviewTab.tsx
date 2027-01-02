import { useState } from 'react'
import { Group, Select, SimpleGrid, Stack, TagsInput, Text, Textarea, TextInput } from '@mantine/core'
import { Info } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { InlineEditDisplay, InlineEditField, KeyValueRow, OverviewCard, purple, radius, RefusalLine, slate, white } from '@nexotec/ui-kit'
import { BlockingFactsStrip } from './BlockingFactsStrip'
import {
  translatedEmailTypeOptions,
  translatedGenderOptions,
  LANGUAGE_OPTIONS,
  translatedLifecycleOptions,
  translatedPaymentTermsOptions,
  translatedPhoneTypeOptions,
  translatedPreferredChannelOptions,
  translatedSalutationOptions,
  translatedSourceOptions,
  translatedLegalFormOptions,
  holdsCustomerRole,
  isSupplierBusiness,
  translatedLifecycleLabel,
} from '../../contactOptions'
import { chfInlineEditor } from '../../../../shared/chfInlineEditor'
import { formatCurrencyChf, formatDate, formatDateOnly } from '../../../../shared/format'
import { inlineDateEditor } from '../../../../shared/inlineDateEditor'
import type { CountryOption } from '../../hooks/useCountryOptions'
import { useAdvisorOptions } from '../../../../shared/useAdvisorOptions'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { useInlineEditRefusal } from '../../../../shared/useInlineEditRefusal'
import { ContactPointsEditor, type ContactPointUpdatePatch } from './ContactPointsEditor'
import { ContactChannelsSummary, PreferredChannelBadge } from './ContactChannelsSummary'
import { ContactGroupsField } from './ContactGroupsField'
import { ContactRolesField } from './ContactRolesField'
import { NoAdvertisingField } from './NoAdvertisingField'
import { FieldRefusal, RefusableCheckboxRow } from './FieldRefusal'
import { ReadOnlyBadges } from './ReadOnlyValue'
import { leavesForTheRefusal, useRefusableSave } from './useRefusableSave'
import { AddressSearchField } from '../../../../shared/address/AddressSearchField'
import { PHONE_INPUT_MIN_WIDTH, PhoneInput } from '../PhoneInput'
import type { ContactEmailRead, ContactPhoneRead, ContactRead, ContactUpdateInput, EmailType, PhoneType } from '../../../../api/types'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { SupplierPartsSection } from '../../../parts'

/** The domicile address form's own field names — mapped onto
 * ContactAddressCreate/Update's addressStreet/addressHouseNumber/... at
 * the API boundary (ContactDetailPage's onSaveAddress), not here. */
export interface AddressDraft {
  street: string
  line2: string
  houseNumber: string
  postalCode: string
  locality: string
  country: string
}

interface OverviewTabProps {
  contact: ContactRead
  /** `contacts`: without it every field is its value as text, none opens an editor (KAN-1649). */
  canWrite?: boolean
  phones: ContactPhoneRead[]
  emails: ContactEmailRead[]
  onSaveField: (patch: Partial<ContactUpdateInput>) => Promise<void>
  isConflict: (err: unknown) => boolean
  onReload: () => void
  // KAN-30: an address is a /contacts/{id}/addresses child row (ADR-067),
  // not a PATCH-able field on the contact — ContactUpdate genuinely has
  // no `address` field. The caller (ContactDetailPage) owns the
  // POST-if-absent / PATCH-if-present / DELETE-if-cleared decision, same
  // as it owns the phone/email endpoints below.
  onSaveAddress: (draft: AddressDraft) => Promise<void>
  onCreatePhone: (row: { type: PhoneType; value: string }) => Promise<void>
  onUpdatePhone: (id: string, patch: ContactPointUpdatePatch<PhoneType>) => Promise<void>
  onDeletePhone: (id: string) => Promise<void>
  onCreateEmail: (row: { type: EmailType; value: string }) => Promise<void>
  onUpdateEmail: (id: string, patch: ContactPointUpdatePatch<EmailType>) => Promise<void>
  onDeleteEmail: (id: string) => Promise<void>
  // KAN-32 — the `country` reference list, resolved once by the page and
  // passed down for both the nationality field and the address country.
  countryOptions: CountryOption[]
  locale: string
}

interface FieldProps {
  onSaveField: OverviewTabProps['onSaveField']
  isConflict: OverviewTabProps['isConflict']
  onReload: OverviewTabProps['onReload']
  // KAN-473: the refused save's sentence and the reload label, in the UI language.
  describeError: (err: unknown) => string
  reloadLabel: string
  locale: string
  emptyLabel: string
  /** The user may not write the contact: the value as plain text (KAN-1649). */
  disabled: boolean
}

function TextField({
  label,
  value,
  patchKey,
  onSaveField,
  isConflict,
  onReload,
  describeError,
  reloadLabel,
  emptyLabel,
  disabled,
}: FieldProps & { label: string; value: string | null; patchKey: keyof ContactUpdateInput }) {
  const { t } = useTranslation()
  // KAN-1113: the value is a button named for the field it edits.
  const editLabel = t('common.editField', { field: label })
  return (
    <KeyValueRow label={label}>
      <InlineEditField
        value={value ?? ''}
        isEmpty={!value}
        emptyLabel={emptyLabel}
        editLabel={editLabel}
        disabled={disabled}
        onSave={(raw) => onSaveField({ [patchKey]: raw.trim() || null } as Partial<ContactUpdateInput>)}
        describeError={describeError}
        isConflict={isConflict}
        onReload={onReload}
        reloadLabel={reloadLabel}
      />
    </KeyValueRow>
  )
}

function DateField({
  label,
  value,
  patchKey,
  onSaveField,
  isConflict,
  onReload,
  describeError,
  reloadLabel,
  locale,
  emptyLabel,
  disabled,
}: FieldProps & { label: string; value: string | null; patchKey: keyof ContactUpdateInput }) {
  const { t } = useTranslation()
  // KAN-1113: the value is a button named for the field it edits.
  const editLabel = t('common.editField', { field: label })
  return (
    <KeyValueRow label={label}>
      <InlineEditField
        value={value ? formatDateOnly(value, locale) : ''}
        isEmpty={!value}
        emptyLabel={emptyLabel}
        editLabel={editLabel}
        disabled={disabled}
        editValue={value ?? ''}
        onSave={(raw) => onSaveField({ [patchKey]: raw || null } as Partial<ContactUpdateInput>)}
        describeError={describeError}
        isConflict={isConflict}
        onReload={onReload}
        reloadLabel={reloadLabel}
        renderEditor={inlineDateEditor(label)}
      />
    </KeyValueRow>
  )
}

function SelectField({
  label,
  value,
  options,
  patchKey,
  clearable,
  onSaveField,
  isConflict,
  onReload,
  describeError,
  reloadLabel,
  emptyLabel,
  disabled,
  readOnly,
}: FieldProps & {
  label: string
  value: string | null
  options: { value: string; label: string }[]
  patchKey: keyof ContactUpdateInput
  clearable?: boolean
  /** Shown, never edited, though the user writes the contact: the customer role's own
   * field, which his role may not write (KAN-464 Q3). */
  readOnly?: boolean
}) {
  const { t } = useTranslation()
  // KAN-1113: the value is a button named for the field it edits.
  const editLabel = t('common.editField', { field: label })
  const displayLabel = options.find((o) => o.value === value)?.label
  return (
    <KeyValueRow label={label}>
      <InlineEditField
        value={displayLabel ?? ''}
        isEmpty={!value}
        emptyLabel={emptyLabel}
        editLabel={editLabel}
        disabled={disabled || readOnly}
        editValue={value ?? ''}
        onSave={(raw) => onSaveField({ [patchKey]: raw || null } as Partial<ContactUpdateInput>)}
        describeError={describeError}
        isConflict={isConflict}
        onReload={onReload}
        reloadLabel={reloadLabel}
        renderEditor={({ value: v, onCommit, autoFocus }) => (
          <Select
            data={options}
            value={v || null}
            onChange={(next) => onCommit(next ?? '')}
            autoFocus={autoFocus}
            clearable={clearable}
            size="xs"
            comboboxProps={{ withinPortal: true }}
          />
        )}
      />
    </KeyValueRow>
  )
}

/** FR-17 `website` — scheme-normalised server-side, rendered as a live
 * link (region 3). Click the link's row (not the link) to edit. */
function WebsiteField({
  label,
  value,
  onSaveField,
  isConflict,
  onReload,
  emptyLabel,
  disabled,
}: Pick<FieldProps, 'onSaveField' | 'isConflict' | 'onReload' | 'emptyLabel' | 'disabled'> & { label: string; value: string | null }) {
  const { t } = useTranslation()
  // KAN-1113: the value is a button named for the field it edits.
  const editLabel = t('common.editField', { field: label })
  const [draft, setDraft] = useState(value ?? '')
  const [editing, setEditing] = useState(false)
  // KAN-1699: a refused save stays in the editor with what was typed, and says why.
  const { save, saving, refusal, clearRefusal, reloadLabel } = useRefusableSave(onSaveField, isConflict)
  const commit = async () => {
    if (saving) return
    if ((draft.trim() || null) === (value ?? null)) {
      clearRefusal()
      setEditing(false)
      return
    }
    if (await save({ website: draft.trim() || null })) setEditing(false)
  }
  // «Neu laden» shows the stored value again: the typed one was refused. Escape leaves the editor on
  // the stored value whatever the refusal was, as the kit's InlineEditField does.
  const cancel = () => {
    clearRefusal()
    setDraft(value ?? '')
    setEditing(false)
  }
  const reload = () => {
    cancel()
    onReload()
  }
  return (
    <KeyValueRow label={label}>
      {editing ? (
        <div data-field-editor>
          <TextInput
            autoFocus
            size="xs"
            aria-label={label}
            value={draft}
            disabled={saving}
            onChange={(e) => setDraft(e.currentTarget.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void commit()
              else if (e.key === 'Escape') {
                // KAN-1825: claimed, as the kit's InlineEditField does: inside the contact overlay
                // Escape closes this editor, not the overlay.
                e.preventDefault()
                cancel()
              }
            }}
            onBlur={(e) => !leavesForTheRefusal(e) && void commit()}
          />
          <FieldRefusal refusal={refusal} onReload={reload} reloadLabel={reloadLabel} />
        </div>
      ) : value ? (
        <Group gap={6} wrap="nowrap">
          <a href={value} target="_blank" rel="noreferrer noopener" style={{ color: purple[6] }}>
            {value}
          </a>
          {!disabled && (
            <button type="button" aria-label={editLabel} onClick={() => { setDraft(value); setEditing(true) }} style={{ border: 'none', background: 'none', cursor: 'pointer', color: slate[4], fontSize: 12 }}>
              ✎
            </button>
          )}
        </Group>
      ) : (
        // KAN-923: the kit's look of an editable value — the pencil at rest.
        <InlineEditDisplay isEmpty emptyLabel={emptyLabel} editLabel={editLabel} disabled={disabled} onStartEdit={() => { setDraft(''); setEditing(true) }}>
          {null}
        </InlineEditDisplay>
      )}
    </KeyValueRow>
  )
}

// KAN-168: a CHF field edits grouped with CHF (CHF 12'500), never as a raw number (ADR-076).
const chfEditor = chfInlineEditor({ min: 0 })

/** FR-18 region 4 `creditLimit` — advisory only. Shown as CHF, and edited
 * as CHF through the shared CHF editor (KAN-168). */
function MoneyField({
  label,
  value,
  patchKey,
  onSaveField,
  isConflict,
  onReload,
  describeError,
  reloadLabel,
  emptyLabel,
  disabled,
}: FieldProps & { label: string; value: string | null; patchKey: keyof ContactUpdateInput }) {
  const { t } = useTranslation()
  // KAN-1113: the value is a button named for the field it edits.
  const editLabel = t('common.editField', { field: label })
  const asNumber = value != null && value !== '' ? Number(value) : null
  return (
    <KeyValueRow label={label}>
      <InlineEditField
        value={asNumber != null && !Number.isNaN(asNumber) ? formatCurrencyChf(asNumber) : ''}
        isEmpty={value == null || value === ''}
        emptyLabel={emptyLabel}
        editLabel={editLabel}
        disabled={disabled}
        editValue={value ?? ''}
        onSave={(raw) => onSaveField({ [patchKey]: raw.trim() || null } as Partial<ContactUpdateInput>)}
        describeError={describeError}
        isConflict={isConflict}
        onReload={onReload}
        reloadLabel={reloadLabel}
        renderEditor={chfEditor}
      />
    </KeyValueRow>
  )
}

/** FR-17 `notes` — PII by default (audit-logged server-side). Multiline;
 * commits on blur. */
function NotesField({
  label,
  value,
  onSaveField,
  isConflict,
  onReload,
  emptyLabel,
  disabled,
}: Pick<FieldProps, 'onSaveField' | 'isConflict' | 'onReload' | 'emptyLabel' | 'disabled'> & { label: string; value: string | null }) {
  const { t } = useTranslation()
  // KAN-1113: the value is a button named for the field it edits.
  const editLabel = t('common.editField', { field: label })
  const [draft, setDraft] = useState(value ?? '')
  const [editing, setEditing] = useState(false)
  // KAN-1699: a refused save stays in the editor with what was typed, and says why.
  const { save, saving, refusal, clearRefusal, reloadLabel } = useRefusableSave(onSaveField, isConflict)
  const commit = async () => {
    if (saving) return
    if ((draft.trim() || null) === (value ?? null)) {
      clearRefusal()
      setEditing(false)
      return
    }
    if (await save({ notes: draft.trim() || null })) setEditing(false)
  }
  // «Neu laden» shows the stored value again: the typed one was refused. Escape leaves the editor on
  // the stored value whatever the refusal was, as the kit's InlineEditField does.
  const cancel = () => {
    clearRefusal()
    setDraft(value ?? '')
    setEditing(false)
  }
  const reload = () => {
    cancel()
    onReload()
  }
  return (
    <KeyValueRow label={label}>
      {editing ? (
        <div data-field-editor>
          <Textarea
            autoFocus
            size="xs"
            autosize
            minRows={2}
            aria-label={label}
            value={draft}
            disabled={saving}
            onChange={(e) => setDraft(e.currentTarget.value)}
            onKeyDown={(e) => {
              if (e.key !== 'Escape') return
              e.preventDefault() // KAN-1825: this editor's Escape, not the overlay's
              cancel()
            }}
            onBlur={(e) => !leavesForTheRefusal(e) && void commit()}
          />
          <FieldRefusal refusal={refusal} onReload={reload} reloadLabel={reloadLabel} />
        </div>
      ) : (
        // KAN-923: the kit's look of an editable value — the pencil at rest.
        <InlineEditDisplay
          isEmpty={!value}
          emptyLabel={emptyLabel}
          editLabel={editLabel}
          disabled={disabled}
          onStartEdit={() => {
            setDraft(value ?? '')
            setEditing(true)
          }}
        >
          <span style={{ whiteSpace: 'pre-wrap' }}>{value}</span>
        </InlineEditDisplay>
      )}
    </KeyValueRow>
  )
}

/** FR-17 `tags` — free per-group labels, full-replace on change. Not a
 * reference list (ADR-058). */
function TagsField({
  label,
  value,
  onSaveField,
  isConflict,
  onReload,
  disabled,
}: Pick<FieldProps, 'onSaveField' | 'isConflict' | 'onReload' | 'disabled'> & { label: string; value: string[] }) {
  // KAN-1699: a refused change keeps the tags as typed beside the refusal;
  // once saved, or on «Neu laden», the field shows the stored tags again.
  const { save, refusal, clearRefusal, reloadLabel } = useRefusableSave(onSaveField, isConflict)
  const [refused, setRefused] = useState<string[] | null>(null)
  const change = async (next: string[]) => {
    setRefused(next)
    if (await save({ tags: next })) setRefused(null)
  }
  const reload = () => {
    clearRefusal()
    setRefused(null)
    onReload()
  }
  return (
    <KeyValueRow label={label}>
      {disabled ? (
        <ReadOnlyBadges labels={value} />
      ) : (
        <>
          <TagsInput
            size="xs"
            aria-label={label}
            value={refusal && refused ? refused : value}
            onChange={(next) => void change(next)}
            comboboxProps={{ withinPortal: true }}
          />
          <FieldRefusal refusal={refusal} onReload={reload} reloadLabel={reloadLabel} />
        </>
      )}
    </KeyValueRow>
  )
}

function AddressField({
  contact,
  onSaveAddress,
  countryOptions,
  t,
  disabled,
}: Pick<FieldProps, 'disabled'> & {
  contact: ContactRead
  onSaveAddress: OverviewTabProps['onSaveAddress']
  countryOptions: CountryOption[]
  t: TFunction
}) {
  const draftFromContact = (): AddressDraft => ({
    street: contact.address?.addressStreet ?? '',
    line2: contact.address?.addressLine2 ?? '',
    houseNumber: contact.address?.addressHouseNumber ?? '',
    postalCode: contact.address?.addressPostalCode ?? '',
    locality: contact.address?.addressLocality ?? '',
    country: contact.address?.addressCountry ?? 'CH',
  })
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState<AddressDraft>(draftFromContact)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const startEdit = () => {
    setDraft(draftFromContact())
    setError(null)
    setEditing(true)
  }

  // No version column on ContactAddress (same as phone/email, ADR-067) —
  // no 409/If-Match here, so no conflict-specific UI, unlike the
  // versioned scalar fields TextField/SelectField/DateField save above.
  const save = async () => {
    setSaving(true)
    setError(null)
    try {
      await onSaveAddress(draft)
      setEditing(false)
    } catch (err) {
      setError(apiRefusalText(t, err, 'contactDetail.errors.failedToSave'))
    } finally {
      setSaving(false)
    }
  }

  const cancel = () => {
    setError(null)
    setEditing(false)
  }

  if (editing) {
    return (
      <div
        style={{ padding: `8px 0` }}
        onKeyDown={(e) => {
          // KAN-1920: Escape is this editor's, not the contact overlay's. An open list (the country,
          // the address search) closes first and keeps the editor.
          if (e.key !== 'Escape' || e.defaultPrevented) return
          e.preventDefault()
          // While the save is on its way the editor stays, so its refusal is seen (as «Abbrechen» waits).
          if (saving || (e.target instanceof HTMLElement && e.target.hasAttribute('data-expanded'))) return
          cancel()
        }}
      >
        <Stack gap="xs">
          {/* KAN-37: a Google Places pick fills the fields below; each stays editable, line 2 is never touched. */}
          <AddressSearchField
            size="xs"
            country={draft.country || 'CH'}
            onSelect={(address) =>
              setDraft((current) => ({
                ...current,
                street: address.street,
                houseNumber: address.houseNumber,
                postalCode: address.postalCode,
                locality: address.locality,
                country: address.country || current.country || 'CH',
              }))
            }
          />
          <Group grow gap="xs">
            <TextInput
              size="xs"
              label={t('contactDetail.overview.addressForm.street')}
              value={draft.street}
              onChange={(e) => setDraft({ ...draft, street: e.currentTarget.value })}
            />
            <TextInput
              size="xs"
              label={t('contactDetail.overview.addressForm.houseNumber')}
              value={draft.houseNumber}
              onChange={(e) => setDraft({ ...draft, houseNumber: e.currentTarget.value })}
            />
          </Group>
          <TextInput
            size="xs"
            label={t('contactDetail.overview.addressForm.line2')}
            value={draft.line2}
            onChange={(e) => setDraft({ ...draft, line2: e.currentTarget.value })}
          />
          <Group grow gap="xs">
            <TextInput
              size="xs"
              label={t('contactDetail.overview.addressForm.postalCode')}
              value={draft.postalCode}
              onChange={(e) => setDraft({ ...draft, postalCode: e.currentTarget.value })}
            />
            <TextInput
              size="xs"
              label={t('contactDetail.overview.addressForm.locality')}
              value={draft.locality}
              onChange={(e) => setDraft({ ...draft, locality: e.currentTarget.value })}
            />
          </Group>
          <Select
            size="xs"
            label={t('contactDetail.overview.addressForm.country')}
            data={countryOptions}
            value={draft.country || null}
            onChange={(next) => setDraft({ ...draft, country: next ?? 'CH' })}
            searchable
            allowDeselect={false}
            comboboxProps={{ withinPortal: true }}
          />
          {error && <RefusalLine text={error} />}
          <Group gap="xs">
            <button
              type="button"
              onClick={() => void save()}
              disabled={saving}
              style={{ fontSize: 12, fontWeight: 600, color: white, backgroundColor: purple[6], border: 'none', borderRadius: radius.sm, padding: '4px 10px', cursor: 'pointer' }}
            >
              {t('contactDetail.overview.addressForm.save')}
            </button>
            <button
              type="button"
              onClick={cancel}
              disabled={saving}
              style={{ fontSize: 12, fontWeight: 600, color: slate[6], background: 'none', border: 'none', cursor: 'pointer' }}
            >
              {t('contactDetail.overview.addressForm.cancel')}
            </button>
          </Group>
        </Stack>
      </div>
    )
  }

  const addr = contact.address
  const line = addr
    ? `${addr.addressLine2 ? `${addr.addressLine2}, ` : ''}${addr.addressStreet} ${addr.addressHouseNumber}, ${addr.addressPostalCode} ${addr.addressLocality}`
    : ''
  return (
    <KeyValueRow label={t('contactDetail.overview.fields.address')}>
      {/* KAN-923: the kit's look of an editable value — the pencil at rest, «Adresse erfassen» when empty. */}
      <InlineEditDisplay
        isEmpty={!addr}
        emptyLabel={t('common.notSet')}
        editLabel={t('common.editField', { field: t('contactDetail.overview.fields.address') })}
        emptyAction={t('contactDetail.overview.enterAddress')}
        disabled={disabled}
        onStartEdit={startEdit}
      >
        {line}
      </InlineEditDisplay>
    </KeyValueRow>
  )
}

export function OverviewTab({
  contact,
  canWrite = true,
  phones,
  emails,
  onSaveField,
  isConflict,
  onReload,
  onSaveAddress,
  onCreatePhone,
  onUpdatePhone,
  onDeletePhone,
  onCreateEmail,
  onUpdateEmail,
  onDeleteEmail,
  countryOptions,
  locale,
}: OverviewTabProps) {
  const { t } = useTranslation()
  const { describeError, reloadLabel } = useInlineEditRefusal()
  const disabled = !canWrite
  const fieldProps: FieldProps = { onSaveField, isConflict, onReload, describeError, reloadLabel, locale, emptyLabel: t('common.notSet'), disabled }
  // KAN-1699: what a field that saves at once needs to say a refusal beside itself.
  const boxProps = { onSaveField, isConflict, onReload, disabled }
  const f = t('contactDetail.overview.fields', { returnObjects: true }) as Record<string, string>
  // KAN-50 / D-24 — everyone who may advise in the acting Betrieb (its
  // active users and its active members, KAN-410), for the advisor picker.
  // The current advisor's stored label still renders when they are not in
  // this list (e.g. assigned in another Betrieb, or since deactivated).
  const { options: advisorOptions } = useAdvisorOptions()
  const isCustomer = holdsCustomerRole(contact)
  // KAN-464 Q3: the customer role's fields are shown read-only to a user who
  // may not write them (inventory); do-not-contact stays every writer's.
  const mayWriteCustomerRole = useCanWrite('contact_customer_role')
  const advisorSelectOptions =
    contact.advisorId && !advisorOptions.some((o) => o.value === contact.advisorId)
      ? [...advisorOptions, { value: contact.advisorId, label: contact.advisorLabel ?? contact.advisorId }]
      : advisorOptions

  return (
    <Stack gap="md">
      {/* FR-18 region 1 (KAN-44) — blocking facts sit ABOVE the cards, not
          inside one; absent entirely when neither applies. */}
      <BlockingFactsStrip contact={contact} />

      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
        <OverviewCard title={t('contactDetail.overview.cards.identity')}>
        {contact.contactType === 'individual' ? (
          <>
            <SelectField label={f.salutation} value={contact.salutation} options={translatedSalutationOptions(t)} patchKey="salutation" clearable {...fieldProps} />
            <TextField label={f.firstName} value={contact.firstName} patchKey="firstName" {...fieldProps} />
            <TextField label={f.lastName} value={contact.lastName} patchKey="lastName" {...fieldProps} />
            {/* FR-17 — free text, rendered after the salutation in the letter opening. */}
            <TextField label={f.title} value={contact.title} patchKey="title" {...fieldProps} />
            <DateField label={f.dateOfBirth} value={contact.birthDate} patchKey="birthDate" {...fieldProps} />
            {/* KAN-32 — chosen from the `country` reference list, not typed. */}
            <SelectField
              label={f.nationality}
              value={contact.nationality}
              options={countryOptions}
              patchKey="nationality"
              clearable
              {...fieldProps}
            />
            {/* FR-17 — segmentation only, distinct from salutation, never inferred. */}
            <SelectField label={f.gender} value={contact.gender} options={translatedGenderOptions(t)} patchKey="gender" {...fieldProps} />
          </>
        ) : (
          <>
            <TextField label={f.companyName} value={contact.companyName} patchKey="companyName" {...fieldProps} />
            {/* Legal form labels in the UI language (contactEnums.legalForm.*,
                KAN-104): SA / Sàrl / Sagl are the French and Italian names of
                AG / GmbH, not separate forms. */}
            <SelectField label={f.legalForm} value={contact.legalForm} options={translatedLegalFormOptions(t)} patchKey="legalForm" clearable {...fieldProps} />
          </>
        )}
        <SelectField label={f.correspondenceLanguage} value={contact.language} options={LANGUAGE_OPTIONS} patchKey="language" {...fieldProps} />
        {/* preferredChannel moved to the Contact card (FR-18 region 3, KAN-54) —
            it names a channel, so it belongs with the channels. */}
      </OverviewCard>

      <OverviewCard title={t('contactDetail.overview.cards.status')}>
        <ContactRolesField label={t('contactDetail.overview.fields.roles')} value={contact.roles ?? []} {...boxProps} />
        {/* KAN-464 (Q1): the lifecycle status is the customer role's. A contact
            without it keeps only do-not-contact, which belongs to every contact. */}
        {isCustomer ? (
          <SelectField label={f.lifecycleStatus} value={contact.lifecycleStatus} options={translatedLifecycleOptions(t)} patchKey="lifecycleStatus" readOnly={!mayWriteCustomerRole} {...fieldProps} />
        ) : (
          <RefusableCheckboxRow
            label={translatedLifecycleLabel(t, 'do_not_contact')}
            checked={contact.lifecycleStatus === 'do_not_contact'}
            patch={(checked) => ({ lifecycleStatus: checked ? 'do_not_contact' : 'active' })}
            {...boxProps}
          />
        )}
        {!isCustomer && (
          <Text fz="xs" c="dimmed">
            {t('contactDetail.overview.customerRoleFieldsHint')}
          </Text>
        )}
        <SelectField label={f.source} value={contact.source} options={translatedSourceOptions(t)} patchKey="source" clearable {...fieldProps} />
        <RefusableCheckboxRow label={f.marketingConsent} checked={contact.marketingConsent} patch={(checked) => ({ marketingConsent: checked })} {...boxProps} />
        <NoAdvertisingField contact={contact} locale={locale} onSaveField={onSaveField} disabled={disabled} />
      </OverviewCard>

      {/* FR-18 region 4 — "on what terms may I sell to them?". Finance's
          region. Placed here in FR-18 order (region 4 before region 5); a
          full re-ordering of this whole tab into FR-18's region sequence
          is a separate FR-18 conformance task. */}
      <OverviewCard title={t('contactDetail.overview.cards.commercialStanding')}>
        <SelectField
          label={f.paymentTerms}
          value={contact.paymentTerms}
          options={translatedPaymentTermsOptions(t)}
          patchKey="paymentTerms"
          clearable
          {...fieldProps}
        />
        {/* Advisory only — surfaced, never enforced (FR-18 region 4). */}
        <MoneyField label={f.creditLimit} value={contact.creditLimit} patchKey="creditLimit" {...fieldProps} />
        <TextField label={f.iban} value={contact.iban} patchKey="iban" {...fieldProps} />
        <RefusableCheckboxRow label={f.vatRegistered} checked={contact.vatRegistered} patch={(checked) => ({ vatRegistered: checked })} {...boxProps} />
        {/* KAN-295 — someone has checked "VAT-registered" (its "no" is also the
            default). The legacy import holds a non-registered contact's
            trade-in until this is ticked. */}
        <RefusableCheckboxRow label={f.vatStatusConfirmed} checked={contact.vatStatusConfirmed} patch={(checked) => ({ vatStatusConfirmed: checked })} {...boxProps} />
      </OverviewCard>

      {/* FR-18 region 5 — "what is our history and what happens next?".
          `website` is spec-region-3; grouped here pending the tab re-order. */}
      <OverviewCard title={t('contactDetail.overview.cards.relationship')}>
        {/* KAN-464 (Q1): the advisor is the customer role's. */}
        {isCustomer && (
          <SelectField
            label={f.advisor}
            value={contact.advisorId}
            options={advisorSelectOptions}
            patchKey="advisorId"
            clearable
            readOnly={!mayWriteCustomerRole}
            {...fieldProps}
          />
        )}
        <DateField label={f.contactSince} value={contact.contactSince} patchKey="contactSince" {...fieldProps} />
        <DateField label={f.nextFollowUp} value={contact.nextFollowUp} patchKey="nextFollowUp" {...fieldProps} />
        <WebsiteField label={f.website} value={contact.website} {...boxProps} emptyLabel={fieldProps.emptyLabel} />
        <RefusableCheckboxRow label={f.newsletter} checked={contact.newsletter} patch={(checked) => ({ newsletter: checked })} {...boxProps} />
        <ContactGroupsField label={f.contactGroups} value={contact.contactGroups ?? []} {...boxProps} />
        <TagsField label={f.tags} value={contact.tags ?? []} {...boxProps} />
        <NotesField label={f.notes} value={contact.notes} {...boxProps} emptyLabel={fieldProps.emptyLabel} />
      </OverviewCard>

      <OverviewCard title={t('contactDetail.overview.cards.address')}>
        <AddressField contact={contact} onSaveAddress={onSaveAddress} countryOptions={countryOptions} t={t} disabled={disabled} />
        {/* D-20 / KAN-55 — the address is optional at creation but a
            contract cannot be confirmed without one. A LIGHT note here
            (not a region-1 strip — this is a missing field, not a
            prohibition) so the advisor completes the record before they
            are sitting in front of the contact with a contract. */}
        {!contact.address && contact.lifecycleStatus !== 'merged' && (
          <Group gap={6} wrap="nowrap" mt={4} align="flex-start">
            <Info size={14} color={slate[5]} style={{ flexShrink: 0, marginTop: 2 }} />
            <Text size="xs" c="dimmed">
              {t('contactDetail.overview.addressRequiredForContract')}
            </Text>
          </Group>
        )}
        {/* Derived server-side from the postal code (D-13), never an
            input — labelled as such so it doesn't read as an empty box
            waiting to be filled in (KAN-30). */}
        <KeyValueRow label={f.cantonDerived}>
          <span style={{ fontStyle: contact.address?.addressCanton ? undefined : 'italic', color: contact.address?.addressCanton ? undefined : slate[3] }}>
            {contact.address?.addressCanton ?? t('common.notSet')}
          </span>
        </KeyValueRow>
      </OverviewCard>

      <OverviewCard title={t('contactDetail.overview.cards.record')}>
        <KeyValueRow label={f.contactNumber}>
          <span style={{ fontFamily: 'ui-monospace, SF Mono, Menlo, monospace' }}>{contact.contactNumber}</span>
        </KeyValueRow>
        <KeyValueRow label={f.created}>{formatDate(contact.createdAt, locale)}</KeyValueRow>
        <KeyValueRow label={f.lastChanged}>{formatDate(contact.updatedAt, locale)}</KeyValueRow>
      </OverviewCard>

      {/* KAN-460 (Anto's answer on the ticket, option A): the contact points take the
          screen's full width, so phone and e-mail rows fit their one-line
          column template with a header (about 872 px of row group, about
          910 px of card; one card of two side by side is 530-610 px on a
          1440-1600 px screen). Last, so the half-width cards keep their pairs. */}
      <div data-card="contact-points" style={{ gridColumn: '1 / -1' }}>
      <OverviewCard
        title={t('contactDetail.overview.cards.contactPoints')}
        badge={<PreferredChannelBadge preferredChannel={contact.preferredChannel} />}
      >
        <Stack gap="md">
          {/* FR-18 region 3 — read view: live tel:/mailto: links, primary
              of the preferred kind marked. The editors below still own
              add / edit / close. */}
          <ContactChannelsSummary
            phones={phones}
            emails={emails}
            address={contact.address ?? null}
            preferredChannel={contact.preferredChannel}
          />
          <SelectField
            label={f.preferredChannel}
            value={contact.preferredChannel}
            options={translatedPreferredChannelOptions(t)}
            patchKey="preferredChannel"
            clearable
            {...fieldProps}
          />
          <ContactPointsEditor<PhoneType>
            label={t('contactDetail.contactPoints.phoneNumbers')}
            addLabel={t('contactDetail.contactPoints.addPhone')}
            typeOptions={translatedPhoneTypeOptions(t)}
            rows={phones.map((p) => ({
              id: p.id,
              type: p.phoneType,
              value: p.phoneE164,
              label: p.label,
              isPrimary: p.isPrimary,
              validTo: p.validTo,
              doNotUse: p.doNotUse,
              doNotUseReason: p.doNotUseReason,
              consentGranted: p.consentGranted,
              consentScope: p.consentScope,
              consentSource: p.consentSource,
              consentTimestamp: p.consentTimestamp,
            }))}
            newRowType="mobile"
            readOnly={disabled}
            valueLabel={t('contactDetail.contactPoints.phoneValueColumn')}
            renderValueEditor={(value, onChange) => <PhoneInput label={t('contactDetail.phoneInput.country')} value={value} onChange={onChange} />}
            valueEditorMinWidth={PHONE_INPUT_MIN_WIDTH}
            onCreate={onCreatePhone}
            onUpdate={onUpdatePhone}
            onDelete={onDeletePhone}
          />
          <ContactPointsEditor<EmailType>
            label={t('contactDetail.contactPoints.emailAddresses')}
            addLabel={t('contactDetail.contactPoints.addEmail')}
            typeOptions={translatedEmailTypeOptions(t)}
            rows={emails.map((e) => ({
              id: e.id,
              type: e.emailType,
              value: e.emailAddress,
              label: e.label,
              isPrimary: e.isPrimary,
              validTo: e.validTo,
              doNotUse: e.doNotUse,
              doNotUseReason: e.doNotUseReason,
              consentGranted: e.consentGranted,
              consentScope: e.consentScope,
              consentSource: e.consentSource,
              consentTimestamp: e.consentTimestamp,
            }))}
            newRowType="personal"
            readOnly={disabled}
            valueLabel={t('contactDetail.contactPoints.emailValueColumn')}
            renderValueEditor={(value, onChange, autoFocus, name) => (
              <TextInput size="xs" type="email" aria-label={name} value={value} onChange={(e) => onChange(e.currentTarget.value)} autoFocus={autoFocus} />
            )}
            // KAN-460: the phone group's width, so both groups share one column template and line up.
            valueEditorMinWidth={PHONE_INPUT_MIN_WIDTH}
            onCreate={onCreateEmail}
            onUpdate={onUpdateEmail}
            onDelete={onDeleteEmail}
          />
        </Stack>
      </OverviewCard>
      </div>

      {/* KAN-963 (Parts, section 3.2): a company contact holding the role «supplier» gets the
          section Parts adds; the section itself hides where the Betrieb holds no Aftersales or the
          user may not read it. Full width, after the contact points. */}
      {isSupplierBusiness(contact) && (
        <div data-card="supplier-parts" style={{ gridColumn: '1 / -1' }}>
          <SupplierPartsSection contactId={contact.id} />
        </div>
      )}
      </SimpleGrid>
    </Stack>
  )
}
