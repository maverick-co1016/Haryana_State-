"""Crawler for Haryana MSME Department - https://msme.haryana.gov.in/"""

from crawler_core import SiteConfig, main

CONFIG = SiteConfig(
    key="msme_haryana",
    title="MSME Department, Haryana",
    base_url="https://msme.haryana.gov.in/",
    allowed_hosts=["msme.haryana.gov.in"],
    seeds=["/sitemap.xml", "/schemes", "/notifications", "/policies", "/downloads", "/contact-us"],
    deny_patterns=[r"/logout", r"/login", r"[?&]lang="],
    file_patterns=[r"/(download|uploads?|documents?|wp-content/uploads)/"],
    browser="auto",
    delay=1.0,
    notes="Pages that load their content with JavaScript are read through a headless browser.",
)

if __name__ == "__main__":
    main(CONFIG)
