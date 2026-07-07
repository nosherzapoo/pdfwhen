/**
 * pdfwhen Cloudflare Worker — the serverless backend for the static web UI.
 *
 * A browser can't fetch arbitrary PDF hosts (CORS), so this Worker does it at
 * the edge and returns JSON with permissive CORS headers, letting the static
 * GitHub Pages site call it directly.
 *
 * It's a faithful JS port of pdf_when() in pdfwhen.py: it reports the server's
 * HTTP Last-Modified plus the PDF's own /CreationDate, /ModDate and XMP dates.
 *
 *   GET /?url=<pdf>   ->  JSON { url, is_pdf, http:{...}, document:{...} }
 *
 * Deploy:  npx wrangler deploy   (see README)
 */

const USER_AGENT = "pdfwhen/0.1 (+https://github.com/nosherzapoo/pdfwhen)";
const MAX_BYTES = 16 * 1024 * 1024; // cap how much of a PDF we read (16 MB)

// Public hardening: only these origins may call the Worker from a browser. Add
// your Pages origin here (and localhost for dev). Others get the first entry,
// which their browser will reject as a cross-origin mismatch. (curl ignores CORS,
// so this limits web embedding/abuse, not the API itself — that's what the
// host-blocking + size cap below are for.)
const ALLOWED_ORIGINS = [
  "https://nosherzapoo.github.io",
  "http://localhost:8000",
  "http://127.0.0.1:8000",
];

function corsHeaders(request) {
  const o = request.headers.get("Origin");
  const allow = ALLOWED_ORIGINS.includes(o) ? o : ALLOWED_ORIGINS[0];
  return {
    "Access-Control-Allow-Origin": allow,
    "Access-Control-Allow-Methods": "GET, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Vary": "Origin",
  };
}

function json(obj, status, request) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json", ...corsHeaders(request) },
  });
}

// Refuse internal / private / loopback / link-local targets (basic SSRF guard).
export function isBlockedHost(hostname) {
  const host = (hostname || "").toLowerCase();
  if (!host) return true;
  if (host === "localhost" || host.endsWith(".local") || host.endsWith(".internal"))
    return true;
  const m = host.match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/);
  if (m) {
    const a = +m[1], b = +m[2];
    if (a === 0 || a === 10 || a === 127) return true;          // this-net / private / loopback
    if (a === 169 && b === 254) return true;                    // link-local (incl. metadata)
    if (a === 172 && b >= 16 && b <= 31) return true;           // private
    if (a === 192 && b === 168) return true;                    // private
    if (a === 100 && b >= 64 && b <= 127) return true;          // CGNAT
  }
  if (host === "[::1]" || host.startsWith("[fc") || host.startsWith("[fd") ||
      host.startsWith("[fe80")) return true;                    // IPv6 loopback / ULA / link-local
  return false;
}

// --- PDF date "D:YYYYMMDDHHmmSS+HH'mm'" -> ISO 8601 string (or null) ----------
export function parsePdfDate(raw) {
  if (!raw) return null;
  let s = String(raw).trim().replace(/^\(|\)$/g, "").trim();
  if (s.startsWith("D:")) s = s.slice(2);
  s = s.replace(/'/g, "");
  const m = s.match(/^(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?(Z|[+-]\d{4})?/);
  if (!m) return null;
  const Y = m[1], Mo = m[2] || "01", D = m[3] || "01",
        h = m[4] || "00", mi = m[5] || "00", se = m[6] || "00", tz = m[7];
  const base = `${Y}-${Mo}-${D}T${h}:${mi}:${se}`;
  if (!tz) return base;                          // no timezone info -> naive
  if (tz === "Z") return base + "Z";
  return base + tz.slice(0, 3) + ":" + tz.slice(3, 5); // +HHMM -> +HH:MM
}

// --- HTTP (RFC 1123) date -> ISO 8601 string (or null) -----------------------
export function parseHttpDate(raw) {
  if (!raw) return null;
  const d = new Date(raw);
  return isNaN(d.getTime()) ? null : d.toISOString();
}

// --- PDF Info-dictionary fields from the raw (latin1) text -------------------
export function extractInfo(text) {
  const out = {};
  for (const key of ["CreationDate", "ModDate", "Producer", "Creator", "Author", "Title"]) {
    const m = text.match(new RegExp("/" + key + "\\s*\\(([^)]*)\\)"));
    if (m) out[key] = m[1];
  }
  return out;
}

// --- XMP CreateDate / ModifyDate / MetadataDate -----------------------------
export function extractXmp(text) {
  const out = {};
  for (const tag of ["CreateDate", "ModifyDate", "MetadataDate"]) {
    let m = text.match(new RegExp("<xmp:" + tag + ">([^<]+)</xmp:" + tag + ">"));
    if (!m) m = text.match(new RegExp('xmp:' + tag + '="([^"]+)"'));
    if (m) out[tag] = m[1].trim();
  }
  return out;
}

// --- read a response body, capped at `max` bytes -----------------------------
async function readCapped(resp, max) {
  const reader = resp.body.getReader();
  const chunks = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    total += value.length;
    if (total >= max) { try { await reader.cancel(); } catch (e) {} break; }
  }
  const size = Math.min(total, max);
  const out = new Uint8Array(size);
  let o = 0;
  for (const c of chunks) {
    if (o >= size) break;
    const take = Math.min(c.length, size - o);
    out.set(c.subarray(0, take), o);
    o += take;
  }
  return out;
}

export async function inspect(target) {
  const resp = await fetch(target, {
    headers: { "User-Agent": USER_AGENT },
    redirect: "follow",
  });
  const H = resp.headers;
  const bytes = await readCapped(resp, MAX_BYTES);
  const text = new TextDecoder("iso-8859-1").decode(bytes);

  const magic = bytes.length >= 5 &&
    bytes[0] === 0x25 && bytes[1] === 0x50 && bytes[2] === 0x44 &&
    bytes[3] === 0x46 && bytes[4] === 0x2d;                 // "%PDF-"
  const ctype = H.get("content-type") || "";
  const isPdf = magic || ctype.toLowerCase().includes("pdf");

  const info = extractInfo(text);
  const xmp = extractXmp(text);

  return {
    url: target,
    is_pdf: isPdf,
    http: {
      last_modified: parseHttpDate(H.get("last-modified")),
      date: parseHttpDate(H.get("date")),
      etag: H.get("etag"),
      content_length: H.get("content-length"),
      content_type: H.get("content-type"),
    },
    document: {
      created: parsePdfDate(info.CreationDate),
      modified: parsePdfDate(info.ModDate),
      xmp_created: xmp.CreateDate || null,
      xmp_modified: xmp.ModifyDate || null,
      xmp_metadata: xmp.MetadataDate || null,
      producer: info.Producer || null,
      creator: info.Creator || null,
      author: info.Author || null,
      title: info.Title || null,
    },
  };
}

export default {
  async fetch(request) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders(request) });
    }
    const target = new URL(request.url).searchParams.get("url");
    if (!target) return json({ error: "missing ?url= parameter" }, 400, request);
    if (!/^https?:\/\//i.test(target)) {
      return json({ error: "url must start with http:// or https://" }, 400, request);
    }
    let host;
    try { host = new URL(target).hostname; }
    catch (e) { return json({ error: "invalid url" }, 400, request); }
    if (isBlockedHost(host)) {
      return json({ error: "refusing to fetch a private/internal address" }, 400, request);
    }
    try {
      return json(await inspect(target), 200, request);
    } catch (e) {
      return json({ url: target, error: String(e && e.message || e) }, 200, request);
    }
  },
};
