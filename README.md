# pdfwhen

**Tell when a PDF (given by a URL) was uploaded / modified.** A tiny web UI + CLI +
importable library. Zero dependencies (Python 3.10+ standard library only).

A PDF at a URL has **two** independent "when" answers, and pdfwhen reports both:

- **Server side** — the HTTP `Last-Modified` header: when the host last changed the
  file. The closest thing to *"when it was uploaded / re-uploaded."*
- **Document side** — the PDF's own `/CreationDate` and `/ModDate` (plus XMP dates):
  when the file was *authored or last saved* by whatever produced it.

These often differ (a document authored months before it was posted), so you get both.

---

There are **two ways** to run the web UI: a zero-setup **local** server, or a
**hosted static** page (GitHub Pages) backed by a Cloudflare Worker.

> **Why a browser alone can't do this:** a page can't fetch arbitrary PDF hosts
> directly — they don't send CORS headers — and reading `Last-Modified` needs the
> request to succeed. So the fetch always runs **somewhere server-side**: either a
> local Python server, or a Cloudflare Worker at the edge.

## Web UI — run locally

```bash
python3 server.py            # then open http://127.0.0.1:8000
python3 server.py --port 9000
```

Paste a PDF link, hit **Check**, and you get a clean two-card result. The page
talks only to its own `/api` endpoint (same origin), which does the work.

| Route | Purpose |
|---|---|
| `GET /` | the UI |
| `GET /api?url=<pdf>` | JSON result from `pdf_when()` |
| `GET /health` | `ok` |

## Deploy the hosted static version

A **static** page on GitHub Pages + a **Cloudflare Worker** (free) that does the
fetch at the edge. The Worker (`worker.js`) is a faithful JS port of `pdf_when()`
and returns permissive CORS headers, so the static page can call it directly.

**1 — Deploy the Worker** (needs a free Cloudflare account):

```bash
npm install -g wrangler      # or use: npx wrangler ...
wrangler login
wrangler deploy              # prints your URL, e.g. https://pdfwhen.<you>.workers.dev
```

**2 — Use it.** For personal use, open `https://<you>.github.io/pdfwhen/`, click
**⚙ API**, and paste your `*.workers.dev` URL (saved in your browser). Or share a
pre-configured link: `…/pdfwhen/?api=https://pdfwhen.<you>.workers.dev`.

**3 — Make it public (zero-config for visitors).** So nobody has to paste a URL:

- In `docs/index.html`, set `DEFAULT_API` to your Worker URL:
  `var DEFAULT_API = "https://pdfwhen.<you>.workers.dev";` — commit + push.
- In `worker.js`, make sure your Pages origin is in `ALLOWED_ORIGINS`
  (`https://<you>.github.io` is there by default), then `wrangler deploy` again.

Now anyone can visit the page and use it — no setup.

| Piece | File | Role |
|---|---|---|
| Static UI | `docs/index.html` | the page (GitHub Pages); `DEFAULT_API` = your Worker |
| Edge backend | `worker.js` + `wrangler.toml` | fetches + parses the PDF |
| Worker API | `GET <worker>/?url=<pdf>` | JSON result (CORS-enabled) |

> **Running a public Worker responsibly.** It fetches URLs on **your** Cloudflare
> account and quota (free tier ≈ 100k requests/day). It's hardened to reduce abuse:
> it **refuses private/internal/loopback addresses** (basic SSRF guard), **caps the
> download** at 16 MB, and **locks CORS** to the origins in `ALLOWED_ORIGINS` so
> other websites can't use it as a free backend from a browser. For heavier traffic,
> add a rate limit (Cloudflare's Rate Limiting binding or WAF rules).

---

## Command line

```bash
python3 pdfwhen.py https://example.com/file.pdf
python3 pdfwhen.py --json https://example.com/file.pdf     # machine-readable
python3 pdfwhen.py a.pdf.url b.pdf.url                      # several at once
```

```
PDF: https://arxiv.org/pdf/1706.03762
  Server (HTTP):
    Last-Modified : 2024-04-12T23:47:34+00:00
    Content-Type  : application/pdf
    Size (bytes)  : 2215244
  Document (PDF metadata):
    Created       : 2024-04-10T21:11:43+00:00
    Modified      : 2024-04-10T21:11:43+00:00
    Producer      : pdfTeX-1.40.25
```

---

## Use as a library ("the skill")

The core is one importable function returning a plain dict:

```python
from pdfwhen import pdf_when

info = pdf_when("https://example.com/file.pdf")
info["http"]["last_modified"]     # server upload time (ISO 8601)
info["document"]["modified"]      # PDF's own /ModDate
info["document"]["created"]       # PDF's own /CreationDate
```

Full shape:

```python
{
  "url": "...", "is_pdf": True,
  "http":     {"last_modified", "date", "etag", "content_length", "content_type"},
  "document": {"created", "modified", "xmp_created", "xmp_modified",
               "xmp_metadata", "producer", "creator", "author", "title"},
}
```

---

## Install / run

No install needed — clone and run:

```bash
git clone https://github.com/nosherzapoo/pdfwhen.git
cd pdfwhen
python3 server.py          # web UI
# or:  python3 pdfwhen.py <url>
```

Optional: `pip install pypdf` improves metadata extraction for PDFs that store
their info dictionary in compressed object streams (auto-used if present).

## Tests

```bash
python3 -m pytest -q       # Python core: date/metadata parsing (offline)
node test_worker.mjs       # Worker port: pure fns + live end-to-end vs real PDFs
```

---

## Caveats & security

- `Last-Modified` isn't sent by every server; some CDNs report their own cache
  time rather than the true upload time.
- PDF internal dates can be absent, wrong, or deliberately stripped — treat them as
  claims by the producing software, not proof.
- The tool downloads the file to read document metadata (capped at 64 MB).
- **Security:** the server fetches whatever URL you give it. It binds to
  `127.0.0.1` (localhost) by default. Don't expose it publicly with `--host
  0.0.0.0` on an untrusted network without adding request limits / URL allow-listing
  (an open fetcher can be abused for SSRF).

## License

MIT — see [LICENSE](LICENSE).
