""" Pure-helper tests for govdocs.legacy_import (no database needed). """

import json
from pathlib import Path

from govdocs.legacy_import import (
    chunk_text, clean_json, clean_text, derive_site_config, discover_sites,
    guess_ext, canon_url, group_documents, www_hosts_to_merge, legacy_filename, resolve_file, load_legacy_site, magic_ok, parse_fetched_at, safe_canonical, slug_for, run_import,
)


def make_tree(root: Path) -> Path:
    site = root / "hsvp"
    (site / "pages_json").mkdir(parents=True)
    (site / "documents").mkdir()
    (site / "pages_json" / "a.json").write_text(json.dumps({
        "url": "https://hsvphry.org.in/Home/Notices", "status": 200, "depth": 0, "found_from": "",
        "fetched_at": "2026-12-01 10:30:00", "text": "hello\x00 world", "via_browser": False}))
    (site / "pages_json" / "b.json").write_text(json.dumps({
        "url": "https://hsvphry.org.in/Home/Tenders", "status": 404, "depth": 1, "found_from": "https://hsvphry.org.in/Home/Notices"}))
    (site / "documents" / "good.pdf").write_bytes(b"%PDF-1.4 fake")
    (site / "documents" / "bad.pdf").write_bytes(b"<html>error</html>")
    (site / "documents_found.json").write_text(json.dumps([
        {"title": "Good", "url": "https://hsvphry.org.in/Uploads/good.pdf", "kind": "pdf",
         "found_on": "https://hsvphry.org.in/Home/Notices", "file": "documents/good.pdf", "pdf_text": "x"},
        {"title": "Bad", "url": "https://hsvphry.org.in/Uploads/bad.pdf", "kind": "pdf", "file": "documents/bad.pdf"},
        {"title": "Gone", "url": "https://hsvphry.org.in/Uploads/gone.pdf", "kind": "pdf", "file": "documents/gone.pdf"},
    ]))
    return root


def test_clean_and_json():
    assert clean_text("a\x00b") == "ab"
    assert clean_json({"k\x00": ["a\x00", 1]}) == {"k": ["a", 1]}


def test_fetched_at_timezone():
    d = parse_fetched_at("2026-12-01 10:30:00")
    assert d.utcoffset().total_seconds() == 19800
    assert parse_fetched_at("garbage") is None and parse_fetched_at(None) is None


def test_chunking():
    assert chunk_text("") == []
    text = "\n".join(["line " * 40] * 30)
    chunks = chunk_text(text, 1500)
    assert len(chunks) > 1 and all(len(c) <= 1500 for c in chunks)
    assert chunk_text("x" * 4000, 1500) and max(len(c) for c in chunk_text("x" * 4000, 1500)) <= 1500
    assert "".join(chunk_text("x" * 4000, 1500)) == "x" * 4000


def test_magic():
    assert magic_ok("pdf", b"%PDF-1.7") and not magic_ok("pdf", b"<html>")
    assert magic_ok("weird", b"anything")
    assert not magic_ok("jpg", b"%PDF")


def test_ext_and_slug():
    assert guess_ext({"kind": "pdf"}, None) == "pdf"
    assert guess_ext({"kind": "file"}, None) == "bin"
    assert guess_ext({}, Path("x/Report.PDF")) == "pdf"
    assert slug_for("msme_haryana") == "msme-haryana"
    assert slug_for("New Site_1") == "new-site-1"


def test_canonical_same_for_both_spellings():
    assert safe_canonical("HTTPS://HSVPHRY.ORG.IN//Home//Notices#x") == safe_canonical("https://hsvphry.org.in/Home/Notices")
    assert safe_canonical("") is None


def test_tree_load_and_config(tmp_path):
    root = make_tree(tmp_path)
    assert [k for k, _ in discover_sites(root)] == ["hsvp"]
    pages, docs = load_legacy_site(root / "hsvp")
    assert len(pages) == 2 and len(docs) == 3
    cfg = derive_site_config("hsvp", "hsvp", pages, docs)
    assert cfg["allowed_domains"] == ["hsvphry.org.in"]
    assert cfg["seeds"] == ["https://hsvphry.org.in/Home/Notices"]
    assert cfg["enabled"] is False


def test_dry_run_counts(tmp_path):
    root = make_tree(tmp_path)
    st = run_import(root, "all", dry_run=True)["hsvp"]
    assert (st.pages_seen, st.docs_seen, st.docs_with_file, st.docs_file_missing, st.docs_bad_magic) == (2, 3, 2, 1, 1)


def test_legacy_filename_matches_crawler_rules():
    assert legacy_filename({"url": "https://x.gov.in/Uploads/My%20File.pdf", "kind": "pdf"}) == "My_File.pdf"
    assert legacy_filename({"url": "https://x.gov.in/Download?id=12&t=a", "kind": "file"}) == "Download_id12ta"
    assert legacy_filename({"url": "https://x.gov.in/a/report", "kind": "pdf"}) == "report.pdf"


def test_resolve_file_relinks_missing_file_key(tmp_path):
    site = tmp_path / "msme_haryana"
    (site / "documents").mkdir(parents=True)
    (site / "documents" / "Scheme.pdf").write_bytes(b"%PDF-1")
    (site / "documents" / "noext.pdf").write_bytes(b"%PDF-1")   # suffix-less file renamed by crawler
    doc1 = {"url": "https://x.gov.in/u/Scheme.pdf", "kind": "pdf"}
    doc2 = {"url": "https://x.gov.in/u/noext", "kind": "file"}
    doc3 = {"url": "https://x.gov.in/u/none.pdf", "kind": "pdf"}
    p1, r1 = resolve_file(site, doc1)
    p2, r2 = resolve_file(site, doc2)
    assert p1 and r1 and p1.name == "Scheme.pdf"
    assert p2 and r2 and p2.name == "noext.pdf"
    assert resolve_file(site, doc3) == (None, False)
    assert resolve_file(site, {**doc1, "file": "documents/Scheme.pdf"}) == (site / "documents" / "Scheme.pdf", False)


def test_shared_file_policy(tmp_path):
    site = tmp_path / "hsvp"
    (site / "pages_json").mkdir(parents=True)
    (site / "documents").mkdir()
    (site / "documents" / "Download_id1.pdf").write_bytes(b"%PDF-1")
    docs = [{"url": f"https://x.gov.in/Download?id=1&n={i}", "kind": "pdf", "file": "documents/Download_id1.pdf"} for i in range(3)]
    (site / "documents_found.json").write_text(json.dumps(docs))
    first = run_import(tmp_path, "hsvp", dry_run=True)["hsvp"]
    assert (first.docs_with_file, first.docs_shared_file) == (1, 2)
    allp = run_import(tmp_path, "hsvp", dry_run=True, shared_files="all")["hsvp"]
    assert (allp.docs_with_file, allp.docs_shared_file) == (3, 2)


def test_www_duplicates_are_merged_not_stripped(tmp_path):
    site = tmp_path / "hsvp"
    (site / "pages_json").mkdir(parents=True)
    (site / "documents").mkdir()
    (site / "documents" / "A.pdf").write_bytes(b"%PDF-1")
    docs = [
        {"url": "https://hsvphry.org.in/documents/A.pdf", "kind": "pdf", "file": "documents/A.pdf"},
        {"url": "https://www.hsvphry.org.in/documents/A.pdf", "kind": "pdf", "file": "documents/A.pdf"},
    ]
    (site / "documents_found.json").write_text(json.dumps(docs))
    (site / "pages_json" / "p.json").write_text(json.dumps({"url": "https://hsvphry.org.in/", "status": 200}))
    st = run_import(tmp_path, "hsvp", dry_run=True)["hsvp"]
    assert (st.docs_seen, st.docs_merged, st.docs_with_file, st.docs_shared_file) == (2, 1, 1, 0)
    merge = www_hosts_to_merge([], docs)
    assert merge == {"www.hsvphry.org.in"}
    assert canon_url("https://www.hsvphry.org.in/x", merge) == "https://hsvphry.org.in/x"
    # a www host with no bare twin in the data is left alone
    assert www_hosts_to_merge([], [docs[1]]) == set()


def test_sidecar_overrides_collided_file(tmp_path):
    site = tmp_path / "ulb_haryana"
    (site / "pages_json").mkdir(parents=True)
    (site / "documents").mkdir()
    (site / "documents" / "shared.pdf").write_bytes(b"%PDF-1")
    (site / "documents" / "u1.pdf").write_bytes(b"%PDF-2")
    (site / "documents" / "u2.pdf").write_bytes(b"%PDF-3")
    docs = [{"url": f"https://u.gov.in/View?fileName=\\C//{i}", "kind": "pdf", "file": "documents/shared.pdf"} for i in (1, 2)]
    (site / "documents_found.json").write_text(json.dumps(docs))
    before = run_import(tmp_path, "ulb_haryana", dry_run=True)["ulb_haryana"]
    assert (before.docs_with_file, before.docs_shared_file) == (1, 1)
    (site / "redownloaded_files.json").write_text(json.dumps({docs[0]["url"]: "documents/u1.pdf", docs[1]["url"]: "documents/u2.pdf"}))
    after = run_import(tmp_path, "ulb_haryana", dry_run=True)["ulb_haryana"]
    assert (after.docs_with_file, after.docs_shared_file) == (2, 0)


def test_failed_redownload_never_falls_back_to_someone_elses_file(tmp_path):
    site = tmp_path / "ulb_haryana"
    (site / "pages_json").mkdir(parents=True)
    (site / "documents").mkdir()
    (site / "documents" / "shared.pdf").write_bytes(b"%PDF-1")
    (site / "documents" / "u1.pdf").write_bytes(b"%PDF-2")
    docs = [{"url": f"https://u.gov.in/View?id={i}", "kind": "pdf", "file": "documents/shared.pdf"} for i in (1, 2, 3)]
    (site / "documents_found.json").write_text(json.dumps(docs))
    (site / "redownloaded_files.json").write_text(json.dumps({docs[1]["url"]: "documents/u1.pdf"}))
    st = run_import(tmp_path, "ulb_haryana", dry_run=True)["ulb_haryana"]
    assert (st.docs_with_file, st.docs_shared_file) == (1, 0)      # only the re-downloaded one has a file
    _p, raw = load_legacy_site(site, apply_sidecar=False)
    assert all(d.get("file") == "documents/shared.pdf" and "_no_file" not in d for d in raw)

