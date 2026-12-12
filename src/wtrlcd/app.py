"""Decide what the screen shows, and keep it current."""

from __future__ import annotations

import logging
import signal
import threading
import time
from collections import deque
from typing import Any, Callable

from PIL import Image

from . import render
from .config import Config
from .model import Level, Status, build_status
from .ntfy import Message, Subscriber
from .panel import FilePanel, Panel, SerialPanel
from .source import Client, SshMidcltClient, WebSocketClient, fetch_snapshot

log = logging.getLogger(__name__)
WAKE_LEVELS = {"warning": Level.WARNING, "failure": Level.FAILURE, "never": None}


def in_quiet_hours(quiet: tuple[int, int] | None, now: float) -> bool:
    if not quiet:
        return False
    start, end = quiet
    hour = time.localtime(now).tm_hour
    return start <= hour < end if start < end else hour >= start or hour < end


class Controller:
    """Pure decision logic. ``frame`` returns the image to show, or None for "screen off"."""

    def __init__(self, config: Config, started: float):
        self.config = config
        self.started = started
        self.status: Status | None = None
        self.status_time: float | None = None
        self.queue: deque[Message] = deque(maxlen=20)
        self.current: Message | None = None
        self.current_until = 0.0

    def update(self, raw: dict[str, Any], now: float) -> None:
        self.status = build_status(raw, self.config.rules)
        self.status_time = now

    def add_message(self, message: Message, now: float) -> None:
        quiet = in_quiet_hours(self.config.quiet_hours, now)
        if quiet and message.priority < self.config.ntfy_wake_priority:
            log.info("quiet hours: not showing message %s (priority %d)", message.id, message.priority)
            return
        self.queue.append(message)

    def _message(self, now: float) -> Message | None:
        if self.current and now >= self.current_until:
            self.current = None
        if self.current is None and self.queue:
            self.current = self.queue.popleft()
            self.current_until = now + self.config.message_seconds.get(self.current.priority, 60)
        return self.current

    def frame(self, now: float) -> Image.Image | None:
        age = None if self.status_time is None else now - self.status_time
        fresh = age is not None and age <= self.config.stale_after
        status = self.status if age is not None and age <= self.config.no_data_after else None
        message = self._message(now)

        if in_quiet_hours(self.config.quiet_hours, now) and message is None:
            wake = WAKE_LEVELS[self.config.wake_level]
            alarming = fresh and status is not None and wake is not None and status.level >= wake
            if not alarming:
                return None

        if message is not None:
            return render.render_message(message, status if fresh else None, now)
        if status is None:
            if self.status_time is None and now - self.started < self.config.no_data_after:
                return render.render_notice("Starting…", "Waiting for data from TrueNAS", now=now)
            return render.render_notice("NO DATA", "TrueNAS is not answering. Status unknown.", Level.FAILURE, now=now)
        return render.render_status(status, now, None if fresh else age)


def make_panel(config: Config) -> Panel:
    return FilePanel(config.preview_file) if config.preview_file else SerialPanel(config.device)


def make_client(config: Config) -> Client:
    if config.truenas_ssh:
        return SshMidcltClient(config.truenas_ssh)
    return WebSocketClient(config.truenas_url, config.truenas_api_key, config.truenas_verify_tls)


def run(config: Config, clock: Callable[[], float] = time.time) -> None:
    panel = make_panel(config)
    client = make_client(config)
    controller = Controller(config, clock())
    subscriber = None
    if config.ntfy_topic:
        subscriber = Subscriber(config.ntfy_server, config.ntfy_topic, config.ntfy_token or None)
        subscriber.start()
        log.info("ntfy: following a topic on %s", config.ntfy_server)

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    is_on: bool | None = None
    last_bytes: bytes | None = None
    next_poll = 0.0
    try:
        while not stop.is_set():
            now = clock()
            if now >= next_poll:
                next_poll = now + config.poll_seconds
                try:
                    controller.update(fetch_snapshot(client), clock())
                except Exception as exc:
                    log.warning("TrueNAS poll failed: %s", exc)
            while subscriber is not None and not subscriber.messages.empty():
                controller.add_message(subscriber.messages.get_nowait(), now)

            image = controller.frame(clock())
            try:
                if image is None:
                    if is_on is not False:
                        panel.off()
                        is_on = False
                else:
                    if config.rotate:
                        image = image.rotate(180)
                    data = image.tobytes()
                    if data != last_bytes:
                        sent = panel.show(image)
                        last_bytes = data
                        log.debug("frame sent, %d chunks", sent)
                    if is_on is not True:
                        panel.on()
                        is_on = True
            except OSError as exc:
                log.error("panel error: %s", exc)
                is_on, last_bytes = None, None
            stop.wait(2.0)
    finally:
        # A stopped service must not leave a stale "ALL GOOD" on the screen.
        try:
            panel.off()
        except OSError as exc:
            log.error("could not switch the panel off: %s", exc)
        panel.close()
        client.close()
        if subscriber is not None:
            subscriber.stop()
