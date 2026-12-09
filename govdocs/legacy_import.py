""" Load output of the legacy "crawler_core.py" crawlers into the govdocs PostgreSQL schema. """

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse, urlunparse
from zoneinfo import ZoneInfo

from govdocs.core.hashing import sha256_file
from govdocs.core.urls import canonicalize_url

LEGACY_TO_SLUG = {
    "haryana_industries": "haryana-industries",
    "hsvp": "hsvp",
    "msme_haryana": "msme-haryana",
    "tcp_haryana": "tcp-haryana",
    "ulb_haryana": "ulb-haryana",
}
SIDECAR_NAME = "redownloaded_files.json"   
SEED_FOUND_FROM = {"", "seed", "start", "sitemap", "robots"}
CHUNK_CHARS = 1500
NUL = re.compile(r"\x00")
MAGIC = {
    "pdf": (b"%PDF",),
    "zip": (b"PK\x03\x04",),
    "docx": (b"PK\x03\x04",),
    "xlsx": (b"PK\x03\x04",),
    "doc": (b"\xd0\xcf\x11\xe0",),
    "xls": (b"\xd0\xcf\x11\xe0",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "png": (b"\x89PNG",),
}


@dataclass
class Stats:
    pages_seen: int = 0
    pages_bad_url: int = 0
    docs_seen: int = 0
    docs_with_file: int = 0
    docs_file_missing: int = 0
    docs_relinked: int = 0      # file found by rebuilding the legacy file name
    docs_shared_file: int = 0   # different URLs that still point at one file on disk
    docs_merged: int = 0        # same document seen under www / non-www host
    pages_merged: int = 0
    docs_bad_magic: int = 0
    versions_new: int = 0
    chunks_new: int = 0
    errors: list[str] = field(default_factory=list)


# pure helpers
def clean_text(s: str | None) -> str:
    """Postgres rejects NUL bytes in text/JSONB; legacy PDF text sometimes has them."""
    return NUL.sub("", s or "")


def clean_json(obj: Any) -> Any:
    if isinstance(obj, str):
        return clean_text(obj)
    if isinstance(obj, list):
        return [clean_json(x) for x in obj]
    if isinstance(obj, dict):
        return {clean_text(str(k)): clean_json(v) for k, v in obj.items()}
    return obj


def parse_fetched_at(value: str | None, tz: str = "Asia/Kolkata") -> datetime | None:
    """Legacy stores local wall-clock '%Y-%m-%d %H:%M:%S' with no zone."""
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo(tz))
    except ValueError:
        return None


def safe_canonical(url: str | None) -> str | None:
    try:
        return canonicalize_url(url or "")
    except Exception:
        return None


def www_hosts_to_merge(pages: list[dict[str, Any]], docs: list[dict[str, Any]]) -> set[str]:
    """Hosts like 'www.x.gov.in' whose bare twin 'x.gov.in' also appears in the data.

    The legacy crawler treated both spellings as different URLs, so many documents and pages
    were stored twice.  They are merged only when both spellings really occur in the crawl.
    """
    hosts: set[str] = set()
    for rec in list(pages) + list(docs):
        for k in ("url", "found_on"):
            if rec.get(k):
                hosts.add(urlparse(str(rec[k])).netloc.lower())
    return {h for h in hosts if h.startswith("www.") and h[4:] in hosts}


def canon_url(url: str | None, merge: set[str]) -> str | None:
    c = safe_canonical(url)
    if not c:
        return None
    pr = urlparse(c)
    if pr.netloc in merge:
        c = urlunparse(pr._replace(netloc=pr.netloc[4:]))
    return c


def group_pages(pages: list[dict[str, Any]], merge: set[str]) -> tuple[list[tuple[str, dict[str, Any]]], int]:
    """One record per canonical URL (best = HTTP 200 with the most text). Returns (groups, bad_urls)."""
    best: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    bad = 0
    for rec in pages:
        c = canon_url(rec.get("url"), merge)
        if not c:
            bad += 1
            continue
        if c not in best:
            best[c] = rec
            order.append(c)
        else:
            def score(r: dict[str, Any]) -> tuple[int, int]:
                return (1 if r.get("status") == 200 else 0, len(r.get("text") or ""))
            if score(rec) > score(best[c]):
                best[c] = rec
    return [(c, best[c]) for c in order], bad


def group_documents(
    site_dir: Path, docs: list[dict[str, Any]], merge: set[str]
) -> tuple[list[tuple[str, dict[str, Any], list[dict[str, Any]]]], int]:
    """One entry per canonical document URL: (canon, representative, all members). Returns (groups, bad_urls).

    The representative is the member that has a file on disk (first such), else the first member.
    """
    members: dict[str, list[dict[str, Any]]] = {}
    bad = 0
    for doc in docs:
        c = canon_url(doc.get("url"), merge)
        if not c:
            bad += 1
            continue
        members.setdefault(c, []).append(doc)
    out = []
    for c, ms in members.items():
        rep = next((m for m in ms if resolve_file(site_dir, m)[0]), ms[0])
        out.append((c, rep, ms))
    return out, bad


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """Split on paragraph/line boundaries into pieces of about ``size`` characters."""
    text = clean_text(text).strip()
    if not text:
        return []
    out: list[str] = []
    cur = ""
    for line in text.splitlines():
        while len(line) > size:  
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:size])
            line = line[size:]
        if len(cur) + len(line) + 1 > size and cur:
            out.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur.strip():
        out.append(cur)
    return [c for c in out if c.strip()]


def legacy_filename(doc: dict[str, Any]) -> str:
    """Rebuild the file name crawler_core.handle_documents() used for a document."""
    u = urlparse(doc.get("url") or "")
    base = unquote(u.path.split("/")[-1]) or (doc.get("title") or "")
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("_")[:90] or "file"
    if u.query:
        base += "_" + re.sub(r"[^A-Za-z0-9]+", "", u.query)[:20]
    kind = doc.get("kind") or ""
    ext = "." + kind if kind not in ("file", "") else ""
    return base if (not ext or base.lower().endswith(ext)) else base + ext


def resolve_file(site_dir: Path, doc: dict[str, Any]) -> tuple[Path | None, bool]:
    """Return (path, relinked). Uses doc['file'] when recorded; otherwise rebuilds the legacy name.

    The legacy crawler wrote documents_found.json only at certain points, so after an
    interrupted run many documents have no 'file' key although the file is on disk.
    """
    if doc.get("_no_file"):
        return None, False
    rel = doc.get("file")
    if rel:
        p = site_dir / rel
        return (p if p.is_file() else None), False
    name = legacy_filename(doc)
    folder = site_dir / "documents"
    for cand in (name, name + ".pdf"):  
        p = folder / cand
        if p.is_file():
            return p, True
    return None, False


def guess_ext(doc: dict[str, Any], file_path: Path | None) -> str:
    if file_path is not None and file_path.suffix:
        return file_path.suffix.lstrip(".").lower()[:16] or "bin"
    kind = (doc.get("kind") or "").lower()
    return kind if kind and kind != "file" else "bin"


def magic_ok(ext: str, head: bytes) -> bool:
    """True when the file's first bytes fit its extension (unknown extensions pass)."""
    sigs = MAGIC.get(ext)
    return True if not sigs else any(head.startswith(s) for s in sigs)


def derive_site_config(slug: str, key: str, pages: list[dict[str, Any]], docs: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a SiteConfig-shaped dict from crawl output (the legacy script files are not needed)."""
    hosts = Counter(urlparse(p["url"]).netloc.lower() for p in pages if p.get("url"))
    page_hosts = [h for h, _ in hosts.most_common()]
    # Documents may live on other hosts (msme): keep them out of allowed_domains on purpose.
    seeds = [p["url"] for p in pages if (p.get("found_from") or "") in SEED_FOUND_FROM][:50]
    if not seeds and pages:
        seeds = [pages[0]["url"]]
    return {
        "slug": slug,
        "name": key.replace("_", " ").title(),
        "seeds": seeds,
        "allowed_domains": page_hosts[:5],
        "render_js": any(p.get("via_browser") for p in pages),
        "doc_link_patterns": [r"\.(pdf|docx?|xlsx?|zip|jpe?g|png)(\?|$)", "download", "viewfile", "getfile"],
        "deny_patterns": ["print=", "javascript:", "mailto:"],
        "enabled": False,  # imported data only; flip to true once a govdocs spider is set up
        "imported_from": "legacy_crawler_core",
    }


def load_legacy_site(
    site_dir: Path, limit: int | None = None, apply_sidecar: bool = True
) -> tuple[list[dict], list[dict]]:
    pages: list[dict] = []
    for f in sorted((site_dir / "pages_json").glob("*.json")):
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("url"):
            pages.append(rec)
        if limit and len(pages) >= limit:
            break
    docs: list[dict] = []
    df = site_dir / "documents_found.json"
    if df.is_file():
        try:
            data = json.loads(df.read_text(encoding="utf-8"))
            docs = data if isinstance(data, list) else list(data.values())
        except (OSError, ValueError):
            docs = []
    if limit:
        docs = docs[:limit]
    side = site_dir / SIDECAR_NAME
    if apply_sidecar and side.is_file():
        try:
            mapping = json.loads(side.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            mapping = {}
        _apply_sidecar(site_dir, pages, docs, mapping)
    return pages, docs


def _apply_sidecar(site_dir: Path, pages: list[dict], docs: list[dict], mapping: dict[str, str]) -> None:
    """Use files fetched again by scripts/redownload_collided.py.

    In a group of different documents that the legacy crawler saved under one file name, that old file
    cannot be trusted once the group has been re-downloaded: members with a new file use it, members
    without one get no file (they need another download attempt) instead of someone else's PDF.
    """
    merge = www_hosts_to_merge(pages, docs)
    by_fp: dict[Path, dict[str, list[dict]]] = {}
    for doc in docs:
        fp, _ = resolve_file(site_dir, doc)
        c = canon_url(doc.get("url"), merge)
        if fp and c:
            by_fp.setdefault(fp, {}).setdefault(c, []).append(doc)
    collided: set[int] = set()
    for fp, per_doc in by_fp.items():
        if len(per_doc) > 1:
            for ms in per_doc.values():
                collided.update(id(m) for m in ms)
    group_has_new = {fp for fp, per_doc in by_fp.items() if len(per_doc) > 1
                     and any(m.get("url") in mapping for ms in per_doc.values() for m in ms)}
    for fp in group_has_new:
        for ms in by_fp[fp].values():
            for m in ms:
                rel = mapping.get(m.get("url"))
                if rel:
                    m["file"] = rel
                else:
                    m["_no_file"] = True


def discover_sites(output_dir: Path, wanted: str = "all") -> list[tuple[str, Path]]:
    found = []
    for key in LEGACY_TO_SLUG:
        d = output_dir / key
        if d.is_dir() and wanted in ("all", key, LEGACY_TO_SLUG[key]):
            found.append((key, d))
    # any other folder that looks like a legacy site
    for d in sorted(output_dir.iterdir()) if output_dir.is_dir() else []:
        if d.is_dir() and d.name not in LEGACY_TO_SLUG and (d / "pages_json").is_dir():
            if wanted in ("all", d.name):
                found.append((d.name, d))
    return found


def slug_for(key: str) -> str:
    return LEGACY_TO_SLUG.get(key, re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")[:64])


# DB import
def run_import(
    output_dir: Path,
    site: str = "all",
    *,
    dry_run: bool = False,
    limit: int | None = None,
    tz: str = "Asia/Kolkata",
    batch: int = 200,
    store_files: bool = True,
    shared_files: str = "first",
) -> dict[str, Stats]:
    sites = discover_sites(output_dir, site)
    results: dict[str, Stats] = {}
    if dry_run:
        for key, d in sites:
            st = Stats()
            pages, docs = load_legacy_site(d, limit)
            merge = www_hosts_to_merge(pages, docs)
            st.pages_seen, st.docs_seen = len(pages), len(docs)
            pgroups, st.pages_bad_url = group_pages(pages, merge)
            st.pages_merged = len(pages) - st.pages_bad_url - len(pgroups)
            dgroups, _bad = group_documents(d, docs, merge)
            st.docs_merged = len(docs) - _bad - len(dgroups)
            used: Counter = Counter()
            for _c, doc, _ms in dgroups:
                fp, relinked = resolve_file(d, doc)
                if fp:
                    dup = used[fp] > 0
                    used[fp] += 1
                    if dup:
                        st.docs_shared_file += 1
                        if shared_files == "first":
                            continue
                    st.docs_with_file += 1
                    st.docs_relinked += int(relinked)
                    with fp.open("rb") as fh:
                        if not magic_ok(guess_ext(doc, fp), fh.read(8)):
                            st.docs_bad_magic += 1
                elif doc.get("file"):
                    st.docs_file_missing += 1
            results[key] = st
        return results

    # heavy imports only when really writing
    from sqlalchemy import select
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from govdocs.core.config import SiteConfig, get_storage
    from govdocs.core.db import get_sync_session_factory
    from govdocs.core.models import (
        Chunk, Document, DocumentRef, DocumentStatus, DocumentVersion,
        ExtractStatus, Page, PageContent, Site,
    )
    from govdocs.core.storage import raw_object_key

    storage = get_storage() if store_files else None
    Session = get_sync_session_factory()

    for key, d in sites:
        st = Stats()
        results[key] = st
        pages, docs = load_legacy_site(d, limit)
        slug = slug_for(key)
        cfg = derive_site_config(slug, key, pages, docs)
        SiteConfig(**{k: v for k, v in cfg.items() if k in SiteConfig.model_fields})  # validate

        with Session() as s:
            site_row = s.scalar(select(Site).where(Site.slug == slug))
            if site_row is None:
                site_row = Site(slug=slug, config=cfg, enabled=False)
                s.add(site_row)
                s.flush()
            site_id = site_row.id

            # ---- pages
            page_ids: dict[str, Any] = {}
            n = 0
            merge = www_hosts_to_merge(pages, docs)
            st.pages_seen, st.docs_seen = len(pages), len(docs)
            pgroups, st.pages_bad_url = group_pages(pages, merge)
            st.pages_merged = len(pages) - st.pages_bad_url - len(pgroups)
            for canon, rec in pgroups:
                text = clean_text(rec.get("text"))
                values = dict(
                    site_id=site_id, url_canonical=canon,
                    depth=int(rec.get("depth") or 0),
                    last_fetched_at=parse_fetched_at(rec.get("fetched_at"), tz),
                    http_status=rec.get("status") if isinstance(rec.get("status"), int) else None,
                    content_fp=hashlib.sha256(text.encode("utf-8")).hexdigest() if text else None,
                    is_seed=(rec.get("found_from") or "") in SEED_FOUND_FROM,
                    fail_count=0 if (isinstance(rec.get("status"), int) and rec["status"] < 400) else 1,
                )
                stmt = pg_insert(Page).values(**values).on_conflict_do_update(
                    constraint="uq_pages_url_canonical",
                    set_={k: v for k, v in values.items() if k not in ("site_id", "url_canonical")},
                ).returning(Page.id)
                pid = s.execute(stmt).scalar_one()
                page_ids[canon] = pid
                cvals = dict(
                    page_id=pid, title=clean_text(rec.get("title")), description=clean_text(rec.get("description")),
                    text=text, headings=clean_json(rec.get("headings") or []), tables=clean_json(rec.get("tables") or []),
                    links=clean_json(rec.get("links") or []), emails=clean_json(rec.get("emails") or []),
                    phones=clean_json(rec.get("phones") or []), via_browser=bool(rec.get("via_browser")),
                    found_from=clean_text(rec.get("found_from")), source="legacy_import",
                )
                s.execute(pg_insert(PageContent).values(**cvals).on_conflict_do_update(
                    index_elements=["page_id"], set_={k: v for k, v in cvals.items() if k != "page_id"}))
                n += 1
                if n % batch == 0:
                    s.commit()
            s.commit()

            # documents
            m = 0
            seen_files: set[Path] = set()
            dgroups, bad_docs = group_documents(d, docs, merge)
            st.docs_merged = len(docs) - bad_docs - len(dgroups)
            if bad_docs:
                st.errors.append(f"{bad_docs} documents had an unusable URL and were skipped")
            for canon, doc, members in dgroups:
                dvals = dict(site_id=site_id, canonical_url=canon,
                             title_guess=clean_text(doc.get("title")) or None, status=DocumentStatus.active)
                doc_id = s.execute(pg_insert(Document).values(**dvals).on_conflict_do_update(
                    constraint="uq_documents_site_url",
                    set_={"title_guess": dvals["title_guess"]}).returning(Document.id)).scalar_one()
                drow = s.get(Document, doc_id)

                for mem in members:  # every page that linked to any spelling of this document
                    found_on = canon_url(mem.get("found_on"), merge)
                    if found_on and found_on in page_ids:
                        s.execute(pg_insert(DocumentRef).values(
                            document_id=drow.id, page_id=page_ids[found_on],
                            anchor_text=clean_text(mem.get("title")) or None,
                        ).on_conflict_do_nothing())

                fp, relinked = resolve_file(d, doc)
                if not fp:
                    if doc.get("file"):
                        st.docs_file_missing += 1
                    m += 1
                    continue
                if fp in seen_files:
                    # The legacy crawler skipped a download when the file name already existed,
                    # so only the FIRST document using a name really owns that file.
                    st.docs_shared_file += 1
                    if shared_files == "first":
                        m += 1
                        continue
                seen_files.add(fp)
                st.docs_with_file += 1
                st.docs_relinked += int(relinked)
                ext = guess_ext(doc, fp)
                sha = sha256_file(fp)
                with fp.open("rb") as fh:
                    ok = magic_ok(ext, fh.read(8))
                err = None
                if not ok:
                    st.docs_bad_magic += 1
                    err = f"file content does not look like .{ext} (probably an HTML/error page saved as {ext})"
                key_ = raw_object_key(sha, ext)
                if storage is not None and not storage.exists(key_):
                    storage.put(key_, fp, content_type=mimetypes.guess_type(fp.name)[0])
                pdf_text = clean_text(doc.get("pdf_text"))
                status = ExtractStatus.failed if err else (ExtractStatus.done if pdf_text else ExtractStatus.pending)
                existing = s.scalar(select(DocumentVersion).where(
                    DocumentVersion.document_id == drow.id, DocumentVersion.sha256 == sha))
                if existing is None:
                    ver = DocumentVersion(
                        document_id=drow.id, sha256=sha, s3_key=key_, mime=mimetypes.guess_type(fp.name)[0],
                        ext=ext, bytes=fp.stat().st_size, extract_status=status, error=err)
                    s.add(ver)
                    s.flush()
                    st.versions_new += 1
                    for i, piece in enumerate(chunk_text(pdf_text)):
                        s.add(Chunk(version_id=ver.id, ord=i, text=piece, meta={"source": "legacy_pdf_text"}))
                        st.chunks_new += 1
                else:
                    ver = existing
                drow.current_version_id = ver.id
                m += 1
                if m % batch == 0:
                    s.commit()
            s.commit()
    return results



