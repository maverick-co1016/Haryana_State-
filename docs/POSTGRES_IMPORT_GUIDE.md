# Haryana_Data -> PostgreSQL: step by step

Status: helper functions and `--dry-run` logic were tested here (8 tests pass). The database writes
(`run_import`, migration 002) were NOT run, because this sandbox has no PostgreSQL, SQLAlchemy or pgvector.
Always do step 6 (dry run) and step 7 (one small site) before the full import.

## 0. What goes where
| Legacy file | PostgreSQL table |
|---|---|
| pages_json/*.json (url, status, depth, fetched_at) | pages |
| same file: text, title, headings, tables, links, emails, phones | page_contents (new, migration 002) |
| documents_found.json | documents, document_refs (found_on page) |
| documents/<file> | document_versions (+ file copied to storage `raw/<sha[:2]>/<sha>.<ext>`) |
| documents_found.json pdf_text | chunks (about 1500 characters each; embeddings stay empty until Phase 4) |
| per-site script config | sites.config (derived from the data; imported sites are `enabled=false`) |
Not imported: progress.json queue, csv/xlsx/docx reports (they are exports of the same data).

## 1. Copy the new files into your govdocs project
- `govdocs/core/models.py`           -> replaces yours (adds PageContent, 2 uniqueness fixes)
- `migrations/versions/002_page_contents_and_dedupe.py`
- `govdocs/legacy_import.py`
- `scripts/import_legacy.py`
- `tests/test_legacy_import_helpers.py`
Back up your own models.py first. Migration 002 changes the schema: `documents` becomes unique per
(site_id, canonical_url), and `document_versions.sha256` is unique per document rather than globally
(so the same file under two URLs is allowed).

## 2. Install PostgreSQL 16 + pgvector (Ubuntu)
    sudo apt install postgresql-16 postgresql-16-pgvector
    sudo -u postgres psql -c "CREATE USER govdocs WITH PASSWORD 'choose-a-password';"
    sudo -u postgres psql -c "CREATE DATABASE govdocs OWNER govdocs;"
    sudo -u postgres psql -d govdocs -c "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm;"
(If the apt package is not found, add the PostgreSQL apt repository first.)

## 3. .env in the project root
    DATABASE_URL=postgresql+asyncpg://govdocs:choose-a-password@localhost:5432/govdocs
    DIRECT_DATABASE_URL=postgresql://govdocs:choose-a-password@localhost:5432/govdocs
    STORAGE_BACKEND=local
    LOCAL_STORAGE_ROOT=./storage

## 4. Create the tables
    uv sync
    uv run alembic upgrade head      # runs 001 then 002
    uv run alembic current           # should print 002_page_contents

## 5. Run the helper tests
    uv run pytest tests/test_legacy_import_helpers.py -q

## 6. Dry run (reads files, touches no database)
    uv run python scripts/import_legacy.py --output-dir ~/Documents/Python_Script/Haryana/Haryana_Output --dry-run
Check the table: pages/docs counts should match your logs (hsvp ~1478 pages / 5051 docs, msme 78 / 320,
ulb 92 / 3341). `badfile` = files that are not what their extension says (HTML saved as .pdf: expected in ulb);
`missing` = documents listed but never downloaded.

## 7. Real import: smallest site first
    uv run python scripts/import_legacy.py --output-dir <same> --site msme_haryana
    uv run python scripts/import_legacy.py --output-dir <same>      # everything
It is safe to re-run; rows are updated, not duplicated.

## 8. Verify
    psql postgresql://govdocs:choose-a-password@localhost:5432/govdocs
    SELECT s.slug, count(DISTINCT p.id) pages, count(DISTINCT d.id) docs
      FROM sites s LEFT JOIN pages p ON p.site_id=s.id LEFT JOIN documents d ON d.site_id=s.id GROUP BY 1;
    SELECT extract_status, count(*) FROM document_versions GROUP BY 1;
    SELECT error, count(*) FROM document_versions WHERE error IS NOT NULL GROUP BY 1;
    -- search the imported page text
    SELECT p.url_canonical FROM page_contents c JOIN pages p ON p.id=c.page_id
     WHERE c.text ILIKE '%tender%' LIMIT 10;
    -- search imported PDF text
    SELECT d.canonical_url, left(ch.text,120) FROM chunks ch
      JOIN document_versions v ON v.id=ch.version_id JOIN documents d ON d.id=v.document_id
     WHERE to_tsvector('simple', ch.text) @@ plainto_tsquery('simple','plot') LIMIT 10;
Note: `chunks.tsv` is filled by your 001 trigger, so full-text search works without extra steps.

## Known limits
- Legacy `pdf_text` was cut at 15 pages / 32,000 characters by the old crawler; Phase 4 extraction will
  re-read full files from storage and replace it.
- Page `text` was cut at 32,000 characters by the old crawler.
- Scanned/handwritten PDFs have no text yet (extract_status = pending until OCR phase).
- tcp_haryana was stopped by hand in a crawl trap, so its data is partial.
