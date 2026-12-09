""" Page contents table, per-document version uniqueness, unique document URLs. """

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "002_page_contents"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_EMPTY = sa.text("'[]'::jsonb")


def upgrade() -> None:
    bind = op.get_bind()
    dupes = bind.execute(
        sa.text(
            "SELECT count(*) FROM (SELECT 1 FROM documents GROUP BY site_id, canonical_url "
            "HAVING count(*) > 1) d"
        )
    ).scalar()
    if dupes:
        raise RuntimeError(
            f"{dupes} duplicate (site_id, canonical_url) groups in documents; merge them first."
        )

    op.create_table(
        "page_contents",
        sa.Column("page_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("headings", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=_EMPTY),
        sa.Column("tables", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=_EMPTY),
        sa.Column("links", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=_EMPTY),
        sa.Column("emails", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=_EMPTY),
        sa.Column("phones", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=_EMPTY),
        sa.Column("via_browser", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("found_from", sa.Text(), nullable=True),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="crawler"),
        sa.Column("imported_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["page_id"], ["pages.id"], ondelete="CASCADE"),
    )
    op.execute(
        "CREATE INDEX ix_page_contents_text_trgm ON page_contents "
        "USING gin (title gin_trgm_ops)"
    )

    op.create_unique_constraint("uq_documents_site_url", "documents", ["site_id", "canonical_url"])

    op.drop_constraint("uq_document_versions_sha256", "document_versions", type_="unique")
    op.create_unique_constraint(
        "uq_document_versions_doc_sha256", "document_versions", ["document_id", "sha256"]
    )
    op.create_index("ix_document_versions_sha256", "document_versions", ["sha256"])


def downgrade() -> None:
    op.drop_index("ix_document_versions_sha256", table_name="document_versions")
    op.drop_constraint("uq_document_versions_doc_sha256", "document_versions", type_="unique")
    op.create_unique_constraint("uq_document_versions_sha256", "document_versions", ["sha256"])
    op.drop_constraint("uq_documents_site_url", "documents", type_="unique")
    op.execute("DROP INDEX IF EXISTS ix_page_contents_text_trgm")
    op.drop_table("page_contents")

