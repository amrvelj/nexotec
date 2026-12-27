"""D-A-53 (KAN-914 part 2, criterion 18): Nexotec staff say why they change a trading Betrieb's
legal identity, VAT, fiscal defaults, a bank account or the account a location's invoices name.

Until the Betrieb is activated staff enter all of it freely — that is the commissioning. «After
activation» is every status but `pending_onboarding`, never `activated_at`: a Betrieb that traded
before the activation gate existed has none (KAN-214). A write that changes nothing needs no
reason, and nobody but staff is ever asked. The reason is kept on the write's audit row, where the
Betrieb's «Änderungen durch Nexotec» shows it."""

from collections.abc import Iterable

from app.core.errors import UnprocessableEntityError
from app.platform.organisation.models.dealership import Dealership, DealershipStatus


def stated_reason(
    dealership: Dealership, *, actor_is_staff: bool, reason: str | None, fields: Iterable[str]
) -> str | None:
    """The reason to keep on the audit row of a write that changes `fields`, or None when none was
    given and none is needed; 422 `staff_reason_required` when staff owe one."""

    said = (reason or "").strip() or None
    if said is None and actor_is_staff and dealership.status is not DealershipStatus.PENDING_ONBOARDING:
        raise UnprocessableEntityError(
            "This business is already active — say why you change this.",
            details={"reason": "staff_reason_required", "fields": sorted(fields)},
        )
    return said
