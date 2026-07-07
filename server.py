#!/usr/bin/env python3
"""pdfwhen web UI — a tiny local web app to inspect PDF upload/modify times.

Paste a PDF URL, get back the server's `Last-Modified` and the PDF's own
`/CreationDate` / `/ModDate` (+ XMP). The fetch happens **server-side** (a browser
can't fetch arbitrary PDF hosts directly — CORS), so this runs a small local
server rather than a static page.

Zero dependencies (Python standard library only). Reuses pdf_when() from
pdfwhen.py.

Run:
    python3 server.py                 # http://127.0.0.1:8000
    python3 server.py --port 9000
    python3 server.py --host 0.0.0.0  # expose on your network (see SECURITY note)

Endpoints:
    GET /                 the UI
    GET /api?url=<pdf>    JSON result from pdf_when()
    GET /health           "ok"
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from pdfwhen import pdf_when

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>pdfwhen — when was this PDF uploaded / modified?</title>
<style>
  :root{ --bg:#f7f8f8; --card:#fff; --ink:#141614; --muted:#5b625b; --line:#e4e7e4;
         --brand:#2a6df4; --warn:#b8860b; --err:#c0392b; }
  @media (prefers-color-scheme:dark){
    :root{ --bg:#0f1114; --card:#171a1e; --ink:#eef0f2; --muted:#a3aab3;
           --line:#2a2f36; --brand:#5a8dff; } }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--ink);
    font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
  .wrap{max-width:680px;margin:0 auto;padding:40px 18px 64px}
  h1{font-size:1.5rem;margin:0 0 .2em}
  .sub{color:var(--muted);margin:0 0 22px}
  form{display:flex;gap:8px;flex-wrap:wrap}
  input{flex:1;min-width:220px;padding:12px 14px;border:1px solid var(--line);
    border-radius:10px;background:var(--card);color:var(--ink);font-size:15px}
  input:focus{outline:2px solid var(--brand);border-color:var(--brand)}
  button{padding:12px 20px;border:0;border-radius:10px;background:var(--brand);
    color:#fff;font-weight:650;font-size:15px;cursor:pointer}
  button:disabled{opacity:.6;cursor:default}
  .card{background:var(--card);border:1px solid var(--line);border-radius:14px;
    padding:18px 20px;margin-top:20px}
  .card h2{font-size:.78rem;text-transform:uppercase;letter-spacing:.06em;
    color:var(--muted);margin:0 0 12px}
  .row{display:flex;justify-content:space-between;gap:16px;padding:7px 0;
    border-top:1px solid var(--line)}
  .row:first-of-type{border-top:0}
  .row .k{color:var(--muted)} .row .v{font-variant-numeric:tabular-nums;text-align:right;
    word-break:break-word}
  .big{font-size:1.05rem;font-weight:650}
  .muted{color:var(--muted)} .warn{color:var(--warn)} .err{color:var(--err)}
  .hint{color:var(--muted);font-size:.85rem;margin-top:18px}
  a{color:var(--brand)} code{background:rgba(128,128,128,.15);padding:.1em .4em;border-radius:5px}
  .spinner{display:inline-block;width:14px;height:14px;border:2px solid #fff;
    border-top-color:transparent;border-radius:50%;animation:spin .7s linear infinite;
    vertical-align:-2px;margin-right:6px}
  @keyframes spin{to{transform:rotate(360deg)}}
</style>
</head>
<body>
<div class="wrap">
  <h1>When was this PDF uploaded / modified?</h1>
  <p class="sub">Paste a link to a PDF. You get two answers: when the <b>host</b>
    last changed the file, and when the <b>document</b> itself was created/saved.</p>
  <form id="f">
    <input id="url" type="url" placeholder="https://example.com/file.pdf"
           autocomplete="off" required>
    <button id="go" type="submit">Check</button>
  </form>
  <div id="out"></div>
  <p class="hint">Fetched server-side (browsers can't read arbitrary PDF hosts
    directly — CORS). Internal PDF dates are claims by the producing software, and
    <code>Last-Modified</code> isn't sent by every server. Runs locally.</p>
</div>
<script>
  var f=document.getElementById("f"), out=document.getElementById("out"),
      go=document.getElementById("go");
  function esc(s){ return (s==null?"":String(s)).replace(/[&<>]/g,
    function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;"}[c];}); }
  function fmt(v){ return v ? esc(v) : '<span class="muted">—</span>'; }
  function row(k,v,big){ return '<div class="row"><span class="k">'+k+
    '</span><span class="v'+(big?' big':'')+'">'+fmt(v)+'</span></div>'; }
  f.addEventListener("submit", function(e){
    e.preventDefault();
    var url=document.getElementById("url").value.trim(); if(!url) return;
    go.disabled=true; go.innerHTML='<span class="spinner"></span>Checking';
    out.innerHTML="";
    fetch("/api?url="+encodeURIComponent(url))
      .then(function(r){ return r.json(); })
      .then(function(d){
        if(d.error){ out.innerHTML='<div class="card err">✗ '+esc(d.error)+'</div>'; return; }
        var h=d.http, doc=d.document, html="";
        if(!d.is_pdf) html+='<div class="card warn">⚠ This doesn\\'t look like a PDF '+
          '(no %PDF header / non-PDF content type). Showing what was found anyway.</div>';
        html+='<div class="card"><h2>Server (HTTP)</h2>'+
          row("Last-Modified", h.last_modified, true)+
          row("Content-Type", h.content_type)+
          row("Size (bytes)", h.content_length)+
          row("ETag", h.etag)+'</div>';
        html+='<div class="card"><h2>Document (PDF metadata)</h2>'+
          row("Created", doc.created, true)+
          row("Modified", doc.modified, true)+
          (doc.xmp_modified||doc.xmp_created ?
            row("XMP created", doc.xmp_created)+row("XMP modified", doc.xmp_modified) : "")+
          (doc.producer ? row("Producer", doc.producer) : "")+
          (doc.author ? row("Author", doc.author) : "")+'</div>';
        out.innerHTML=html;
      })
      .catch(function(err){ out.innerHTML='<div class="card err">✗ '+esc(err.message)+'</div>'; })
      .then(function(){ go.disabled=false; go.textContent="Check"; });
  });
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "pdfwhen/0.1"

    def _send(self, code, body, ctype):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif parsed.path == "/health":
            self._send(200, "ok", "text/plain")
        elif parsed.path == "/api":
            url = (parse_qs(parsed.query).get("url") or [""])[0].strip()
            if not url:
                result = {"error": "missing ?url= parameter"}
            elif not url.lower().startswith(("http://", "https://")):
                result = {"error": "url must start with http:// or https://"}
            else:
                try:
                    result = pdf_when(url)
                except Exception as e:  # noqa: BLE001 -- report cleanly to the UI
                    result = {"url": url, "error": str(e)}
            self._send(200, json.dumps(result), "application/json")
        else:
            self._send(404, "not found", "text/plain")

    def log_message(self, fmt, *args):  # quieter, one clean line
        print("[pdfwhen] %s - %s" % (self.address_string(), fmt % args))


def main(argv=None):
    ap = argparse.ArgumentParser(description="pdfwhen web UI (local).")
    ap.add_argument("--host", default="127.0.0.1",
                    help="bind address (default 127.0.0.1 = localhost only)")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args(argv)
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"pdfwhen UI → http://{args.host}:{args.port}  (Ctrl-C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
        srv.shutdown()


if __name__ == "__main__":
    main()
