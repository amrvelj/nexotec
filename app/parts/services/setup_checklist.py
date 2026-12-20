"""Parts' item on the setup checklist (KAN-963; slice 2, section 5).

«Article groups … No article can be created: on the setup checklist.» An article names its
group (section 3.1), so a Betrieb holding Aftersales with no article group cannot enter its
first article. The checklist is platform's and platform never calls up (ADR-131): the item
is described here as a `ChecklistContribution` and registered by `app/checklist_registry.py`.
It is a reminder (KAN-1267, ADR-380 (10)): it never holds activation back and names no
blocked action; a Betrieb without a group loses the ability to add an article, which the
article dialog says itself — so the item is marked `refuses_its_use` and the checklist says
the work that needs it is refused, never «blocks nothing».

The item's code has no dot (a code with a dot is a setting's key); the SPA titles it from
`setup.items.parts_article_groups`.
"""

import uuid

from sqlalchemy.orm import Session

from app.core.permissions import ModuleCode
from app.core.setup_checklist import ChecklistContribution
from app.parts.services import master_data

ARTICLE_GROUPS_ITEM_CODE = "parts_article_groups"
# The tab «Artikelgruppen» of Verwaltung › Werkstatt (Dealer Administration, revision 1.3).
ARTICLE_GROUPS_LINK = "/administration/workshop/article-groups"


def _has_an_article_group(db: Session, dealership_id: uuid.UUID) -> bool:
    return master_data.has_entries(db, master_data.ARTICLE_GROUPS, dealership_id=dealership_id)


def article_groups_checklist_item() -> ChecklistContribution:
    # The area's module is Aftersales (ADR-258): the module switch «Parts» is not the area.
    return ChecklistContribution(
        code=ARTICLE_GROUPS_ITEM_CODE,
        applies_to_modules=frozenset({ModuleCode.AFTERSALES.value}),
        blocks=None,
        link=ARTICLE_GROUPS_LINK,
        is_complete=_has_an_article_group,
        refuses_its_use=True,
    )
