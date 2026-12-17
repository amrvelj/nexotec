import type { FilterFieldDef, FilterPredicate } from '@nexotec/ui-kit'
import { LANGUAGE_OPTIONS } from '../../i18n/languageEndonyms'
import { CANTON_OPTIONS } from '../../shared/cantons'
import { filterFieldsFromGridSchema, listQueryFilter } from '../../shared/gridSchema'
import type {
  ConsentScope,
  ContactRole,
  ContactRead,
  ConsentSource,
  ContactLifecycleStatus,
  ContactSource,
  ContactType,
  EmailType,
  Gender,
  GridSchemaRead,
  LegalForm,
  PaymentTerms,
  PhoneType,
  PreferredChannel,
  Salutation,
} from '../../api/types'

// The correspondence language is named in itself for every user (KAN-343):
// one list, shared with the reference-data screen.
export { LANGUAGE_OPTIONS } from '../../i18n/languageEndonyms'

// FR-13: the option lists, labelled in the UI language (contactEnums.* in
// the locale bundles). The plain English lists that stood beside them were
// read by no screen and went in KAN-995.
type Translate = (key: string) => string

export function translatedContactTypeOptions(t: Translate): { value: ContactType; label: string }[] {
  return [
    { value: 'individual', label: t('contactEnums.contactType.individual') },
    { value: 'business', label: t('contactEnums.contactType.business') },
  ]
}

export function translatedLifecycleOptions(t: Translate): { value: ContactLifecycleStatus; label: string }[] {
  return [
    { value: 'prospect', label: t('contactEnums.lifecycleStatus.prospect') },
    { value: 'active', label: t('contactEnums.lifecycleStatus.active') },
    { value: 'inactive', label: t('contactEnums.lifecycleStatus.inactive') },
    { value: 'do_not_contact', label: t('contactEnums.lifecycleStatus.do_not_contact') },
  ]
}

// KAN-464: the roles a contact holds (Kunde, Lieferant). Status, advisor and
// credit block belong to the customer role (Q1, app/contact/services/roles.py).
export const CONTACT_ROLES: ContactRole[] = ['customer', 'supplier']

export function translatedRoleOptions(t: Translate): { value: ContactRole; label: string }[] {
  return CONTACT_ROLES.map((value) => ({ value, label: t(`contactEnums.role.${value}`) }))
}

export function translatedRoleLabel(t: Translate, role: ContactRole): string {
  return t(`contactEnums.role.${role}`)
}

/** Whether the contact holds the customer role — the one its status, advisor
 * and credit block belong to. */
export function holdsCustomerRole(contact: Pick<ContactRead, 'roles'>): boolean {
  return (contact.roles ?? []).includes('customer')
}

/** Whether the contact is a supplier in Parts' sense: a company holding the role «supplier»
 * (ruling 199). A private person who sold the garage a car holds the role for Stock's purchase and
 * is no parts supplier (KAN-963). */
export function isSupplierBusiness(contact: Pick<ContactRead, 'roles' | 'contactType'>): boolean {
  return contact.contactType === 'business' && (contact.roles ?? []).includes('supplier')
}

/** Whether the contact's lifecycle status means anything to show: a contact
 * without the customer role has none, unless it is do-not-contact or merged
 * (those belong to every contact). */
export function showsLifecycleStatus(contact: Pick<ContactRead, 'roles' | 'lifecycleStatus'>): boolean {
  return holdsCustomerRole(contact) || contact.lifecycleStatus === 'do_not_contact' || contact.lifecycleStatus === 'merged'
}

export function translatedLifecycleLabel(t: Translate, status: ContactLifecycleStatus): string {
  return t(`contactEnums.lifecycleStatus.${status}`)
}

export function translatedContactTypeLabel(t: Translate, type: ContactType): string {
  return t(`contactEnums.contactType.${type}`)
}

export function translatedSalutationOptions(t: Translate): { value: Salutation; label: string }[] {
  return [
    { value: 'herr', label: t('contactEnums.salutation.herr') },
    { value: 'frau', label: t('contactEnums.salutation.frau') },
    { value: 'firma', label: t('contactEnums.salutation.firma') },
    { value: 'neutral', label: t('contactEnums.salutation.neutral') },
  ]
}

// D-21 — the pickable set is the four current values. `message` (legacy
// SMS) is never offered; translatedPreferredChannelLabel still resolves it
// for a contact who already holds it.
export function translatedPreferredChannelOptions(t: Translate): { value: PreferredChannel; label: string }[] {
  return [
    { value: 'email', label: t('contactEnums.preferredChannel.email') },
    { value: 'phone', label: t('contactEnums.preferredChannel.phone') },
    { value: 'post', label: t('contactEnums.preferredChannel.post') },
    { value: 'whatsapp', label: t('contactEnums.preferredChannel.whatsapp') },
  ]
}

export function translatedSourceOptions(t: Translate): { value: ContactSource; label: string }[] {
  return [
    { value: 'walk_in', label: t('contactEnums.source.walk_in') },
    { value: 'phone', label: t('contactEnums.source.phone') },
    { value: 'web_lead', label: t('contactEnums.source.web_lead') },
    { value: 'marketplace', label: t('contactEnums.source.marketplace') },
    { value: 'other', label: t('contactEnums.source.other') },
  ]
}

// KAN-104 item 4: the six legal-form codes, labelled in the UI language
// (contactEnums.legalForm.*). SA, Sàrl and Sagl are the French/Italian
// names of AG and GmbH, not separate forms (.claude/rules/contact.md).
const LEGAL_FORM_VALUES: LegalForm[] = ['ag', 'gmbh', 'einzelfirma', 'verein', 'genossenschaft', 'weitere']

export function translatedLegalFormOptions(t: Translate): { value: LegalForm; label: string }[] {
  return LEGAL_FORM_VALUES.map((value) => ({ value, label: t(`contactEnums.legalForm.${value}`) }))
}

export function translatedLegalFormLabel(t: Translate, value: LegalForm): string {
  return t(`contactEnums.legalForm.${value}`)
}

// Single-value label helpers, same shape as translatedLifecycleLabel /
// translatedContactTypeLabel above — for a grid cell that renders one
// stored enum value rather than a full option list (KAN-51).
export function translatedSalutationLabel(t: Translate, value: Salutation): string {
  return t(`contactEnums.salutation.${value}`)
}

export function translatedPreferredChannelLabel(t: Translate, value: PreferredChannel): string {
  return t(`contactEnums.preferredChannel.${value}`)
}

export function translatedSourceLabel(t: Translate, value: ContactSource): string {
  return t(`contactEnums.source.${value}`)
}

// FR-17 / FR-18 stored fields (KAN-50). `gender` is segmentation-only and
// distinct from `salutation`; `paymentTerms` is FR-18 region 4.
const GENDER_VALUES: Gender[] = ['female', 'male', 'other', 'unspecified']
const PAYMENT_TERMS_VALUES: PaymentTerms[] = ['prepayment', 'net_10', 'net_30', 'net_60', 'on_delivery']

export function translatedGenderOptions(t: Translate): { value: Gender; label: string }[] {
  return GENDER_VALUES.map((value) => ({ value, label: t(`contactEnums.gender.${value}`) }))
}

export function translatedGenderLabel(t: Translate, value: Gender): string {
  return t(`contactEnums.gender.${value}`)
}

export function translatedPaymentTermsOptions(t: Translate): { value: PaymentTerms; label: string }[] {
  return PAYMENT_TERMS_VALUES.map((value) => ({ value, label: t(`contactEnums.paymentTerms.${value}`) }))
}

export function translatedPaymentTermsLabel(t: Translate, value: PaymentTerms): string {
  return t(`contactEnums.paymentTerms.${value}`)
}

// FR-23 §1 (KAN-52) — per-channel consent scope + source, closed enums,
// stored language-independent.
const CONSENT_SCOPE_VALUES: ConsentScope[] = ['marketing', 'invoicing', 'service']
const CONSENT_SOURCE_VALUES: ConsentSource[] = ['form', 'counter', 'web', 'phone']

export function translatedConsentScopeOptions(t: Translate): { value: ConsentScope; label: string }[] {
  return CONSENT_SCOPE_VALUES.map((value) => ({ value, label: t(`contactEnums.consentScope.${value}`) }))
}

export function translatedConsentSourceOptions(t: Translate): { value: ConsentSource; label: string }[] {
  return CONSENT_SOURCE_VALUES.map((value) => ({ value, label: t(`contactEnums.consentSource.${value}`) }))
}

export function translatedVehiclePartyRoleLabel(t: Translate, role: 'owner' | 'keeper' | 'driver'): string {
  return t(`contactEnums.vehiclePartyRole.${role}`)
}

export function translatedPhoneTypeOptions(t: Translate): { value: PhoneType; label: string }[] {
  return [
    { value: 'mobile', label: t('contactEnums.channelType.mobile') },
    { value: 'landline', label: t('contactEnums.channelType.landline') },
    { value: 'work', label: t('contactEnums.channelType.work') },
    { value: 'fax', label: t('contactEnums.channelType.fax') },
  ]
}

export function translatedEmailTypeOptions(t: Translate): { value: EmailType; label: string }[] {
  return [
    { value: 'personal', label: t('contactEnums.channelType.personal') },
    { value: 'work', label: t('contactEnums.channelType.work') },
    { value: 'invoicing', label: t('contactEnums.channelType.invoicing') },
  ]
}

/** KAN-200 (FR-A-37): the advisor filter's "unassigned" option — the queue
 * a leaver's hand-over to nobody fills. */
export const UNASSIGNED_ADVISOR = '__unassigned__'

type FieldOption = { value: string; label: string }

/** The Contacts grid's filter fields (KAN-461 PR-2): one per field the served
 * schema gives conditions to (`shared/gridSchema.ts`), in schema order, sent
 * as `filter` predicates. Two fields filter through their own parameters,
 * because their values are no fixed code set the schema can serve: the
 * advisor (a person, or «Nicht zugewiesen» — FR-A-37's queue) and the
 * contact groups (the platform list's codes, KAN-466). They keep their
 * place in the schema's order. */
/** Two option lists keep their one shared source, whatever the schema's label
 * keys: the languages are named in themselves (KAN-343, `LANGUAGE_OPTIONS`),
 * the cantons by the reference list every screen uses (`CANTON_OPTIONS`). The
 * schema's own keys for them (`contactEnums.language.*`, `contactEnums.canton.*`)
 * have no text and are never looked up (KAN-1181). */
export const CONTACT_OWN_OPTIONS: Readonly<Record<string, FieldOption[]>> = {
  language: LANGUAGE_OPTIONS,
  addressCanton: CANTON_OPTIONS,
}

export function buildContactFilterFields(
  t: Translate,
  schema: GridSchemaRead | undefined,
  advisorOptions: FieldOption[],
  contactGroupOptions: FieldOption[],
): FilterFieldDef[] {
  if (!schema) return []
  const own: Record<string, FilterFieldDef> = {
    advisor: {
      id: 'advisor',
      label: t('contactsList.columns.advisor'),
      type: 'select',
      options: [{ value: UNASSIGNED_ADVISOR, label: t('contactsList.advisorFilter.unassigned') }, ...advisorOptions],
      conditions: ['is', 'isNot'],
    },
    contactGroups: {
      id: 'contactGroups',
      label: t('contactsList.columns.contactGroups'),
      type: 'select',
      options: contactGroupOptions,
      conditions: ['is', 'isNot'],
    },
  }
  return filterFieldsFromGridSchema(schema, t, CONTACT_OWN_OPTIONS)
    .map((field) => own[field.id] ?? field)
    .filter((field) => (field.conditions ?? []).length > 0)
}

/**
 * FilterPredicate[] → `/contacts` query params: a `filter` predicate per
 * schema field (KAN-461 PR-2); the advisor as `advisorUserId` /
 * `advisorUserIdNot`, its «Nicht zugewiesen» as `unassigned` / `assigned`
 * (KAN-200, KAN-476); the contact groups as `contactGroup` /
 * `contactGroupNot` (KAN-466).
 *
 * Every field and condition `buildContactFilterFields` offers is sent;
 * `architecture/grid-filters-are-applied.test.ts` fails if one is not
 * (KAN-458). The page passes only offered predicates (`offeredPredicates`).
 */
export function applyContactFilters(params: URLSearchParams, predicates: FilterPredicate[], fields: FilterFieldDef[]): void {
  for (const predicate of predicates) {
    const value = typeof predicate.value === 'string' ? predicate.value : undefined
    if (predicate.fieldId === 'advisor') {
      if (predicate.condition === 'is' && value === UNASSIGNED_ADVISOR) params.set('unassigned', 'true')
      else if (predicate.condition === 'is' && value !== undefined) params.set('advisorUserId', value)
      else if (predicate.condition === 'isNot' && value === UNASSIGNED_ADVISOR) params.set('assigned', 'true')
      else if (predicate.condition === 'isNot' && value !== undefined) params.set('advisorUserIdNot', value)
    } else if (predicate.fieldId === 'contactGroups') {
      if (predicate.condition === 'is' && value !== undefined) params.set('contactGroup', value)
      else if (predicate.condition === 'isNot' && value !== undefined) params.set('contactGroupNot', value)
    } else {
      const filter = listQueryFilter(predicate, fields)
      if (filter !== null) params.append('filter', filter)
    }
  }
}
