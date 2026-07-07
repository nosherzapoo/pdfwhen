// Tests for the Cloudflare Worker port. Runs in Node (fetch/Request/Response are
// global in Node 18+), so the handler is exercised end-to-end without Cloudflare.
//   node test_worker.mjs
import worker, { parsePdfDate, parseHttpDate, extractInfo, extractXmp, isBlockedHost } from "./worker.js";

let fails = 0;
function eq(got, want, msg) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log((ok ? "ok   " : "FAIL ") + msg + (ok ? "" : `  got=${JSON.stringify(got)} want=${JSON.stringify(want)}`));
  if (!ok) fails++;
}
function truthy(v, msg) { const ok = !!v; console.log((ok ? "ok   " : "FAIL ") + msg); if (!ok) fails++; }

// --- pure functions (offline) ---
eq(parsePdfDate("D:20230115120000+05'30'"), "2023-01-15T12:00:00+05:30", "pdf date with offset");
eq(parsePdfDate("D:20240410211143Z"), "2024-04-10T21:11:43Z", "pdf date UTC Z");
truthy(parsePdfDate("D:20070223175637")?.startsWith("2007-02-23T17:56:37"), "pdf date no tz");
eq(parsePdfDate(""), null, "pdf date empty");
eq(parsePdfDate(null), null, "pdf date null");
eq(parseHttpDate("Mon, 27 Aug 2007 17:15:36 GMT"), "2007-08-27T17:15:36.000Z", "http date");
eq(parseHttpDate(null), null, "http date null");
eq(extractInfo("/Producer(pdfTeX)/CreationDate(D:20240410211143Z)").CreationDate, "D:20240410211143Z", "info CreationDate");
eq(extractInfo("/Producer(pdfTeX)").Producer, "pdfTeX", "info Producer");
eq(extractXmp("<xmp:ModifyDate>2024-04-10T21:11:43Z</xmp:ModifyDate>").ModifyDate, "2024-04-10T21:11:43Z", "xmp tag");
eq(extractXmp('xmp:CreateDate="2023-01-01T00:00:00+00:00"').CreateDate, "2023-01-01T00:00:00+00:00", "xmp attr");

// --- SSRF host guard ---
for (const h of ["localhost", "127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254",
                 "172.16.0.1", "foo.local", "[::1]"])
  truthy(isBlockedHost(h), "blocks private host " + h);
for (const h of ["example.com", "arxiv.org", "8.8.8.8", "173.194.1.1"])
  truthy(!isBlockedHost(h), "allows public host " + h);

// --- full handler against real PDFs (network) ---
async function call(url, origin) {
  const headers = origin ? { Origin: origin } : {};
  const res = await worker.fetch(new Request("https://w/?url=" + encodeURIComponent(url), { headers }));
  return { status: res.status, body: await res.json(),
           cors: res.headers.get("access-control-allow-origin") };
}

const cases = [
  ["https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf",
   d => truthy(d.is_pdf && d.http.last_modified && d.document.created, "dummy.pdf: has http + document dates")],
  ["https://arxiv.org/pdf/1706.03762",
   d => truthy(d.is_pdf && d.document.modified && d.document.producer, "arxiv: modified + producer")],
];

for (const [url, check] of cases) {
  try {
    const { status, body, cors } = await call(url, "https://nosherzapoo.github.io");
    eq(cors, "https://nosherzapoo.github.io", "CORS echoes allowed origin for " + url.slice(0, 34));
    eq(status, 200, "HTTP 200 for " + url.slice(0, 40));
    check(body);
    console.log("     ->", JSON.stringify({ last_modified: body.http.last_modified,
      created: body.document.created, modified: body.document.modified,
      producer: body.document.producer }));
  } catch (e) { console.log("FAIL network " + url + " : " + e.message); fails++; }
}

// CORS locks to the allowed origin for a disallowed caller
const evil = await call("https://arxiv.org/pdf/1706.03762", "https://evil.example");
eq(evil.cors, "https://nosherzapoo.github.io", "CORS does not echo a disallowed origin");

// error handling
const bad = await call("not-a-url");
eq(bad.body.error, "url must start with http:// or https://", "rejects bad url");
const priv = await call("http://169.254.169.254/latest/meta-data/");
eq(priv.body.error, "refusing to fetch a private/internal address", "blocks SSRF target");

console.log(fails ? `\n${fails} FAILED` : "\nALL PASS");
process.exit(fails ? 1 : 0);
