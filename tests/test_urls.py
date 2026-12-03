"""Unit tests for URL canonicalization."""

from __future__ import annotations

import pytest
from govdocs.core.urls import canonicalize_url


def test_lowercase_scheme_and_host() -> None:
    assert (
        canonicalize_url("HTTPS://Example.GOV.IN/Path")
        == "https://example.gov.in/Path"
    )


def test_drop_fragment() -> None:
    assert canonicalize_url("https://ex.gov/a#section") == "https://ex.gov/a"


def test_sort_query_params() -> None:
    assert (
        canonicalize_url("https://ex.gov/x?b=2&a=1")
        == "https://ex.gov/x?a=1&b=2"
    )


def test_strip_utm_and_session_params() -> None:
    url = (
        "https://ex.gov/doc?utm_source=x&utm_medium=y&id=9&jsessionid=ABC"
        "&sid=1&__VIEWSTATE=xxx&keep=1"
    )
    assert canonicalize_url(url) == "https://ex.gov/doc?id=9&keep=1"


def test_strip_jsessionid_path_param() -> None:
    assert (
        canonicalize_url("https://ex.gov/a;jsessionid=DEADBEEF?x=1")
        == "https://ex.gov/a?x=1"
    )


def test_resolve_relative_against_base() -> None:
    assert (
        canonicalize_url(
            "../files/a.pdf",
            base="https://ex.gov/dept/page/",
        )
        == "https://ex.gov/dept/files/a.pdf"
    )


def test_collapse_duplicate_slashes() -> None:
    assert canonicalize_url("https://ex.gov//a///b") == "https://ex.gov/a/b"


def test_keep_scheme_from_site() -> None:
    # Candidate came in as http; site actually serves https.
    assert (
        canonicalize_url(
            "http://ex.gov/a",
            keep_scheme_host_from="https://ex.gov/",
        )
        == "https://ex.gov/a"
    )


def test_aspnet_viewstate_stripped_case_insensitive() -> None:
    url = "https://ulb.example/Home/Docs?__viewstate=QQ&page=2"
    assert canonicalize_url(url) == "https://ulb.example/Home/Docs?page=2"


def test_empty_url_raises() -> None:
    with pytest.raises(ValueError):
        canonicalize_url("  ")


def test_idempotent() -> None:
    once = canonicalize_url("HTTPS://Ex.Gov/a?b=1&utm_source=z&a=2#frag")
    twice = canonicalize_url(once)
    assert once == twice == "https://ex.gov/a?a=2&b=1"
