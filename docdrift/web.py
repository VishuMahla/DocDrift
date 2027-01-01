"""A tiny local-only, read-only browser dashboard for document search."""
from dataclasses import asdict
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from urllib.parse import parse_qs, urlsplit
from .index import KnowledgeIndex

STYLE = """
:root{font:16px system-ui;color:#132238;background:#f5f7fa}
body{max-width:900px;margin:0 auto;padding:38px 22px 80px}
header{border-bottom:1px solid #c8d2df;padding-bottom:20px;margin-bottom:28px}
.badge{background:#e1f3ed;padding:6px 12px;border-radius:5px;color:#22644e;font-size:.8rem}
h1{font-size:2.6rem;letter-spacing:-.05em;margin:15px 0 4px}
p{line-height:1.6;color:#4a596d}form{display:flex;gap:10px;flex-wrap:wrap}
input{flex:1;min-width:220px;font:inherit;padding:12px;border:1px solid #a2b7cb;border-radius:5px}
button{background:#193654;color:white;font:inherit;border:0;border-radius:5px;padding:12px 20px}
article{background:white;padding:18px 22px;border:1px solid #d4dce7;border-radius:8px;margin:12px 0}
h2{font-size:1.15rem;margin:5px 0}small{color:#53687b}code{font-size:.85rem}
"""


def render_page(query, hits, stats):
    cards = "".join(
        '<article><small>' + escape(h.path) + f' · chunk {h.ordinal}</small>'
        + '<h2>' + escape(h.heading) + '</h2><p>' + escape(h.excerpt)
        + '</p><small>Lexical score: ' + f'{h.score:.4f}</small></article>'
        for h in hits
    )
    if query and not cards:
        cards = '<p>No matching text. Try another phrase.</p>'
    if not query:
        cards = '<p>Try “VPN”, “leave request”, or “access approval”.</p>'
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>DocDrift · local knowledge search</title><style>{STYLE}</style><body>
<header><span class="badge">LOCAL ONLY · LEXICAL RETRIEVAL</span>
<h1>DocDrift</h1><p>Search a version-aware document index, with traceable source chunks.</p>
<small>{stats['documents']} documents · {stats['chunks']} chunks</small></header>
<form action="/" method="get"><input name="q" aria-label="Search your indexed documents"
value="{escape(query,quote=True)}" placeholder="Search the knowledge base..." maxlength="500">
<button>Search</button></form>{cards}
<p><small>No LLM, external API or personal data is required. JSON endpoint: <code>/api/search?q=VPN</code></small></p>
</body></html>"""


def handler_for(database):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlsplit(self.path)
            if parsed.path not in ("/", "/api/search"):
                self.send_error(404)
                return
            q = parse_qs(parsed.query).get("q", [""])[0][:500]
            with KnowledgeIndex(database) as index:
                hits = index.search(q)
                stats = index.stats()
            if parsed.path == "/api/search":
                content = json.dumps([asdict(h) for h in hits], ensure_ascii=False)
                kind = "application/json"
            else:
                content = render_page(q, hits, stats)
                kind = "text/html"
            data = content.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):
            # Do not log queries to console.
            return

    return Handler


def serve(database, port=8000):
    with ThreadingHTTPServer(("127.0.0.1", port), handler_for(database)) as server:
        print(f"DocDrift running at http://127.0.0.1:{server.server_port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
