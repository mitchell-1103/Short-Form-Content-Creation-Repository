"""Polite HTTP GET for asset APIs (Wikimedia Commons, Openverse, Pexels, ...).

Free APIs answer bursts with 429 "Too Many Requests" or a short 503. This
helper waits and tries again instead of failing the whole asset search:

- Retries on 429, 500, 502, 503, 504 and on dropped connections.
- Honors the server's Retry-After header (seconds or an HTTP date).
- Otherwise backs off exponentially with jitter: about 1, 2, 4, 8 ... seconds.
- Keeps a small gap between calls to the same host, so a loop of searches
  does not burst in the first place.
- Gives up after --tries attempts, or if the server asks for a wait longer
  than --max-wait seconds, with a clear error. It never retries other 4xx
  errors (a bad key or a missing file will not fix itself).

Use from Python:
    from polite_fetch import get_json, get_bytes
    data = get_json("https://commons.wikimedia.org/w/api.php", params={...})

Or from the shell (prints the body, or saves it with --out):
    python pipeline/polite_fetch.py "https://api.openverse.org/v1/images/?q=factory"
    python pipeline/polite_fetch.py URL --out assets/job-0001/photo.jpg

Wikimedia asks every client to send a descriptive User-Agent. The helper uses
WIKIMEDIA_USER_AGENT from the environment (.env) when it is set. Keys are never
printed: pass them in headers=, and error messages show the URL without its
query string.
"""

from __future__ import annotations

import argparse
import email.utils
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

RETRY_STATUS = {429, 500, 502, 503, 504}
DEFAULT_TRIES = 6
DEFAULT_BASE_DELAY = 1.0   # first backoff, in seconds
DEFAULT_MAX_WAIT = 120.0   # never sleep longer than this for one retry
MIN_HOST_GAP = 0.5         # seconds between calls to the same host
DEFAULT_UA = "ShortsAssetFinder/1.0 (stock-market Shorts pipeline)"

_last_call: dict[str, float] = {}


class FetchError(RuntimeError):
    """The request failed for good (not retryable, or out of tries)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _safe_url(url: str) -> str:
    """URL without query string or fragment, for messages (keys can sit in queries)."""
    p = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, "", ""))


def parse_retry_after(value: str | None, now: float | None = None) -> float | None:
    """Seconds to wait from a Retry-After header, or None if absent/unreadable."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    now = time.time() if now is None else now
    return max(0.0, when.timestamp() - now)


def backoff_delay(attempt: int, base: float = DEFAULT_BASE_DELAY, cap: float = DEFAULT_MAX_WAIT,
                  rng: random.Random | None = None) -> float:
    """Exponential backoff with full jitter: random in [base*2^(n-1)/2, base*2^(n-1)]."""
    r = rng or random
    top = min(cap, base * (2 ** (attempt - 1)))
    return top / 2 + r.random() * top / 2


def _default_headers() -> dict[str, str]:
    return {"User-Agent": os.environ.get("WIKIMEDIA_USER_AGENT") or DEFAULT_UA}


def _respect_host_gap(url: str, sleep) -> None:
    host = urllib.parse.urlsplit(url).netloc
    last = _last_call.get(host)
    if last is not None:
        wait = MIN_HOST_GAP - (time.monotonic() - last)
        if wait > 0:
            sleep(wait)
    _last_call[host] = time.monotonic()


def get_bytes(url: str, params: dict | None = None, headers: dict | None = None, *,
              tries: int = DEFAULT_TRIES, base_delay: float = DEFAULT_BASE_DELAY,
              max_wait: float = DEFAULT_MAX_WAIT, timeout: float = 30.0,
              opener=None, sleep=time.sleep, log=None) -> bytes:
    """GET a URL politely and return the body. Raises FetchError on failure."""
    if params:
        sep = "&" if urllib.parse.urlsplit(url).query else "?"
        url = url + sep + urllib.parse.urlencode(params)
    hdrs = {**_default_headers(), **(headers or {})}
    open_ = opener or urllib.request.urlopen
    log = log or (lambda msg: print(msg, file=sys.stderr))
    shown = _safe_url(url)
    last_err = "no attempt made"
    for attempt in range(1, max(1, tries) + 1):
        _respect_host_gap(url, sleep)
        retry_after = None
        try:
            with open_(urllib.request.Request(url, headers=hdrs), timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code not in RETRY_STATUS:
                raise FetchError(f"HTTP {e.code} from {shown}; not retrying", e.code) from e
            retry_after = parse_retry_after(e.headers.get("Retry-After") if e.headers else None)
            last_err = f"HTTP {e.code}"
            status = e.code
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            reason = getattr(e, "reason", e)
            last_err = f"connection error ({reason})"
            status = None
        if attempt >= tries:
            break
        wait = retry_after if retry_after is not None else backoff_delay(attempt, base_delay, max_wait)
        if wait > max_wait:
            raise FetchError(f"{last_err} from {shown}: server asks to wait {wait:.0f} s, "
                             f"more than the {max_wait:.0f} s limit; try again later", status)
        how = "Retry-After" if retry_after is not None else "backoff"
        log(f"{last_err} from {shown}; waiting {wait:.1f} s ({how}), try {attempt + 1} of {tries}")
        sleep(wait)
    raise FetchError(f"{last_err} from {shown} after {tries} tries; try again later",
                     status if last_err.startswith("HTTP") else None)


def get_json(url: str, params: dict | None = None, headers: dict | None = None, **kw):
    hdrs = {"Accept": "application/json", **(headers or {})}
    return json.loads(get_bytes(url, params, hdrs, **kw).decode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("url")
    p.add_argument("--out", type=Path, help="save the body to this file instead of printing it")
    p.add_argument("--tries", type=int, default=DEFAULT_TRIES)
    p.add_argument("--max-wait", type=float, default=DEFAULT_MAX_WAIT)
    a = p.parse_args(argv)
    try:
        body = get_bytes(a.url, tries=a.tries, max_wait=a.max_wait)
    except FetchError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_bytes(body)
        print(f"saved {len(body)} bytes to {a.out}")
    else:
        sys.stdout.buffer.write(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
