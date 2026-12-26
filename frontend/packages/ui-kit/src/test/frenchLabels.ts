// The kit ships no English of its own (KAN-364): a component's tests pass its
// labels in French, so a string that leaks past them — a forgotten default, a
// hardcoded aria-label — shows up as English text the tests then refuse.
import type { FilterBuilderLabels } from '../datagrid/FilterBuilder'
import type { ViewsAndFiltersLabels } from '../datagrid/ViewsAndFilters'
import type { RepeatableRowGroupLabels } from '../components/RepeatableRowGroup'
import type { ActionBarLabels } from '../datagrid/ActionBar'
import type { DateInputLabels } from '../components/DateInput'
import type { TimeInputLabels } from '../components/TimeInput'
import type { FilterConditionLabels } from '../datagrid/filterPredicate'
import type { DataGridLabels, HeadingFilters } from '../datagrid/DataGrid'
import type { GridToolbarLabels } from '../datagrid/GridToolbar'
import type { GridFilterPanelLabels } from '../datagrid/GridFilterPanel'
import type { FilterEditorLabels } from '../datagrid/FilterEditor'

// One template per condition, word order included (KAN-415).
export const FR_CONDITION_LABELS: FilterConditionLabels = {
  conditions: {
    contains: 'contient',
    equals: 'est exactement',
    notEquals: "n'est pas",
    is: 'est',
    isNot: "n'est pas",
    greaterThan: 'supérieur à',
    lessThan: 'inférieur à',
    atLeast: 'au moins',
    atMost: 'au plus',
    today: "aujourd'hui",
    thisWeek: 'cette semaine',
    thisMonth: 'ce mois-ci',
    thisYear: 'cette année',
    inTheLastDays: 'au cours des N derniers jours',
    moreThanDaysAgo: 'il y a plus de N jours',
    between: 'entre',
    on: 'le',
    before: 'avant le',
    after: 'après le',
    onOrAfter: 'à partir du',
    onOrBefore: 'jusqu’au',
    in: 'est l’une des valeurs',
    isEmpty: 'seulement les vides',
  },
  predicateText: {
    contains: ({ field, value }) => `${field} : contient ${value}`,
    equals: ({ field, value }) => `${field} : exactement ${value}`,
    notEquals: ({ field, value }) => `${field} : sauf ${value}`,
    is: ({ field, value }) => `${field} : ${value}`,
    isNot: ({ field, value }) => `${field} : sauf ${value}`,
    greaterThan: ({ field, value }) => `${field} : plus de ${value}`,
    lessThan: ({ field, value }) => `${field} : moins de ${value}`,
    atLeast: ({ field, value }) => `${field} : au moins ${value}`,
    atMost: ({ field, value }) => `${field} : au plus ${value}`,
    today: ({ field }) => `${field} : aujourd'hui`,
    thisWeek: ({ field }) => `${field} : cette semaine`,
    thisMonth: ({ field }) => `${field} : ce mois-ci`,
    thisYear: ({ field }) => `${field} : cette année`,
    inTheLastDays: ({ field, days }) => `${field} : au cours des ${days} derniers jours`,
    moreThanDaysAgo: ({ field, days }) => `${field} : il y a plus de ${days} jours`,
    between: ({ field, value }) => `${field} : entre ${value}`,
    on: ({ field, value }) => `${field} : le ${value}`,
    before: ({ field, value }) => `${field} : avant le ${value}`,
    after: ({ field, value }) => `${field} : après le ${value}`,
    onOrAfter: ({ field, value }) => `${field} : à partir du ${value}`,
    onOrBefore: ({ field, value }) => `${field} : jusqu’au ${value}`,
    in: ({ field, value }) => `${field} : ${value}`,
    isEmpty: ({ field }) => `${field} : vide`,
  },
  booleanTrue: (field) => `${field} : oui`,
  booleanFalse: (field) => `${field} : non`,
  selectedCount: (count) => `${count} sélectionnées`,
  emptyValue: '(vide)',
}

export const FR_DATE_INPUT_LABELS: DateInputLabels = {
  language: 'fr',
  placeholder: 'JJ.MM.AAAA',
  invalid: 'Cette date n’existe pas ou est incomplète. Exemple : 31.12.2026.',
  openCalendar: 'Ouvrir le calendrier',
  calendar: 'Calendrier',
  calendarUnavailable: 'Le calendrier ne peut pas être affiché pour le moment. Vous pouvez saisir la date.',
  previousMonth: 'Mois précédent',
  nextMonth: 'Mois suivant',
  previousYear: 'Année précédente',
  nextYear: 'Année suivante',
  previousDecade: 'Décennie précédente',
  nextDecade: 'Décennie suivante',
}

export const FR_TIME_INPUT_LABELS: TimeInputLabels = {
  placeholder: 'HH:MM',
  invalid: 'Cette heure n’existe pas ou est incomplète. Exemple : 08:30.',
}

export const FR_FILTER_BUILDER_LABELS: FilterBuilderLabels = {
  addFilter: 'Nouveau filtre…',
  save: 'Enregistrer',
  cancel: 'Annuler',
  matchCount: (count) => `${count} résultats`,
  editFilter: 'Modifier le filtre',
  deleteFilter: 'Supprimer le filtre',
  dayCount: 'Nombre de jours',
  invalidDayCount: (min, max) => `Saisissez un nombre entier de jours entre ${min} et ${max}.`,
  day: 'Date',
  dateInput: FR_DATE_INPUT_LABELS,
  rangeFrom: 'De',
  rangeTo: 'À',
  invalidRange: 'La première valeur doit être inférieure ou égale à la seconde.',
  ...FR_CONDITION_LABELS,
}

export const FR_VIEWS_AND_FILTERS_LABELS: ViewsAndFiltersLabels = {
  viewsHeading: 'Vues',
  saveCurrentView: 'Enregistrer la vue actuelle sous…',
  savePlaceholder: 'Nom de la vue',
  confirmSaveView: 'Enregistrer la vue',
  manageFiltersHeading: 'Gérer les filtres',
  reset: 'Réinitialiser',
  setDefault: 'Définir par défaut',
  unsetDefault: 'Ne plus utiliser par défaut',
  deleteView: 'Supprimer la vue',
  viewChanged: 'Modifiée par rapport à la vue enregistrée',
  filters: FR_FILTER_BUILDER_LABELS,
}

export const FR_REPEATABLE_ROW_LABELS: RepeatableRowGroupLabels = {
  primary: 'Principal',
  noLongerValid: 'Plus valable',
  doesNotWork: 'Ne fonctionne pas',
  doesNotWorkReasonPlaceholder: 'Motif',
  delete: 'Supprimer',
  consent: 'Consentement',
  consentScope: 'Portée',
  consentSource: 'Source',
  save: 'Enregistrer',
  cancel: 'Annuler',
  confirm: 'Confirmer',
  none: 'Aucun enregistré',
  genericError: 'Une erreur est survenue.',
  typeColumn: 'Type',
  labelColumn: 'Désignation',
  labelHint: 'Indique de quel numéro ou de quelle adresse il s’agit, p. ex. Bureau, Comptabilité, Atelier Winterthour.',
  consentHint: 'Consentement donné pour ce numéro ou cette adresse précis.',
  hintIcon: 'Indication',
  rowActions: (label) => `Actions de la ligne ${label}`,
}

export const FR_ACTION_BAR_LABELS: ActionBarLabels = {
  density: { compact: 'Compacte', default: 'Standard', comfortable: 'Confortable' },
  densityTooltip: (label) => `Densité : ${label}`,
  densityAriaLabel: 'Changer la densité des lignes',
  refresh: 'Actualiser',
}

export const FR_GRID_TOOLBAR_LABELS: GridToolbarLabels = {
  views: 'Vues',
  viewWithCount: (label, count) => `${label}, ${count}`,
  filter: 'Filtre',
  filterWithCount: (count) => `Filtre, ${count} définis`,
  view: 'Affichage',
  rowHeight: 'Hauteur des lignes',
  compact: 'Compacte',
  roomy: 'Aérée',
  columns: 'Colonnes',
  refresh: 'Actualiser',
  columnChooser: {
    search: 'Rechercher une colonne',
    reset: 'Réinitialiser',
    presets: 'Préréglages',
    lockedTooltip: 'Toujours affichée',
    pin: 'Épingler',
    unpin: 'Détacher',
    moveUp: (label) => `Monter ${label}`,
    moveDown: (label) => `Descendre ${label}`,
    automatic: {
      auto: 'Automatique : autant de colonnes que l’écran en contient.',
      own: 'Choix personnel. Les autres colonnes continuent de remplir la largeur libre.',
      reset: 'Revenir à l’automatique',
      leftOut: 'ne tient pas',
    },
  },
  ownViews: {
    saveView: 'Enregistrer la vue',
    namePlaceholder: 'Nom de la vue',
    save: 'Enregistrer',
    actions: (name) => `Actions pour « ${name} »`,
    defaultName: (name) => `${name}, vue par défaut`,
    setDefault: 'Définir par défaut',
    unsetDefault: 'Ne plus utiliser par défaut',
    delete: 'Supprimer',
    deleteQuestion: (name) => `Supprimer la vue « ${name} » ?`,
    cancel: 'Annuler',
  },
  removeFilter: (field) => `Retirer le filtre : ${field}`,
  clearAllFilters: 'Tout retirer',
}

export const FR_FILTER_EDITOR_LABELS: FilterEditorLabels = {
  close: 'Fermer',
  back: 'Tous les champs',
  sort: 'Trier',
  sortAscending: { text: 'A à Z', number: 'Plus petit', date: 'Plus ancien', rank: 'Croissant' },
  sortDescending: { text: 'Z à A', number: 'Plus grand', date: 'Plus récent', rank: 'Décroissant' },
  values: 'Valeurs',
  atLeast: 'au moins',
  atMost: 'au plus',
  rangeTo: 'à',
  dateHint: 'Date (JJ.MM.AAAA) ou seulement l’année.',
  invalidRange: 'La première valeur doit être inférieure ou égale à la seconde.',
  contains: 'contient …',
  containsLabel: (field) => `${field} contient`,
  onlyEmpty: 'Seulement les vides',
  emptyValue: '(vide)',
  yes: 'Oui',
  no: 'Non',
  removeFilter: 'Retirer le filtre',
  hideColumn: 'Masquer la colonne',
}

export const FR_GRID_FILTER_PANEL_LABELS: GridFilterPanelLabels = {
  filterBy: 'Filtrer par',
  filtered: (field) => `${field}, filtré`,
}

export const FR_HEADING_FILTER_LABELS: HeadingFilters['labels'] = {
  open: (column) => `Filtrer, trier, masquer : ${column}`,
  change: (column) => `Modifier le filtre : ${column}`,
}

export const FR_DATA_GRID_LABELS: DataGridLabels = {
  showing: (shown) => `${shown} affichés`,
  showingOfTotal: (shown, total) => `${shown} affichés sur ${total}`,
  loadingMore: 'Chargement…',
  retry: 'Réessayer',
  rowActionsLabel: 'Actions de la ligne',
}

export const FR_WIZARD_LABELS = {
  nextLabel: 'Suivant',
  submitLabel: 'Créer',
  backLabel: 'Retour',
  cancelLabel: 'Annuler',
}

export const FR_GLOBAL_SEARCH_LABELS = {
  placeholder: 'Rechercher…',
  recentsLabel: 'Récents',
  noResultsLabel: 'Aucun résultat',
  errorLabel: 'La recherche a échoué — réessayez.',
}

/** English words the kit used to ship as defaults — the panel's strings
 * (KAN-364), the Filter Builder's condition names and saved-filter text
 * (KAN-415), the Action Bar's, Selection Bar's and Filter Chips' strings
 * (KAN-364 part 2), and the DataGrid's, Wizard's, GlobalSearch's, Picker's,
 * InlineEditField's, DocumentPreview's and PresentMode's (KAN-422); none may
 * render now. */
export const FORMER_ENGLISH_DEFAULTS =
  /^(\+ New filter…|Save|Cancel|Views|Reset|Save current view as…|View name|Manage filters|Set as default|Remove as default|Delete view|Edit filter|Duplicate filter|Delete filter|Primary|No longer valid|Does not work|Delete|Consent|Scope|Confirm|None recorded|Label|Close|.* row actions|.* matching|contains|is exactly|is not|is|equals|greater than|less than|at least|at most|is today|is this week|is this month|is this year|is in the last N days|is more than N days ago|.* (contains|is exactly|is not|is|equals|greater than|less than|at least|at most) .*|.* is (today|this week|this month|this year)|.* is in the last \d+ days|.* is more than \d+ days ago|Not .*|Search…|Compact|Default|Comfortable|Density: .*|Change row density|Refresh|Clear|Clear selection|.* selected|Remove filter: .*|Showing .*|Loading…|Retry|Row actions|Select all|Select row|Next|Submit|Back|Recent|No matches|Search failed — try again\.|Not set|Download|Exit present mode)$/
