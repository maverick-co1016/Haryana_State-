#!/usr/bin/env python
""" Show which documents point at the same file on disk (legacy name collisions).

  uv run python scripts/diag_shared_files.py --output-dir ../Haryana_Output --site hsvp
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path

from govdocs.legacy_import import (
    canon_url, discover_sites, group_documents, load_legacy_site, resolve_file, www_hosts_to_merge,
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", required=True, type=Path)
    ap.add_argument("--site", default="all")
    ap.add_argument("--top", type=int, default=8)
    a = ap.parse_args()
    for key, d in discover_sites(a.output_dir, a.site):
        pages, docs = load_legacy_site(d)
        merge = www_hosts_to_merge(pages, docs)
        docs = [rep for _c, rep, _m in group_documents(d, docs, merge)[0]]  # after merging www duplicates
        groups: dict[Path, list[dict]] = defaultdict(list)
        for doc in docs:
            fp, _ = resolve_file(d, doc)
            if fp:
                groups[fp].append(doc)
        shared = {fp: g for fp, g in groups.items() if len(g) > 1}
        print(f"\n=== {key}: {len(docs)} docs, {len(groups)} distinct files, "
              f"{len(shared)} files used by 2+ documents "
              f"({sum(len(g) - 1 for g in shared.values())} documents would lose their file)")
        for fp, g in sorted(shared.items(), key=lambda kv: -len(kv[1]))[: a.top]:
            print(f"\n  {fp.name}  <- {len(g)} documents")
            for doc in g[:3]:
                print(f"      title={doc.get('title','')[:50]!r}  url={doc['url'][:110]}")
if __name__ == "__main__":
    main()

