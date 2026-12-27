import type {
  ContactAddressRead,
  ContactEmailRead,
  ContactPhoneRead,
  ContactRead,
  EmailType,
  LocationRead,
  PhoneType,
} from '../api/types'

// Minimal, valid domain objects for render tests. Every field the screens
// actually read is populated; the rest gets a sane default so a test only
// has to spell out what it is asserting on.

export function contact(overrides: Partial<ContactRead> = {}): ContactRead {
  return {
    id: 'cust-1',
    groupId: 'group-1',
    contactNumber: 'K-1001',
    contactType: 'individual',
    language: 'de',
    salutation: 'herr',
    firstName: 'Hans',
    lastName: 'Muster',
    birthDate: null,
    nationality: null,
    companyName: null,
    legalForm: null,
    preferredChannel: null,
    address: null,
    lifecycleStatus: 'active',
    source: null,
    sourceRef: null,
    duplicateOfContactId: null,
    marketingConsent: false,
    noAdvertising: false,
    noAdvertisingAt: null,
    noAdvertisingById: null,
    noAdvertisingByLabel: null,
    creditBlock: false,
    creditBlockReason: null,
    creditBlockedAt: null,
    blocked: false,
    blockedReason: null,
    blockedAt: null,
    // FR-17 / FR-18 stored fields (KAN-50)
    title: null,
    gender: 'unspecified',
    website: null,
    newsletter: false,
    paymentTerms: null,
    creditLimit: null,
    iban: null,
    vatRegistered: false,
    vatStatusConfirmed: false,
    advisorId: null,
    advisorLabel: null,
    advisorLabelRefreshedAt: null,
    contactSince: null,
    nextFollowUp: null,
    notes: null,
    tags: [],
    roles: ['customer'],
    dealershipId: null,
    createdBy: null,
    updatedBy: null,
    version: 1,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-02-01T00:00:00Z',
    ...overrides,
  }
}

let phoneSeq = 0
export function phone(overrides: Partial<ContactPhoneRead> & { type?: PhoneType; value?: string } = {}): ContactPhoneRead {
  phoneSeq += 1
  const { type, value, ...rest } = overrides
  return {
    id: `phone-${phoneSeq}`,
    contactId: 'cust-1',
    phoneType: type ?? 'mobile',
    label: null,
    phoneE164: value ?? '+41 79 000 00 00',
    isPrimary: false,
    validFrom: '2026-01-01T00:00:00Z',
    validTo: null,
    doNotUse: false,
    doNotUseReason: null,
    consentGranted: false,
    consentScope: null,
    consentSource: null,
    consentTimestamp: null,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    ...rest,
  }
}

let emailSeq = 0
export function email(overrides: Partial<ContactEmailRead> & { type?: EmailType; value?: string } = {}): ContactEmailRead {
  emailSeq += 1
  const { type, value, ...rest } = overrides
  return {
    id: `email-${emailSeq}`,
    contactId: 'cust-1',
    emailType: type ?? 'personal',
    label: null,
    emailAddress: value ?? 'hans.muster@example.ch',
    isPrimary: false,
    validFrom: '2026-01-01T00:00:00Z',
    validTo: null,
    doNotUse: false,
    doNotUseReason: null,
    consentGranted: false,
    consentScope: null,
    consentSource: null,
    consentTimestamp: null,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    ...rest,
  }
}

export function contactAddress(overrides: Partial<ContactAddressRead> = {}): ContactAddressRead {
  return {
    id: 'address-1',
    contactId: 'cust-1',
    addressType: 'domicile',
    label: null,
    addressStreet: 'Bahnhofstrasse',
    addressLine2: null,
    addressHouseNumber: '1',
    addressPostalCode: '8001',
    addressLocality: 'Zürich',
    addressCanton: 'ZH',
    addressCountry: 'CH',
    isPrimary: true,
    validFrom: '2026-01-01T00:00:00Z',
    validTo: null,
    doNotUse: false,
    doNotUseReason: null,
    consentGranted: false,
    consentScope: null,
    consentSource: null,
    consentTimestamp: null,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

export function contactPage(items: ContactRead[]): {
  items: ContactRead[]
  nextCursor: string | null
  total: number
  totalIsEstimate: boolean
} {
  return { items, nextCursor: null, total: items.length, totalIsEstimate: false }
}

/** KAN-204 — a site of the Betrieb, active, in Zürich. */
export function location(overrides: Partial<LocationRead> = {}): LocationRead {
  return {
    id: 'loc-1',
    dealershipId: 'dealership-1',
    code: 'ZH-NORD',
    name: 'Zürich Nord',
    locationTypes: ['showroom', 'workshop'],
    addressStreet: 'Thurgauerstrasse',
    addressHouseNumber: '40',
    addressPostalCode: '8050',
    addressLocality: 'Zürich',
    addressCanton: 'ZH',
    addressCountry: 'CH',
    contactPerson: null,
    phone: '+41441234567',
    email: null,
    leadEmail: null,
    geoLat: null,
    geoLng: null,
    holidayCalendarId: null,
    letterheadAddressOverride: null,
    bankAccountOverrideId: null,
    isActive: true,
    validFrom: null,
    validTo: null,
    calendarRef: null,
    warehouseRef: null,
    version: 1,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    createdBy: null,
    updatedBy: null,
    ...overrides,
  }
}
