"""Crawler for Haryana Shahari Vikas Pradhikaran (HSVP) - https://hsvphry.org.in/"""

from crawler_core import SiteConfig, main

CONFIG = SiteConfig(
    key="hsvp",
    title="Haryana Shahari Vikas Pradhikaran (HSVP)",
    base_url="https://hsvphry.org.in/",
    allowed_hosts=["hsvphry.org.in", "www.hsvphry.org.in"],
    seeds=[
        "/Home/Notices", "/Home/Tenders", "/Home/Documents", "/Home/Auctions", "/Home/Schemes",
        "/Home/Circulars", "/Home/Policies", "/Home/ContactUs", "/Home/Rti", "/Home/Faq",
        "/Information/Wings/Administration", "/Information/Wings/Engineering",
        "/Information/Wings/Estate", "/Information/Wings/Finance", "/Information/Wings/Legal",
    ],
    deny_patterns=[r"/Account/", r"/Login", r"/Logout", r"[?&]culture="],
    file_patterns=[r"/(Home/)?(Download|ViewFile|GetFile|ViewUploadFile)", r"/(Uploads?|UploadedFiles?|Documents)/[^?]+\.\w{3,4}$"],
    browser="auto",
    delay=1.0,
    notes="Several seed pages are guesses from the site menu; pages that do not exist are listed in failed_pages.csv.",
)

if __name__ == "__main__":
    main(CONFIG)
