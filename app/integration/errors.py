"""The failure vocabulary of a provider connection.

A leaf on purpose: it imports nothing from this context, so the gateway, the
resilience layer and every adapter can raise or subclass these without a cycle.
`ProviderGatewayError` used to live in `services/gateway.py`, and the gateway
imports the adapters — so an adapter could not import it, and every failure a
real adapter raised (an empty response, a maintenance window, a transport
error) was a type the gateway had no way to name. `gateway.test_connection`
caught `ProviderGatewayError` only, and a wrong password reached the dealer as
an HTTP 500.

The rule this module exists to keep: **an adapter translates what its
third-party client throws into one of these, at the one place it calls that
client** — never a blanket `except Exception` in the gateway, which would file
programmer errors under "the connection failed".

Each class also says which `ConnectionFailure` it is (KAN-1637): the reason a
dealer manager is told in their own words when «Test connection» fails. The
message is for Nexotec staff.
"""

import enum


class ConnectionFailure(enum.StrEnum):
    """Why the last «Test connection» failed, as the dealer is told it
    (KAN-1637, ADR-NEW-1637): the screen has one sentence per member, naming
    what failed and what to do (`integrationsList.failures`). Stored on the
    connection; a new member is a migration, a sentence in four languages and
    the exception that carries it."""

    CREDENTIALS_REFUSED = "credentials_refused"
    USER_LIMIT_REACHED = "user_limit_reached"
    ACCOUNT_LIMIT_REACHED = "account_limit_reached"
    SETUP_INCOMPLETE = "setup_incomplete"
    MEMBER_REQUIRED = "member_required"
    REQUEST_DECLINED = "request_declined"
    DETAILS_NOT_RECOGNISED = "details_not_recognised"
    NO_ANSWER = "no_answer"
    PAUSED = "paused"
    TEST_ACCESS_ONLY = "test_access_only"
    SWITCHED_OFF = "switched_off"
    OTHER = "other"


class ProviderGatewayError(Exception):
    """Base for every failure a provider connection can end a call with —
    never a bare exception reaching a caller outside this context.

    **The message is persisted and shown to Nexotec staff.**
    `gateway.test_connection` stores `str(exc)` in
    `integration_connection.last_error`; a dealer manager reads `failure` in
    their own words instead (KAN-1637). Raise these with text you wrote, never
    with `str()` of a foreign exception: a library's message can carry a URL, a
    header, or a server's echo of what it was sent. Chain the original with
    `from exc` instead — the traceback keeps it, the screen never shows it.
    """

    failure: ConnectionFailure = ConnectionFailure.OTHER


class ProviderTransportError(ProviderGatewayError):
    """A call failed below the level of anything the provider said: DNS, TLS,
    a timeout, an HTTP fault. Worded from
    the original exception's CLASS NAME only, and always raised `from` it.
    """

    failure = ConnectionFailure.NO_ANSWER


class ProviderTimeoutError(ProviderTransportError):
    """The provider did not answer within the transport's timeout (KAN-108):
    connected and then silent, or never connected at all. Still a transport
    failure — it counts toward the circuit breaker like any other — but the
    gateway logs it as `CallStatus.TIMEOUT`, so a hanging provider can be
    told apart from one that refuses or faults.
    """


class ProviderNoAnswerError(ProviderTimeoutError):
    """A request that sends a message reached the provider and no answer came
    (a read or write timeout, KAN-1547): the provider may have carried it out.
    The delivery is recorded `unknown` and never sent again by itself
    (ADR-458). A timeout while connecting is a plain `ProviderTimeoutError`:
    nothing left Nexotec.
    """


class ProviderConfigurationError(ProviderGatewayError):
    """The connection is not configured well enough to make the call — no
    `clientId`, a credential that cannot be read, no signed-in user to enrol.
    Something the dealer manager
    can fix, as opposed to a provider that is down.
    """

    failure = ConnectionFailure.SETUP_INCOMPLETE


class ProviderMemberRequiredError(ProviderConfigurationError):
    """auto-i enrols the acting user, and nobody could be named: no user at
    all, or one who is no member of the connection's business — Nexotec staff
    testing a dealer's connection. Handled like any other configuration error;
    a type of its own so that such a test never leaves the dealer reading that
    their credentials are missing (KAN-1637).
    """

    failure = ConnectionFailure.MEMBER_REQUIRED


class ProviderAccountConfigurationError(ProviderConfigurationError):
    """KAN-780: the credential of ONE account behind a shared connection
    cannot be read — a Business Profile binding's grant the secrets manager
    cannot resolve — as opposed to the connection's own client credentials
    (its `clientId`, its client secret). A configuration error like any
    other for every caller that does not look closer; a caller that walks
    several accounts (`gbp_client_check`) skips to the next one, and only a
    plain `ProviderConfigurationError` says the client itself is not set up.
    """


class ProviderRejectedError(ProviderGatewayError):
    """The provider understood the request and said no to the caller's
    credentials or to the call itself — a wrong client secret, a refused
    login (KAN-488). Never transient: a retry with the same input would not
    help.
    """

    failure = ConnectionFailure.CREDENTIALS_REFUSED


class ProviderAccountLimitError(ProviderRejectedError):
    """The provider refused the call because the account's rate limit or quota
    is reached (an AI provider's or Twilio's HTTP 429, Meta's rate-limit
    codes). Handled everywhere like the refusal it is, the breaker's charge
    included; a type of its own so that a failed test never tells the dealer
    that their credentials are wrong (KAN-1637).
    """

    failure = ConnectionFailure.ACCOUNT_LIMIT_REACHED


class ProviderUserQuotaExceededError(ProviderRejectedError):
    """auto-i refused to enrol the acting user (`user_quota_exceeded` at the
    token endpoint, KAN-586): the service account has no user quota left for
    one more Nexotec user. A refused login like any other for the caller — the
    same message, the same handling — but it is this one user's answer, not
    the connection's: the gateway never charges it to the circuit breaker, so
    five users auto-i will not enrol cannot take the connection offline for
    the users who hold a token. A wrong client secret (401) stays a plain,
    charged `ProviderRejectedError`.
    """

    failure = ConnectionFailure.USER_LIMIT_REACHED


class ProviderAccountRefusedError(ProviderRejectedError):
    """KAN-215: the provider refused one account behind a shared connection —
    a mailbox whose owner withdrew the consent, a deleted mailbox, a refresh
    token that no longer works. Nexotec's mail app is ONE platform-scope
    connection for every Betrieb, so this is that account's answer, never the
    connection's: like `ProviderUserQuotaExceededError`, the gateway never
    charges it to the circuit breaker (five dealers' revoked mailboxes must not
    stop every other dealer's mail). A refused client secret stays a plain,
    charged `ProviderRejectedError`.
    """


class ProviderNotEntitledError(ProviderGatewayError):
    """The provider answered 403 (KAN-488): the account was accepted and the
    request declined. For the identAPI that is no licence statement (KAN-918):
    its public OpenAPI document describes every 403 as "request was declined"
    — never "not licensed" — so `gateway.test_connection`'s probes record it
    as "could not be checked" and leave the entitlement as it was. The
    features read it as «Abfrage vom Anbieter abgelehnt» (KAN-933, Anto Q2 A).
    Where only a 403 leads to a reason, that reason says it: a detail's
    `not_in_contract` with this error's name as its note, the residual table,
    the caption refresh. Where the reason is also given without a call (a
    licence row not granted), the 403 has one of its own: the valuation
    quote's `provider_refused` beside `not_entitled`, identification's
    `*_refused` notes beside `*_not_entitled`.
    `operation` is the provider's own name
    for what was asked; `provider_error` the provider's identifier for the
    refusal (json:api `title`), never its free text.
    """

    failure = ConnectionFailure.REQUEST_DECLINED

    def __init__(self, operation: str, message: str | None = None, *, provider_error: str | None = None) -> None:
        self.operation = operation
        self.provider_error = provider_error
        super().__init__(message or f"{operation}: the provider declined the request (HTTP 403).")


class ProviderRequestError(ProviderGatewayError):
    """The provider refused the request as malformed or unprocessable (400 or
    422 on the identAPI, with a json:api error body; KAN-488). The licence
    allowed the call and the credentials were accepted, so it says nothing
    about entitlement — an entitlement probe leaves its row untouched. The
    message carries the status and the provider's bounded `title`, never its
    free-text `detail` and never a credential.
    """

    failure = ConnectionFailure.DETAILS_NOT_RECOGNISED

    def __init__(self, message: str, *, http_status: int | None = None, provider_error: str | None = None) -> None:
        # Both optional (KAN-918): set where the HTTP answer is at hand, so a
        # probe can show what the provider said; `provider_error` an identifier only.
        self.http_status = http_status
        self.provider_error = provider_error
        super().__init__(message)


class ProviderAnswerEmptyError(ProviderRequestError):
    """The provider answered 200 with no row for a single key it was asked for
    (KAN-977). Not a vanished key: on staging the same FzKey's options and
    images loaded in the same open, and only a 404 says a key is gone. Like a
    400 it is the provider's coherent answer to this one request: its row reads
    `ERROR` and the breaker is never charged; the detail is `present` with this
    class name as its note, until «Neu laden»."""


class ProviderAnswerOutOfScopeError(ProviderRequestError):
    """The provider answered (200), but with something other than the
    request's scope — a brand tree with no block of the brand asked (another
    brand, or blocks without a readable brand), vehicle types none of them the
    one asked, or a tree that says it is paged (KAN-892). The answer is not stored. Like a 400, it is the provider's
    coherent answer to this one request, not an outage: its row reads `ERROR`
    and the breaker is never charged, so one brand answered out of scope can
    never switch off identification for the connection (ADR-112 as amended)."""
