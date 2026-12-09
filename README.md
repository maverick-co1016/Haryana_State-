# Haryana_State

Crawlers that collect public information and documents from Haryana government department websites:
page text, tables, contacts, and every linked PDF/DOC/XLS file, saved in a form that can be searched and analysed.

> **Status:** working crawlers (this branch, `main`). A database-backed successor, **govdocs** (PostgreSQL, versioned
> documents, scheduled re-crawls, search), is being built on the `shiv-code` branch.

## Sites covered

| Script | Site | Key |
|---|---|---|
| `dich_crawler.py` | Department of Industries & Commerce, Haryana (`haryanaindustries.gov.in`) | `haryana_industries` |
| `hsvp_crawler.py` | Haryana Shahari Vikas Pradhikaran (`hsvphry.org.in`) | `hsvp` |
| `msme_crawler.py` | MSME Department, Haryana (`msme.haryana.gov.in`) | `msme_haryana` |
| `tcph_crawler.py` | Town & Country Planning Department (`tcpharyana.gov.in`) | `tcp_haryana` |
| `ulbdh_crawler.py` | Urban Local Bodies Department (`ulbharyana.gov.in`) | `ulb_haryana` |

All five are thin configuration files (seeds, allowed hosts, deny/file URL patterns) on top of one shared engine,
`crawler_core.py`.

## What the engine does

- Breadth-first crawl limited to each site's allowed hosts, honouring `robots.txt` (override flag exists) and a per-request delay
- Optional sitemap discovery and an optional headless-browser fallback (Playwright) for pages that need JavaScript
- Extracts title, description, headings, text, tables, links, e-mails and phone numbers for every page
- Finds document links (PDF, Word, Excel, images, archives) and can download them
- Reads the text of the first pages of each PDF
- Saves progress regularly so an interrupted crawl can resume
- Exports CSV, Excel (`<key>_data.xlsx`) and Word (`<key>_report.docx`) summaries

## Requirements

- Python 3.11+
- `requests`, `beautifulsoup4`, `lxml`
- Optional: `pdfplumber` or `pypdf` (PDF text), `openpyxl` (Excel export), `python-docx` (Word export), `playwright` (JS pages)

```bash
python -m venv .venv && source .venv/bin/activate
pip install requests beautifulsoup4 lxml pdfplumber pypdf openpyxl python-docx
# only if you need the browser fallback:
pip install playwright && playwright install chromium
```

## Usage

Look at the first page only and see what would be found:

```bash
python hsvp_crawler.py --inspect
```

Crawl, download documents and read PDF text:

```bash
python hsvp_crawler.py --download-files --pdf-text
```

Useful options:

| Option | Meaning |
|---|---|
| `--out DIR` | Output folder (default `Haryana_Output`) |
| `--max-pages N` | Stop after N pages |
| `--depth N` | How many link levels to follow (default 8) |
| `--delay S` | Seconds between requests |
| `--browser auto\|never\|always` | JavaScript rendering policy |
| `--download-files` | Download every document found |
| `--pdf-text`, `--pdf-pages N` | Extract text from PDFs (default first 15 pages) |
| `--export-only` | Rebuild CSV/Excel/Word from saved pages without crawling |
| `--fresh` | Ignore saved progress and start over |

## Output layout

```
Haryana_Output/<key>/
├── pages_json/          one JSON file per page
├── documents/           downloaded files
├── documents_found.json every document link found (title, url, kind, found_on, file, pdf_text)
├── progress.json        resume state
├── failed_pages.csv
├── csv/ , <key>_data.xlsx , <key>_report.docx
```

## Known limitations (from real runs)

- **`tcp_haryana`** has pages with thousands of links each, so a full crawl can run away. Use `--max-pages` and `--depth`
  and avoid `--download-files` on the first run.
- Some servers return an HTML error page for a file link; the file is saved with a `.pdf` name but is not a PDF.
  Check file contents (not the extension) before processing.
- PDF text covers only the first 15 pages by default, and page text is truncated at 32,000 characters in the exports.
- Scanned or handwritten PDFs contain no extractable text; they need OCR.
- Some seed paths are guesses from site menus; missing pages are listed in `failed_pages.csv`.

## Roadmap

1. **govdocs** (branch `shiv-code`): PostgreSQL + pgvector schema, content-hash file storage (local or S3), versioning, scheduler.
2. Importer to load existing `Haryana_Output` data into PostgreSQL.
3. Content check before saving downloads, and scope limits for crawl traps.
4. Text extraction with OCR for scanned documents, then full-text and semantic search.

## Responsible use

These crawlers read public pages only. Keep the request delay polite, respect `robots.txt`, and do not use them to
bypass logins or CAPTCHAs. Crawled output can contain personal contact details, so it is not committed to this repository.

## Contributing

Issues and pull requests are welcome. Please describe the site and the command you ran when reporting a problem.

## License

No license file has been added yet. Add a `LICENSE` file to state the terms under which others may use this code.
