"""Pannello web del banco: API HTTP locale e file statici (contratto, sez. 9).

Solo libreria standard. Il pannello legge e modifica il modello in memoria: non e' un client Modbus
e non apre connessioni verso l'esterno. Difese: Host ammessi, POST solo JSON con X-Omni-Lab, corpo
piccolo, nessun CORS, percorsi statici chiusi nella cartella static/."""
import json
import mimetypes
import re
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs

from .errors import LabError

STATIC = Path(__file__).with_name("static")
MAX_BODY = 4096
ALLOWED_HOSTS = ("127.0.0.1", "localhost", "[::1]")

CSP = ("default-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
       "object-src 'none'")

# errori del modello -> stato HTTP (400 di default, 404 per "non esiste")
_STATUS = {"unknown_device": 404, "unknown_point": 404, "unknown_fault": 404}

_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
          ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
          ".svg": "image/svg+xml", ".ttf": "font/ttf", ".woff2": "font/woff2",
          ".txt": "text/plain; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon"}

_ID = r"(\d{1,3})"
_KEY = r"([a-z][a-z0-9_]{0,63})"
_POST_ROUTES = (
    (re.compile(rf"^/api/devices/{_ID}/points/{_KEY}$"), "point"),
    (re.compile(rf"^/api/devices/{_ID}/force/{_KEY}$"), "force"),
    (re.compile(rf"^/api/devices/{_ID}/faults/{_KEY}$"), "fault"),
    (re.compile(rf"^/api/devices/{_ID}/online$"), "online"),
    (re.compile(rf"^/api/devices/{_ID}/reset$"), "reset_one"),
    (re.compile(r"^/api/reset$"), "reset_all"),
)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False  # una connessione ferma non deve bloccare stop()

    def handle_error(self, request, client_address):
        pass  # client che chiude a meta': niente rumore su stderr


def _host_ok(value) -> bool:
    """Host (con o senza porta) tra quelli ammessi: protezione dal DNS rebinding."""
    if not value:
        return False
    value = value.strip().lower()
    if value.startswith("["):
        host, _, rest = value.partition("]")
        host += "]"
        port = rest[1:] if rest.startswith(":") else rest
        if rest and not rest.startswith(":"):
            return False
    else:
        host, _, port = value.partition(":")
    if port and not port.isdigit():
        return False
    return host in ALLOWED_HOSTS


def _origin_ok(origin) -> bool:
    if origin is None:
        return True
    parts = urlsplit(origin)
    host = parts.netloc
    return parts.scheme in ("http",) and _host_ok(host)


def _make_handler(bench):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "OmniLab"
        sys_version = ""
        timeout = 15

        def log_message(self, *args):
            pass  # log delle richieste spento

        # --- risposta ---
        def _headers(self, status, ctype, length, extra=None, close=False):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            if self.path.split("?", 1)[0].startswith("/api/"):
                self.send_header("Cache-Control", "no-store")
            else:
                self.send_header("Cache-Control", "no-cache")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            if close:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()

        def _send(self, status, body: bytes, ctype, extra=None, close=False):
            self._headers(status, ctype, len(body), extra, close)
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status, obj, extra=None, close=False):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8", extra, close)

        def _error(self, status, kind, message, extra=None, close=False):
            self._json(status, {"error": kind, "message": message}, extra, close)

        def send_error(self, code, message=None, explain=None):
            # errori di protocollo del modulo standard: stessa forma JSON
            try:
                text = message or HTTPStatus(code).phrase
                self._error(code, "bad_request", text, close=True)
            except Exception:
                pass

        # --- difese comuni ---
        def _guard(self) -> bool:
            if not _host_ok(self.headers.get("Host")):
                self._error(403, "forbidden", "Host non ammesso", close=True)
                return False
            return True

        # --- GET ---
        def do_GET(self):
            self._get()

        def do_HEAD(self):
            self._get()

        def _get(self):
            if not self._guard():
                return
            parts = urlsplit(self.path)
            path = parts.path
            if path.startswith("/api/"):
                return self._api_get(path, parse_qs(parts.query))
            if path == "/":
                return self._static("index.html")
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):])
            self._error(404, "not_found", "Percorso non trovato")

        def _api_get(self, path, query):
            try:
                if path == "/api/health":
                    return self._json(200, {"ok": True})
                if path == "/api/state":
                    return self._json(200, bench.snapshot())
                if path == "/api/events":
                    raw = query.get("after", ["0"])[0]
                    if not raw.isdigit() or len(raw) > 12:
                        raise LabError("bad_request", "'after' deve essere un numero intero")
                    return self._json(200, bench.events(int(raw)))
                if path == "/api/bench/export":
                    body = json.dumps(bench.export_bench(), ensure_ascii=False, indent=2).encode("utf-8")
                    return self._send(200, body, "application/json; charset=utf-8",
                                      {"Content-Disposition": 'attachment; filename="banco.json"'})
            except LabError as exc:
                return self._lab_error(exc)
            self._error(404, "not_found", "Percorso non trovato")

        def _static(self, rel):
            rel = unquote(rel)
            segments = rel.split("/")
            if (not rel or "\0" in rel or "\\" in rel or rel.startswith("/")
                    or any(s in ("", ".", "..") or s.startswith(".") for s in segments)):
                return self._error(404, "not_found", "File non trovato")
            base = STATIC.resolve()
            try:
                target = (base / rel).resolve()
                target.relative_to(base)
            except (ValueError, OSError):
                return self._error(404, "not_found", "File non trovato")
            if not target.is_file():
                return self._error(404, "not_found", "File non trovato")
            ctype = _TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] \
                or "application/octet-stream"
            if target.name.startswith("LICENSE"):
                ctype = "text/plain; charset=utf-8"
            self._send(200, target.read_bytes(), ctype)

        # --- POST ---
        def do_POST(self):
            if not self._guard():
                return
            path = urlsplit(self.path).path
            action = None
            for rx, name in _POST_ROUTES:
                m = rx.match(path)
                if m:
                    action = (name, m.groups())
                    break
            if action is None:
                if path.startswith("/api/") or path == "/" or path.startswith("/static/"):
                    return self._error(404 if path.startswith("/api/") else 405,
                                       "not_found" if path.startswith("/api/") else "method_not_allowed",
                                       "Percorso non trovato" if path.startswith("/api/") else "Metodo non ammesso",
                                       close=True)
                return self._error(404, "not_found", "Percorso non trovato", close=True)
            ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if ctype != "application/json":
                return self._error(415, "unsupported_media_type", "Serve Content-Type: application/json",
                                   close=True)
            if self.headers.get("X-Omni-Lab") != "1" or not _origin_ok(self.headers.get("Origin")):
                return self._error(403, "forbidden", "Richiesta non ammessa", close=True)
            if self.headers.get("Transfer-Encoding"):
                return self._error(400, "bad_request", "Corpo senza Content-Length non ammesso", close=True)
            length = self.headers.get("Content-Length", "0")
            if not length.isdigit():
                return self._error(400, "bad_request", "Content-Length non valido", close=True)
            if int(length) > MAX_BODY:
                return self._error(413, "payload_too_large", f"Corpo oltre {MAX_BODY} byte", close=True)
            raw = self.rfile.read(int(length)) if int(length) else b""
            try:
                try:
                    body = json.loads(raw.decode("utf-8")) if raw.strip() else {}
                except (ValueError, UnicodeDecodeError):
                    raise LabError("bad_request", "Il corpo non e' JSON valido")
                if not isinstance(body, dict):
                    raise LabError("bad_request", "Il corpo deve essere un oggetto JSON")
                self._run(action[0], action[1], body)
            except LabError as exc:
                self._lab_error(exc)
            except Exception:
                self._error(500, "internal", "Errore interno del banco")

        def _run(self, name, args, body):
            if name == "reset_all":
                bench.reset()
                return self._json(200, {"ok": True})
            unit = int(args[0])
            if name == "reset_one":
                bench.reset(unit)
            elif name == "online":
                bench.set_online(unit, body.get("online"))
            elif name == "fault":
                bench.arm_fault(unit, args[1], body.get("armed"))
            elif name == "point":
                bench.set_point(unit, args[1], self._int(body, "value"))
            elif name == "force":
                if "value" not in body:
                    raise LabError("bad_request", "Manca 'value'")
                value = body["value"]
                bench.force(unit, args[1], None if value is None else self._int(body, "value"))
            self._json(200, {"ok": True})

        @staticmethod
        def _int(body, key):
            if key not in body:
                raise LabError("bad_request", f"Manca '{key}'")
            v = body[key]
            if isinstance(v, bool) or not isinstance(v, int):
                raise LabError("illegal_value", f"'{key}' deve essere un numero intero")
            return v

        def _lab_error(self, exc):
            self._error(_STATUS.get(exc.kind, 400), exc.kind, exc.message)

        # altri metodi: JSON 405 senza CORS
        def _no(self):
            self._error(405, "method_not_allowed", "Metodo non ammesso", {"Allow": "GET, POST"}, close=True)

        do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _no

    return Handler


class PanelServer:
    """Pannello HTTP in un thread. start() torna quando ascolta; stop() e' idempotente."""

    def __init__(self, bench, host="127.0.0.1", port=8080):
        self.bench = bench
        self.host = host
        self.port = port
        self._httpd = None
        self._thread = None

    def start(self):
        if self._httpd is not None:
            return
        server_cls = _Server
        if ":" in self.host:  # indirizzo IPv6
            server_cls = type("_Server6", (_Server,), {"address_family": __import__("socket").AF_INET6})
        self._httpd = server_cls((self.host, self.port), _make_handler(self.bench))
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, kwargs={"poll_interval": 0.1},
                                        name="omni-lab-web", daemon=True)
        self._thread.start()

    def stop(self):
        httpd, thread = self._httpd, self._thread
        self._httpd = self._thread = None
        if httpd is None:
            return
        httpd.shutdown()
        httpd.server_close()
        if thread is not None:
            thread.join(timeout=5)
