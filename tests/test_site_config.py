"""Tests for SiteConfig YAML loading and env allowlist filtering."""

from __future__ import annotations

from pathlib import Path

import pytest
from govdocs.core.config import Settings, load_site_config, load_site_configs

FIXTURES = Path(__file__).parent / "fixtures" / "sites"


def test_load_single_site_config() -> None:
    site = load_site_config(FIXTURES / "example.yaml")
    assert site.slug == "example"
    assert site.render_js is False
    assert "example.gov.in" in site.allowed_domains
    assert site.enabled is True


def test_load_site_configs_skips_disabled() -> None:
    settings = Settings(govdocs_sites="", sites_dir=FIXTURES)
    sites = load_site_configs(settings, sites_dir=FIXTURES)
    slugs = {s.slug for s in sites}
    assert "example" in slugs
    assert "disabled-site" not in slugs


def test_load_site_configs_include_disabled() -> None:
    sites = load_site_configs(
        Settings(govdocs_sites=""),
        sites_dir=FIXTURES,
        include_disabled=True,
    )
    slugs = {s.slug for s in sites}
    assert "disabled-site" in slugs


def test_govdocs_sites_allowlist() -> None:
    settings = Settings(govdocs_sites="example")
    sites = load_site_configs(settings, sites_dir=FIXTURES, include_disabled=True)
    assert [s.slug for s in sites] == ["example"]


def test_govdocs_sites_allowlist_excludes_others() -> None:
    settings = Settings(govdocs_sites="nope")
    sites = load_site_configs(settings, sites_dir=FIXTURES)
    assert sites == []


def test_invalid_yaml_mapping_raises(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("- just\n- a\n- list\n", encoding="utf-8")
    with pytest.raises(ValueError, match="mapping"):
        load_site_config(bad)


def test_storage_backend_setting() -> None:
    local = Settings(storage_backend="local", local_storage_root=Path("/tmp/g"))
    assert local.storage_backend == "local"
    s3 = Settings(storage_backend="s3", s3_bucket="my-bucket")
    assert s3.storage_backend == "s3"
    assert s3.s3_bucket == "my-bucket"


def test_get_storage_local(tmp_path: Path) -> None:
    from govdocs.core.config import get_storage

    settings = Settings(storage_backend="local", local_storage_root=tmp_path)
    store = get_storage(settings)
    store.put("raw/aa/test.bin", b"x")
    assert store.get("raw/aa/test.bin") == b"x"
