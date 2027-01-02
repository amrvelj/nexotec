"""The notification catalogue in code (KAN-216; Dealer Administration FR-A-47).

`notification_event` holds the catalogue in the database; this module is the
same list as declarations, so a call site can name a code the type checker
knows (`NotificationEventCode.NEW_DEVICE_LOGIN`) and the push title can be
rendered in the user's UI language without a round trip to the SPA.

A module that raises a notification registers its events here **and** in a
migration of the platform chain that inserts the `notification_event` rows,
in the same PR (A-RULE-6 applied to notifications). Three tests keep the
copies in step: the migrated rows equal `CATALOGUE`
(`tests/platform/test_migrated_notification_catalogue.py`), every title and body key
is in the SPA's four bundles and every push title below is the bundle's text
word for word (`tests/platform/test_notification_catalogue.py`), and every `notify`
call site in `app/` names a code declared here
(`tests/architecture/test_notify_call_sites_use_registered_codes.py`).

Families: `security` ships in v1 (D-A-40). `administration`'s events: an
integration connection nearing its expiry (KAN-222, FR-A-22), raised by
platform's consumer of integration's `integration.connection.expiry_approaching`
fact (ADR-047: integration never calls `notify`); a setup-checklist item that
broke after activation (KAN-214, D-A-21), raised by platform's daily job; an
item of the status page that is no longer green (KAN-223, D-A-38), raised by
platform's daily job once per degradation; a car in stock that reached one of the
Betrieb's ageing thresholds (KAN-926, FR-I-14), raised by platform's consumer of
Stock's `inventory.stock_item.ageing_threshold_crossed` fact (ADR-172).
`assignment`'s first event: a workshop job stopped while the person's clock
ran on it (KAN-861, ruling 48), raised by platform's consumer of Aftersales'
`aftersales.service_order_job.stopped` fact (ADR-172: a context's staff
notification is its own outbox fact, consumed by platform; Aftersales never
calls `notify`). Its second: a decline, a delete or a stop of a workshop job
released planner bookings of an order the person is the responsible advisor of
(KAN-866), raised by platform's consumer of Aftersales'
`aftersales.service_order_booking_release.decided` fact (ADR-172). Its third: a
position a colleague marked done while the person's clock ran on it (KAN-814,
decision 56), from `aftersales.service_order_position.done`. Its fourth: somebody
else corrected the person's clock (KAN-814 part 3b, decision 81), from
`aftersales.service_order_clock.corrected`. Its fifth: a quality check of an order
the person clocked on failed (KAN-815, decision 58), from
`aftersales.service_order_quality_check.failed`. And the five of an absence (KAN-1873), from
worktime's `worktime.absence.*` facts: none of them names the category (Z-RULE-4). And a working time
somebody else wrote by hand (KAN-1876), from `worktime.day.corrected`.
"""

import dataclasses
import enum

from app.platform.identity.models.notification import NotificationFamily, NotificationTiming

LANGUAGES = ("de", "fr", "it", "en")
DEFAULT_LANGUAGE = "de"  # the SPA's default UI language, the mail texts' rule too


class NotificationEventCode(str, enum.Enum):
    # FR-AU-12, FR-AU-26 and D-A-40's security row, in the PRD's order.
    NEW_DEVICE_LOGIN = "security.new_device_login"
    FACTOR_ENROLLED = "security.factor_enrolled"
    FACTOR_REMOVED = "security.factor_removed"
    RECOVERY_CODE_USED = "security.recovery_code_used"
    ACCOUNT_LOCKED = "security.account_locked"
    PASSWORD_CHANGED = "security.password_changed"
    SESSION_REVOKED_BY_OTHER = "security.session_revoked_by_other"
    # Raised by the support session's start and end (KAN-221 PR-4).
    IMPERSONATION_STARTED = "security.impersonation_started"
    IMPERSONATION_ENDED = "security.impersonation_ended"
    # Both raised by `security_alerts.on_auth_event`: linked on the auth event
    # `connected_account_linked` (KAN-215's mailbox link, KAN-799), revoked on
    # `connected_account_revoked`.
    CONNECTED_ACCOUNT_LINKED = "security.connected_account_linked"
    CONNECTED_ACCOUNT_REVOKED = "security.connected_account_revoked"
    PLATFORM_RECOVERY_ACTION = "security.platform_recovery_action"
    # KAN-222 (FR-A-22, D-A-40): T-30/14/7 before a connection expires, to the
    # Betrieb's managers. Raised by `consumers.handle_connection_expiry_approaching_message`.
    INTEGRATION_EXPIRING = "administration.integration_expiring"
    # KAN-214 (D-A-21, FR-A-26): a setup-checklist item broken after activation.
    CHECKLIST_ITEM_REGRESSED = "administration.checklist_item_regressed"
    # KAN-223 (D-A-38): an item of the status page that is no longer green —
    # once per degradation until it clears (`services/status_notifications.py`).
    STATUS_ITEM_DEGRADED = "administration.status_item_degraded"
    # KAN-776 (Anto, 2026-11-21, decision 2 B): the Business Profile item's own
    # degradation notice — Nexotec's connection is interrupted, nothing to do
    # on the Betrieb's side. Named by the item (`StatusItem.notification_event`).
    BUSINESS_PROFILE_INTERRUPTED = "administration.business_profile_interrupted"
    # KAN-926 (FR-I-14; Anto, 2026-12-11; ADR-172): a car in stock reached one of the Betrieb's
    # ageing thresholds. Raised by `consumers.handle_stock_ageing_threshold_crossed_message`.
    STOCK_AGEING = "administration.stock_ageing"
    # KAN-861 (ruling 48, ADR-172): the customer stopped a workshop job while the
    # person's clock ran on it — stop working on it. Raised by
    # `consumers.handle_service_order_job_stopped_message` for each person named.
    WORKSHOP_JOB_STOPPED = "assignment.workshop_job_stopped"
    # KAN-814 part 2a (decision 56, criterion 5): a colleague marked a position done while the
    # person's clock ran on it — his clock ended. Raised by
    # `consumers.handle_service_order_position_done_message` for each such person.
    WORKSHOP_POSITION_DONE = "assignment.workshop_position_done"
    # KAN-814 part 3b (decision 81; ADR-172): somebody else — the desk — corrected the person's
    # clock. Raised by `consumers.handle_service_order_clock_corrected_message`.
    WORKSHOP_CLOCK_CORRECTED = "assignment.workshop_clock_corrected"
    # KAN-1005 (ruling 211, ADR-172): the desk marked a position done for the person — he went
    # home without tapping «Fertig». Raised by `consumers.handle_service_order_position_done_message`.
    WORKSHOP_POSITION_DONE_FOR = "assignment.workshop_position_done_for"
    # KAN-1005 (ruling 211, ADR-172): the desk added worked time for the person, who did not
    # clock. Raised by `consumers.handle_service_order_clock_added_message`.
    WORKSHOP_CLOCK_ADDED = "assignment.workshop_clock_added"
    # KAN-815 (decision 58; ADR-172): the quality check of an order the person clocked on failed —
    # the note tells what to put right. Raised by `consumers.handle_quality_check_failed_message`.
    WORKSHOP_QUALITY_CHECK_FAILED = "assignment.workshop_quality_check_failed"

    # KAN-866 (decision 18, check 20; ADR-172): a decline, a delete or a stop of a job
    # released planner bookings of an order the person is the responsible advisor of.
    # Raised by `consumers.handle_service_order_booking_release_decided_message`.
    WORKSHOP_BOOKINGS_RELEASED = "assignment.workshop_bookings_released"
    # KAN-1873 (FR-Z-15 to FR-Z-19; ADR-172). To who decides for the person: a request, or an
    # absence that needed none. To the person: the decision, and what somebody else did to their
    # absences. Raised by `consumers.handle_absence_message`.
    ABSENCE_REQUESTED = "assignment.absence_requested"
    ABSENCE_REPORTED = "assignment.absence_reported"
    ABSENCE_APPROVED = "assignment.absence_approved"
    ABSENCE_REFUSED = "assignment.absence_refused"
    ABSENCE_CHANGED = "assignment.absence_changed"
    # KAN-1876 (Z-RULE-1; ADR-172): somebody else corrected or added working time of the person.
    # Raised by `consumers.handle_worktime_day_corrected_message`.
    WORKTIME_CORRECTED = "assignment.worktime_corrected"


@dataclasses.dataclass(frozen=True)
class NotificationEventSpec:
    code: NotificationEventCode
    family: NotificationFamily
    default_timing: NotificationTiming
    switchable: bool
    title_key: str
    body_key: str
    # The push title in each UI language — the bundle's text for `title_key`.
    push_title: dict[str, str]


def _security(code: NotificationEventCode, key: str, push_title: dict[str, str]) -> NotificationEventSpec:
    # The security family is always immediate and cannot be switched (FR-A-48).
    return NotificationEventSpec(
        code=code,
        family=NotificationFamily.SECURITY,
        default_timing=NotificationTiming.IMMEDIATE,
        switchable=False,
        title_key=f"notifications.events.{key}.title",
        body_key=f"notifications.events.{key}.body",
        push_title=push_title,
    )


def _administration(code: NotificationEventCode, key: str, push_title: dict[str, str]) -> NotificationEventSpec:
    # The Betrieb's health for its managers (FR-A-22): immediate by default,
    # switchable — each manager may move it to the digest or switch it off.
    return NotificationEventSpec(
        code=code,
        family=NotificationFamily.ADMINISTRATION,
        default_timing=NotificationTiming.IMMEDIATE,
        switchable=True,
        title_key=f"notifications.events.{key}.title",
        body_key=f"notifications.events.{key}.body",
        push_title=push_title,
    )


def _assignment(code: NotificationEventCode, key: str, push_title: dict[str, str]) -> NotificationEventSpec:
    # Something handed to me, or taken back (D-A-40): immediate by default,
    # switchable like every family but security.
    return NotificationEventSpec(
        code=code,
        family=NotificationFamily.ASSIGNMENT,
        default_timing=NotificationTiming.IMMEDIATE,
        switchable=True,
        title_key=f"notifications.events.{key}.title",
        body_key=f"notifications.events.{key}.body",
        push_title=push_title,
    )


CATALOGUE: tuple[NotificationEventSpec, ...] = (
    _security(
        NotificationEventCode.NEW_DEVICE_LOGIN,
        "newDeviceLogin",
        {
            "de": "Anmeldung von einem neuen Gerät",
            "fr": "Connexion depuis un nouvel appareil",
            "it": "Accesso da un nuovo dispositivo",
            "en": "Sign-in from a new device",
        },
    ),
    _security(
        NotificationEventCode.FACTOR_ENROLLED,
        "factorEnrolled",
        {
            "de": "Zweiter Faktor eingerichtet",
            "fr": "Deuxième facteur ajouté",
            "it": "Secondo fattore aggiunto",
            "en": "Second factor added",
        },
    ),
    _security(
        NotificationEventCode.FACTOR_REMOVED,
        "factorRemoved",
        {
            "de": "Zweiter Faktor entfernt",
            "fr": "Deuxième facteur supprimé",
            "it": "Secondo fattore rimosso",
            "en": "Second factor removed",
        },
    ),
    _security(
        NotificationEventCode.RECOVERY_CODE_USED,
        "recoveryCodeUsed",
        {
            "de": "Wiederherstellungscode verwendet",
            "fr": "Code de récupération utilisé",
            "it": "Codice di recupero utilizzato",
            "en": "Recovery code used",
        },
    ),
    _security(
        NotificationEventCode.ACCOUNT_LOCKED,
        "accountLocked",
        {
            "de": "Konto vorübergehend gesperrt",
            "fr": "Compte temporairement verrouillé",
            "it": "Account temporaneamente bloccato",
            "en": "Account temporarily locked",
        },
    ),
    _security(
        NotificationEventCode.PASSWORD_CHANGED,
        "passwordChanged",
        {
            "de": "Passwort geändert",
            "fr": "Mot de passe modifié",
            "it": "Password modificata",
            "en": "Password changed",
        },
    ),
    _security(
        NotificationEventCode.SESSION_REVOKED_BY_OTHER,
        "sessionRevokedByOther",
        {
            "de": "Sitzungen von jemand anderem beendet",
            "fr": "Sessions terminées par une autre personne",
            "it": "Sessioni terminate da un'altra persona",
            "en": "Sessions ended by someone else",
        },
    ),
    _security(
        NotificationEventCode.IMPERSONATION_STARTED,
        "impersonationStarted",
        {
            "de": "Der Nexotec-Support arbeitet in Ihrem Konto",
            "fr": "Le support Nexotec travaille dans votre compte",
            "it": "Il supporto Nexotec lavora nel suo account",
            "en": "Nexotec support is working in your account",
        },
    ),
    _security(
        NotificationEventCode.IMPERSONATION_ENDED,
        "impersonationEnded",
        {
            "de": "Support-Sitzung beendet",
            "fr": "Session de support terminée",
            "it": "Sessione di supporto terminata",
            "en": "Support session ended",
        },
    ),
    _security(
        NotificationEventCode.CONNECTED_ACCOUNT_LINKED,
        "connectedAccountLinked",
        {
            "de": "Verbundenes Konto verknüpft",
            "fr": "Compte connecté associé",
            "it": "Account collegato aggiunto",
            "en": "Connected account linked",
        },
    ),
    _security(
        NotificationEventCode.CONNECTED_ACCOUNT_REVOKED,
        "connectedAccountRevoked",
        {
            "de": "Verbundenes Konto getrennt",
            "fr": "Compte connecté dissocié",
            "it": "Account collegato scollegato",
            "en": "Connected account disconnected",
        },
    ),
    _security(
        NotificationEventCode.PLATFORM_RECOVERY_ACTION,
        "platformRecoveryAction",
        {
            "de": "Wiederherstellung durch den Nexotec-Support",
            "fr": "Récupération par le support Nexotec",
            "it": "Recupero da parte del supporto Nexotec",
            "en": "Recovery by Nexotec support",
        },
    ),
    _administration(
        NotificationEventCode.INTEGRATION_EXPIRING,
        "integrationExpiring",
        {
            "de": "Eine Integration läuft bald ab",
            "fr": "Une intégration arrive bientôt à échéance",
            "it": "Un'integrazione scade a breve",
            "en": "An integration expires soon",
        },
    ),
    _administration(
        NotificationEventCode.CHECKLIST_ITEM_REGRESSED,
        "checklistItemRegressed",
        {
            "de": "Ein Punkt der Einrichtung ist offen",
            "fr": "Un point de la configuration est ouvert",
            "it": "Un punto della configurazione è aperto",
            "en": "A setup item is open",
        },
    ),
    _administration(
        NotificationEventCode.STATUS_ITEM_DEGRADED,
        "statusItemDegraded",
        {
            "de": "Die Statusseite ist nicht mehr grün",
            "fr": "La page d'état n'est plus au vert",
            "it": "La pagina di stato non è più verde",
            "en": "The status page is no longer green",
        },
    ),
    _administration(
        NotificationEventCode.BUSINESS_PROFILE_INTERRUPTED,
        "businessProfileInterrupted",
        {
            "de": "Google Business Profile: Verbindung von Nexotec unterbrochen",
            "fr": "Google Business Profile : connexion de Nexotec interrompue",
            "it": "Google Business Profile: connessione di Nexotec interrotta",
            "en": "Google Business Profile: Nexotec's connection interrupted",
        },
    ),
    _administration(
        NotificationEventCode.STOCK_AGEING,
        "stockAgeing",
        {
            "de": "Ein Fahrzeug steht lange an Lager",
            "fr": "Un véhicule est en stock depuis longtemps",
            "it": "Un veicolo è a magazzino da molto tempo",
            "en": "A vehicle has been in stock for a long time",
        },
    ),
    _assignment(
        NotificationEventCode.WORKSHOP_JOB_STOPPED,
        "workshopJobStopped",
        {
            # An order's job is «Gruppe» on every screen (KAN-850); the bundle's
            # `jobIsGruppe.test.ts` guards the title, and this copy must equal it.
            "de": "Eine Gruppe wurde gestoppt",
            "fr": "Un groupe a été arrêté",
            "it": "Un gruppo è stato fermato",
            "en": "A group was stopped",
        },
    ),
    _assignment(
        NotificationEventCode.WORKSHOP_POSITION_DONE,
        "workshopPositionDone",
        {
            "de": "Eine Position wurde als erledigt gemeldet",
            "fr": "Une position a été signalée terminée",
            "it": "Una posizione è stata segnalata come terminata",
            "en": "A position was marked done",
        },
    ),
    _assignment(
        NotificationEventCode.WORKSHOP_CLOCK_CORRECTED,
        "workshopClockCorrected",
        {
            "de": "Ihre Stempelung wurde korrigiert",
            "fr": "Votre pointage a été corrigé",
            "it": "La sua timbratura è stata corretta",
            "en": "Your clock was corrected",
        },
    ),
    _assignment(
        NotificationEventCode.WORKSHOP_POSITION_DONE_FOR,
        "workshopPositionDoneFor",
        {
            "de": "Eine Position wurde für Sie als erledigt erfasst",
            "fr": "Une position a été enregistrée terminée pour vous",
            "it": "Una posizione è stata registrata come terminata per lei",
            "en": "A position was recorded as done for you",
        },
    ),
    _assignment(
        NotificationEventCode.WORKSHOP_CLOCK_ADDED,
        "workshopClockAdded",
        {
            "de": "Für Sie wurde Arbeitszeit nachgetragen",
            "fr": "Du temps de travail a été ajouté pour vous",
            "it": "È stato aggiunto tempo di lavoro per lei",
            "en": "Worked time was added for you",
        },
    ),
    _assignment(
        NotificationEventCode.WORKSHOP_QUALITY_CHECK_FAILED,
        "workshopQualityCheckFailed",
        {
            "de": "Kontrolle nicht bestanden",
            "fr": "Contrôle non réussi",
            "it": "Controllo non superato",
            "en": "Quality check failed",
        },
    ),
    _assignment(
        NotificationEventCode.WORKSHOP_BOOKINGS_RELEASED,
        "workshopBookingsReleased",
        {
            "de": "Planeinträge freigegeben",
            "fr": "Entrées du planning libérées",
            "it": "Voci del planner liberate",
            "en": "Planner bookings released",
        },
    ),
    _assignment(
        NotificationEventCode.ABSENCE_REQUESTED,
        "absenceRequested",
        {
            "de": "Ein Absenzantrag wartet auf Sie",
            "fr": "Une demande d'absence vous attend",
            "it": "Una richiesta di assenza la attende",
            "en": "An absence request is waiting for you",
        },
    ),
    _assignment(
        NotificationEventCode.ABSENCE_REPORTED,
        "absenceReported",
        {
            "de": "Eine Absenz wurde gemeldet",
            "fr": "Une absence a été annoncée",
            "it": "È stata segnalata un'assenza",
            "en": "An absence was reported",
        },
    ),
    _assignment(
        NotificationEventCode.ABSENCE_APPROVED,
        "absenceApproved",
        {
            "de": "Ihr Absenzantrag ist bewilligt",
            "fr": "Votre demande d'absence est approuvée",
            "it": "La sua richiesta di assenza è approvata",
            "en": "Your absence request is approved",
        },
    ),
    _assignment(
        NotificationEventCode.ABSENCE_REFUSED,
        "absenceRefused",
        {
            "de": "Ihr Absenzantrag ist abgelehnt",
            "fr": "Votre demande d'absence est refusée",
            "it": "La sua richiesta di assenza è rifiutata",
            "en": "Your absence request is refused",
        },
    ),
    _assignment(
        NotificationEventCode.ABSENCE_CHANGED,
        "absenceChanged",
        {
            "de": "Ihre Absenzen wurden geändert",
            "fr": "Vos absences ont été modifiées",
            "it": "Le sue assenze sono state modificate",
            "en": "Your absences were changed",
        },
    ),
    _assignment(
        NotificationEventCode.WORKTIME_CORRECTED,
        "worktimeCorrected",
        {
            "de": "Ihre Arbeitszeit wurde korrigiert",
            "fr": "Votre temps de travail a été corrigé",
            "it": "Il suo tempo di lavoro è stato corretto",
            "en": "Your working time was corrected",
        },
    ),
)

BY_CODE: dict[str, NotificationEventSpec] = {spec.code.value: spec for spec in CATALOGUE}

# The one push the daily digest sends a user (title + link only, FR-A-50).
DIGEST_PUSH_TITLE_KEY = "notifications.digest.pushTitle"
DIGEST_PUSH_TITLE = {
    "de": "Neue Benachrichtigungen",
    "fr": "Nouvelles notifications",
    "it": "Nuove notifiche",
    "en": "New notifications",
}
# The SPA's inbox page — where the digest push points.
INBOX_LINK = "/notifications"


def language_or_default(language: str | None) -> str:
    return language if language in LANGUAGES else DEFAULT_LANGUAGE


def push_title(code: str, language: str | None) -> str:
    return BY_CODE[code].push_title[language_or_default(language)]


def digest_push_title(language: str | None) -> str:
    return DIGEST_PUSH_TITLE[language_or_default(language)]
