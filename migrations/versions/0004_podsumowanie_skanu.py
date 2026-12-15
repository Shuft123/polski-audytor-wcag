"""Sprint 3: podsumowanie witryny zapisane przy skanie (F7).

`skan.podsumowanie` – wynik `audytor.wyniki.szablon.podsumuj_witryne` (grupy problemów z szablonu strony,
liczniki), liczony raz na końcu skanu zamiast przy każdym `GET /skany/{id}/wyniki`. Puste dla skanów
w trakcie i sprzed tej migracji – API liczy je wtedy na bieżąco.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("skan") as batch:
        batch.add_column(sa.Column("podsumowanie", JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("skan") as batch:
        batch.drop_column("podsumowanie")
