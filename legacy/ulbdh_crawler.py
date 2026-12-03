"""Crawler for Urban Local Bodies Department Haryana - https://ulbharyana.gov.in/"""

from crawler_core import SiteConfig, main

CONFIG = SiteConfig(
    key="ulb_haryana",
    title="Urban Local Bodies Department, Haryana",
    base_url="https://ulbharyana.gov.in/",
    allowed_hosts=["ulbharyana.gov.in", "www.ulbharyana.gov.in"],
    seeds=[
        "/Home/Notifications", "/Home/Tenders", "/Home/Circulars", "/Home/Acts", "/Home/Policies",
        "/Home/Schemes", "/Home/Orders", "/Home/Rti", "/Home/ContactUs", "/Home/StateMunicipalities",
        "/Home/Officers", "/Home/Gallery",
    ],
    deny_patterns=[r"/Account/", r"/Login", r"/Logout"],
    file_patterns=[r"ViewUploadFile", r"/(Download|GetFile|ViewFile)", r"/Uploads?/[^?]+\.\w{3,4}$"],
    browser="auto",
    delay=1.0,
    notes="Many documents are served through ViewUploadFile links and are listed in the Documents sheet.",
)

if __name__ == "__main__":
    main(CONFIG)
