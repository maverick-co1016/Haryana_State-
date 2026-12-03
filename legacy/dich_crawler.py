"""Crawler for Department of Industries & Commerce Haryana - https://haryanaindustries.gov.in/"""

from crawler_core import SiteConfig, main

CONFIG = SiteConfig(
    key="haryana_industries",
    title="Department of Industries & Commerce, Haryana",
    base_url="https://haryanaindustries.gov.in/",
    allowed_hosts=["haryanaindustries.gov.in", "www.haryanaindustries.gov.in"],
    seeds=["/notifications", "/office-orders", "/employees", "/policies", "/schemes", "/tenders",
           "/contact-us", "/acts-rules"],
    deny_patterns=[r"/login", r"/logout", r"/admin"],
    file_patterns=[r"/themes/backend/uploads/", r"/uploads?/[^?]+\.\w{3,4}$"],
    browser="auto",
    delay=1.0,
    notes="Documents are stored under /themes/backend/uploads/ and are listed in the Documents sheet.",
)

if __name__ == "__main__":
    main(CONFIG)
