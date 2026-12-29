"""The line to Apple, for a notice of the phone app while it is closed (E11.65, design 180).

Only Apple can wake an iPhone. This file knows the line and nothing else: one connection that
stays open while there is something to send, a signed pass, and what Apple says back. What is
sent, when and to whom is in ``brain/push.py``; the text in it is locked before it comes here.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import h2.events as events
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from h2.config import H2Configuration
from h2.connection import H2Connection
from h2.errors import ErrorCodes
from h2.exceptions import H2Error
from hpack import NeverIndexedHeaderTuple

_LOGGER = logging.getLogger(__name__)
# It writes every header in the log on debug: the pass and where a phone is do not belong there.
logging.getLogger("hpack").setLevel(logging.INFO)

HOST = "api.push.apple.com"
TEST_HOST = "api.sandbox.push.apple.com"  # an app that comes straight from Xcode
OPEN_S = 5.0  # to get a connection
ANSWER_S = 10.0  # from the start until Apple said something: then it goes another way
# A line that was quiet may be dead without a word (another router, another address): asked
# whether it lives, it answers within this time, or a new one is made.
QUIET_S = 5.0
ALIVE_S = 3.0
IDLE_S = 600.0  # nothing to send for this long: the connection closes
PASS_S = 40 * 60  # Apple wants a pass that is younger than an hour, and not one per message
MAX_BODY = 4096
AT_ONCE = 20
SECRET = {"authorization", ":path"}


@dataclass(frozen=True, slots=True)
class Reply:
    """What Apple said. 200 is yes; 0: no answer came."""

    status: int
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.status == 200


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@dataclass(slots=True)
class AppleKey:
    """The key of the Apple account the app belongs to. It signs a pass; it never leaves."""

    pem: str = field(repr=False)
    key_id: str
    team_id: str
    now: Callable[[], float] = field(default=time.time, repr=False)
    _pass: tuple[float, str] = field(default=(0.0, ""), repr=False)

    def __post_init__(self) -> None:
        self._private()  # a wrong key fails here, not with the first message

    def _private(self) -> ec.EllipticCurvePrivateKey:
        try:
            key = serialization.load_pem_private_key(self.pem.encode(), password=None)
        except Exception as why:  # each kind of damage has an exception of its own
            raise ValueError("this is not a key file of Apple") from why
        if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
            raise ValueError("this is not a key file of Apple")
        return key

    def signed(self) -> str:
        """The pass that goes with every message: the same one for a while."""
        made, there = self._pass
        now = self.now()
        if there and 0 <= now - made < PASS_S:
            return there
        head = _b64(json.dumps({"alg": "ES256", "kid": self.key_id}).encode())
        body = _b64(json.dumps({"iss": self.team_id, "iat": int(now)}).encode())
        signature = self._private().sign(f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(signature)
        self._pass = (now, f"{head}.{body}.{_b64(r.to_bytes(32) + s.to_bytes(32))}")
        return self._pass[1]

    def renew(self) -> None:
        self._pass = (0.0, "")


@dataclass(slots=True)
class _Asked:
    answer: asyncio.Future[Reply]
    status: int = 0
    body: bytearray = field(default_factory=bytearray)


class _Connection:
    """One HTTP/2 connection. Whatever happens to it, everything that waits hears it."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader, self._writer = reader, writer
        self._h2 = H2Connection(H2Configuration(client_side=True, header_encoding="utf-8"))
        self._asked: dict[int, _Asked] = {}
        self._changed = asyncio.Event()
        self._ready = False
        self.over = False
        self.heard = 0.0  # when Apple last said something
        self._h2.initiate_connection()
        self._flush()
        self._reading = asyncio.create_task(self._read(), name="housemind-apple")

    def _flush(self) -> None:
        if data := self._h2.data_to_send():
            self._writer.write(data)

    async def _read(self) -> None:
        try:
            while data := await self._reader.read(65536):
                self.heard = asyncio.get_running_loop().time()
                for event in self._h2.receive_data(data):
                    self._handle(event)
                self._flush()
        except (OSError, H2Error, asyncio.IncompleteReadError) as why:
            _LOGGER.debug("The line to Apple broke: %s", why)
        finally:
            self.close()

    def _handle(self, event: events.Event) -> None:
        if isinstance(event, events.RemoteSettingsChanged):
            self._ready = True
        elif isinstance(event, events.ConnectionTerminated):
            self.over = True  # nothing new on it
            last = event.last_stream_id
            for stream in [*self._asked]:
                # What Apple did not take can go again; of the rest nobody knows, for after
                # this word the library reads no answers any more.
                mine = last is not None and stream <= last
                self._end(stream, Reply(0, "unknown" if mine else "closed"))
            asyncio.get_running_loop().call_soon(self.close)
        elif isinstance(event, events.ResponseReceived):
            asked = self._asked.get(event.stream_id)
            if asked is not None:
                found = {str(k): str(v) for k, v in event.headers or ()}.get(":status", "")
                asked.status = int(found) if found.isdigit() else 0
        elif isinstance(event, events.DataReceived):
            asked = self._asked.get(event.stream_id)
            if asked is not None and len(asked.body) < MAX_BODY:
                asked.body.extend(event.data or b"")
            self._h2.acknowledge_received_data(event.flow_controlled_length, event.stream_id)
        elif isinstance(event, events.StreamEnded):
            asked = self._asked.get(event.stream_id)
            if asked is not None:
                self._end(event.stream_id, Reply(asked.status, _reason(asked.body)))
        elif isinstance(event, events.StreamReset):
            self._end(event.stream_id, Reply(0, "reset"))
        self._changed.set()

    def _end(self, stream: int, reply: Reply) -> None:
        asked = self._asked.pop(stream, None)
        if asked is not None and not asked.answer.done():
            asked.answer.set_result(reply)
        self._changed.set()

    def _room(self) -> bool:
        most = min(AT_ONCE, self._h2.remote_settings.max_concurrent_streams)
        return self._ready and self._h2.open_outbound_streams < most

    async def alive(self) -> bool:
        """Does it still answer? Asked only when it was quiet for a while."""
        loop = asyncio.get_running_loop()
        asked, end = loop.time(), loop.time() + ALIVE_S
        if asked - self.heard < QUIET_S:
            return True
        with contextlib.suppress(H2Error):
            self._h2.ping(b"housemnd")
            self._flush()
        while not self.over and self.heard < asked and (left := end - loop.time()) > 0:
            self._changed.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._changed.wait(), left)
        return not self.over and self.heard >= asked

    async def post(self, headers: list[tuple[str, str]], body: bytes) -> Reply:
        """One message, and what Apple says of it. ``ConnectionError``: it did not go."""
        while not self.over and not self._room():
            self._changed.clear()
            await self._changed.wait()
        if self.over:
            raise ConnectionError("this connection is over")
        answer: asyncio.Future[Reply] = asyncio.get_running_loop().create_future()
        try:
            stream = self._h2.get_next_available_stream_id()
            self._asked[stream] = _Asked(answer)
            self._h2.send_headers(
                stream,
                [NeverIndexedHeaderTuple(k, v) if k in SECRET else (k, v) for k, v in headers],
            )
            self._h2.send_data(stream, body, end_stream=True)
        except H2Error as why:
            self.close()
            raise ConnectionError("this connection is over") from why
        self._flush()
        try:
            return await answer
        finally:
            if self._asked.pop(stream, None) is not None and not self.over:  # nobody waits on it
                with contextlib.suppress(H2Error):
                    self._h2.reset_stream(stream, ErrorCodes.CANCEL)
                self._flush()

    def close(self) -> None:
        if self.over and not self._asked and self._writer.is_closing():
            return
        self.over = True
        for stream in [*self._asked]:
            self._end(stream, Reply(0, "closed"))
        self._changed.set()
        self._reading.cancel()
        self._writer.close()


def _reason(body: bytes | bytearray) -> str:
    try:
        found = json.loads(bytes(body) or b"{}")
    except ValueError:
        return ""
    return str(found.get("reason", ""))[:80] if isinstance(found, dict) else ""


class Apple:
    """Sends to Apple and says what came of it; it never raises and never waits long."""

    def __init__(
        self,
        host: str = HOST,
        test_host: str = TEST_HOST,
        port: int = 443,
        context: ssl.SSLContext | None = None,
    ) -> None:
        self._hosts = {False: host, True: test_host}
        self._port = port
        self._context = context
        self._open: dict[bool, _Connection] = {}
        self._opening = {False: asyncio.Lock(), True: asyncio.Lock()}
        self._idle: asyncio.TimerHandle | None = None

    async def send(self, token: str, headers: dict[str, str], body: bytes, *, test: bool) -> Reply:
        """To one phone, by the address Apple gave it."""
        if len(body) > MAX_BODY:
            return Reply(413, "PayloadTooLarge")
        lines = [
            (":method", "POST"),
            (":scheme", "https"),
            (":authority", self._hosts[test]),
            (":path", f"/3/device/{token}"),
            *headers.items(),
        ]
        try:
            async with asyncio.timeout(ANSWER_S):
                return await self._send(test, lines, body)
        except TimeoutError:
            return Reply(0, "timeout")
        except (OSError, H2Error, ssl.SSLError) as why:
            _LOGGER.info("Apple could not be reached: %s", why)
            return Reply(0, "unreachable")
        finally:
            self._rest()

    async def _send(self, test: bool, lines: list[tuple[str, str]], body: bytes) -> Reply:
        there = self._open.get(test)
        if there is not None and not there.over:
            if not await there.alive():
                there.close()
            with contextlib.suppress(ConnectionError):
                reply = await there.post(lines, body)
                if reply.reason not in ("closed", "reset"):
                    return reply
            # Once more, over a new one. The same number makes it one notice, also if both came.
        return await (await self._line(test)).post(lines, body)

    async def _line(self, test: bool) -> _Connection:
        async with self._opening[test]:
            there = self._open.get(test)
            if there is not None and not there.over:
                return there
            if self._context is None:
                self._context = await asyncio.to_thread(ssl.create_default_context)
            self._context.set_alpn_protocols(["h2"])
            try:
                async with asyncio.timeout(OPEN_S):
                    reader, writer = await asyncio.open_connection(
                        self._hosts[test],
                        self._port,
                        ssl=self._context,
                        # An IPv6 that goes nowhere does not use up all the time.
                        happy_eyeballs_delay=0.25,
                    )
            except TimeoutError:
                raise ConnectionError("no answer") from None  # so nothing can have arrived
            chosen = writer.get_extra_info("ssl_object")
            if chosen is None or chosen.selected_alpn_protocol() != "h2":
                writer.close()
                raise ConnectionError("the other side does not speak HTTP/2")
            self._open[test] = _Connection(reader, writer)
            return self._open[test]

    def _rest(self) -> None:
        if self._idle is not None:
            self._idle.cancel()
        self._idle = asyncio.get_running_loop().call_later(IDLE_S, self.close)

    def close(self) -> None:
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None
        for line in self._open.values():
            line.close()
        self._open.clear()


__all__ = ["ANSWER_S", "Apple", "AppleKey", "Reply"]
