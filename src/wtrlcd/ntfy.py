"""Receive custom messages from an ntfy topic (https://ntfy.sh or self-hosted).

Messages are display-only text. Nothing received here is ever interpreted as a
command. Anyone who knows the topic name of an unprotected topic can put text
on the screen, so treat the topic name as a secret or use an access token.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

log = logging.getLogger(__name__)

MAX_TITLE = 60
MAX_BODY = 280


@dataclass
class Message:
    id: str
    time: float
    title: str
    body: str
    priority: int  # 1 (min) .. 5 (urgent), ntfy default is 3


def _clean(text: object, limit: int) -> str:
    text = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in str(text or ""))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def parse_event(line: str | bytes) -> Message | None:
    """Parse one line of the ntfy JSON stream. Returns None for non-messages."""
    try:
        event = json.loads(line)
    except (ValueError, TypeError):
        return None
    if not isinstance(event, dict) or event.get("event") != "message":
        return None
    body = _clean(event.get("message"), MAX_BODY)
    title = _clean(event.get("title"), MAX_TITLE)
    if not body and not title:
        return None
    try:
        priority = min(5, max(1, int(event.get("priority") or 3)))
    except (TypeError, ValueError):
        priority = 3
    try:
        when = float(event.get("time") or time.time())
    except (TypeError, ValueError):
        when = time.time()
    return Message(str(event.get("id") or ""), when, title, body, priority)


class Subscriber(threading.Thread):
    """Background thread that follows a topic and queues incoming messages."""

    def __init__(self, server: str, topic: str, token: str | None = None):
        super().__init__(name="ntfy", daemon=True)
        self.url = f"{server.rstrip('/')}/{urllib.parse.quote(topic, safe=',')}/json"
        self.token = token
        self.messages: queue.Queue[Message] = queue.Queue(maxsize=50)
        self.connected = False
        self._last_id: str | None = None
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def _follow(self) -> None:
        # Only replay what we missed during a reconnect, never old history.
        url = self.url + (f"?since={urllib.parse.quote(self._last_id)}" if self._last_id else "")
        request = urllib.request.Request(url, headers={"User-Agent": "wtrlcd"})
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        # ntfy sends a keepalive every 45 s, so a 120 s read timeout means a dead link.
        with urllib.request.urlopen(request, timeout=120) as response:
            self.connected = True
            for line in response:
                if self._stop.is_set():
                    return
                message = parse_event(line)
                if message is None:
                    continue
                self._last_id = message.id or self._last_id
                try:
                    self.messages.put_nowait(message)
                except queue.Full:
                    log.warning("ntfy queue full, dropping message %s", message.id)

    def run(self) -> None:
        delay = 2.0
        while not self._stop.is_set():
            try:
                self._follow()
                delay = 2.0
            except urllib.error.HTTPError as exc:
                log.warning("ntfy connection lost: HTTP %d", exc.code)
            except Exception as exc:  # error text may include the private topic URL
                log.warning("ntfy connection lost: %s", type(exc).__name__)
            self.connected = False
            self._stop.wait(delay)
            delay = min(delay * 2, 120.0)
