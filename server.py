"""
Solb IDE server.

Usage:
    python server.py            # then open http://localhost:8000
    python server.py 9000       # use another port

It serves the IDE files (index.html, css/, js/) and exposes one API endpoint,
POST /analyze, which runs lexer.py and parser.py on the source text sent by the
editor and returns everything the IDE shows as JSON. Standard library only.
"""

import json
import os
import sys
import threading
import webbrowser
from dataclasses import asdict
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from lexer import build_trace
from solb_parser import analyze, token_category
ROOT = os.path.dirname(os.path.abspath(__file__))
MAX_BODY = 2 * 1024 * 1024          # refuse sources bigger than 2 MB

# True: the IDE reports only the first error in the program. Fix it and the
# next one shows up on the next analysis. False: report every error at once.
ONE_ERROR_AT_A_TIME = True


def node_to_dict(node):
    return {
        "label": node.label,
        "text": node.text,
        "line": node.line,
        "col": node.col,
        "children": [node_to_dict(c) for c in node.children],
    }


def analyze_source(src):
    """Run lexer + parser and return one JSON-ready dictionary."""
    result = analyze(src, first_error_only=ONE_ERROR_AT_A_TIME)

    tokens = [{"line": t.line, "col": t.col, "length": len(t.lexeme),
               "type": t.type, "category": token_category(t),
               "lexeme": t.lexeme} for t in result.tokens]

    comments = []
    for kind, start, end, _tok_type, msg in result.segs:
        if kind == "comment" and msg is None:
            line, col = result.lc(start)
            comments.append({"line": line, "col": col, "length": end - start})

    return {
        "tokens": tokens,
        "comments": comments,
        "trace": build_trace(src, result.segs, result.lc),
        "diagnostics": [asdict(d) for d in result.diagnostics],
        "more_errors": result.hidden_errors > 0,
        "tree": node_to_dict(result.tree),
    }


class IDEHandler(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "application/javascript",
        ".css": "text/css",
        ".html": "text/html",
    }

    def end_headers(self):
        # Always reload files while the team edits them.
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/analyze":
            self._send_json(404, {"error": "unknown endpoint"})
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            if size > MAX_BODY:
                self._send_json(413, {"error": "source too large"})
                return
            payload = json.loads(self.rfile.read(size).decode("utf-8"))
            source = payload.get("source", "")
            if not isinstance(source, str):
                raise ValueError("'source' must be a string")
            self._send_json(200, analyze_source(source))
        except Exception as exc:               # never crash the server
            self._send_json(400, {"error": f"{type(exc).__name__}: {exc}"})

    def log_message(self, fmt, *args):
        pass                                    # keep the terminal quiet


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port),
                                     partial(IDEHandler, directory=ROOT))
    except OSError:
        print(f"Port {port} is already in use. Try: python server.py {port + 1}")
        return 1
    url = f"http://localhost:{port}"
    print(f"Solb IDE running at {url}  (press Ctrl+C to stop)")
    threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
