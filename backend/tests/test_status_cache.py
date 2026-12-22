"""No wall-clock sleeps or network; the loader is held open until all readers have returned."""

from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from services.status_cache import TtlStatusCache


@pytest.mark.parametrize("ttl", [0, -1, float("inf"), float("nan")])
def test_ttl_must_be_positive_and_finite(ttl):
    with pytest.raises(ValueError, match="ttl_seconds"):
        TtlStatusCache(lambda: 1, ttl_seconds=ttl)


def test_cold_and_expired_readers_share_one_daemon_and_never_wait():
    now = [10.0]
    entered, release = threading.Event(), threading.Event()
    threads = []

    def load():
        threads.append(threading.current_thread())
        entered.set()
        assert release.wait(5)
        return len(threads)

    cache = TtlStatusCache(load, ttl_seconds=5, clock=lambda: now[0])
    assert not cache.snapshot().computing and not threads
    for previous in (None, 1):
        entered.clear()
        release.clear()
        try:
            with ThreadPoolExecutor(max_workers=12) as pool:
                reads = [pool.submit(cache.get) for _ in range(48)]
                assert entered.wait(3)
                for future in reads:
                    result = future.result(timeout=1)
                    assert result.computing and result.value == previous
                    assert result.stale == (previous is not None)
                assert len(threads) == (previous or 0) + 1
                assert threads[-1].daemon
                now[0] += 30  # TTL starts at publication, not at launch.
        finally:
            release.set()
            threads[-1].join(timeout=3)
        fresh = cache.get()
        assert fresh.value == len(threads) and not fresh.computing and not fresh.stale
        assert fresh.last_success_at and fresh.last_error is None
        now[0] += 4
        assert cache.get() == fresh
        now[0] += 1
    assert len(threads) == 2


def test_failed_background_refresh_keeps_last_success_and_records_error(caplog):
    threads = []
    now = [0.0]
    entered = threading.Event()

    def load():
        threads.append(threading.current_thread())
        entered.set()
        if len(threads) == 2:
            raise OSError("disk offline")
        return len(threads)

    cache = TtlStatusCache(load, ttl_seconds=10, clock=lambda: now[0])
    first = cache.refresh_sync()
    assert first.value == 1
    now[0] = 10
    entered.clear()
    assert cache.get().computing and entered.wait(3)
    threads[1].join(timeout=3)
    failed = cache.snapshot()
    assert failed.value == first.value and failed.last_success_at == first.last_success_at
    assert failed.last_error == "OSError: disk offline" and "disk offline" in caplog.text
    assert not failed.computing and failed.stale
    assert cache.get() == failed and len(threads) == 2
    cache.invalidate()
    entered.clear()
    assert cache.get().computing and entered.wait(3)
    threads[2].join(timeout=3)
    assert cache.snapshot().last_error is None and cache.get().value == 3


def test_cold_failure_never_becomes_a_success():
    def load():
        raise ValueError("corrupt file")

    cache = TtlStatusCache(load, ttl_seconds=10)
    failed = cache.refresh_sync()
    assert not failed.computing and failed.last_error == "ValueError: corrupt file"
    assert failed.last_success_at is None and failed.value is None


def test_invalidate_during_compute_discards_old_result():
    entered, release = threading.Event(), threading.Event()
    threads = []

    def load():
        threads.append(threading.current_thread())
        entered.set()
        assert release.wait(5)
        return len(threads)

    cache = TtlStatusCache(load, ttl_seconds=10)
    try:
        cache.get()
        assert entered.wait(3)
        cache.invalidate()
        assert cache.get().computing and len(threads) == 1
    finally:
        release.set()
        threads[0].join(timeout=3)
    assert cache.snapshot().value is None and cache.snapshot().last_success_at is None
    assert cache.refresh_sync().value == 2
