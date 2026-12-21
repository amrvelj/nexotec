---
paths:
  - "frontend/apps/dms/src/i18n/locales/it/**"
  - "frontend/apps/dms/src/i18n/locales/fr/**"
  - "frontend/apps/dms/src/i18n/italianShortForm*"
---
<!-- Maintainer note. Anto's rulings on KAN-1077 (2026-12-09) and KAN-1108 (2026-12-15, option A). Split out of
ui-i18n.md by KAN-1282/KAN-1279 (2026-12-21) for the full-stack sales scenario's byte budget: it loads where French
and Italian text is written. Wording unchanged. Last verified against main@99b4635 (2026-12-21). -->

# Form of address

- **One form of address per language** (Anto, 2026-12-09, KAN-1077): German «Sie», French «vous», Italian
  «Lei» — every full sentence or instruction that addresses the user («Ricarichi la pagina», «Scelga …»,
  possessive «suo»; «tu» too is gone; the courtesy forms in lower case inside a sentence — «lei», «le», «suo» —
  and where «suo» could mean someone else, that one is named: «il manager dell'azienda»); buttons, menu items, links, action titles and search
  fields use the **short imperative** (Anto, 2026-12-15, KAN-1108 option A): «Salva», «Annulla», «Modifica l'articolo»,
  «Accedi», «Cerca contatto…» — never the infinitive («Salvare») and never «Cerchi …» on a search field; it reads as
  a command, not as «tu». A column header names what the column holds (a noun, or an infinitive phrase such as
  «Ordinare entro», «Passare a»); an action's title is short imperative; a sentence quotes a label as it reads. A select placeholder that asks the user to choose stays a Lei instruction («Scelga …»).
  Never «voi» or «tu» in a sentence, never an infinitive sentence telling the user what to do; a yes/no question
  («Eliminare «…»?») may stay in the infinitive. `i18n/italianShortForm.test.ts` refuses an Italian value starting
  with an infinitive (a question, the nouns and the headers it names aside), a label whose second verb is an infinitive,
  a quoted label or menu step in the infinitive, and «Cerchi …» on a label.
- Bundles, the missing-key marker and the other wording rules: `ui-i18n.md`.
