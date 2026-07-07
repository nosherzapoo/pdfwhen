#!/usr/bin/env python3
"""pdfwhen — tell when a PDF (given by URL) was uploaded / modified.

A PDF at a URL has two independent "when" answers, and this reports both:

  * Server side  — the HTTP `Last-Modified` header (when the file last changed
                   on the host; the closest thing to "uploaded / re-uploaded").
  * Document side — the PDF's own `/CreationDate` and `/ModDate`, plus XMP
                   `CreateDate` / `ModifyDate` / `MetadataDate` (when the file
                   was authored or last saved by whatever produced it).

Zero dependencies (Python standard library only). If the optional `pypdf`
package happens to be installed, it's used as a fallback for PDFs that hide
their metadata inside compressed object streams.

CLI:
    python pdfwhen.py <url> [<url> ...]
    python pdfwhen.py --json <url>

Reusable core:
    from pdfwhen import pdf_when
    info = pdf_when("https://example.com/file.pdf")   # -> dict
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

USER_AGENT = "pdfwhen/0.1 (+https://local; PDF timestamp inspector)"
MAX_BYTES = 64 * 1024 * 1024  # safety cap on how much of a PDF we download (64 MB)


# --------------------------------------------------------------------------- #
# Fetching
# --------------------------------------------------------------------------- #
def fetch(url: str, timeout: int = 30) -> tuple[dict, bytes]:
    """GET the URL. Returns (headers, body_bytes). Raises on network errors."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        headers = {k.lower(): v for k, v in resp.headers.items()}
        body = resp.read(MAX_BYTES)
    return headers, body


# --------------------------------------------------------------------------- #
# Date parsing
# --------------------------------------------------------------------------- #
def _parse_pdf_date(raw: str | None) -> str | None:
    """PDF date `D:YYYYMMDDHHmmSS+HH'mm'` -> ISO 8601 string (or None)."""
    if not raw:
        return None
    s = raw.strip().strip("()").strip()
    if s.startswith("D:"):
        s = s[2:]
    s = s.replace("'", "")
    m = re.match(
        r"(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?(Z|[+-]\d{4})?", s)
    if not m:
        return None
    y = int(m.group(1))
    mo = int(m.group(2) or 1)
    d = int(m.group(3) or 1)
    hh = int(m.group(4) or 0)
    mm = int(m.group(5) or 0)
    ss = int(m.group(6) or 0)
    tz = None
    off = m.group(7)
    if off and off != "Z":
        sign = 1 if off[0] == "+" else -1
        tz = timezone(sign * timedelta(hours=int(off[1:3]), minutes=int(off[3:5])))
    elif off == "Z":
        tz = timezone.utc
    try:
        return datetime(y, mo, d, hh, mm, ss, tzinfo=tz).isoformat()
    except ValueError:
        return None


def _parse_http_date(raw: str | None) -> str | None:
    """RFC 1123 HTTP date -> ISO 8601 string (or None)."""
    if not raw:
        return None
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(raw).isoformat()
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# PDF metadata extraction
# --------------------------------------------------------------------------- #
def _extract_info_dict(data: bytes) -> dict:
    """Regex the Info dictionary dates/producer from raw bytes (uncompressed)."""
    text = data.decode("latin-1", errors="replace")
    out = {}
    for key in ("CreationDate", "ModDate"):
        m = re.search(r"/%s\s*\(([^)]*)\)" % key, text)
        if m:
            out[key] = m.group(1)
    for key in ("Producer", "Creator", "Author", "Title"):
        m = re.search(r"/%s\s*\(([^)]*)\)" % key, text)
        if m:
            out[key] = m.group(1).encode("latin-1").decode("latin-1")
    return out


def _extract_xmp(data: bytes) -> dict:
    """Pull XMP CreateDate / ModifyDate / MetadataDate from the XMP packet."""
    text = data.decode("latin-1", errors="replace")
    out = {}
    for tag in ("CreateDate", "ModifyDate", "MetadataDate"):
        m = re.search(r"<xmp:%s>([^<]+)</xmp:%s>" % (tag, tag), text)
        if not m:  # also try attribute form  xmp:ModifyDate="..."
            m = re.search(r'xmp:%s="([^"]+)"' % tag, text)
        if m:
            out[tag] = m.group(1).strip()
    return out


def _extract_via_pypdf(data: bytes) -> dict:
    """Optional fallback for compressed metadata; used only if pypdf installed."""
    try:
        import io
        from pypdf import PdfReader
    except Exception:  # noqa: BLE001 -- pypdf is optional
        return {}
    try:
        meta = PdfReader(io.BytesIO(data)).metadata or {}
        out = {}
        if meta.get("/CreationDate"):
            out["CreationDate"] = str(meta["/CreationDate"])
        if meta.get("/ModDate"):
            out["ModDate"] = str(meta["/ModDate"])
        for k in ("/Producer", "/Creator", "/Author", "/Title"):
            if meta.get(k):
                out[k[1:]] = str(meta[k])
        return out
    except Exception:  # noqa: BLE001
        return {}


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def pdf_when(url: str) -> dict:
    """Inspect a PDF URL and return server + document timestamps.

    Returns a dict:
      {
        "url", "is_pdf",
        "http":     {"last_modified", "date", "etag", "content_length",
                     "content_type"},
        "document": {"created", "modified", "xmp_created", "xmp_modified",
                     "xmp_metadata", "producer", "creator", "author", "title"},
      }
    """
    headers, body = fetch(url)
    is_pdf = body[:5] == b"%PDF-" or "pdf" in headers.get("content-type", "").lower()

    info = _extract_info_dict(body)
    xmp = _extract_xmp(body)
    if not info.get("ModDate") and not info.get("CreationDate"):
        info = {**_extract_via_pypdf(body), **info}  # fallback fills gaps

    document = {
        "created": _parse_pdf_date(info.get("CreationDate")),
        "modified": _parse_pdf_date(info.get("ModDate")),
        "xmp_created": xmp.get("CreateDate"),
        "xmp_modified": xmp.get("ModifyDate"),
        "xmp_metadata": xmp.get("MetadataDate"),
        "producer": info.get("Producer"),
        "creator": info.get("Creator"),
        "author": info.get("Author"),
        "title": info.get("Title"),
    }
    http = {
        "last_modified": _parse_http_date(headers.get("last-modified")),
        "date": _parse_http_date(headers.get("date")),
        "etag": headers.get("etag"),
        "content_length": headers.get("content-length"),
        "content_type": headers.get("content-type"),
    }
    return {"url": url, "is_pdf": is_pdf, "http": http, "document": document}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _fmt(v) -> str:
    return v if v else "—"


def _report(info: dict) -> str:
    d, h = info["document"], info["http"]
    lines = [f"PDF: {info['url']}"]
    if not info["is_pdf"]:
        lines.append("  ⚠ warning: this doesn't look like a PDF "
                     "(no %PDF header / non-PDF content-type)")
    lines += [
        "  Server (HTTP):",
        f"    Last-Modified : {_fmt(h['last_modified'])}",
        f"    Content-Type  : {_fmt(h['content_type'])}",
        f"    Size (bytes)  : {_fmt(h['content_length'])}",
        f"    ETag          : {_fmt(h['etag'])}",
        "  Document (PDF metadata):",
        f"    Created       : {_fmt(d['created'])}",
        f"    Modified      : {_fmt(d['modified'])}",
    ]
    if d["xmp_modified"] or d["xmp_created"]:
        lines.append(f"    XMP created   : {_fmt(d['xmp_created'])}")
        lines.append(f"    XMP modified  : {_fmt(d['xmp_modified'])}")
    if d["producer"]:
        lines.append(f"    Producer      : {d['producer']}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Tell when a PDF (given by URL) was uploaded / modified.")
    ap.add_argument("urls", nargs="+", help="one or more PDF URLs")
    ap.add_argument("--json", action="store_true", help="emit JSON instead of text")
    args = ap.parse_args(argv)

    results = []
    for url in args.urls:
        try:
            info = pdf_when(url)
        except Exception as e:  # noqa: BLE001 -- report per-URL, keep going
            info = {"url": url, "error": str(e)}
        results.append(info)
        if not args.json:
            print(_report(info) if "error" not in info
                  else f"PDF: {url}\n  ✗ error: {info['error']}")
            print()

    if args.json:
        print(json.dumps(results if len(results) > 1 else results[0], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
