# govdocs

Document crawler and search for Haryana government sites. Crawls on a schedule,
stores files by content hash (local disk or S3), tracks versions in PostgreSQL,
and prepares text/embeddings for hybrid search.

**Status:** Phase 1 (scaffold) — config, models, storage, URL canonicalization.

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
- PostgreSQL 16 with `pgvector` and `pg_trgm` (needed for migrations)

## Setup

```bash
uv sync
cp .env.example .env
# edit .env: DATABASE_URL, DIRECT_DATABASE_URL, STORAGE_BACKEND=local
createdb govdocs   # or equivalent
uv run alembic upgrade head
```

## Tests & checks

```bash
uv run pytest
uv run ruff check govdocs
uv run mypy govdocs/core
```

## Configuration

| Env var | Purpose |
|---------|---------|
| `STORAGE_BACKEND` | `local` or `s3` |
| `LOCAL_STORAGE_ROOT` | Root dir when using local storage |
| `GOVDOCS_SITES` | Optional comma-separated site slug allowlist |
| `SITES_DIR` | Directory of per-site YAML configs |
| `EMBEDDING_DIM` | Vector size (default 1024; changing needs a new migration) |

Site configs live in `sites/<slug>.yaml` (written in Phase 2). Each YAML has an
`enabled` flag; combine with `GOVDOCS_SITES` to choose what to crawl.

## Layout

```
govdocs/       Python package (core, crawler, processing, workers, api)
sites/         Per-site YAML configs
migrations/    Alembic
tests/
legacy/        Previous one-off crawlers (reference only)
deploy/        systemd / nginx (Phase 6)
```

## Phases

1. Scaffold (current)
2. Generic spider + download/dedup pipelines
3. Repeat-crawl, fingerprints, scheduler
4. Text extraction, OCR, chunking, embeddings
5. FastAPI admin + hybrid search
6. systemd deployment
