#!/usr/bin/env python
"""Import legacy Haryana_Output/<site>/ crawl results into PostgreSQL (govdocs schema).

  uv run python scripts/import_legacy.py --output-dir ~/Documents/Python_Script/Haryana/Haryana_Output --dry-run
  uv run python scripts/import_legacy.py --output-dir ... --site hsvp
  uv run python scripts/import_legacy.py --output-dir ...            # all five sites
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from govdocs.legacy_import import run_import


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output-dir", required=True, type=Path, help="folder that contains the per-site folders")
    ap.add_argument("--site", default="all", help="legacy key (hsvp, msme_haryana, ...) or 'all'")
    ap.add_argument("--dry-run", action="store_true", help="read and check only; touch no database")
    ap.add_argument("--limit", type=int, default=None, help="only first N pages/documents per site (for a trial)")
    ap.add_argument("--tz", default="Asia/Kolkata", help="timezone the legacy fetched_at values were written in")
    ap.add_argument("--no-store-files", action="store_true", help="skip copying files into storage (DB rows only)")
    ap.add_argument("--shared-files", choices=["first", "all"], default="first",
                    help="when several documents point at one file on disk: 'first' links the file only to the "
                         "first document (default, safest); 'all' links it to every one")
    a = ap.parse_args()

    if not a.output_dir.is_dir():
        print(f"not a folder: {a.output_dir}", file=sys.stderr)
        return 2
    res = run_import(a.output_dir, a.site, dry_run=a.dry_run, limit=a.limit, tz=a.tz,
                     store_files=not a.no_store_files, shared_files=a.shared_files)
    if not res:
        print("no legacy site folders found (expected <output-dir>/<key>/pages_json)")
        return 1
    print(f"\n{'site':20} {'pages':>7} {'docs':>7} {'files':>7} {'missing':>8} {'badfile':>8} {'relinked':>9} {'shared':>7} {'dupdocs':>8} {'duppgs':>7} {'newver':>7} {'chunks':>7}")
    for k, s in res.items():
        print(f"{k:20} {s.pages_seen:7} {s.docs_seen:7} {s.docs_with_file:7} {s.docs_file_missing:8} "
              f"{s.docs_bad_magic:8} {s.docs_relinked:9} {s.docs_shared_file:7} {s.docs_merged:8} {s.pages_merged:7} {s.versions_new:7} {s.chunks_new:7}")
        for e in s.errors[:5]:
            print("   !", e)
    print("\nDRY RUN - nothing written." if a.dry_run else "\nDone. Verify with the SQL in the guide.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

