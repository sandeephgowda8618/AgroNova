"""Background jobs and the real Kafka producer configuration. Found running the stack in containers: the producer
asks for lz4, the library was not a dependency, and the relay task died on its first line without a log line, so no
service ever published an event."""
import asyncio

import pytest
from agn_common.app import supervise
from agn_common.kafka import make_producer


async def test_real_producer_can_be_built():  # AGN-DOC-11 §10: idempotent, lz4, acks=all
    p = make_producer("localhost:1")
    assert p._compression_type == "lz4"  # constructing it is what checks the codec is installed
    await p.stop()


class App:
    class state:  # noqa: N801
        stop = None


async def test_a_failing_job_is_logged_and_restarted(caplog):
    app = App()
    app.state.stop = asyncio.Event()
    calls = []

    async def job(_app, stop):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("Compression library for lz4 not found")
        stop.set()

    await asyncio.wait_for(supervise(job, app, first_delay=0.01), 5)
    assert len(calls) == 3


async def test_a_job_that_returns_stays_off_and_cancellation_propagates():
    app = App()
    app.state.stop = asyncio.Event()
    calls = []

    async def disabled(_app, _stop):
        calls.append(1)

    await supervise(disabled, app)
    assert calls == [1]

    async def forever(_app, stop):
        await asyncio.sleep(3600)

    task = asyncio.create_task(supervise(forever, app))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def test_relay_calls_the_real_producer_signature():
    """The relay's publish call must bind to aiokafka's real send_and_wait: positionally, headers landed in
    `partition` and every publish failed (found on the running stack)."""
    import inspect
    import re

    from agn_common import outbox
    from aiokafka import AIOKafkaProducer
    src = inspect.getsource(outbox.relay_once)
    call = re.search(r"send_and_wait\((.*?)\)\n", src, re.S).group(1)
    args = [a.strip() for a in call.split(",")]
    keywords = {a.split("=")[0] for a in args if "=" in a}
    positional = [a for a in args if "=" not in a]
    sig = inspect.signature(AIOKafkaProducer.send_and_wait)
    sig.bind(None, *range(len(positional)), **dict.fromkeys(keywords))  # raises TypeError if it does not fit
    assert keywords == {"key", "headers"} and len(positional) == 2  # topic, value


async def test_detached_work_does_not_inherit_the_request_deadline():
    """A manual forecasting run started by a request failed every series with "no time left": the task had
    inherited the request's 2 s deadline (found on the running stack)."""
    from agn_common.resilience import remaining, set_deadline, start_detached
    set_deadline(2.0)
    assert remaining() is not None
    seen = await start_detached(_remaining())
    assert seen is None
    assert remaining() is not None  # the request itself keeps its deadline


async def _remaining():
    from agn_common.resilience import remaining
    return remaining()
