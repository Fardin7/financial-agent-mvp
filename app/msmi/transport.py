"""Bounded HTTP transport for fixed, documented provider hosts."""
from copy import deepcopy
from hashlib import sha256
import json
from threading import Lock
from time import monotonic, sleep
from urllib.parse import urlsplit
import httpx
from ..research_sources import SourceError

HOSTS = {"www.federalreserve.gov", "api.stlouisfed.org", "api.quiverquant.com", "api.unusualwhales.com", "whalewisdom.com", "www.sec.gov", "data.sec.gov", "raw.githubusercontent.com"}
_cache, _blocked, _next = {}, {}, {}
_lock = Lock()


def request(url, headers=None, params=None, *, text=False, ttl=300):
    host = urlsplit(url).hostname
    if urlsplit(url).scheme != "https" or host not in HOSTS:
        raise SourceError("access_denied", "Unregistered data host")
    if host == "raw.githubusercontent.com" and urlsplit(url).path != "/cisagov/kev-data/develop/known_exploited_vulnerabilities.json":
        raise SourceError("access_denied", "Only the registered official CISA catalog is allowed")
    # Key includes credentials only as a digest, never as a logged/stored value.
    key = sha256(json.dumps([url, headers or {}, params or {}], sort_keys=True).encode()).hexdigest()
    with _lock:
        if monotonic() < _blocked.get(host, 0):
            raise SourceError("circuit_open", "Provider temporarily paused after an access failure or rate limit.")
        if key in _cache and monotonic() < _cache[key][0]:
            return deepcopy(_cache[key][1])
        spacing = 3.1 if host == "whalewisdom.com" else 0.3
        wait = max(0, _next.get(host, 0) - monotonic())
        _next[host] = monotonic() + wait + spacing
    sleep(wait)
    for attempt in range(2):
        try:
            with httpx.stream("GET", url, headers=headers, params=params, timeout=8, follow_redirects=False) as response:
                if response.status_code in (401, 403, 429):
                    with _lock:
                        _blocked[host] = monotonic() + 300
                    raise SourceError("rate_limited" if response.status_code == 429 else "access_denied", "Provider denied access or reached its request limit.")
                if response.status_code != 200:
                    if response.status_code >= 500 and attempt == 0:
                        sleep(0.5)
                        continue
                    raise SourceError("unavailable", f"Provider returned HTTP {response.status_code}.")
                body = bytearray()
                started = monotonic()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > 5_000_000 or monotonic() - started > 15:
                        raise SourceError("unavailable", "Provider response exceeds size/time bounds.")
                payload = body.decode("utf-8-sig") if text else json.loads(body)
                with _lock:
                    if len(_cache) > 100:
                        _cache.clear()
                    _cache[key] = (monotonic() + ttl, payload)
                return deepcopy(payload)
        except httpx.HTTPError:
            if attempt == 0:
                sleep(0.5)
                continue
            raise SourceError("unavailable", "Provider connection failed.") from None
        except (ValueError, UnicodeError):
            raise SourceError("invalid_data", "Provider response is invalid.") from None
