import asyncio
import logging

from app.perf import loop_lag_monitor, timed_call


def test_timed_call_returns_value_and_logs_slow_calls(caplog):
    @timed_call("unit", warn_wall=0.0, warn_cpu=0.0)
    def work(x):
        return x * 2

    with caplog.at_level(logging.INFO, logger="pulsefeed.perf"):
        assert work(21) == 42
    assert any("perf unit" in r.message for r in caplog.records)


def test_loop_lag_monitor_reports_blocking(caplog):
    async def main():
        async def blocker():
            await asyncio.sleep(0.05)
            import time
            time.sleep(0.3)  # block the loop on purpose

        mon = asyncio.create_task(loop_lag_monitor(interval=0.05, threshold=0.1))
        await blocker()
        await asyncio.sleep(0.1)
        mon.cancel()

    with caplog.at_level(logging.WARNING, logger="pulsefeed.perf"):
        asyncio.run(main())
    assert any("event loop lag" in r.message for r in caplog.records)
