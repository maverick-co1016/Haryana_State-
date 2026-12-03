"""Application settings and per-site YAML config loading."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import yaml
from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    from govdocs.core.storage import Storage


class SiteConfig(BaseModel):
    """Validated per-site crawl configuration loaded from YAML."""

    slug: str
    name: str
    seeds: list[str]
    allowed_domains: list[str]
    render_js: bool = False
    doc_link_patterns: list[str] = Field(
        default_factory=lambda: [
            r"\.(pdf|docx?|xlsx?|zip|jpe?g|png)(\?|$)",
            "download",
            "viewfile",
            "getfile",
        ]
    )
    deny_patterns: list[str] = Field(
        default_factory=lambda: ["print=", "javascript:", "mailto:"]
    )
    content_selector: str | None = None
    rate_per_sec: float = 1.0
    max_depth: int = 6
    seed_depth: int = 2
    seed_interval: str = "1d"
    deep_interval: str = "7d"
    enabled: bool = True
    verify_ssl: bool = True
    tolerate_broken_tls: bool = False

    @field_validator("slug")
    @classmethod
    def slug_nonempty(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("slug must be non-empty")
        return cleaned

    @field_validator("seeds", "allowed_domains")
    @classmethod
    def nonempty_list(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("must contain at least one entry")
        return value


class Settings(BaseSettings):
    """Env-driven application settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    app_name: str = "govdocs"
    env: str = "development"
    log_level: str = "INFO"

    contact_email: str = "ops@example.com"
    user_agent: str = ""

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/govdocs"
    direct_database_url: str = "postgresql://postgres:postgres@localhost:5432/govdocs"

    embedding_dim: int = 1024

    storage_backend: Literal["local", "s3"] = "local"
    local_storage_root: Path = Path("./storage")

    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    s3_bucket: str = "govdocs"
    s3_region: str = "ap-south-1"
    s3_endpoint_url: str = ""

    sites_dir: Path = Path("./sites")
    govdocs_sites: str = ""
    tmp_dir: Path = Path("./tmp")

    crawl_launcher: Literal["systemctl", "subprocess"] = "subprocess"
    alert_webhook_url: str = ""
    redis_url: str = "redis://localhost:6379/0"
    api_key: str = "change-me"
    embedder: Literal["local", "openai"] = "local"
    openai_api_key: str = ""

    def site_allowlist(self) -> set[str] | None:
        """Return lowercase slug allowlist, or None when all enabled sites apply."""
        raw = self.govdocs_sites.strip()
        if not raw:
            return None
        return {part.strip().lower() for part in raw.split(",") if part.strip()}

    def resolved_user_agent(self) -> str:
        if self.user_agent.strip():
            return self.user_agent.strip()
        return (
            f"govdocs/0.1 (+https://github.com/local/govdocs; {self.contact_email})"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


def load_site_config(path: Path) -> SiteConfig:
    """Load and validate a single site YAML file."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"site config must be a mapping: {path}")
    return SiteConfig.model_validate(data)


def load_site_configs(
    settings: Settings | None = None,
    *,
    sites_dir: Path | None = None,
    include_disabled: bool = False,
) -> list[SiteConfig]:
    """Load site YAMLs, filter by ``enabled`` and optional ``GOVDOCS_SITES`` allowlist."""
    cfg = settings or get_settings()
    directory = sites_dir if sites_dir is not None else Path(cfg.sites_dir)
    if not directory.exists():
        return []

    allowlist = cfg.site_allowlist()
    configs: list[SiteConfig] = []
    for path in sorted(directory.glob("*.yaml")):
        site = load_site_config(path)
        if not include_disabled and not site.enabled:
            continue
        if allowlist is not None and site.slug not in allowlist:
            continue
        configs.append(site)
    return configs


def get_storage(settings: Settings | None = None) -> Storage:
    """Return the configured Storage implementation (lazy import to avoid cycles)."""
    from govdocs.core.storage import LocalStorage, S3Storage

    cfg = settings or get_settings()
    if cfg.storage_backend == "local":
        return LocalStorage(root=Path(cfg.local_storage_root))
    return S3Storage(
        bucket=cfg.s3_bucket,
        region=cfg.s3_region,
        endpoint_url=cfg.s3_endpoint_url or None,
        access_key_id=cfg.aws_access_key_id or None,
        secret_access_key=cfg.aws_secret_access_key or None,
    )
