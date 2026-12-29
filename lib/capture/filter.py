"""
What the capture browser may reach. The owner types the link, so it can point at this computer, the home network or a
cloud's own address, and a public page can redirect there. Playwright's request blocking misses redirects, so every
connection goes through this small proxy: it looks a name up once, refuses anything that is not a public address, and
connects to exactly the address it checked (a second lookup could give another answer).
"""
import ipaddress
import re
import select
import socket
import socketserver
import threading
from urllib.parse import urlsplit

MAX_BYTES = 40_000_000                 # one capture
MAX_REQUESTS = 800                     # desktop and phone together
PORTS = (80, 443)
_NAT64 = ipaddress.ip_network("64:ff9b::/96")      # carries an IPv4 address that may be private


class LinkProblem(Exception):
    """The site could not be used. `reason` is one of REASONS."""

    def __init__(self, reason: str):
        super().__init__(REASONS[reason])
        self.reason = reason


REASONS = {
    "bad_link": "That link is not a normal web address.",
    "private_address": "That link does not lead to a public website.",
    "not_found": "That web address does not exist.",
    "missing": "That page does not exist on the site.",
    "certificate": "That site's security certificate is not valid, so FORGE did not open it.",
    "unreachable": "That site did not answer.",
    "timeout": "That site took too long to open.",
    "broken": "That site has an error of its own right now.",
    "too_big": "That page is too big for FORGE to read.",
    "blocked": "That site does not let FORGE in.",
    "robot_check": "That site asks visitors to prove they are human, so FORGE stopped there.",
    "not_allowed": "The owner of that site does not allow programs like FORGE to read it.",
    "login": "That page asks for a login or private details, and FORGE never follows such pages.",
    "phone": "That site asks for a phone number or email before it shows anything.",
    "payment": "That page asks for a payment.",
    "age": "That site asks visitors to confirm their age.",
    "popup": "A popup covers that site, and FORGE could not get past it.",
    "not_a_page": "That link is a file, not a web page.",
    "blank": "That page stayed empty.",
    "not_a_site": "That address shows no real website, only a notice.",
    "refused": "FORGE does not follow this kind of site (banks, payments, government, adult or gambling).",
    "reader": "FORGE opened the site but could not describe it.",
}


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast and not (ip.version == 6 and ip in _NAT64)


def check_link(link: str) -> str:
    """The link as a full address. The browser opens file: links without asking the proxy, so the type is checked here,
    before every visit."""
    link = link.strip().strip("<>\"'").rstrip(".,;!?)")
    if not re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", link, re.I):
        link = "https://" + link.lstrip("/")
    try:
        parts = urlsplit(link)
        port = parts.port
    except ValueError:
        raise LinkProblem("bad_link") from None
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise LinkProblem("bad_link")
    if port not in (None, *PORTS):
        raise LinkProblem("private_address")
    return link


def _lookup(host: str, port: int) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


class _Handler(socketserver.StreamRequestHandler):
    rbufsize = 0                       # a buffered reader would swallow the start of a request's body
    timeout = 30

    def _refuse(self, host: str, reason: str) -> None:
        self.server.refused[host] = reason
        self.wfile.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

    def handle(self) -> None:
        try:
            self._serve()
        except (OSError, ValueError):
            pass                       # a closed or malformed connection: nothing was passed on

    def _serve(self) -> None:
        proxy: Filter = self.server
        first = self.rfile.readline(65536).decode("latin1").split()
        if len(first) != 3:
            return
        method, target, _ = first
        headers = []
        while (line := self.rfile.readline(65536)) not in (b"\r\n", b"\n", b""):
            headers.append(line)
        url = urlsplit("//" + target if method == "CONNECT" else target)
        host, port = url.hostname or "", url.port or (443 if method == "CONNECT" else 80)
        if proxy.full():
            return self._refuse(host, "too_big")
        if port not in PORTS or (method != "CONNECT" and url.scheme != "http"):
            return self._refuse(host, "private_address")
        try:
            addresses = proxy.lookup(host, port)
        except (OSError, UnicodeError):
            return self._refuse(host, "not_found")
        if not addresses or not all(is_public(a) for a in addresses):
            return self._refuse(host, "private_address")
        far = None
        for address in addresses[:3]:                      # the first may be IPv6 on a machine without it
            try:
                far = proxy.connect((address, port), 4)
                break
            except OSError:
                continue
        if far is None:
            return self._refuse(host, "unreachable")
        with far:
            if method == "CONNECT":
                self.wfile.write(b"HTTP/1.1 200 OK\r\n\r\n")
            else:
                kept = [h for h in headers if not h.lower().startswith((b"proxy-", b"connection:"))]
                path = (url.path or "/") + (f"?{url.query}" if url.query else "")
                far.sendall(f"{method} {path} HTTP/1.1\r\n".encode("latin1") + b"".join(kept) + b"Connection: close\r\n\r\n")
            near = self.connection
            while not proxy.full():
                ready, _, _ = select.select([near, far], [], [], 30)
                if not ready:
                    return
                for side in ready:
                    data = side.recv(65536)
                    if not data:
                        return
                    if side is far:
                        proxy.received += len(data)
                    (near if side is far else far).sendall(data)


class Filter(socketserver.ThreadingTCPServer):
    """`with Filter() as f:` runs the proxy at f.url. `refused` says why a host was turned away."""
    daemon_threads = True
    block_on_close = False

    def __init__(self, lookup=_lookup, connect=socket.create_connection, max_bytes: int = MAX_BYTES):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.lookup, self.connect, self.max_bytes = lookup, connect, max_bytes
        self.refused: dict[str, str] = {}
        self.rules: dict = {}                              # each site's robots.txt, read once
        self.received = self.requests = 0
        self.url = f"http://127.0.0.1:{self.server_address[1]}"

    def full(self) -> bool:
        return self.received > self.max_bytes or self.requests > MAX_REQUESTS

    def handle_error(self, request, client_address) -> None:
        pass                           # a visitor's browser closing early is no news

    def __enter__(self):
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.1}, name="capture-filter", daemon=True).start()
        return self

    def __exit__(self, *_):
        self.shutdown()
        self.server_close()
