"""Deep connectivity checks for Discord (priority) and YouTube via zapret.

A simple ping is not enough to judge a bypass strategy: DPI often lets a
connection open and pass the first packets, then *freezes* it a few seconds
later (throttling). So besides base reachability we measure:

  * freeze test  -- stream data for N seconds; a stall means the strategy only
                    looks like it works.
  * throughput   -- sustained download speed (Mbit/s).
  * stability    -- several probes; how many succeed + jitter.
  * Discord voice-- signaling reachability (HTTPS) plus real UDP capability via
                    a STUN round-trip (a reliable proxy for voice working).

Discord is weighted highest and voice is part of the score.
"""
from __future__ import annotations

import os
import socket
import struct
import time
from dataclasses import dataclass
from statistics import pstdev
from typing import List, Optional, Tuple

try:
    import requests
except ImportError:  # pragma: no cover - requests is a hard dependency
    requests = None  # type: ignore

# --- endpoints ------------------------------------------------------------
# Discord first: it is the priority service.
DISCORD_TARGETS: List[str] = [
    "https://discord.com/api/v9/gateway",
    "https://gateway.discord.gg/",
    "https://cdn.discordapp.com/",
]
YOUTUBE_TARGETS: List[str] = [
    "https://www.youtube.com/",
    "https://i.ytimg.com/",
    "https://rr1---sn-4g5e6nzz.googlevideo.com/generate_204",
]

# Public, no-auth assets used for the sustained freeze/throughput test.
DISCORD_STREAM_URLS: List[str] = [
    "https://cdn.discordapp.com/embed/avatars/0.png",
    "https://cdn.discordapp.com/embed/avatars/1.png",
    "https://cdn.discordapp.com/embed/avatars/2.png",
    "https://cdn.discordapp.com/embed/avatars/3.png",
    "https://cdn.discordapp.com/embed/avatars/4.png",
]
YOUTUBE_STREAM_URLS: List[str] = [
    "https://i.ytimg.com/vi/aqz-KE-bpKQ/maxresdefault.jpg",
    "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
    "https://www.youtube.com/",
]

# STUN servers answer a UDP Binding Request -- used to prove real-time UDP
# (the transport Discord voice relies on) actually works on this connection.
STUN_SERVERS: List[Tuple[str, int]] = [
    ("stun.l.google.com", 19302),
    ("stun1.l.google.com", 19302),
    ("stun2.l.google.com", 19302),
]

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
}


@dataclass
class CheckResult:
    """Result of a quick base reachability check (also used by the UI button)."""

    youtube: bool
    discord: bool
    detail: str = ""
    yt_ms: float = 0.0
    dc_ms: float = 0.0

    @property
    def ok(self) -> bool:
        return self.youtube and self.discord

    @property
    def score(self) -> int:
        return (1 if self.youtube else 0) + (1 if self.discord else 0)

    @property
    def latency_ms(self) -> Optional[float]:
        vals = [v for v in (self.yt_ms, self.dc_ms) if v > 0]
        if not vals:
            return None
        return sum(vals) / len(vals)


@dataclass
class DeepResult:
    """Rich result of a deep check, with a Discord-weighted score."""

    youtube: bool
    discord: bool
    discord_freeze_ok: bool
    youtube_freeze_ok: bool
    voice_signaling: bool
    voice_udp: bool
    throughput_mbps: float
    stability: float          # 0..1 fraction of successful Discord probes
    jitter_ms: float
    latency_ms: Optional[float]
    score: float
    detail: str = ""

    @property
    def voice_ok(self) -> bool:
        return self.voice_signaling and self.voice_udp

    @property
    def ok(self) -> bool:
        """Fully usable: Discord reachable, no freeze, voice works."""
        return self.discord and self.discord_freeze_ok and self.voice_ok


# --- low level probes -----------------------------------------------------
def _probe(url: str, timeout: float) -> Tuple[bool, float]:
    """Return (reachable, elapsed_ms) for a single URL."""
    if requests is None:
        return (False, 0.0)
    start = time.monotonic()
    try:
        resp = requests.get(
            url,
            headers=_HEADERS,
            timeout=timeout,
            stream=True,
            allow_redirects=True,
        )
        elapsed = (time.monotonic() - start) * 1000.0
        ok = resp.status_code < 500
        resp.close()
        return (ok, elapsed)
    except Exception:
        return (False, 0.0)


def _probe_set(urls: List[str], timeout: float) -> Tuple[bool, float]:
    """Reachable if ANY url answers; returns the latency of the first hit."""
    for u in urls:
        ok, ms = _probe(u, timeout)
        if ok:
            return (True, ms)
    return (False, 0.0)


def _freeze_test(
    urls: List[str],
    connect_timeout: float,
    duration: float,
    stall_timeout: float,
) -> Tuple[bool, float, bool]:
    """Stream data for ``duration`` seconds and watch for a mid-stream stall.

    Returns (no_freeze, throughput_mbps, reached).
      * no_freeze -- True if data kept flowing without a stall for the window.
      * reached   -- True if we managed to connect at least once.
    Small assets are requested repeatedly to keep the path busy for the whole
    window, so DPI that throttles after a few seconds is still caught.
    """
    if requests is None:
        return (False, 0.0, False)
    reached = False
    froze = False
    total_bytes = 0
    start = time.monotonic()
    i = 0
    while time.monotonic() - start < duration:
        url = urls[i % len(urls)]
        i += 1
        try:
            resp = requests.get(
                url,
                headers=_HEADERS,
                timeout=(connect_timeout, stall_timeout),
                stream=True,
                allow_redirects=True,
            )
            reached = True
            for chunk in resp.iter_content(8192):
                total_bytes += len(chunk)
                if time.monotonic() - start >= duration:
                    break
            resp.close()
        except requests.exceptions.ReadTimeout:
            # Connected, then data stopped arriving -> classic DPI freeze.
            froze = True
            break
        except Exception:
            if not reached:
                # Never even connected; not a freeze, just unreachable.
                break
            # Transient hiccup after a good start; keep trying within window.
            continue
    elapsed = max(time.monotonic() - start, 0.001)
    mbps = (total_bytes * 8.0) / elapsed / 1_000_000.0
    return (reached and not froze, mbps, reached)


def _stun_udp_ok(timeout: float = 3.0) -> bool:
    """Send a STUN Binding Request over UDP; True if a server replies.

    This proves real-time UDP traffic (what Discord voice uses) can leave the
    machine and come back -- a reliable proxy for voice being usable.
    """
    for host, port in STUN_SERVERS:
        sock = None
        try:
            txid = os.urandom(12)
            packet = struct.pack(">HHI", 0x0001, 0x0000, 0x2112A442) + txid
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(timeout)
            sock.sendto(packet, (host, port))
            data, _ = sock.recvfrom(2048)
            if len(data) >= 2 and struct.unpack(">H", data[:2])[0] == 0x0101:
                return True
        except Exception:
            continue
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
    return False


def _voice_signaling_ok(timeout: float) -> bool:
    """Discord voice signaling travels over the gateway -- check it answers."""
    ok, _ = _probe_set(
        ["https://gateway.discord.gg/", "https://discord.com/api/v9/gateway"],
        timeout,
    )
    return ok


# --- public checks --------------------------------------------------------
def check(timeout: float = 6.0) -> CheckResult:
    """Quick base availability of YouTube and Discord (used by the UI button)."""
    dc, dc_ms = _probe_set(DISCORD_TARGETS, timeout)
    yt, yt_ms = _probe_set(YOUTUBE_TARGETS, timeout)
    detail = f"YouTube={'OK' if yt else 'FAIL'} Discord={'OK' if dc else 'FAIL'}"
    return CheckResult(youtube=yt, discord=dc, detail=detail, yt_ms=yt_ms, dc_ms=dc_ms)


def check_services(timeout: float = 6.0) -> Tuple[bool, bool]:
    r = check(timeout)
    return r.youtube, r.discord


def deep_check(
    timeout: float = 6.0,
    freeze_seconds: float = 16.0,
    attempts: int = 3,
    enable_voice: bool = True,
    stall_timeout: float = 4.0,
) -> DeepResult:
    """Run the full battery of checks and compute a Discord-weighted score."""
    # Base reachability.
    dc, dc_ms = _probe_set(DISCORD_TARGETS, timeout)
    yt, yt_ms = _probe_set(YOUTUBE_TARGETS, timeout)

    # Stability: repeated Discord probes -> success rate + jitter.
    oks = 1 if dc else 0
    lats: List[float] = [dc_ms] if (dc and dc_ms > 0) else []
    for _ in range(max(attempts - 1, 0)):
        o, ms = _probe_set(DISCORD_TARGETS, timeout)
        if o:
            oks += 1
            if ms > 0:
                lats.append(ms)
    denom = max(attempts, 1)
    stability = oks / denom
    jitter = pstdev(lats) if len(lats) >= 2 else 0.0
    latency = (sum(lats) / len(lats)) if lats else (dc_ms or None)

    # Freeze + throughput. Discord gets the full window; YouTube a shorter one.
    dc_freeze, dc_mbps, _dc_reach = _freeze_test(
        DISCORD_STREAM_URLS, timeout, freeze_seconds, stall_timeout
    )
    yt_freeze, yt_mbps, _yt_reach = _freeze_test(
        YOUTUBE_STREAM_URLS, timeout, max(freeze_seconds * 0.5, 5.0), stall_timeout
    )
    throughput = max(dc_mbps, yt_mbps)

    # Voice (signaling + real UDP).
    if enable_voice:
        v_sig = _voice_signaling_ok(timeout)
        v_udp = _stun_udp_ok(min(timeout, 4.0))
    else:
        v_sig = dc
        v_udp = True

    # --- weighted score (Discord-centric, voice mandatory) ----------------
    score = 0.0
    if dc:
        score += 30.0
    if dc_freeze:
        score += 25.0
    if enable_voice:
        if v_sig:
            score += 10.0
        if v_udp:
            score += 12.0
    else:
        score += 22.0
    score += stability * 10.0
    if yt:
        score += 6.0
    if yt_freeze:
        score += 3.0
    score += min(throughput / 10.0, 1.0) * 6.0
    if latency:
        score += max(0.0, 1.0 - min(latency, 1000.0) / 1000.0) * 3.0

    voice_txt = "✓" if (v_sig and v_udp) else ("частично" if (v_sig or v_udp) else "✗")
    detail = (
        f"Discord {'✓' if dc else '✗'}"
        f", голос {voice_txt}"
        f", {'без фриза' if dc_freeze else 'фриз!'}"
        f", {throughput:.1f} Мбит/с"
        f", стаб. {oks}/{denom}"
        f", YouTube {'✓' if yt else '✗'}"
    )

    return DeepResult(
        youtube=yt,
        discord=dc,
        discord_freeze_ok=dc_freeze,
        youtube_freeze_ok=yt_freeze,
        voice_signaling=v_sig,
        voice_udp=v_udp,
        throughput_mbps=throughput,
        stability=stability,
        jitter_ms=jitter,
        latency_ms=latency,
        score=score,
        detail=detail,
    )
