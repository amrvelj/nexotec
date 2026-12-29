"""Which canonical body a marketplace's file can word (KAN-1665).

AutoScout24's file names a body by its German word (`adapters/autoscout24.py::_AUFBAU_BY_BODY_STYLE`). A code
of the platform's `body_style` list without a word there would go out as its raw English code, which
AutoScout24 cannot map; Stock asks this before it publishes, as it asks whether the channel takes the
vehicle kind (`adapters/marketplace_base.py::marketplace_refuses_vehicle_kind`), and holds the car back by a
blocking condition. No other channel words a body."""

from app.integration.adapters.autoscout24 import names_body_style


def marketplace_lacks_body_style_word(provider_code: str, body_style: str) -> bool:
    """Whether the channel's file has no word for this canonical `body_style` code."""

    return provider_code == "autoscout24" and not names_body_style(body_style)
