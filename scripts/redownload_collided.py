#!/usr/bin/env python
""" Download again the documents whose legacy file name collided (several URLs, one file on disk). """

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, urlparse

from govdocs.legacy_import import (
    SIDECAR_NAME, discover_sites, group_documents, load_legacy_site, resolve_file, www_hosts_to_merge,
)

UA = "govdocs/0.1 (+polite re-download of public government documents)"
MAX_BYTES = 200 * 1024 * 1024


def safe_url(u: str) -> str:
    # keep existing %XX, encode spaces and backslashes
    return quote(u, safe=":/?&=%#+@,;$!*'()~[]-_.")


def select_collided(site_dir: Path, pages: list, docs: list) -> list[dict]:
    merge = www_hosts_to_merge(pages, docs)
    groups, _ = group_documents(site_dir, docs, merge)
    by_fp: dict[Path, list[dict]] = defaultdict(list)
    for _c, rep, _ms in groups:
        fp, _ = resolve_file(site_dir, rep)
        if fp:
            by_fp[fp].append(rep)
    return [rep for g in by_fp.values() if len(g) > 1 for rep in g]


class Robots:
    def __init__(self) -> None:
        self._by_host: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def allowed(self, url: str) -> bool:
        pr = urlparse(url)
        host = f"{pr.scheme}://{pr.netloc}"
        if host not in self._by_host:
            rp = urllib.robotparser.RobotFileParser()
            try:
                req = urllib.request.Request(host + "/robots.txt", headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=30) as r:
                    rp.parse(r.read().decode("utf-8", "replace").splitlines())
                self._by_host[host] = rp
            except Exception:
                self._by_host[host] = None  # no readable robots.txt -> allowed
        rp = self._by_host[host]
        return True if rp is None else rp.can_fetch(UA, safe_url(url))


def sniff_ext(head: bytes, ctype: str, kind: str) -> tuple[str | None, str | None]:
    """Return (ext, error). Rejects HTML/text pages."""
    if head.startswith(b"%PDF"):
        return "pdf", None
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg", None
    if head.startswith(b"\x89PNG"):
        return "png", None
    if head.startswith(b"PK\x03\x04"):
        return (kind if kind in ("docx", "xlsx", "zip", "pptx") else "zip"), None
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return (kind if kind in ("doc", "xls", "ppt") else "doc"), None
    if ctype == "text/html" or head.lstrip()[:1] == b"<":
        return None, "server returned an HTML page, not a document"
    if not head:
        return None, "empty response"
    return (kind if kind and kind != "file" else "bin"), None


def download(url: str, folder: Path, kind: str, tries: int = 2) -> tuple[str | None, str]:
    name = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    tmp = folder / f".{name}.part"
    last = ""
    for attempt in range(tries):
        try:
            req = urllib.request.Request(safe_url(url), headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=90) as r, tmp.open("wb") as fh:
                ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                size = 0
                head = b""
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    if not head:
                        head = chunk[:16]
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ValueError("file larger than 200 MB")
                    fh.write(chunk)
            ext, err = sniff_ext(head, ctype, kind)
            if err:
                tmp.unlink(missing_ok=True)
                return None, err
            dest = folder / f"{name}.{ext}"
            tmp.replace(dest)
            return dest.name, ""
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (401, 403, 404, 410):
                break
        except Exception as e:  # network, timeout, size
            last = str(e)[:120]
        time.sleep(2 + attempt * 3)
    tmp.unlink(missing_ok=True)
    return None, last


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output-dir", required=True, type=Path)
    ap.add_argument("--site", required=True, help="legacy key, e.g. ulb_haryana")
    ap.add_argument("--delay", type=float, default=1.0, help="seconds between requests (default 1.0)")
    ap.add_argument("--limit", type=int, default=None, help="only the first N (for a trial)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    sites = discover_sites(a.output_dir, a.site)
    if not sites:
        print("site not found")
        return 2
    key, d = sites[0]
    pages, docs = load_legacy_site(d, apply_sidecar=False)   # the original collisions, before any re-download
    side = d / SIDECAR_NAME
    mapping: dict[str, str] = json.loads(side.read_text(encoding="utf-8")) if side.is_file() else {}
    todo = [x for x in select_collided(d, pages, docs) if x["url"] not in mapping]
    if a.limit:
        todo = todo[: a.limit]
    print(f"{key}: {len(todo)} documents share a file with another URL and need downloading again")
    for doc in todo[:5]:
        print("   e.g.", doc["url"][:120])
    if a.dry_run or not todo:
        print(f"estimated time at {a.delay}s delay: about {len(todo) * (a.delay + 0.7) / 60:.0f} minutes")
        return 0

    folder = d / "documents"
    folder.mkdir(exist_ok=True)
    failed: list[tuple[str, str]] = []
    robots = Robots()
    ok = 0
    try:
        for i, doc in enumerate(todo, 1):
            url = doc["url"]
            if not robots.allowed(url):
                failed.append((url, "blocked by robots.txt (skipped, not downloaded)"))
                continue
            name, err = download(url, folder, doc.get("kind") or "")
            if name:
                mapping[url] = f"documents/{name}"
                ok += 1
            else:
                failed.append((url, err))
            if i % 25 == 0:
                side.write_text(json.dumps(mapping, ensure_ascii=False), encoding="utf-8")
                print(f"  {i}/{len(todo)} done, {ok} saved, {len(failed)} failed", flush=True)
            time.sleep(a.delay)
    except KeyboardInterrupt:
        print("\nstopped by you - progress is saved; run the same command again to continue")
    finally:
        side.write_text(json.dumps(mapping, ensure_ascii=False), encoding="utf-8")
        if failed:
            with (d / "redownload_failed.csv").open("w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["url", "reason"])
                w.writerows(failed)
    print(f"\nsaved {ok}, failed {len(failed)}" + ("  (see redownload_failed.csv)" if failed else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
