"""KAN-974: merge the two vehicle heads of KAN-918 and KAN-936

KAN-918's 4c8f1e6b2d70 (#463) and KAN-936's 9d3f6a2c8e41 (#477) both revise
e366d7069e30, so the vehicle chain had two heads on main. This revision joins
them and changes nothing else. A merge revision, not a re-parent: a database
that already applied both (staging deploys with `alembic upgrade heads`)
keeps a valid history either way. The two migrations touch disjoint rows
(KAN-918: tyre and energy-label detail states; KAN-936: the variants' model
year), so their order is immaterial.

Revision ID: dc565887ae62
Revises: 4c8f1e6b2d70, 9d3f6a2c8e41
Create Date: 2026-12-04 08:00:00.000000

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "dc565887ae62"
down_revision: str | Sequence[str] | None = ("4c8f1e6b2d70", "9d3f6a2c8e41")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
