"""The public booking page's API shapes (KAN-1504; ADR-519; slice 10). A public answer carries no
personal data beyond what the caller typed in the same step (section 6, «For every ticket»)."""

from app.core.schemas import CamelModel


class PublicBookingPageProbe(CamelModel):
    """The page exists and may be shown: nothing but the code the caller typed. The page's read
    (the Betrieb, the location, its hours and services) is AS10-05's."""

    page_code: str
