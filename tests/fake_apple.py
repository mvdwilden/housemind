"""An Apple of our own, for tests: it really speaks HTTP/2 over TLS on this computer, checks the
pass as Apple does, and says yes, no or nothing. Nothing in a test ever goes to the real one."""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import ipaddress
import json
import ssl
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import h2.events as events
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.x509.oid import NameOID
from h2.config import H2Configuration
from h2.connection import H2Connection
from h2.settings import SettingCodes, Settings

from housemind.support.apple import Apple

KEY_ID, TEAM_ID = "ABC123DEF4", "TEAM123456"
SHOP, XCODE = "localhost", "127.0.0.1"  # the two address books of Apple


def key_file() -> tuple[str, ec.EllipticCurvePublicKey]:
    """A key as Apple gives it: the file, and what Apple keeps of it."""
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return pem.decode(), key.public_key()


def _own_certificate(folder: Path) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, SHOP)])
    now = dt.datetime.now(dt.UTC)
    names = [x509.DNSName(SHOP), x509.IPAddress(ipaddress.ip_address(XCODE))]
    made = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert, own = folder / "cert.pem", folder / "key.pem"
    cert.write_bytes(made.public_bytes(serialization.Encoding.PEM))
    own.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert, own


@dataclass(frozen=True, slots=True)
class Sent:
    token: str
    test: bool  # to the address book of Xcode
    headers: dict[str, str]
    body: dict[str, Any]
    raw: bytes

    @property
    def background(self) -> bool:
        return self.headers["apns-push-type"] == "background"

    @property
    def level(self) -> str:
        return str(self.body["aps"].get("interruption-level", ""))

    def opened(self, key: str) -> dict[str, Any]:
        """As the phone opens it."""
        box = base64.b64decode(self.body["box"])
        found = AESGCM(base64.b64decode(key)).decrypt(box[:12], box[12:], b"housemind")
        return dict(json.loads(found))


type Says = Callable[[Sent], tuple[int, str] | None]


def yes(_: Sent) -> tuple[int, str]:
    return 200, ""


@dataclass
class FakeApple:
    keeps: ec.EllipticCurvePublicKey
    says: Says = yes  # None: it never answers
    key_id: str = KEY_ID
    wrong: list[str] = field(default_factory=list)  # what the real one would not take either
    dead: bool = False  # lines that are open now give no sign of life any more
    sent: list[Sent] = field(default_factory=list)
    connections: int = 0
    at_once: int = 100
    _writers: set[asyncio.StreamWriter] = field(default_factory=set)
    _lines: list[H2Connection] = field(default_factory=list)
    _dead_until: int = 0
    _newest: list[asyncio.StreamWriter] = field(default_factory=list)

    def die(self) -> None:
        """The lines of now are dead without a word: another router, another address."""
        self.dead, self._dead_until = True, self.connections

    def _pass_ok(self, headers: dict[str, str]) -> bool:
        kind, _, token = headers.get("authorization", "").partition(" ")
        head, _, rest = token.partition(".")
        body, _, signature = rest.partition(".")

        def raw(part: str) -> bytes:
            return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))

        try:
            sig = raw(signature)
            der = encode_dss_signature(int.from_bytes(sig[:32]), int.from_bytes(sig[32:]))
            self.keeps.verify(der, f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))
        except (InvalidSignature, ValueError):
            return False
        first, second = json.loads(raw(head)), json.loads(raw(body))
        self.check(first == {"alg": "ES256", "kid": self.key_id} and len(sig) == 64, "pass")
        return bool(
            kind == "bearer" and second["iss"] == TEAM_ID and abs(second["iat"] - time.time()) < 60
        )

    def check(self, right: bool, what: str) -> None:
        if not right:
            self.wrong.append(what)

    def _answer(self, sent: Sent, of_line: list[str]) -> tuple[int, str] | None:
        # A line belongs to the key of the first message on it.
        signed_by = sent.headers.get("authorization", "").partition(".")[0]
        of_line.append(signed_by)
        if of_line[0] != signed_by:
            return 403, "UnrelatedKeyIdInToken"
        if not self._pass_ok(sent.headers):
            return 403, "InvalidProviderToken"
        kind, aps = sent.headers["apns-push-type"], sent.body["aps"]
        if kind == "background":
            self.check(sent.headers["apns-priority"] == "5", "a background push has priority 5")
            self.check(aps == {"content-available": 1}, "a background push shows nothing")
        else:
            self.check(kind == "alert" and "alert" in aps, "an alert shows something")
        self.check(len(sent.headers.get("apns-collapse-id", "")) <= 64, "collapse id")
        self.check(int(sent.headers["apns-expiration"]) > time.time(), "expiration")
        if sent.headers.get("apns-topic") != "io.github.mvdwilden.housemind":
            return 400, "TopicDisallowed"
        return self.says(sent)

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        self._writers.add(writer)
        self._newest = [writer]
        line = H2Connection(H2Configuration(client_side=False, header_encoding="utf-8"))
        line.local_settings = Settings(
            client=False, initial_values={SettingCodes.MAX_CONCURRENT_STREAMS: self.at_once}
        )
        line.initiate_connection()
        writer.write(line.data_to_send())
        heads: dict[int, dict[str, str]] = {}
        bodies: dict[int, bytearray] = {}
        of_line: list[str] = []
        self._lines.append(line)
        born = self.connections
        with suppress(OSError):
            while data := await reader.read(65536):
                if self.dead and born <= self._dead_until:
                    continue
                for event in line.receive_data(data):
                    if isinstance(event, events.RequestReceived):
                        heads[event.stream_id] = {str(k): str(v) for k, v in event.headers or ()}
                        bodies[event.stream_id] = bytearray()
                    elif isinstance(event, events.DataReceived):
                        bodies[event.stream_id].extend(event.data or b"")
                        line.acknowledge_received_data(
                            event.flow_controlled_length, event.stream_id
                        )
                    elif isinstance(event, events.StreamEnded):
                        self._reply(
                            line, event.stream_id, heads, bytes(bodies[event.stream_id]), of_line
                        )
                writer.write(line.data_to_send())
        writer.close()

    def _reply(
        self,
        line: H2Connection,
        stream: int,
        heads: dict[int, dict[str, str]],
        raw: bytes,
        of_line: list[str],
    ) -> None:
        headers = heads[stream]
        self.check(len(raw) <= 4096, "size")
        sent = Sent(
            headers[":path"].removeprefix("/3/device/"),
            headers[":authority"] == XCODE,
            headers,
            json.loads(raw),
            raw,
        )
        self.sent.append(sent)
        said = self._answer(sent, of_line)
        if said is None:
            return
        status, reason = said
        line.send_headers(stream, [(":status", str(status))], end_stream=not reason)
        if reason:
            line.send_data(stream, json.dumps({"reason": reason}).encode(), end_stream=True)

    def goodbye(self) -> None:
        """It takes nothing new on the lines of now, as before it closes them."""
        for line, writer in zip(self._lines[-1:], [*self._newest], strict=False):
            line.close_connection()
            writer.write(line.data_to_send())

    def hang_up(self) -> None:
        for writer in self._writers:
            writer.close()
        self._writers.clear()

    @property
    def alerts(self) -> list[Sent]:
        return [s for s in self.sent if not s.background]


@asynccontextmanager
async def fake_apple(keeps: ec.EllipticCurvePublicKey) -> AsyncIterator[tuple[FakeApple, Apple]]:
    """Apple, and HouseMind's line to it."""
    with tempfile.TemporaryDirectory() as folder:
        cert, own = _own_certificate(Path(folder))
        theirs = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        theirs.load_cert_chain(cert, own)
        theirs.set_alpn_protocols(["h2"])
        ours = ssl.create_default_context(cafile=str(cert))
        apple = FakeApple(keeps)
        server = await asyncio.start_server(apple.serve, "127.0.0.1", 0, ssl=theirs)
        port = server.sockets[0].getsockname()[1]
        line = Apple(SHOP, XCODE, port, ours)
        try:
            yield apple, line
        finally:
            line.close()
            apple.hang_up()
            server.close()
        assert apple.wrong == []
