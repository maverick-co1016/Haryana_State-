"""Crawler for Town & Country Planning Department Haryana - https://tcpharyana.gov.in/"""

from crawler_core import SiteConfig, main

CONFIG = SiteConfig(
    key="tcp_haryana",
    title="Town & Country Planning Department, Haryana",
    base_url="https://tcpharyana.gov.in/",
    allowed_hosts=["tcpharyana.gov.in", "www.tcpharyana.gov.in"],
    seeds=["/sitemap.xml", "/notifications", "/acts-and-rules", "/policies", "/downloads", "/contact-us"],
    deny_patterns=[r"/logout", r"/login", r"[?&]lang=", r"/print/"],
    file_patterns=[r"/(download|DownloadFile|uploads?|documents?)/"],
    browser="auto",
    delay=1.0,
    notes="Pages that load their content with JavaScript are read through a headless browser.",
)

if __name__ == "__main__":
    main(CONFIG)
