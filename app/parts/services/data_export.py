"""Parts' export declaration (KAN-218, FR-A-44; KAN-963): the Betrieb's units, article groups
and reasons, the marker of the starting set copied, what it keeps about its suppliers
(`parts_supplier`; the contact itself is Contact's to export), Parts' copy of its locations'
names, and its articles with the numbers their suppliers know them by, where each is kept on
the shelf, its prices and its alternatives. Every Parts table carries
`tenant_id`, so each is scoped by it."""

from collections.abc import Sequence

from app.core.export import ExportedTable, TableExporter, table_of
from app.parts.models.article import Article, ArticleAlternative, ArticleSupplierNumber
from app.parts.models.article_location import ArticleLocation, ArticlePrice, PartsLocation
from app.parts.models.master_data import ArticleGroup, Reason, Unit
from app.parts.models.starting_set import StartingSet
from app.parts.models.supplier import Supplier


def _tenant(model) -> ExportedTable:
    table = table_of(model)
    return ExportedTable(table=table, scope=lambda scope: table.c.tenant_id == scope.dealership_id)


class PartsExporter(TableExporter):
    context = "parts"

    def exported_tables(self) -> Sequence[ExportedTable]:
        return (
            _tenant(Unit),
            _tenant(ArticleGroup),
            _tenant(Reason),
            _tenant(StartingSet),
            _tenant(Supplier),
            _tenant(Article),
            _tenant(ArticleSupplierNumber),
            _tenant(PartsLocation),
            _tenant(ArticleLocation),
            _tenant(ArticlePrice),
            _tenant(ArticleAlternative),
        )
