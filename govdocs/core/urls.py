"""URL canonicalization for crawl deduplication and storage keys."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urljoin, urlparse, urlunparse

# Query params that are session/tracking noise and must be dropped.
_STRIP_EXACT = frozenset(
    {
        "jsessionid",
        "sid",
        "phpsessid",
        "sessionid",
        "session_id",
        "__viewstate",
        "__viewstategenerator",
        "__eventvalidation",
        "__eventtarget",
        "__eventargument",
        "__requestverificationtoken",
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
    }
)

_STRIP_PREFIXES = ("utm_",)
_PATH_SESSION = re.compile(r";jsessionid=[^;/]*", re.IGNORECASE)


def canonicalize_url(
    url: str,
    *,
    base: str | None = None,
    keep_scheme_host_from: str | None = None,
) -> str:
    """Normalize ``url`` for comparison and storage.

    - Resolve relative URLs against ``base`` when given.
    - Lowercase scheme and host.
    - Drop fragments.
    - Sort query parameters and strip tracking/session/ASP.NET params.
    - Collapse duplicate slashes in the path (preserve leading ``/``).
    - Strip ``;jsessionid=...`` path segments.
    - When ``keep_scheme_host_from`` is set, use that URL's scheme (and optionally
      host if the candidate is relative-host-less) so we keep the scheme the
      site actually serves.
    """
    raw = (url or "").strip()
    if not raw:
        raise ValueError("url must be non-empty")

    if base:
        raw = urljoin(base, raw)

    parsed = urlparse(raw)

    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()

    if keep_scheme_host_from:
        ref = urlparse(keep_scheme_host_from)
        if ref.scheme:
            scheme = ref.scheme.lower()
        if not netloc and ref.netloc:
            netloc = ref.netloc.lower()

    path = parsed.path or "/"
    path = _PATH_SESSION.sub("", path)
    path = re.sub(r"/{2,}", "/", path)
    if not path.startswith("/"):
        path = "/" + path

    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not _should_strip_param(k)
    ]
    query_pairs.sort(key=lambda kv: (kv[0].lower(), kv[1]))
    query = "&".join(f"{k}={v}" for k, v in query_pairs)

    return urlunparse((scheme, netloc, path, "", query, ""))


def _should_strip_param(name: str) -> bool:
    lower = name.lower()
    if lower in _STRIP_EXACT:
        return True
    return any(lower.startswith(prefix) for prefix in _STRIP_PREFIXES)
