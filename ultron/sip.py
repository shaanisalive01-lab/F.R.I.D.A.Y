"""A small internet phone: registers with a SIP provider, makes and takes one call at a time.

Plain SIP over UDP with G.711 sound, which practically every provider supports. It only ever
connects outwards, so nothing has to be opened on your router.
"""

from __future__ import annotations

import hashlib
import logging
import queue
import random
import re
import secrets
import socket
import struct
import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np

log = logging.getLogger(__name__)
FRAME = 160  # 20 ms at 8 kHz
SHORT = {"v": "via", "f": "from", "t": "to", "i": "call-id", "m": "contact", "c": "content-type", "l": "content-length"}


class CallFailed(Exception):
    """The call didn't go through; the text says why."""


# -- sound -------------------------------------------------------------------


def _mu_table() -> np.ndarray:
    u = ~np.arange(256, dtype=np.int32) & 0xFF
    x = (((u & 0x0F) << 3) + 0x84 << ((u >> 4) & 7)) - 0x84
    return np.where(u & 0x80, -x, x).astype(np.float32) / 32768


def _a_table() -> np.ndarray:
    a = np.arange(256, dtype=np.int32) ^ 0x55
    e, m = (a >> 4) & 7, (a & 0x0F) << 4
    x = np.where(e == 0, m + 8, (m + 0x108) << np.maximum(e - 1, 0))
    return np.where(a & 0x80, x, -x).astype(np.float32) / 32768


TABLES = {0: _mu_table(), 8: _a_table()}
_ORDER = {k: np.argsort(t, kind="stable") for k, t in TABLES.items()}
_EDGES = {k: (t[_ORDER[k]][1:] + t[_ORDER[k]][:-1]) / 2 for k, t in TABLES.items()}


def encode(x: np.ndarray, codec: int) -> bytes:
    """The nearest value the codec can carry."""
    return _ORDER[codec][np.searchsorted(_EDGES[codec], x)].astype(np.uint8).tobytes()


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or not len(x):
        return x.astype(np.float32)
    n = round(len(x) * dst / src)
    f = np.fft.rfft(x)
    out = np.zeros(n // 2 + 1, dtype=complex)
    k = min(len(f), len(out))
    out[:k] = f[:k]
    return (np.fft.irfft(out, n) * (n / len(x))).astype(np.float32)


# -- messages ----------------------------------------------------------------


class Message:
    def __init__(self, data: bytes):
        head, _, body = data.partition(b"\r\n\r\n")
        lines = re.sub(r"\r\n[ \t]+", " ", head.decode("utf-8", "replace")).split("\r\n")
        self.first, self.body = lines[0], body.decode("utf-8", "replace")
        self.headers: list[tuple[str, str]] = []
        for line in lines[1:]:
            name, colon, value = line.partition(":")
            if colon:
                name = name.strip().lower()
                self.headers.append((SHORT.get(name, name), value.strip()))
        parts = self.first.split(" ", 2)
        self.status = int(parts[1]) if parts[0] == "SIP/2.0" and len(parts) > 1 and parts[1].isdigit() else 0
        self.reason = parts[2] if self.status and len(parts) > 2 else ""
        self.method = "" if self.status else parts[0]

    def get(self, name: str) -> str:
        return next((v for n, v in self.headers if n == name), "")

    def all(self, name: str) -> list[str]:
        return [v for n, v in self.headers if n == name]

    @property
    def branch(self) -> str:
        m = re.search(r"branch=([^;,\s]+)", self.get("via"))
        return m[1] if m else ""


def _uri(header: str) -> str:
    m = re.search(r"<([^>]+)>", header)
    return m[1] if m else header.split(";")[0].strip()


def _tag(header: str) -> str:
    m = re.search(r";\s*tag=([^;\s]+)", header)
    return m[1] if m else ""


def _where(uri: str) -> tuple[str, int]:
    m = re.match(r"sips?:(?:[^@]*@)?(\[[^\]]+\]|[^:;>?]+)(?::(\d+))?", _uri(uri))
    if not m:
        raise ValueError(f"not a SIP address: {uri[:60]}")
    return m[1], int(m[2] or 5060)


def caller(header: str) -> tuple[str, str]:
    """(name, number) from a From header."""
    name = re.match(r'\s*"?([^"<]*?)"?\s*<', header)
    user = re.match(r"sips?:([^@;]+)@", _uri(header))
    return (name[1].strip() if name else ""), (user[1] if user else "")


def digest(challenge: str, method: str, uri: str, user: str, password: str) -> str:
    f = {k.lower(): q or v for k, q, v in re.findall(r'(\w+)=(?:"([^"]*)"|([^\s,]+))', challenge)}
    algorithm = f.get("algorithm", "MD5")
    hashes = {"md5": hashlib.md5, "sha-256": hashlib.sha256}
    if algorithm.lower() not in hashes:
        raise CallFailed("The phone provider uses a sign-in method I don't know.")
    h = lambda s: hashes[algorithm.lower()](s.encode()).hexdigest()  # noqa: E731
    a1, a2, cnonce = h(f"{user}:{f['realm']}:{password}"), h(f"{method}:{uri}"), secrets.token_hex(8)
    out = f'Digest username="{user}", realm="{f["realm"]}", nonce="{f["nonce"]}", uri="{uri}", algorithm={algorithm}'
    if "auth" in f.get("qop", "").split(","):
        proof = h(":".join([a1, f["nonce"], "00000001", cnonce, "auth", a2]))
        out += f', qop=auth, nc=00000001, cnonce="{cnonce}", response="{proof}"'
    else:
        proof = h(":".join([a1, f["nonce"], a2]))
        out += f', response="{proof}"'
    return out + (f', opaque="{f["opaque"]}"' if "opaque" in f else "")


# -- one call ----------------------------------------------------------------


class Call:
    def __init__(self, phone: Phone, number: str = "", name: str = ""):
        self.phone, self.number, self.name = phone, number, name
        self.id, self.tag = secrets.token_hex(12), secrets.token_hex(6)
        self.me = self.them = self.target = ""  # From and To as we send them, and where they are
        self.routes: list[str] = []
        self.cseq = 1
        self.invite: Message | None = None  # incoming calls: what we answer
        self.last_reply = b""
        self.acked = threading.Event()
        self.answered = threading.Event()
        self.ended = threading.Event()
        self.why = ""
        self.codec, self.keys_type = 0, 0
        self.remote: tuple[str, int] | None = None
        self.locked = False
        self.heard: queue.Queue[np.ndarray] = queue.Queue()
        self._left = np.zeros(0, np.float32)
        self._out: list[bytes] = []
        self._keys: list[int] = []
        self._lock = threading.Lock()
        self.rtp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rtp.bind(("", 0))
        self.rtp.settimeout(0.5)

    # sound

    def sdp(self) -> str:
        ip, port = self.phone.address[0], self.rtp.getsockname()[1]
        codecs = [self.codec] if self.remote else [0, 8]
        names = {0: "PCMU", 8: "PCMA"}
        keys = self.keys_type or 101
        return "\r\n".join([
            "v=0", f"o=- {random.randrange(10**9)} 1 IN IP4 {ip}", "s=-", f"c=IN IP4 {ip}", "t=0 0",
            f"m=audio {port} RTP/AVP {' '.join(map(str, codecs))} {keys}", *(f"a=rtpmap:{c} {names[c]}/8000" for c in codecs),
            f"a=rtpmap:{keys} telephone-event/8000", f"a=fmtp:{keys} 0-15", "a=ptime:20", "a=sendrecv", ""])

    def agree(self, sdp: str) -> bool:
        """Take the other side's address and a sound format we share."""
        audio = re.search(r"^m=audio (\d+) \S+ ([\d ]+)", sdp, re.M)
        ip = re.search(r"^c=IN IP4 (\S+)", sdp[audio.start():] if audio else "", re.M) or re.search(r"^c=IN IP4 (\S+)", sdp, re.M)
        shared = [int(p) for p in audio[2].split() if int(p) in TABLES] if audio else []
        if not (audio and ip and shared):
            return False
        keys = re.search(r"^a=rtpmap:(\d+) telephone-event/8000", sdp, re.M)
        self.codec, self.keys_type = shared[0], int(keys[1]) if keys else 0
        self.remote, self.locked = (ip[1], int(audio[1])), False
        return True

    def start_sound(self) -> None:
        self.answered.set()
        threading.Thread(target=self._send_sound, daemon=True, name="rtp-out").start()
        threading.Thread(target=self._get_sound, daemon=True, name="rtp-in").start()

    def play(self, audio: np.ndarray, rate: int) -> None:
        x = resample(audio, rate, 8000)
        x = np.pad(x, (0, -len(x) % FRAME))
        frames = [encode(np.clip(f, -1, 1), self.codec) for f in x.reshape(-1, FRAME)]
        with self._lock:
            self._out += frames

    @property
    def playing(self) -> bool:
        return bool(self._out)

    def hush(self) -> None:
        with self._lock:
            self._out.clear()

    def press(self, keys: str) -> None:
        with self._lock:
            self._keys += ["0123456789*#".index(k) for k in keys if k in "0123456789*#"]

    def read(self, n: int = 1280) -> np.ndarray:
        """The next n samples at 16 kHz. Silence if nothing arrives, so time always moves on."""
        until = time.monotonic() + n / 16000 + 0.06
        while len(self._left) < n:
            try:
                got = self.heard.get(timeout=max(0.001, until - time.monotonic()))
                self._left = np.concatenate([self._left, resample_double(got)])
            except queue.Empty:
                self._left = np.concatenate([self._left, np.zeros(n - len(self._left), np.float32)])
        out, self._left = self._left[:n], self._left[n:]
        return out

    def _packet(self, kind: int, payload: bytes, seq: int, stamp: int, mark: bool = False) -> None:
        head = struct.pack("!BBHII", 0x80, kind | (0x80 if mark else 0), seq & 0xFFFF, stamp & 0xFFFFFFFF, self._ssrc)
        try:
            if self.remote:
                self.rtp.sendto(head + payload, self.remote)
        except OSError:
            pass

    def _send_sound(self) -> None:
        self._ssrc = random.getrandbits(32)
        seq, stamp, due = random.getrandbits(15), random.getrandbits(31), time.monotonic()
        silence = encode(np.zeros(FRAME, np.float32), self.codec)
        while not self.ended.is_set():
            with self._lock:
                key = self._keys.pop(0) if self._keys else None
                frame = None if key is not None or not self._out else self._out.pop(0)
            if key is not None and self.keys_type:
                for i in range(1, 13):  # a 160 ms press, its end sent three times as the standard asks
                    done = i > 9
                    self._packet(self.keys_type, struct.pack("!BBH", key, (0x80 if done else 0) | 10, min(i, 9) * FRAME), seq, stamp, i == 1)
                    seq += 1
                    due += 0.02
                    time.sleep(max(0, due - time.monotonic()))
                stamp += 12 * FRAME
                continue
            self._packet(self.codec, frame or silence, seq, stamp)
            seq, stamp, due = seq + 1, stamp + FRAME, due + 0.02
            wait = due - time.monotonic()
            if wait < -1:  # the computer slept: don't send a burst
                due = time.monotonic()
            time.sleep(max(0, wait))
        self.rtp.close()

    def _get_sound(self) -> None:
        last = time.monotonic()
        while not self.ended.is_set():
            try:
                data, source = self.rtp.recvfrom(2048)
            except TimeoutError:
                if time.monotonic() - last > 30:
                    self.hang_up("The line went dead.")
                continue
            except OSError:
                if self.ended.is_set():
                    return
                continue  # Windows reports a refused earlier packet here
            if len(data) < 12 or data[0] >> 6 != 2 or (self.locked and source != self.remote):
                continue
            self.remote, self.locked, last = source, True, time.monotonic()  # answers go where sound comes from
            start = 12 + (data[0] & 15) * 4
            if data[0] & 0x10 and len(data) >= start + 4:
                start += 4 + 4 * struct.unpack("!H", data[start + 2:start + 4])[0]
            end = len(data) - (data[-1] if data[0] & 0x20 else 0)
            if data[1] & 0x7F in TABLES and end > start:
                self.heard.put(TABLES[data[1] & 0x7F][np.frombuffer(data[start:end], np.uint8)])

    # control

    def answer(self) -> None:
        self.phone._answer(self)

    def decline(self) -> None:
        if not self.answered.is_set() and self.invite and not self.ended.is_set():
            self.phone._reply(self.invite, 603, "Decline", self)
            self.finish("Declined.")

    def hang_up(self, why: str = "") -> None:
        if self.ended.is_set():
            return
        if self.invite and not self.answered.is_set():
            return self.decline()
        self.finish(why or "I hung up.")
        if self.answered.is_set():
            threading.Thread(target=self.phone._bye, args=(self,), daemon=True).start()

    def finish(self, why: str) -> None:
        if not self.ended.is_set():
            self.why = why
            self.ended.set()
            self.phone._over(self)
            if not self.answered.is_set():
                self.rtp.close()


def resample_double(x: np.ndarray) -> np.ndarray:
    """8 to 16 kHz for one small packet."""
    out = np.repeat(x, 2)
    out[1:-1:2] = (x[:-1] + x[1:]) / 2
    return out


# -- the phone ---------------------------------------------------------------

WHY = {404: "That number doesn't exist.", 480: "They can't be reached right now.", 486: "The line is busy.", 600: "The line is busy.",
       603: "They declined the call.", 487: "Nobody answered.", 408: "Nobody answered.", 484: "That number isn't complete.",
       403: "The phone provider refused the call. Check your balance and caller ID.", 402: "The phone account needs credit."}


class Phone:
    def __init__(self, server: str, user: str, password: str, caller_id: str = "",
                 on_ring: Callable[[Call], None] = lambda c: c.decline()):
        host, _, port = server.partition(":")
        self.host, self.port, self.user, self.password = host, int(port or 5060), user, password
        self.caller_id, self.on_ring = caller_id or user, on_ring
        self.call: Call | None = None
        self.registered = False
        self.problem = ""
        self.alive = True
        self.waiting: dict[str, queue.Queue[Message]] = {}
        self._reg = (secrets.token_hex(12), secrets.token_hex(6))
        self._seq = 0
        self._lock = threading.Lock()
        self.servers: set[str] = set()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("", 0))
        self.address = ("127.0.0.1", self.sock.getsockname()[1])

    def start(self) -> None:
        threading.Thread(target=self._receive, daemon=True, name="sip-in").start()
        threading.Thread(target=self._stay_registered, daemon=True, name="sip-register").start()

    def stop(self) -> None:
        self.alive = False
        if self.call:
            self.call.hang_up()
            time.sleep(0.1)
        if self.registered:
            try:
                self._register(0)
            except (CallFailed, OSError):
                pass
        self.sock.close()

    # sending

    def _send(self, text: str, to: tuple[str, int] | None = None) -> bytes:
        data = text.encode()
        self.sock.sendto(data, to or (self.host, self.port))
        return data

    def _contact(self) -> str:
        return f"<sip:{self.user}@{self.address[0]}:{self.address[1]}>"

    def _build(self, method: str, uri: str, me: str, them: str, call_id: str, cseq: int, extra: list[str] = [], body: str = "") -> tuple[str, str]:  # noqa: B006
        branch = "z9hG4bK" + secrets.token_hex(10)
        lines = [f"{method} {uri} SIP/2.0", f"Via: SIP/2.0/UDP {self.address[0]}:{self.address[1]};branch={branch};rport", "Max-Forwards: 70",
                 f"From: {me}", f"To: {them}", f"Call-ID: {call_id}", f"CSeq: {cseq} {method}", f"Contact: {self._contact()}",
                 "Allow: INVITE, ACK, CANCEL, BYE, OPTIONS, INFO, UPDATE", "User-Agent: Ultron", *extra]
        if body:
            lines.append("Content-Type: application/sdp")
        return "\r\n".join([*lines, f"Content-Length: {len(body.encode())}", "", body]), branch

    def _ask(self, text: str, branch: str, to: tuple[str, int] | None = None, patience: float = 8, stop: Callable[[], bool] = lambda: False):
        """Send until something comes back; gives every answer, the last one being final."""
        box = self.waiting[branch] = queue.Queue()
        try:
            data, gap, begun, heard = self._send(text, to), 0.5, time.monotonic(), False
            again = begun + gap
            while time.monotonic() - begun < patience and not stop():
                try:
                    msg = box.get(timeout=0.1)
                except queue.Empty:
                    if not heard and time.monotonic() > again:
                        self.sock.sendto(data, to or (self.host, self.port))
                        gap = min(gap * 2, 4)
                        again = time.monotonic() + gap
                    continue
                heard = True
                yield msg
                if msg.status >= 200:
                    return
        finally:
            self.waiting.pop(branch, None)

    # registering

    def _learn_address(self) -> None:
        infos = socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_DGRAM)
        self.servers = {i[4][0] for i in infos}
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(infos[0][4])
            if self.address[0] == "127.0.0.1":
                self.address = (probe.getsockname()[0], self.address[1])
        finally:
            probe.close()

    def _register(self, seconds: int) -> int:
        uri, me = f"sip:{self.host}", f"<sip:{self.user}@{self.host}>"
        auth: list[str] = []
        for _ in range(4):
            self._seq += 1
            text, branch = self._build("REGISTER", uri, f"{me};tag={self._reg[1]}", me, self._reg[0], self._seq, [*auth, f"Expires: {seconds}"])
            final = None
            for final in self._ask(text, branch):
                pass
            if not final or final.status < 200:
                raise CallFailed("The phone provider didn't answer. Check ULTRON_SIP_SERVER and your internet.")
            if final.status in (401, 407):
                if auth and "stale=true" not in (final.get("www-authenticate") + final.get("proxy-authenticate")).lower():
                    raise CallFailed("The phone provider didn't accept the user name or password.")
                auth = [self._authorize(final, "REGISTER", uri)]
                continue
            if final.status != 200:
                raise CallFailed(f"The phone provider said: {final.status} {final.reason}")
            seen = (re.search(r"received=([\d.]+)", final.get("via")), re.search(r"rport=(\d+)", final.get("via")))
            outside = (seen[0][1] if seen[0] else self.address[0], int(seen[1][1]) if seen[1] else self.address[1])
            if outside != self.address and seconds:  # behind a router: use the address the provider sees
                self.address = outside
                continue
            granted = [int(m[1]) for c in final.all("contact") if (m := re.search(r"expires=(\d+)", c))]
            return min(granted or [int(final.get("expires") or seconds or 0)])
        raise CallFailed("The phone provider kept asking me to sign in again.")

    def _authorize(self, msg: Message, method: str, uri: str) -> str:
        proxy = msg.status == 407
        challenge = msg.get("proxy-authenticate" if proxy else "www-authenticate")
        return f"{'Proxy-' if proxy else ''}Authorization: {digest(challenge, method, uri, self.user, self.password)}"

    def _stay_registered(self) -> None:
        while self.alive:
            try:
                self._learn_address()
                lasts = self._register(300)
                if not self.registered:
                    log.info("Phone line ready")
                self.registered, self.problem = True, ""
                wait = max(20, lasts * 0.8)
            except (CallFailed, OSError, KeyError, ValueError) as exc:
                self.registered = False
                text = str(exc) if isinstance(exc, CallFailed) else "I can't reach the phone provider."
                if self.alive and text != self.problem:
                    log.warning("Phone line: %s", text)
                self.problem, wait = text, 30
            until = time.monotonic() + wait
            while self.alive and time.monotonic() < until:
                time.sleep(min(15, max(0.1, until - time.monotonic())))
                try:
                    self.sock.sendto(b"\r\n\r\n", (self.host, self.port))  # keeps the way back open in the router
                except OSError:
                    pass

    # calling

    def dial(self, number: str, on_call: Callable[[Call], None] = lambda c: None, ring_for: float = 45) -> Call:
        """Ring a number and wait until they pick up."""
        if not self.registered:
            raise CallFailed(self.problem or "The phone line isn't ready yet. Try again in a moment.")
        with self._lock:
            if self.call:
                raise CallFailed("I'm already on a call.")
            c = self.call = Call(self, number)
        try:
            on_call(c)
            uri = f"sip:{number}@{self.host}"
            c.me, c.them, c.target = f"<sip:{self.caller_id}@{self.host}>;tag={c.tag}", f"<{uri}>", uri
            auth: list[str] = []
            for _ in range(3):
                text, branch = self._build("INVITE", uri, c.me, c.them, c.id, c.cseq, auth, c.sdp())
                final = None
                for msg in self._ask(text, branch, patience=ring_for, stop=c.ended.is_set):
                    final = msg if msg.status >= 200 else None
                if not final:
                    self._cancel(c, uri, branch, auth)
                    raise CallFailed(c.why or "Nobody answered.")
                if final.status < 300:
                    c.them, c.target = final.get("to"), _uri(final.get("contact")) or uri
                    c.routes = [r.strip() for h in final.all("record-route") for r in h.split(",")][::-1]
                    self._ack(c)
                    if not c.agree(final.body):
                        c.answered.set()
                        c.hang_up("Their phone uses a sound format I don't have.")
                        raise CallFailed(c.why)
                    c.start_sound()
                    return c
                ack = self._build("ACK", uri, c.me, final.get("to"), c.id, c.cseq)[0]
                self._send(re.sub(r"branch=[^;]+", f"branch={branch}", ack, count=1))
                if final.status in (401, 407) and not auth:
                    auth = [self._authorize(final, "INVITE", uri)]
                    c.cseq += 1
                    continue
                raise CallFailed(WHY.get(final.status, f"The call didn't go through ({final.status} {final.reason})."))
            raise CallFailed("The phone provider didn't let me sign in for the call.")
        except Exception as exc:
            c.finish(str(exc))
            raise

    def _next_hop(self, c: Call) -> tuple[str, int]:
        return _where(c.routes[0] if c.routes else c.target)

    def _ack(self, c: Call) -> None:
        text, _ = self._build("ACK", c.target, c.me, c.them, c.id, c.cseq, [f"Route: {r}" for r in c.routes])
        self._send(text, self._next_hop(c))

    def _cancel(self, c: Call, uri: str, branch: str, auth: list[str]) -> None:
        text, _ = self._build("CANCEL", uri, c.me, f"<{uri}>", c.id, c.cseq, auth)
        text = re.sub(r"branch=[^;]+", f"branch={branch}", text, count=1)
        for msg in self._ask(text, branch, patience=2):
            if msg.status == 487 or ("INVITE" in msg.get("cseq") and msg.status >= 200):
                break

    def _bye(self, c: Call) -> None:
        try:
            c.cseq += 1
            text, branch = self._build("BYE", c.target, c.me, c.them, c.id, c.cseq, [f"Route: {r}" for r in c.routes])
            for _ in self._ask(text, branch, self._next_hop(c), patience=4):
                pass
        except (OSError, ValueError):
            log.info("Couldn't say goodbye to the provider", exc_info=True)

    def _over(self, c: Call) -> None:
        if self.call is c:
            self.call = None

    # receiving

    def _receive(self) -> None:
        while self.alive:
            try:
                data, source = self.sock.recvfrom(65535)
            except OSError:
                if self.alive:
                    time.sleep(0.05)
                continue
            if not data.strip():
                continue
            try:
                msg = Message(data)
                if msg.status:
                    self._response(msg)
                elif source[0] in self.servers or (self.call and msg.get("call-id") == self.call.id):
                    self._request(msg, source)  # strangers scanning the internet get no reply at all
            except Exception:
                log.warning("Skipped a phone message I couldn't read", exc_info=True)

    def _response(self, msg: Message) -> None:
        c, box = self.call, self.waiting.get(msg.branch)
        if c and c.answered.is_set() and msg.status == 200 and "INVITE" in msg.get("cseq") and msg.get("call-id") == c.id:
            self._ack(c)  # they didn't get our first one
        elif box:
            box.put(msg)

    def _reply(self, req: Message, status: int, reason: str, c: Call | None = None, body: str = "", to: tuple[str, int] | None = None) -> None:
        them = req.get("to")
        if not _tag(them) and status > 100:
            them += f";tag={c.tag if c else secrets.token_hex(6)}"
        lines = [f"SIP/2.0 {status} {reason}", *(f"Via: {v}" for v in req.all("via")), *(f"Record-Route: {r}" for r in req.all("record-route")),
                 f"From: {req.get('from')}", f"To: {them}", f"Call-ID: {req.get('call-id')}", f"CSeq: {req.get('cseq')}",
                 f"Contact: {self._contact()}", "Allow: INVITE, ACK, CANCEL, BYE, OPTIONS, INFO, UPDATE"]
        if body:
            lines.append("Content-Type: application/sdp")
        data = self._send("\r\n".join([*lines, f"Content-Length: {len(body.encode())}", "", body]), to or getattr(req, "source", None))
        if c and req is c.invite:
            c.last_reply = data

    def _request(self, msg: Message, source: tuple[str, int]) -> None:
        msg.source = source  # type: ignore[attr-defined]
        c = self.call if self.call and self.call.id == msg.get("call-id") else None
        if msg.method == "INVITE" and not c:
            self._incoming(msg)
        elif msg.method == "INVITE":
            if c.invite and msg.branch == c.invite.branch:
                self.sock.sendto(c.last_reply, source)
            elif c.agree(msg.body) or not msg.body:  # they changed something mid-call
                self._reply(msg, 200, "OK", c, c.sdp())
            else:
                self._reply(msg, 488, "Not Acceptable Here", c)
        elif msg.method == "ACK":
            if c:
                c.acked.set()
        elif msg.method == "BYE":
            self._reply(msg, 200 if c else 481, "OK" if c else "No Such Call", c)
            if c:
                c.finish("They hung up.")
        elif msg.method == "CANCEL":
            self._reply(msg, 200, "OK", c)
            if c and c.invite and not c.answered.is_set():
                self._reply(c.invite, 487, "Request Terminated", c)
                c.finish("They stopped ringing.")
        else:
            self._reply(msg, 200, "OK", c)

    def _incoming(self, msg: Message) -> None:
        name, number = caller(msg.get("from"))
        with self._lock:
            busy = self.call is not None
            if not busy:
                c = self.call = Call(self, number, name)
        if busy:
            return self._reply(msg, 486, "Busy Here")
        c.id, c.invite, c.them = msg.get("call-id"), msg, msg.get("from")
        c.me, c.target = f"{msg.get('to')};tag={c.tag}", _uri(msg.get("contact"))
        c.routes = [r.strip() for h in msg.all("record-route") for r in h.split(",")]
        if msg.body and not c.agree(msg.body):
            self._reply(msg, 488, "Not Acceptable Here", c)
            return c.finish("Their phone uses a sound format I don't have.")
        self._reply(msg, 180, "Ringing", c)
        threading.Thread(target=self.on_ring, args=(c,), daemon=True, name="ring").start()

    def _answer(self, c: Call) -> None:
        if c.ended.is_set() or c.answered.is_set() or not c.invite:
            raise CallFailed(c.why or "They already hung up.")
        self._reply(c.invite, 200, "OK", c, c.sdp())
        c.start_sound()

        def until_acked() -> None:
            gap = 0.5
            while not c.acked.wait(gap) and not c.ended.is_set():
                self.sock.sendto(c.last_reply, c.invite.source)  # type: ignore[union-attr]
                gap = min(gap * 2, 4)

        threading.Thread(target=until_acked, daemon=True).start()
