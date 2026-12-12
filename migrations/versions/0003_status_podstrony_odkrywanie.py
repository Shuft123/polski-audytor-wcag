"""Sprint 3: status podstrony, odkryte adresy, dokumenty witryny, limit tempa między zadaniami (F4, F7).

- `podstrona.status` – oczekuje | w_trakcie | gotowa | blad (kolejka paczek, docs/kolejka.md).
  Istniejące wiersze: `gotowa`, a z wypełnionym `blad` – `blad`. Domyślnie w bazie `gotowa`.
- `podstrona.sprawdzono` może być puste – podstrona odkryta, jeszcze nie sprawdzona (status oczekuje).
- `podstrona.glebokosc`, `podstrona.znaleziono_na` – skąd crawler wziął adres.
- `skan.dokumenty` – linki do PDF/DOC… znalezione w witrynie (pod audyt dokumentów, F25).
- `skan.odkrywanie` – podsumowanie crawlowania (stop_reason, site_url, liczby – crawl.json bez listy stron).
- `skan.ostatnie_zapytanie` – chwila ostatniego zapytania do witryny; limit tempa działa też między zadaniami.

Opis i diagram: docs/model-danych.md.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
STATUSY = ("oczekuje", "w_trakcie", "gotowa", "blad")


def upgrade() -> None:
    with op.batch_alter_table("skan") as batch:
        # server_default zostaje na stałe: wypełnia istniejące wiersze i pozwala wstawiać skany bez tej
        # kolumny (np. surowym SQL-em w testach i skryptach).
        batch.add_column(sa.Column("dokumenty", JSON, nullable=False, server_default=sa.text("'[]'")))
        batch.add_column(sa.Column("odkrywanie", JSON, nullable=True))
        batch.add_column(sa.Column("ostatnie_zapytanie", sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table("podstrona") as batch:
        batch.add_column(sa.Column(
            "status",
            sa.Enum(*STATUSY, name="status_podstrony", native_enum=False, create_constraint=True, length=20),
            nullable=False,
            server_default="gotowa",
        ))
        batch.add_column(sa.Column("glebokosc", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("znaleziono_na", sa.String(length=2048), nullable=True))
        batch.alter_column("sprawdzono", existing_type=sa.DateTime(timezone=True), nullable=True)
    op.execute("UPDATE podstrona SET status = 'blad' WHERE blad IS NOT NULL")
    with op.batch_alter_table("podstrona") as batch:
        batch.create_index("ix_podstrona_skan_status", ["skan_id", "status"])


def downgrade() -> None:
    # Podstrony jeszcze nie sprawdzone nie mają sensu w modelu 0002 (sprawdzono NOT NULL) – usuwamy je.
    op.execute("DELETE FROM podstrona WHERE sprawdzono IS NULL")
    with op.batch_alter_table("podstrona") as batch:
        batch.drop_index("ix_podstrona_skan_status")
        batch.alter_column("sprawdzono", existing_type=sa.DateTime(timezone=True), nullable=False)
        batch.drop_column("znaleziono_na")
        batch.drop_column("glebokosc")
        batch.drop_constraint("status_podstrony", type_="check")
        batch.drop_column("status")
    with op.batch_alter_table("skan") as batch:
        batch.drop_column("ostatnie_zapytanie")
        batch.drop_column("odkrywanie")
        batch.drop_column("dokumenty")
