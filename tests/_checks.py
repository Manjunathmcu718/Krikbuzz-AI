"""Shared URL and response checks for the two command-line verifiers."""

from urllib.parse import urlsplit

MATCH = "/api/matches/demo"


class Failure(Exception):
    """A safe diagnostic that never contains credentials or a raw HTTP body."""


def require(condition, message):
    if not condition:
        raise Failure(message)


def diagnostic(error):
    if isinstance(error, BaseExceptionGroup):
        return diagnostic(error.exceptions[0])
    if isinstance(error, Failure):
        return str(error)
    if isinstance(error, TimeoutError):
        return "Timed out waiting for the server"
    return type(error).__name__


def base_urls(value, *, websocket=False):
    url = urlsplit(value.strip())
    schemes = {"http", "https", "ws", "wss"} if websocket else {"http", "https"}
    require(url.scheme in schemes and url.hostname and url.username is None
            and not url.query and not url.fragment,
            "Supply a base URL without credentials, query or fragment")
    path = url.path.rstrip("/")
    if websocket:
        path = path.removesuffix("/ws")
    http, ws = ("https", "wss") if url.scheme in {"https", "wss"} else ("http", "ws")
    root = url.netloc + path
    return f"{http}://{root}", f"{ws}://{root}/ws"


def demo_match(response):
    require(response.status_code == 200, f"GET /api/matches returned HTTP {response.status_code}")
    matches = response.json()
    require(isinstance(matches, list), "Expected a match array")
    match = next((m for m in matches if m.get("id") == "demo"), None)
    require(match is not None, "Missing demo match")
    seq = match.get("scoreboard", {}).get("last_seq")
    require(type(seq) is int and seq >= 0, "Missing or invalid scoreboard.last_seq")
    return match
