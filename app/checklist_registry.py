"""Registers the setup-checklist items owned above platform with
`app.core.setup_checklist` (KAN-214's port; first used by KAN-963, ADR-266). A composition
root directly under app/, like app.setting_registry: the one place that names a context's
checklist item, so platform's checklist asks the registry and imports no context
(ADR-131), and nothing is registered by an import's side effect elsewhere.

Today, both for a Betrieb holding Aftersales: Parts' «at least one article group» (slice 2,
section 5) and Planning's «a person and a workplace in the planner» (KAN-1336).
Platform's own items and the settings on the checklist are derived by platform itself and
are not registered here.

Imported by app.main (the API serves the checklist and the activation) and app.worker
(the checklist's daily job sees the same items). Registering twice is harmless: the
registry replaces by code.
"""


def register_checklist_contributions() -> None:
    from app.core.setup_checklist import register_checklist_contribution
    from app.parts import public as parts
    from app.planning import public as planning

    for contribution in (parts.article_groups_checklist_item(), planning.planner_resources_checklist_item()):
        register_checklist_contribution(contribution)


register_checklist_contributions()
