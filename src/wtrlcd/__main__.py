"""Command line: ``wtrlcd run``, ``wtrlcd preview``, ``wtrlcd panel``."""

from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

from PIL import Image

from . import config as config_module
from . import render, samples
from .app import Controller, run
from .model import Level, build_status
from .ntfy import Message
from .panel import HEIGHT, WIDTH, SerialPanel


def cmd_preview(args: argparse.Namespace) -> None:
    """Write every screen and edge state as PNG, from made-up data."""
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    now = time.mktime((2026, 11, 29, 14, 47, 0, 0, 0, -1))
    S = lambda raw: build_status(raw, samples.RULES)  # noqa: E731
    msg = lambda **kw: Message(**{"id": "x", "time": now - 60, "title": "", "body": "", "priority": 3, **kw})  # noqa: E731
    screens = {
        "01-main": render.render_status(S(samples.healthy()), now),
        "02-main-notices": render.render_status(S(samples.with_notices()), now),
        "03-job-scrub": render.render_status(S(samples.scrubbing()), now),
        "04-warning-degraded": render.render_status(S(samples.degraded()), now),
        "05-warning-hot-disk": render.render_status(S(samples.hot_disk()), now),
        "06-warning-nearly-full": render.render_status(S(samples.nearly_full()), now),
        "07-failure-pool-offline": render.render_status(S(samples.offline()), now),
        "08-stale": render.render_main(S(samples.healthy()), now, stale_age=125),
        "09-no-data": render.render_notice("NO DATA", "TrueNAS is not answering. Status unknown.", Level.FAILURE, now=now),
        "10-starting": render.render_notice("Starting…", "Waiting for data from TrueNAS", now=now),
        "11-message": render.render_message(msg(title="Dinner", body="Dinner is ready. Come downstairs."), S(samples.healthy()), now),
        "12-message-urgent": render.render_message(
            msg(priority=5, title="Backup failed", body="The nightly offsite backup did not finish. Check the restic job on the backup host before tonight's run."),
            S(samples.healthy()), now),
        "13-message-during-alarm": render.render_message(msg(body="Courier arrives between 15:00 and 16:00."), S(samples.degraded()), now),
        "14-message-long": render.render_message(msg(body="word " * 80), None, now),
    }
    for name, image in screens.items():
        image.save(out / f"{name}.png")
    print(f"wrote {len(screens)} screens to {out}")


def cmd_once(args: argparse.Namespace) -> None:
    """Fetch live data once and write the resulting screen to a PNG."""
    from .app import make_client
    from .source import fetch_snapshot

    cfg = config_module.load(args.config)
    client = make_client(cfg)
    controller = Controller(cfg, time.time())
    controller.config.quiet_hours = None
    try:
        controller.update(fetch_snapshot(client), time.time())
    finally:
        client.close()
    controller.frame(time.time()).save(args.out)
    print(f"level={controller.status.level.name} wrote {args.out}")


def cmd_panel(args: argparse.Namespace) -> None:
    panel = SerialPanel(args.device)
    try:
        if args.action == "on":
            panel.on()
        elif args.action == "off":
            panel.off()
        else:
            image = Image.open(args.image).convert("RGB")
            if image.size != (WIDTH, HEIGHT):
                raise SystemExit(f"image must be {WIDTH}x{HEIGHT}")
            started = time.monotonic()
            chunks = panel.show(image)
            panel.on()
            print(f"sent {chunks} chunks in {time.monotonic() - started:.2f}s")
    finally:
        panel.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="wtrlcd", description=__doc__)
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run", help="run the display service")
    p.add_argument("-c", "--config", default=None)
    p.set_defaults(func=lambda a: run(config_module.load(a.config)))

    p = sub.add_parser("preview", help="write all screens as PNG from sample data")
    p.add_argument("--out", default="preview")
    p.set_defaults(func=cmd_preview)

    p = sub.add_parser("once", help="render one screen from live TrueNAS data to a PNG")
    p.add_argument("-c", "--config", default=None)
    p.add_argument("--out", default="live.png")
    p.set_defaults(func=cmd_once)

    p = sub.add_parser("panel", help="low-level panel control")
    p.add_argument("action", choices=["on", "off", "image"])
    p.add_argument("image", nargs="?")
    p.add_argument("--device", default=config_module.Config.device)
    p.set_defaults(func=cmd_panel)

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if args.verbose:
        # WebSocket frame traces include the API key and NAS data.
        logging.getLogger("wtrlcd").setLevel(logging.DEBUG)
    args.func(args)


if __name__ == "__main__":
    main()
