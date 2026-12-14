"""Offline tests for pipeline/polite_fetch.py: a fake opener stands in for the network."""

import email.message
import io
import random
import sys
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import polite_fetch as pf  # noqa: E402


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, retry_after=None):
    h = email.message.Message()
    if retry_after is not None:
        h["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://x.test/api?key=SECRET", code, "err", h, None)


def opener_from(outcomes, seen=None):
    outcomes = list(outcomes)

    def open_(req, timeout=None):
        if seen is not None:
            seen.append(req)
        o = outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return FakeResp(o)
    return open_


@pytest.fixture(autouse=True)
def no_host_gap(monkeypatch):
    monkeypatch.setattr(pf, "MIN_HOST_GAP", 0.0)
    pf._last_call.clear()


def test_retries_429_using_retry_after_then_succeeds():
    sleeps, logs = [], []
    body = pf.get_bytes("https://commons.wikimedia.org/w/api.php", {"q": "x"},
                        opener=opener_from([http_error(429, "3"), http_error(503), b"ok"]),
                        sleep=sleeps.append, log=logs.append)
    assert body == b"ok"
    assert sleeps[0] == 3.0                    # server's Retry-After wins
    assert 0.5 <= sleeps[1] <= 2.0             # then exponential backoff (attempt 2)
    assert len(logs) == 2 and "Retry-After" in logs[0]


def test_http_date_retry_after():
    when = "Wed, 21 Oct 2015 07:28:10 GMT"
    now = pf.email.utils.parsedate_to_datetime(when).timestamp() - 7
    assert pf.parse_retry_after(when, now=now) == pytest.approx(7)
    assert pf.parse_retry_after("garbage") is None and pf.parse_retry_after(None) is None


def test_gives_up_after_tries_without_leaking_query():
    with pytest.raises(pf.FetchError) as e:
        pf.get_bytes("https://api.openverse.org/v1/images/?key=SECRET",
                     opener=opener_from([http_error(429)] * 3), tries=3,
                     sleep=lambda s: None, log=lambda m: None)
    assert "after 3 tries" in str(e.value) and "SECRET" not in str(e.value)
    assert e.value.status == 429


def test_other_4xx_is_not_retried():
    calls = []
    with pytest.raises(pf.FetchError) as e:
        pf.get_bytes("https://x.test/a", opener=opener_from([http_error(403)], calls),
                     sleep=lambda s: None, log=lambda m: None)
    assert len(calls) == 1 and e.value.status == 403


def test_refuses_to_wait_longer_than_max_wait():
    with pytest.raises(pf.FetchError) as e:
        pf.get_bytes("https://x.test/a", opener=opener_from([http_error(429, "3600")]),
                     max_wait=60, sleep=lambda s: pytest.fail("should not sleep"),
                     log=lambda m: None)
    assert "3600" in str(e.value)


def test_connection_errors_are_retried():
    body = pf.get_bytes("https://x.test/a",
                        opener=opener_from([urllib.error.URLError("reset"), b"fine"]),
                        sleep=lambda s: None, log=lambda m: None)
    assert body == b"fine"


def test_user_agent_from_env(monkeypatch):
    monkeypatch.setenv("WIKIMEDIA_USER_AGENT", "MyBot/1.0 (contact)")
    seen = []
    pf.get_json("https://x.test/a", opener=opener_from([b'{"a": 1}'], seen), log=lambda m: None)
    assert seen[0].get_header("User-agent") == "MyBot/1.0 (contact)"


def test_backoff_grows_and_is_capped():
    rng = random.Random(1)
    delays = [pf.backoff_delay(n, base=1.0, cap=10.0, rng=rng) for n in range(1, 8)]
    assert delays[0] <= 1.0 and delays[3] >= 4.0 and max(delays) <= 10.0


def test_host_gap_spaces_calls(monkeypatch):
    monkeypatch.setattr(pf, "MIN_HOST_GAP", 0.5)
    sleeps = []
    for _ in range(2):
        pf.get_bytes("https://x.test/a", opener=opener_from([b"ok"]), sleep=sleeps.append,
                     log=lambda m: None)
    assert len(sleeps) == 1 and 0 < sleeps[0] <= 0.5
