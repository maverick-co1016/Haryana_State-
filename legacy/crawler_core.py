"""
crawler_core.py - shared engine for the websites we want to crawl.
"""
import argparse
import csv
import hashlib
import json
import re
import sys
import time
import urllib.robotparser
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlparse, urldefrag, unquote

import requests
from bs4 import BeautifulSoup

try:
    requests.packages.urllib3.disable_warnings()
except Exception:
    pass

VERSION = "1.0.0"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) HaryanaSiteCrawler/1.0 (public-data research)"
FILE_EXT = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".xlsm", ".csv", ".ppt", ".pptx",
            ".zip", ".rar", ".7z", ".odt", ".ods", ".rtf", ".txt", ".kml", ".dwg")
SKIP_EXT = (".jpg", ".jpeg", ".png", ".gif", ".svg", ".ico", ".webp", ".bmp", ".css", ".js",
            ".woff", ".woff2", ".ttf", ".eot", ".mp3", ".mp4", ".avi", ".mov", ".wmv", ".map")
BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+91[\s-]?)?(?:\(?0\d{2,4}\)?[\s-]?\d{6,8}|\b[6-9]\d{9}\b)")


@dataclass
class SiteConfig:
    key: str                      
    title: str                    
    base_url: str
    seeds: list = field(default_factory=list)       
    allowed_hosts: list = field(default_factory=list)
    deny_patterns: list = field(default_factory=list)  
    file_patterns: list = field(default_factory=list)   
    browser: str = "auto"         
    max_pages: int = 3000
    delay: float = 1.0
    verify_ssl: bool = True
    notes: str = ""


# helpers
def clean(text):
    text = BAD_XML.sub("", text or "")
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()


def short(text, n=32000):
    text = BAD_XML.sub("", text or "")
    return text if len(text) <= n else text[:n - 20] + " ...[cut]"


def norm_url(url):
    url, _ = urldefrag(url.strip())
    p = urlparse(url)
    path = re.sub(r"/{2,}", "/", p.path) or "/"
    return p._replace(path=path, netloc=p.netloc.lower()).geturl()


def deobfuscate(text):
    t = re.sub(r"\s*[\[\(]\s*at\s*[\]\)]\s*", "@", text, flags=re.I)
    t = re.sub(r"\s*[\[\(]\s*dot\s*[\]\)]\s*", ".", t, flags=re.I)
    return t


def slug(text, n=60):
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")[:n] or "page"


def log(msg):
    print(msg, flush=True)


# fetching
class Fetcher:
    def __init__(self, cfg, delay, browser_mode, insecure=False):
        self.cfg = cfg
        self.delay = delay
        self.mode = browser_mode
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8"})
        self.verify = not insecure and cfg.verify_ssl
        self._last = 0.0
        self._pw = self._browser = self._ctx = None

    def _wait(self):
        gap = time.time() - self._last
        if gap < self.delay:
            time.sleep(self.delay - gap)
        self._last = time.time()

    def get(self, url, retries=3):
        """Return (status, content_type, text_or_None, final_url, used_browser)."""
        if self.mode == "always":
            html, final = self._browser_get(url)
            return (200 if html else 0), "text/html", html, final, True
        last_err = ""
        for attempt in range(1, retries + 1):
            self._wait()
            try:
                r = self.session.get(url, timeout=40, verify=self.verify, allow_redirects=True)
                ctype = r.headers.get("Content-Type", "").lower()
                if "text/html" in ctype or "xml" in ctype or not ctype:
                    r.encoding = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else r.apparent_encoding
                    html = r.text
                    if self.mode == "auto" and r.status_code == 200 and self._looks_empty(html):
                        bhtml, bfinal = self._browser_get(url)
                        if bhtml:
                            return 200, ctype, bhtml, bfinal, True
                    return r.status_code, ctype, html, r.url, False
                return r.status_code, ctype, None, r.url, False
            except requests.exceptions.SSLError as e:
                last_err = f"SSL: {e}"
                if self.verify:
                    log("   ! certificate problem, retrying without verification (public pages only)")
                    self.verify = False
            except requests.RequestException as e:
                last_err = str(e)
                time.sleep(2 * attempt)
        log(f"   ! failed after {retries} tries: {last_err[:120]}")
        return 0, "", None, url, False

    @staticmethod
    def _looks_empty(html):
        soup = BeautifulSoup(html or "", "lxml")
        for t in soup(["script", "style", "noscript"]):
            t.decompose()
        return len(soup.get_text(" ", strip=True)) < 200 and len(soup.find_all("a")) < 5

    def _browser_get(self, url):
        try:
            if not self._browser:
                from playwright.sync_api import sync_playwright
                self._pw = sync_playwright().start()
                self._browser = self._pw.chromium.launch(headless=True)
                self._ctx = self._browser.new_context(user_agent=USER_AGENT, ignore_https_errors=not self.verify)
            page = self._ctx.new_page()
            try:
                self._wait()
                page.goto(url, wait_until="networkidle", timeout=60000)
                page.wait_for_timeout(1200)
                return page.content(), page.url
            finally:
                page.close()
        except Exception as e:
            log(f"   ! browser fetch failed: {str(e)[:120]}")
            return None, url

    def download(self, url, dest):
        self._wait()
        try:
            with self.session.get(url, timeout=120, verify=self.verify, stream=True) as r:
                if r.status_code != 200:
                    return False, f"HTTP {r.status_code}"
                with open(dest, "wb") as f:
                    for chunk in r.iter_content(65536):
                        f.write(chunk)
            return True, ""
        except Exception as e:
            return False, str(e)[:100]

    def close(self):
        try:
            if self._browser:
                self._browser.close()
            if self._pw:
                self._pw.stop()
        except Exception:
            pass


# reading a page
def file_kind(url, patterns):
    path = unquote(urlparse(url).path).lower()
    for ext in FILE_EXT:
        if path.endswith(ext):
            return ext.strip(".")
    for pat in patterns:
        if re.search(pat, url, re.I):
            return "file"
    return ""


def parse_page(url, html, cfg):
    soup = BeautifulSoup(html, "lxml")
    title = clean(soup.title.get_text()) if soup.title else ""
    meta = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    description = clean(meta.get("content", "")) if meta else ""
    for t in soup(["script", "style", "noscript", "template"]):
        t.decompose()

    tables = []
    for t in soup.find_all("table"):
        rows = []
        for tr in t.find_all("tr"):
            cells = [clean(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
            if any(cells):
                rows.append(cells)
        if rows:
            tables.append(rows)

    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith(("javascript:", "#", "tel:")):
            continue
        if href.lower().startswith("mailto:"):
            continue
        full = norm_url(urljoin(url, href))
        if not full.startswith(("http://", "https://")):
            continue
        text = clean(a.get_text(" ")) or clean(a.get("title", "")) or ""
        links.append({"text": text, "url": full, "kind": file_kind(full, cfg.file_patterns)})
    for tag, attr in (("iframe", "src"), ("embed", "src"), ("object", "data")):
        for el in soup.find_all(tag):
            src = el.get(attr)
            if src:
                full = norm_url(urljoin(url, src))
                k = file_kind(full, cfg.file_patterns)
                if k:
                    links.append({"text": "(embedded file)", "url": full, "kind": k})

    emails = set()
    for a in soup.find_all("a", href=True):
        if a["href"].lower().startswith("mailto:"):
            emails.add(a["href"][7:].split("?")[0].strip().lower())

    body = soup.body or soup
    headings = [(h.name.upper(), clean(h.get_text(" "))) for h in body.find_all(re.compile("^h[1-4]$"))
                if clean(h.get_text(" "))]
    
    text = clean(body.get_text("\n"))
    flat = deobfuscate(text)
    emails.update(e.lower() for e in EMAIL_RE.findall(flat))
    phones = sorted({re.sub(r"\s+", " ", p).strip() for p in PHONE_RE.findall(text) if len(re.sub(r"\D", "", p)) >= 8})
    return {
        "url": url, "title": title, "description": description, "headings": headings,
        "text": text, "tables": tables, "links": links,
        "emails": sorted(emails), "phones": phones,
    }


# crawler
class Crawler:
    def __init__(self, cfg, out_dir, args):
        self.cfg = cfg
        self.args = args
        self.dir = Path(out_dir) / cfg.key
        (self.dir / "pages_json").mkdir(parents=True, exist_ok=True)
        (self.dir / "documents").mkdir(exist_ok=True)
        host = urlparse(cfg.base_url).netloc.lower()
        hosts = {host, host[4:] if host.startswith("www.") else "www." + host}
        hosts.update(h.lower() for h in cfg.allowed_hosts)
        self.hosts = hosts
        self.fetcher = Fetcher(cfg, args.delay, args.browser, args.insecure)
        self.deny = [re.compile(p, re.I) for p in cfg.deny_patterns]
        self.seen, self.queue = set(), deque()
        self.docs = {}      # url -> dict
        self.failed = []
        self.robots = None
        self.progress_file = self.dir / "progress.json"

    # scope
    def in_scope(self, url):
        p = urlparse(url)
        if p.netloc.lower() not in self.hosts:
            return False
        if p.path.lower().endswith(SKIP_EXT):
            return False
        return not any(d.search(url) for d in self.deny)

    def allowed_by_robots(self, url):
        if self.args.no_robots or not self.robots:
            return True
        try:
            return self.robots.can_fetch(USER_AGENT, url)
        except Exception:
            return True

    def load_robots(self):
        if self.args.no_robots:
            return
        try:
            rp = urllib.robotparser.RobotFileParser()
            r = self.fetcher.session.get(urljoin(self.cfg.base_url, "/robots.txt"), timeout=20, verify=self.fetcher.verify)
            if r.status_code == 200 and "<html" not in r.text[:200].lower():
                rp.parse(r.text.splitlines())
                self.robots = rp
                return r.text
        except Exception:
            pass
        return None

    def sitemap_urls(self):
        found = []
        for path in ("/sitemap.xml", "/sitemap_index.xml"):
            try:
                r = self.fetcher.session.get(urljoin(self.cfg.base_url, path), timeout=20, verify=self.fetcher.verify)
                if r.status_code == 200 and "<loc>" in r.text:
                    found += re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text)
            except Exception:
                pass
        return found

    # storing
    def page_path(self, url):
        return self.dir / "pages_json" / f"{slug(urlparse(url).path + '_' + urlparse(url).query, 80)}_{hashlib.md5(url.encode()).hexdigest()[:10]}.json"

    def save_progress(self):
        tmp = self.progress_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"seen": sorted(self.seen), "queue": list(self.queue)}), encoding="utf-8")
        tmp.replace(self.progress_file)

    def load_progress(self):
        if self.progress_file.exists():
            d = json.loads(self.progress_file.read_text(encoding="utf-8"))
            self.seen = set(d.get("seen", []))
            self.queue = deque(d.get("queue", []))
            log(f"Resuming: {len(self.seen)} pages already done, {len(self.queue)} waiting")
            return True
        return False

    def add(self, url, depth, via=""):
        url = norm_url(url)
        if url in self.seen or not self.in_scope(url):
            return
        if file_kind(url, self.cfg.file_patterns):
            return
        self.seen.add(url)
        self.queue.append((url, depth, via))

    # main loop
    def crawl(self):
        resumed = self.load_progress()
        self.load_docs()
        robots_text = self.load_robots()
        if robots_text:
            (self.dir / "robots.txt").write_text(robots_text, encoding="utf-8")
        if not resumed:
            self.add(self.cfg.base_url, 0, "start")
            for s in self.cfg.seeds:
                self.add(urljoin(self.cfg.base_url, s), 0, "seed")
            if not self.args.no_sitemap:
                sm = self.sitemap_urls()
                if sm:
                    log(f"Sitemap gave {len(sm)} addresses")
                for u in sm:
                    self.add(u, 1, "sitemap")
        done = len(list((self.dir / "pages_json").glob("*.json")))
        started = time.time()
        n_this_run = 0
        try:
            while self.queue and done < self.args.max_pages:
                url, depth, via = self.queue.popleft()
                if not self.allowed_by_robots(url):
                    log(f"  skip (robots.txt): {url}")
                    continue
                status, ctype, html, final, used_browser = self.fetcher.get(url)
                n_this_run += 1
                if html is None or status >= 400 or status == 0:
                    if html is None and status == 200:      # not html: probably a file served from a page-like url
                        kind = file_kind(final, self.cfg.file_patterns) or ctype.split("/")[-1].split(";")[0] or "file"
                        self.docs.setdefault(final, {"title": "", "url": final, "kind": kind, "found_on": via, "size": ""})
                    else:
                        self.failed.append({"url": url, "status": status})
                    log(f"[{done:>4}] {status or 'ERR'}  {url}")
                    continue
                rec = parse_page(final, html, self.cfg)
                rec.update({"status": status, "depth": depth, "found_from": via,
                            "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"), "via_browser": used_browser})
                self.page_path(url).write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
                done += 1
                new_links = 0
                for ln in rec["links"]:
                    if ln["kind"]:
                        d = self.docs.setdefault(ln["url"], {"title": ln["text"], "url": ln["url"], "kind": ln["kind"],
                                                             "found_on": url, "size": ""})
                        if not d["title"] and ln["text"]:
                            d["title"] = ln["text"]
                    elif depth < self.args.depth:
                        before = len(self.queue)
                        self.add(ln["url"], depth + 1, url)
                        new_links += len(self.queue) - before
                rate = n_this_run / max(time.time() - started, 1)
                eta = int((len(self.queue)) / rate / 60) if rate else 0
                log(f"[{done:>4}] {status}  {rec['title'][:50] or '(no title)':<50} | links {len(rec['links']):>3} "
                    f"| new {new_links:>3} | docs {len(self.docs):>4} | queue {len(self.queue):>4} | ~{eta} min left")
                if done % 20 == 0:
                    self.save_progress()
                    self.save_docs()
        except KeyboardInterrupt:
            log("\nStopped by you. Progress is saved - run the same command again to continue.")
        finally:
            self.save_progress()
            self.save_docs()
        return done

    def save_docs(self):
        (self.dir / "documents_found.json").write_text(json.dumps(list(self.docs.values()), ensure_ascii=False), encoding="utf-8")

    def load_docs(self):
        f = self.dir / "documents_found.json"
        if f.exists():
            for d in json.loads(f.read_text(encoding="utf-8")):
                self.docs.setdefault(d["url"], d)

    # documents
    def handle_documents(self):
        if not (self.args.download_files or self.args.pdf_text):
            return
        folder = self.dir / "documents"
        total = len(self.docs)
        for i, d in enumerate(self.docs.values(), 1):
            u = urlparse(d["url"])
            base = unquote(u.path.split("/")[-1]) or d["title"]
            base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("_")[:90] or "file"
            if u.query:
                base += "_" + re.sub(r"[^A-Za-z0-9]+", "", u.query)[:20]
            ext = "." + d["kind"] if d["kind"] not in ("file", "") else ""
            dest = folder / (base if (not ext or base.lower().endswith(ext)) else base + ext)
            if not dest.exists():
                ok, err = self.fetcher.download(d["url"], dest)
                if not ok:
                    d["note"] = err
                    log(f"  [{i}/{total}] could not download {d['url']} ({err})")
                    continue
                log(f"  [{i}/{total}] saved {dest.name}")
            if not dest.suffix:
                with open(dest, "rb") as fh:
                    if fh.read(4) == b"%PDF":
                        dest = dest.rename(dest.with_name(dest.name + ".pdf"))
                        d["kind"] = "pdf"
            d["file"] = str(dest.relative_to(self.dir))
            d["size"] = f"{dest.stat().st_size / 1024:.0f} KB"
            if self.args.pdf_text and dest.suffix.lower() == ".pdf":
                d["pdf_text"] = pdf_text(dest, self.args.pdf_pages)
        self.save_docs()


def pdf_text(path, max_pages=15):
    try:
        import pdfplumber
        out = []
        with pdfplumber.open(path) as pdf:
            d_pages = pdf.pages[:max_pages]
            for p in d_pages:
                out.append(p.extract_text() or "")
        return clean("\n".join(out))
    except Exception:
        try:
            from pypdf import PdfReader
            r = PdfReader(str(path))
            return clean("\n".join((p.extract_text() or "") for p in r.pages[:max_pages]))
        except Exception:
            return ""


# exporting
def load_pages(folder):
    pages = []
    for f in sorted((folder / "pages_json").glob("*.json")):
        try:
            pages.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            pass
    pages.sort(key=lambda p: (p.get("depth", 0), p["url"]))
    return pages


def section_of(url, base):
    path = urlparse(url).path.strip("/")
    first = path.split("/")[0] if path else "home"
    return unquote(first) or "home"


def build_tables(cfg, pages, docs):
    """Turn crawled data into the flat tables used by CSV / Excel / Word."""
    t = {}
    t["Pages"] = [["No", "Section", "Page title", "Main heading", "Address (URL)", "Words", "Tables", "Links",
                   "Documents", "Emails", "Phones", "Found from", "Fetched at"]]
    for i, p in enumerate(pages, 1):
        h1 = next((h[1] for h in p["headings"] if h[0] in ("H1", "H2")), "")
        n_docs = sum(1 for l in p["links"] if l["kind"])
        t["Pages"].append([i, section_of(p["url"], cfg.base_url), p["title"], h1, p["url"],
                           len(p["text"].split()), len(p["tables"]), len(p["links"]), n_docs,
                           ", ".join(p["emails"]), ", ".join(p["phones"]), p.get("found_from", ""), p.get("fetched_at", "")])

    t["Documents"] = [["No", "Document title", "Type", "Section", "Size", "Download address", "Found on page", "Saved file"]]
    for i, d in enumerate(sorted(docs, key=lambda d: (d["kind"], d["title"])), 1):
        t["Documents"].append([i, d["title"] or unquote(urlparse(d["url"]).path.split("/")[-1]), d["kind"].upper(),
                               section_of(d.get("found_on", ""), cfg.base_url), d.get("size", ""), d["url"],
                               d.get("found_on", ""), d.get("file", "")])

    t["Contacts"] = [["Type", "Value", "Found on page", "Page title"]]
    seen = set()
    for p in pages:
        for e in p["emails"]:
            if ("Email", e) not in seen:
                seen.add(("Email", e)); t["Contacts"].append(["Email", e, p["url"], p["title"]])
        for ph in p["phones"]:
            if ("Phone", ph) not in seen:
                seen.add(("Phone", ph)); t["Contacts"].append(["Phone", ph, p["url"], p["title"]])

    t["Table_Data"] = [["Table ID", "Page title", "Page address", "Row", "Column 1", "Column 2", "Column 3", "Column 4",
                        "Column 5", "Column 6", "Column 7", "Column 8", "More columns"]]
    for pi, p in enumerate(pages, 1):
        for ti, tab in enumerate(p["tables"], 1):
            for ri, row in enumerate(tab, 1):
                cells = row[:8] + [""] * (8 - len(row[:8]))
                t["Table_Data"].append([f"P{pi}-T{ti}", p["title"], p["url"], ri] + cells + [" | ".join(row[8:])])

    t["Links"] = [["From page", "Link text", "Link address", "Is document"]]
    linkseen = set()
    for p in pages:
        for l in p["links"]:
            key = (p["url"], l["url"])
            if key not in linkseen:
                linkseen.add(key); t["Links"].append([p["url"], l["text"], l["url"], l["kind"].upper()])

    t["Page_Text"] = [["No", "Page title", "Address", "Headings", "Full text"]]
    for i, p in enumerate(pages, 1):
        t["Page_Text"].append([i, p["title"], p["url"], " > ".join(h[1] for h in p["headings"][:12]), p["text"]])

    if any("pdf_text" in d for d in docs):
        t["PDF_Text"] = [["Document title", "Address", "Text (first pages)"]]
        for d in docs:
            if d.get("pdf_text"):
                t["PDF_Text"].append([d["title"], d["url"], d["pdf_text"]])
    return t


def write_csv(folder, tables):
    cdir = folder / "csv"
    cdir.mkdir(exist_ok=True)
    for name, rows in tables.items():
        with open(cdir / f"{name}.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            for r in rows:
                w.writerow([short(str(c)) if not isinstance(c, int) else c for c in r])
    return cdir


def write_excel(cfg, folder, tables, summary):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = cfg.title
    ws["A1"].font = Font(bold=True, size=15)
    for i, (k, v) in enumerate(summary, 3):
        ws.cell(i, 1, k).font = Font(bold=True)
        ws.cell(i, 2, v)
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 80
    head_fill = PatternFill("solid", fgColor="1F4E78")
    widths = {"Page_Text": [6, 40, 50, 50, 100], "PDF_Text": [40, 50, 110]}
    for name, rows in tables.items():
        ws = wb.create_sheet(name[:31])
        for ri, row in enumerate(rows[:1_000_000], 1):
            ws.append([short(str(c)) if not isinstance(c, int) else c for c in row])
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = head_fill
            c.alignment = Alignment(vertical="center", wrap_text=True)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for ci in range(1, len(rows[0]) + 1):
            w = widths.get(name, [])
            if ci <= len(w):
                width = w[ci - 1]
            else:
                longest = max((len(str(r[ci - 1])) for r in rows[:200] if ci - 1 < len(r)), default=10)
                width = min(max(longest + 2, 10), 60)
            ws.column_dimensions[get_column_letter(ci)].width = width
        if name in ("Page_Text", "PDF_Text"):
            for row in ws.iter_rows(min_row=2):
                for c in row:
                    c.alignment = Alignment(wrap_text=False, vertical="top")
    path = folder / f"{cfg.key}_data.xlsx"
    wb.save(path)
    return path


def write_docx(cfg, folder, pages, docs, summary, per_file=150):
    from docx import Document
    from docx.shared import Pt, Inches
    out = []
    chunks = [pages[i:i + per_file] for i in range(0, max(len(pages), 1), per_file)] or [[]]
    for ci, chunk in enumerate(chunks, 1):
        d = Document()
        d.styles["Normal"].font.name = "Calibri"
        d.styles["Normal"].font.size = Pt(10.5)
        d.add_heading(cfg.title, 0)
        d.add_paragraph(f"Part {ci} of {len(chunks)}  |  source: {cfg.base_url}")
        if ci == 1:
            d.add_heading("Summary", 1)
            tab = d.add_table(rows=0, cols=2)
            tab.style = "Light Grid Accent 1"
            for k, v in summary:
                row = tab.add_row().cells
                row[0].text, row[1].text = k, short(str(v), 500)
            d.add_heading("Contents", 1)
            for i, p in enumerate(pages, 1):
                if i > 400:
                    d.add_paragraph("... (full list is in the Excel file)")
                    break
                d.add_paragraph(f"{i}. {p['title'] or p['url']}")
            d.add_page_break()
        for p in chunk:
            n = pages.index(p) + 1
            d.add_heading(f"{n}. {BAD_XML.sub('', p['title'] or p['url'])[:120]}", 1)
            d.add_paragraph(f"Address: {p['url']}")
            if p["description"]:
                d.add_paragraph(p["description"]).runs[0].italic = True
            if p["emails"] or p["phones"]:
                d.add_paragraph("Contact: " + ", ".join(p["emails"] + p["phones"]))
            text = p["text"]
            for para in [x for x in text.split("\n") if x.strip()][:400]:
                d.add_paragraph(BAD_XML.sub("", para)[:3000])
            for ti, rows in enumerate(p["tables"][:15], 1):
                d.add_heading(f"Table {ti}", 3)
                ncol = min(max(len(r) for r in rows), 10)
                t = d.add_table(rows=0, cols=ncol)
                t.style = "Table Grid"
                for r in rows[:80]:
                    cells = t.add_row().cells
                    for j in range(ncol):
                        cells[j].text = BAD_XML.sub("", r[j])[:500] if j < len(r) else ""
            dl = [l for l in p["links"] if l["kind"]]
            if dl:
                d.add_heading("Documents on this page", 3)
                for l in dl[:60]:
                    d.add_paragraph(f"{l['text'] or 'document'}  [{l['kind'].upper()}]  {l['url']}")
        if ci == len(chunks):
            d.add_page_break()
            d.add_heading("All documents found", 1)
            for i, x in enumerate(sorted(docs, key=lambda x: (x["kind"], x["title"])), 1):
                d.add_paragraph(f"{i}. {x['title'] or unquote(x['url'].split('/')[-1])}  [{x['kind'].upper()}]\n    {x['url']}")
        path = folder / (f"{cfg.key}_report.docx" if len(chunks) == 1 else f"{cfg.key}_report_part{ci:02d}.docx")
        d.save(path)
        out.append(path)
    return out


def export_all(cfg, crawler):
    folder = crawler.dir
    pages = load_pages(folder)
    docs = list(crawler.docs.values())
    summary = [
        ("Website", cfg.base_url),
        ("Pages read", len(pages)),
        ("Documents found", len(docs)),
        ("Pages with tables", sum(1 for p in pages if p["tables"])),
        ("Emails found", len({e for p in pages for e in p["emails"]})),
        ("Pages that failed", len(crawler.failed)),
        ("Crawled on", time.strftime("%d %b %Y %H:%M")),
        ("Notes", cfg.notes),
    ]
    tables = build_tables(cfg, pages, docs)
    write_csv(folder, tables)
    x = write_excel(cfg, folder, tables, summary)
    dx = write_docx(cfg, folder, pages, docs, summary)
    if crawler.failed:
        with open(folder / "failed_pages.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f); w.writerow(["url", "status"])
            for r in crawler.failed:
                w.writerow([r["url"], r["status"]])
    log("\nOutput written to: " + str(folder))
    log("  Excel : " + x.name)
    for p in dx:
        log("  Word  : " + p.name)
    log("  CSV   : csv/ folder (" + ", ".join(tables) + ")")
    return folder


# command line
def main(cfg):
    ap = argparse.ArgumentParser(description=f"Crawler for {cfg.title} ({cfg.base_url})")
    ap.add_argument("--out", default="Haryana_Output", help="output folder (default Haryana_Output)")
    ap.add_argument("--max-pages", type=int, default=cfg.max_pages, help="stop after this many pages")
    ap.add_argument("--depth", type=int, default=8, help="how many link levels to follow")
    ap.add_argument("--delay", type=float, default=cfg.delay, help="seconds between requests")
    ap.add_argument("--browser", choices=["auto", "never", "always"], default=cfg.browser,
                    help="auto = use a real browser only when a page looks empty")
    ap.add_argument("--download-files", action="store_true", help="also download every PDF/DOC/XLS found")
    ap.add_argument("--pdf-text", action="store_true", help="read text of PDFs (downloads them first)")
    ap.add_argument("--pdf-pages", type=int, default=15, help="pages of each PDF to read")
    ap.add_argument("--no-robots", action="store_true", help="ignore robots.txt")
    ap.add_argument("--no-sitemap", action="store_true")
    ap.add_argument("--insecure", action="store_true", help="skip SSL certificate check")
    ap.add_argument("--inspect", action="store_true", help="only look at the first page and show what is found")
    ap.add_argument("--export-only", action="store_true", help="skip crawling, rebuild files from saved pages")
    ap.add_argument("--fresh", action="store_true", help="forget saved progress and start again")
    args = ap.parse_args()

    log(f"=== {cfg.title}  ({cfg.base_url})  crawler v{VERSION} ===")
    c = Crawler(cfg, args.out, args)
    if args.fresh:
        for f in list((c.dir / "pages_json").glob("*.json")) + [c.progress_file, c.dir / "documents_found.json"]:
            f.unlink(missing_ok=True)
    if args.inspect:
        status, ctype, html, final, br = c.fetcher.get(cfg.base_url)
        log(f"status {status}, type {ctype}, browser used: {br}, final url {final}")
        if html:
            rec = parse_page(final, html, cfg)
            log(f"title   : {rec['title']}\nwords   : {len(rec['text'].split())}\nlinks   : {len(rec['links'])}"
                f"\ntables  : {len(rec['tables'])}\ndocs    : {sum(1 for l in rec['links'] if l['kind'])}")
            for l in rec["links"][:25]:
                log(f"   {l['text'][:40]:<40} {l['url']}")
        c.fetcher.close()
        return
    try:
        if not args.export_only:
            n = c.crawl()
            log(f"\nCrawl finished: {n} pages, {len(c.docs)} documents, {len(c.queue)} still waiting")
        c.load_docs()
        c.handle_documents()
        export_all(cfg, c)
    finally:
        c.fetcher.close()



















