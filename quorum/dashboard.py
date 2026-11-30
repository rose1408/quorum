"""Local read-only research dashboard. Never bind to a public interface."""
from __future__ import annotations

import argparse
import html
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from contextlib import closing
from urllib.parse import urlsplit,parse_qs
from .dashboard_pages import PAGES,page_data,render_page,nav


def snapshot(path):
    # Read-only mode; no schema creation or accidental blank database.
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        count = lambda table: db.execute("SELECT count(*) FROM " + table).fetchone()[0]
        research = db.execute("SELECT id,symbol,cutoff,evidence FROM research ORDER BY id DESC LIMIT 50").fetchall()
        candidates = []
        for ident,symbol,cutoff,raw in research:
            e = json.loads(raw)
            forward = db.execute("SELECT evidence FROM forward_evidence WHERE candidate_id=? ORDER BY rowid DESC LIMIT 1",
                                 (ident,)).fetchone()
            suspended = db.execute("SELECT 1 FROM suspended_candidates WHERE candidate_id=?", (ident,)).fetchone()
            candidates.append({"id": ident, "symbol": symbol, "cutoff": cutoff, "family": e.get("family"),
                               "exam_passed": e.get("exam_passed", False), "adaptation": e.get("adaptation"),
                               "forward": json.loads(forward[0]) if forward else None,
                               "suspended": bool(suspended)})
        return {"orders_enabled": False, "research": count("research"), "forward": count("forward_evidence"),
                "paper": count("paper_outcomes"), "errors": count("errors"), "candidates": candidates,
                "last_cycles": db.execute("SELECT symbol,updated,state FROM worker_status ORDER BY symbol").fetchall()}


def render(data):
    esc = lambda x: html.escape(str(x))
    tiles = "".join(f"<section><small>{esc(k)}</small><h2>{data[k]}</h2></section>" for k in ("research","forward","paper","errors"))
    rows = "".join("<tr>" + "".join("<td>"+esc(x)+"</td>" for x in
        (c["id"],c["symbol"],c["family"] or "None",c["exam_passed"],
         "Suspended" if c["suspended"] else (c["forward"] or {}).get("status","No forward evidence"),
         (c["adaptation"] or {}).get("mode","Not recorded")))+"</tr>" for c in data["candidates"])
    workers = "".join("<li>"+esc(s)+" — "+esc(state)+" · last cycle UTC epoch "+esc(t)+"</li>"
                      for s,t,state in data["last_cycles"])
    return """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Quorum AI · Research</title><style>body{margin:0;background:#101b2d;color:#e4ecf4;font:16px system-ui;padding:clamp(16px,4vw,48px)}
h1{color:#78e0ed}small{color:#b3c4d5}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:12px}
section{background:#1b2b43;padding:16px;border:1px solid #354962;border-radius:10px}table{border-collapse:collapse;width:100%}
td,th{text-align:left;padding:12px;border-bottom:1px solid #354962}.scroll{overflow:auto}p{color:#b3c4d5}</style>
<h1>QUORUM AI</h1><p>Research command center · Read only · Orders disabled</p><main>""" + tiles + """</main>
<h2>Research candidates</h2><div class="scroll"><table><thead><tr><th>ID</th><th>Market</th><th>Family</th>
<th>Historical exam</th><th>Forward / paper status</th><th>Search policy</th></tr></thead><tbody>""" + (rows or '<tr><td colspan="6">No research recorded</td></tr>') + """</tbody></table></div>
<h2>Worker observations</h2><p>Last recorded cycles, not proof of a running process.</p><ul>""" + (workers or "<li>No worker cycles recorded</li>") + """</ul>
<p>Historical and simulated evidence is not real trading performance.</p></html>"""


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default="quorum.sqlite3")
    p.add_argument("--port", type=int, default=8766)
    a = p.parse_args(argv)
    if not 1024 <= a.port <= 65535:
        p.error("invalid local port")
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if len(self.path)>2048:
                self.send_error(414)
                return
            try:
                url=urlsplit(self.path)
                if url.scheme or url.netloc:
                    raise ValueError("absolute URL forbidden")
                route=url.path
                params=parse_qs(url.query,max_num_fields=4)
                search=params.get("q",[""])[0]
                if len(search)>100 or set(params)-{"q"}:
                    raise ValueError("invalid search")
            except ValueError:
                self.send_error(400)
                return
            if route not in ("/", "/api/status") and route.lstrip("/") not in PAGES:
                self.send_error(404)
                return
            # Prevent arbitrary Host headers and DNS rebinding.
            if self.headers.get("Host") not in (f"127.0.0.1:{a.port}", f"localhost:{a.port}"):
                self.send_error(403)
                return
            try:
                page = route.lstrip("/")
                if page in PAGES and page != "dashboard":
                    body = render_page(page,page_data(a.db,page),search).encode()
                else:
                    data = snapshot(a.db)
                    body = (json.dumps(data, allow_nan=False) if route == "/api/status" else
                            render(data).replace("<main>",nav()+"<main>",1)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json" if route == "/api/status" else "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
                self.end_headers()
                self.wfile.write(body)
            except (sqlite3.Error, ValueError, KeyError):
                self.send_error(503, "Research database unavailable")
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"Quorum local dashboard: http://127.0.0.1:{a.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
