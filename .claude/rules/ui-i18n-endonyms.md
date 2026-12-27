---
paths:
  - "frontend/apps/dms/src/i18n/languageEndonyms.ts"
  - "frontend/apps/dms/src/architecture/language-endonyms*"
  - "frontend/apps/dms/src/modules/aftersales/phone/PhoneMenu*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/HistoryTab.tsx"
  - "frontend/apps/dms/src/modules/contact/contactOptions.ts"
  - "frontend/apps/dms/src/modules/contact/columns/contactListColumns.tsx"
  - "frontend/apps/dms/src/modules/admin/components/business/CorrespondenceSection.tsx"
  - "frontend/apps/dms/src/modules/admin/components/settings/SettingCell.tsx"
  - "frontend/apps/dms/src/modules/admin/pages/ReferenceDataPage*"
  - "frontend/apps/dms/src/modules/admin/pages/PlatformStatusPage*"
  - "frontend/apps/dms/src/modules/admin/pages/PlatformLegalDocumentsPage*"
---
<!-- Maintainer note. Anto's rulings on KAN-343 and KAN-750. Split out of ui-i18n.md by KAN-1601: only the
screens that name a language need it. Last verified against main@29d1b5e (2026-12-25). -->

# Language names (the four endonyms)

- **The one exception to translated text: the four language endonyms** (Anto, KAN-343, KAN-750): where a language
  names itself for every user (the reference-data screen's language fields, a contact's
  correspondence language, a legal document's or a status incident's language) it reads
  «Deutsch», «Français», «Italiano», «English» from the one list `i18n/languageEndonyms.ts`
  (`architecture/language-endonyms-one-list.test.ts`). The UI-language picker and the other
  per-language editors translate the names.
