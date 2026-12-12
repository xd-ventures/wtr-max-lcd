"""Driver for the AOOSTAR WTR Max front LCD (USB CDC serial, 0416:90a1).

The wire protocol is not documented by the vendor. This module follows the
reverse-engineered description published by the aoostar-rs project
(https://github.com/zehnm/aoostar-rs, docs/lcd_protocol.md) and sends the same
byte sequences in the same order as its reference implementation.

Only commands described there are sent. The firmware is known to hang on
malformed input, so nothing in this module is configurable at the byte level.
"""

from __future__ import annotations

import logging
import os
import select
import time
from pathlib import Path
from typing import Protocol

from PIL import Image, ImageChops

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 960, 376
FRAME_BYTES = WIDTH * HEIGHT * 2
CHUNK = 47  # payload bytes per chunk, taken from the vendor app

_MAGIC = bytes([0xAA, 0x55, 0xAA, 0x55])
CMD_OFF = _MAGIC + bytes([0x0A, 0x00, 0x00, 0x00])
CMD_ON = _MAGIC + bytes([0x0B, 0x00, 0x00, 0x00])
CMD_IMAGE_START = _MAGIC + bytes(
    [0x05, 0x00, 0x00, 0x00, 0x04, 0x00, 0x0F, 0x2F, 0x00, 0x04, 0x0B, 0x00]
)
CMD_IMAGE_CHUNK = _MAGIC + bytes([0x08, 0x00, 0x00, 0x00])
CMD_IMAGE_END = _MAGIC + bytes([0x06, 0x00, 0x00, 0x00])
ACK = b"A"

DEFAULT_DEVICE = "/dev/serial/by-id/usb-Synwit_USB_Virtual_COM-if00"


def to_rgb565_le(image: Image.Image) -> bytes:
    """Convert an image to little-endian RGB565 (R5 G6 B5), row-major."""
    if image.size != (WIDTH, HEIGHT):
        raise ValueError(f"image must be {WIDTH}x{HEIGHT}, got {image.size}")
    r, g, b = image.convert("RGB").split()
    high = ImageChops.add(r.point(lambda v: v & 0xF8), g.point(lambda v: v >> 5))
    low = ImageChops.add(g.point(lambda v: (v & 0x1C) << 3), b.point(lambda v: v >> 3))
    return Image.merge("LA", (low, high)).tobytes()


def image_frames(frame: bytes, previous: bytes | None = None) -> list[bytes]:
    """Build the serial frames for one image.

    Chunks identical to the same offset in ``previous`` are skipped; the panel
    keeps the old content for them.
    """
    if len(frame) != FRAME_BYTES:
        raise ValueError(f"frame must be {FRAME_BYTES} bytes, got {len(frame)}")
    if previous is not None and len(previous) != FRAME_BYTES:
        previous = None
    out = [CMD_IMAGE_START]
    for offset in range(0, FRAME_BYTES, CHUNK):
        chunk = frame[offset : offset + CHUNK]
        if previous is not None and previous[offset : offset + CHUNK] == chunk:
            continue
        out.append(CMD_IMAGE_CHUNK + offset.to_bytes(4, "little") + chunk)
    out.append(CMD_IMAGE_END)
    return out


class Panel(Protocol):
    def on(self) -> None: ...
    def off(self) -> None: ...
    def show(self, image: Image.Image) -> int: ...
    def close(self) -> None: ...


class SerialPanel:
    """The real panel. Linux only; uses termios directly, no pyserial."""

    def __init__(self, device: str = DEFAULT_DEVICE, ack_timeout: float = 1.0):
        import termios
        import tty

        self._termios = termios
        self.device = device
        self.ack_timeout = ack_timeout
        self._previous: bytes | None = None
        self._fd = os.open(device, os.O_RDWR | os.O_NOCTTY)
        tty.setraw(self._fd)
        attrs = termios.tcgetattr(self._fd)
        speed = getattr(termios, "B1500000", termios.B115200)  # ignored by CDC ACM
        attrs[4] = attrs[5] = speed
        termios.tcsetattr(self._fd, termios.TCSANOW, attrs)
        termios.tcflush(self._fd, termios.TCIOFLUSH)

    def _write(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            view = view[os.write(self._fd, view) :]

    def _wait_ack(self) -> bool:
        deadline = time.monotonic() + self.ack_timeout
        while (left := deadline - time.monotonic()) > 0:
            ready, _, _ = select.select([self._fd], [], [], left)
            if ready and ACK in os.read(self._fd, 64):
                return True
        return False

    def _command(self, data: bytes, name: str) -> None:
        self._termios.tcflush(self._fd, self._termios.TCIFLUSH)
        self._write(data)
        if not self._wait_ack():
            raise OSError(f"LCD did not acknowledge '{name}' within {self.ack_timeout}s")

    def on(self) -> None:
        self._command(CMD_ON, "display on")

    def off(self) -> None:
        self._command(CMD_OFF, "display off")

    def show(self, image: Image.Image) -> int:
        """Send an image. Returns the number of chunks transmitted."""
        frame = to_rgb565_le(image)
        frames = image_frames(frame, self._previous)
        self._previous = None  # unknown panel state if we fail midway
        self._termios.tcflush(self._fd, self._termios.TCIFLUSH)
        for data in frames[:-1]:
            self._write(data)
        self._command(frames[-1], "image end")
        self._previous = frame
        return len(frames) - 2

    def close(self) -> None:
        os.close(self._fd)


class FilePanel:
    """Stand-in panel that writes each frame to a PNG. For development."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._previous: bytes | None = None
        self.is_on = True

    def on(self) -> None:
        self.is_on = True
        log.info("panel on")

    def off(self) -> None:
        self.is_on = False
        log.info("panel off")

    def show(self, image: Image.Image) -> int:
        frame = to_rgb565_le(image)
        sent = len(image_frames(frame, self._previous)) - 2
        self._previous = frame
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp.png")
        image.save(tmp)
        tmp.replace(self.path)
        return sent

    def close(self) -> None:
        pass
