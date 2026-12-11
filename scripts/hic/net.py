"""Polite HTTP client: per-host rate limiting, retries with back-off, local response cache."""

from __future__ import annotations

import hashlib
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import config

log = logging.getLogger("hic.net")


class PoliteClient:
    """Fetch URLs while respecting a minimum delay per host.

    Responses are cached on disk (``.cache/api``) keyed by the full URL so that
    repeated development runs do not hit the external APIs again.
    """

    def __init__(self, use_cache: bool = True, cache_ttl_hours: float = config.CACHE_TTL_HOURS):
        self.use_cache = use_cache
        self.cache_ttl_s = cache_ttl_hours * 3600
        self._last_request: dict[str, float] = {}
        self.delays = {
            "export.arxiv.org": config.ARXIV_MIN_DELAY_S,
            "inspirehep.net": config.INSPIRE_MIN_DELAY_S,
        }
        self.stats = {"network": 0, "cache": 0}
        if use_cache:
            config.CACHE_DIR.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ cache
    def _cache_path(self, url: str) -> Path:
        h = hashlib.sha256(url.encode()).hexdigest()[:32]
        return config.CACHE_DIR / f"{h}.json"

    def _cache_get(self, url: str) -> str | None:
        if not self.use_cache:
            return None
        p = self._cache_path(url)
        if not p.exists():
            return None
        try:
            blob = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if time.time() - blob.get("t", 0) > self.cache_ttl_s:
            return None
        return blob["body"]

    def _cache_put(self, url: str, body: str) -> None:
        if self.use_cache:
            self._cache_path(url).write_text(
                json.dumps({"url": url, "t": time.time(), "body": body}), encoding="utf-8")

    # --------------------------------------------------------------- requests
    def _throttle(self, host: str) -> None:
        delay = self.delays.get(host, 1.0)
        elapsed = time.monotonic() - self._last_request.get(host, 0.0)
        if elapsed < delay:
            time.sleep(delay - elapsed)
        self._last_request[host] = time.monotonic()

    def get(self, url: str, params: dict | None = None, accept: str = "*/*") -> str:
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        cached = self._cache_get(url)
        if cached is not None:
            self.stats["cache"] += 1
            log.debug("cache hit %s", url)
            return cached

        host = urllib.parse.urlparse(url).netloc
        last_err: Exception | None = None
        for attempt in range(1, config.HTTP_MAX_RETRIES + 1):
            self._throttle(host)
            req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT, "Accept": accept})
            try:
                log.info("GET %s", url if len(url) < 160 else url[:157] + "...")
                with urllib.request.urlopen(req, timeout=config.HTTP_TIMEOUT_S) as resp:
                    body = resp.read().decode("utf-8", errors="replace")
                self.stats["network"] += 1
                self._cache_put(url, body)
                return body
            except urllib.error.HTTPError as e:
                last_err = e
                if e.code in (429, 500, 502, 503, 504):
                    retry_after = e.headers.get("Retry-After")
                    wait = float(retry_after) if retry_after and retry_after.isdigit() else 5 * attempt ** 2
                    log.warning("HTTP %s from %s, retrying in %.0fs", e.code, host, wait)
                    time.sleep(wait)
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last_err = e
                wait = 5 * attempt ** 2
                log.warning("Network error %s, retrying in %.0fs", e, wait)
                time.sleep(wait)
        raise RuntimeError(f"Failed to fetch {url}: {last_err}")

    def invalidate(self, url: str, params: dict | None = None) -> None:
        """Drop a cached response (e.g. arXiv sometimes returns an empty page under load)."""
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        p = self._cache_path(url)
        if p.exists():
            p.unlink()

    def get_json(self, url: str, params: dict | None = None) -> dict:
        return json.loads(self.get(url, params, accept="application/json"))
