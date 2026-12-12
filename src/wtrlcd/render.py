"""Draw the screens. Pure functions from state to a 960x376 image."""

from __future__ import annotations

import time
from functools import lru_cache
from importlib import resources

from PIL import Image, ImageDraw, ImageFont

from .model import Bay, Level, Status
from .ntfy import Message
from .panel import HEIGHT, WIDTH

BG = (10, 12, 16)
FG = (232, 235, 240)
DIM = (128, 136, 148)
FAINT = (56, 62, 72)
TRACK = (34, 39, 47)
GREEN = (72, 190, 120)
AMBER = (240, 180, 50)
RED = (232, 78, 70)
BLUE = (96, 160, 240)
LEVEL_COLOR = {Level.OK: GREEN, Level.WARNING: AMBER, Level.FAILURE: RED}
LEVEL_WORD = {Level.OK: "ALL GOOD", Level.WARNING: "WARNING", Level.FAILURE: "FAILURE"}
M = 36  # outer margin


@lru_cache(maxsize=None)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    with resources.as_file(resources.files("wtrlcd") / "fonts" / name) as path:
        return ImageFont.truetype(str(path), size)


def _canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    return image, ImageDraw.Draw(image)


def _fit(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont, width: int) -> str:
    if draw.textlength(text, font=f) <= width:
        return text
    while text and draw.textlength(text + "…", font=f) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _wrap(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont, width: int, max_lines: int) -> list[str]:
    lines: list[str] = []
    current = ""
    words = text.split()
    for i, word in enumerate(words):
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=f) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
        current = word
        if len(lines) == max_lines - 1:
            current = _fit(draw, " ".join(words[i:]), f, width)
            break
    if current:
        lines.append(current)
    return lines[:max_lines]


def _duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    days, hours, minutes = minutes // 1440, (minutes // 60) % 24, minutes % 60
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min"


def _size_pair(used: int, total: int) -> str:
    for unit, factor in (("TiB", 2**40), ("GiB", 2**30), ("MiB", 2**20)):
        if total >= factor:
            return f"{used / factor:.1f} / {total / factor:.1f} {unit}"
    return f"{used} / {total} B"


def _clock(now: float) -> str:
    return time.strftime("%H:%M", time.localtime(now))


def _icon(draw: ImageDraw.ImageDraw, level: Level, cx: int, cy: int, r: int) -> None:
    """Each level has its own shape, so colour is never the only signal."""
    color = LEVEL_COLOR[level]
    if level is Level.OK:
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)
        w = max(3, r // 5)
        draw.line((cx - r * 0.45, cy, cx - r * 0.1, cy + r * 0.38, cx + r * 0.5, cy - r * 0.35), fill=BG, width=w, joint="curve")
    elif level is Level.WARNING:
        draw.polygon(((cx, cy - r), (cx + r * 1.1, cy + r * 0.9), (cx - r * 1.1, cy + r * 0.9)), fill=color)
        w = max(3, r // 5)
        draw.line((cx, cy - r * 0.35, cx, cy + r * 0.3), fill=BG, width=w)
        draw.ellipse((cx - w / 2, cy + r * 0.5, cx + w / 2, cy + r * 0.5 + w), fill=BG)
    else:
        draw.rounded_rectangle((cx - r, cy - r, cx + r, cy + r), radius=r // 4, fill=color)
        w, d = max(3, r // 5), r * 0.45
        draw.line((cx - d, cy - d, cx + d, cy + d), fill=BG, width=w)
        draw.line((cx - d, cy + d, cx + d, cy - d), fill=BG, width=w)


def _bar(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], fraction: float, color) -> None:
    x0, y0, x1, y1 = box
    radius = (y1 - y0) // 2
    draw.rounded_rectangle(box, radius=radius, fill=TRACK)
    fraction = min(1.0, max(0.0, fraction))
    if fraction >= 0.005:
        draw.rounded_rectangle((x0, y0, x0 + max(y1 - y0, int((x1 - x0) * fraction)), y1), radius=radius, fill=color)


def _bays(draw: ImageDraw.ImageDraw, bays: list[Bay], x: int, y: int) -> int:
    """Draw drive bays in physical order, left to right. Returns the right edge."""
    w, h, gap = 54, 60, 10
    for bay in bays:
        box = (x, y, x + w, y + h)
        if bay.state == "empty":
            draw.rounded_rectangle(box, radius=8, outline=FAINT, width=2)
            draw.text((x + w / 2, y + h / 2), str(bay.number), font=font(22), fill=FAINT, anchor="mm")
        elif bay.state == "ok":
            draw.rounded_rectangle(box, radius=8, fill=TRACK, outline=GREEN, width=2)
            draw.text((x + w / 2, y + 20), str(bay.number), font=font(22, True), fill=FG, anchor="mm")
            draw.ellipse((x + w / 2 - 6, y + 39, x + w / 2 + 6, y + 51), fill=GREEN)
        else:
            draw.rounded_rectangle(box, radius=8, fill=RED)
            draw.text((x + w / 2, y + 20), str(bay.number), font=font(22, True), fill=BG, anchor="mm")
            draw.text((x + w / 2, y + 44), "!", font=font(24, True), fill=BG, anchor="mm")
        x += w + gap
    return x - gap


def _header(draw: ImageDraw.ImageDraw, status: Status | None, now: float, hostname: str = "") -> None:
    name = status.hostname if status else hostname
    draw.text((M, 44), name, font=font(26), fill=DIM, anchor="ls")
    right = _clock(now)
    if status and status.address:
        right = f"{status.address}   ·   {right}"
    draw.text((WIDTH - M, 44), right, font=font(26), fill=DIM, anchor="rs")


def _metrics(draw: ImageDraw.ImageDraw, status: Status, y: int) -> None:
    items = [
        ("CPU", f"{status.cpu_percent:.0f}%" if status.cpu_percent is not None else "–"),
        ("RAM", f"{status.ram_percent:.0f}%" if status.ram_percent is not None else "–"),
        ("DISK", f"{status.max_disk_temp:.0f}°C" if status.max_disk_temp is not None else "–"),
    ]
    x = WIDTH - M
    for label, value in reversed(items):
        draw.text((x, y), value, font=font(30, True), fill=FG, anchor="rs")
        draw.text((x - 90, y), label, font=font(20), fill=DIM, anchor="rs")
        x -= 172


def _stale_note(draw: ImageDraw.ImageDraw, age: float) -> None:
    text = f"data from {_duration(age)} ago" if age >= 60 else f"data from {int(age)} s ago"
    f = font(22, True)
    w = draw.textlength(text, font=f) + 28
    draw.rounded_rectangle((WIDTH / 2 - w / 2, 16, WIDTH / 2 + w / 2, 54), radius=19, fill=AMBER)
    draw.text((WIDTH / 2, 35), text, font=f, fill=BG, anchor="mm")


def render_main(status: Status, now: float, stale_age: float | None = None) -> Image.Image:
    image, draw = _canvas()
    _header(draw, status, now)
    level = status.level
    _icon(draw, level, M + 34, 122, 34)
    draw.text((M + 92, 122), LEVEL_WORD[level], font=font(60, True), fill=FG, anchor="lm")
    draw.text((WIDTH - M, 112), f"up {_duration(status.uptime_seconds)}", font=font(26), fill=DIM, anchor="rm")
    if status.notices:
        note = f"{status.notices} notice{'s' if status.notices != 1 else ''} in TrueNAS"
        draw.text((WIDTH - M, 146), note, font=font(20), fill=DIM, anchor="rm")

    y = 190
    for pool in status.pools[:2]:
        draw.text((M, y + 13), _fit(draw, pool.name, font(28, True), 120), font=font(28, True), fill=FG, anchor="lm")
        color = AMBER if pool.fraction >= 0.85 else BLUE
        _bar(draw, (M + 132, y, 600, y + 26), pool.fraction, color)
        draw.text((624, y + 13), f"{_size_pair(pool.used, pool.total)}   {pool.fraction:.0%}", font=font(26), fill=FG, anchor="lm")
        y += 42
    if not status.pools:
        draw.text((M, y + 13), "No data pool", font=font(28), fill=DIM, anchor="lm")

    _bays(draw, status.bays, M, 284)
    _metrics(draw, status, 334)
    if stale_age is not None:
        image = Image.blend(image, Image.new("RGB", image.size, BG), 0.55)
        _stale_note(ImageDraw.Draw(image), stale_age)
    return image


def render_alarm(status: Status, now: float) -> Image.Image:
    alarm = status.alarm
    assert alarm is not None
    image, draw = _canvas()
    color = LEVEL_COLOR[alarm.level]
    draw.rectangle((0, 0, WIDTH, 8), fill=color)
    _icon(draw, alarm.level, M + 30, 70, 30)
    draw.text((M + 84, 52), LEVEL_WORD[alarm.level], font=font(26, True), fill=color, anchor="lm")
    draw.text((WIDTH - M, 52), _clock(now), font=font(26), fill=DIM, anchor="rm")
    f = font(40, True)
    draw.text((M + 84, 96), _fit(draw, alarm.headline, f, WIDTH - 2 * M - 84), font=f, fill=FG, anchor="lm")

    y = 162
    lines: list[str] = []
    for detail in alarm.details:
        lines += _wrap(draw, detail, font(28), WIDTH - 2 * M - 84, 2)
    for line in lines[:3]:
        draw.text((M + 84, y), line, font=font(28), fill=FG, anchor="lm")
        y += 38

    _bays(draw, status.bays, M, 284)
    footer = []
    if len(status.alarms) > 1:
        footer.append(f"+{len(status.alarms) - 1} more")
    if alarm.since:
        footer.append(f"since {time.strftime('%H:%M', time.localtime(alarm.since))}")
    draw.text((WIDTH - M, 320), "   ·   ".join(footer), font=font(26), fill=DIM, anchor="rm")
    return image


def render_job(status: Status, now: float) -> Image.Image:
    job = status.job
    assert job is not None
    image, draw = _canvas()
    _header(draw, status, now)
    draw.text((M, 108), job.title, font=font(44, True), fill=FG, anchor="lm")
    if job.seconds_left:
        draw.text((WIDTH - M, 112), f"about {_duration(job.seconds_left)} left", font=font(26), fill=DIM, anchor="rm")
    _bar(draw, (M, 162, WIDTH - M - 130, 198), job.fraction, BLUE)
    draw.text((WIDTH - M, 180), f"{job.fraction:.0%}", font=font(44, True), fill=FG, anchor="rm")
    _bays(draw, status.bays, M, 284)
    _metrics(draw, status, 334)
    return image


def render_message(message: Message, status: Status | None, now: float) -> Image.Image:
    image, draw = _canvas()
    urgent = message.priority >= 4
    accent = AMBER if urgent else BLUE
    draw.rectangle((0, 0, WIDTH, 8), fill=accent)
    draw.text((M, 50), "URGENT MESSAGE" if urgent else "MESSAGE", font=font(24, True), fill=accent, anchor="lm")
    stamp = time.strftime("%H:%M", time.localtime(message.time))
    draw.text((WIDTH - M, 50), f"received {stamp}", font=font(24), fill=DIM, anchor="rm")

    y = 104
    width = WIDTH - 2 * M
    if message.title:
        f = font(42, True)
        draw.text((M, y), _fit(draw, message.title, f, width), font=f, fill=FG, anchor="lm")
        y += 58
    lines_left = 4 if message.title else 5
    for size, max_lines in ((44, 2), (36, 3), (30, lines_left)):
        f = font(size)
        lines = _wrap(draw, message.body, f, width, max_lines)
        if " ".join(lines).rstrip("…") == message.body.rstrip("…") or size == 30:
            break
    for line in lines:
        draw.text((M, y), line, font=f, fill=FG, anchor="lm")
        y += int(size * 1.3)

    # The NAS status never disappears behind a message.
    draw.line((M, 316, WIDTH - M, 316), fill=FAINT, width=1)
    if status is None:
        draw.text((M, 344), "NAS status unknown", font=font(24), fill=DIM, anchor="lm")
    else:
        level = status.level
        _icon(draw, level, M + 14, 344, 14)
        text = LEVEL_WORD[level] if level is Level.OK else f"{LEVEL_WORD[level]}: {status.alarm.headline}"
        f = font(24, True)
        draw.text((M + 40, 344), _fit(draw, text, f, width - 120), font=f, fill=LEVEL_COLOR[level], anchor="lm")
    draw.text((WIDTH - M, 344), _clock(now), font=font(24), fill=DIM, anchor="rm")
    return image


def render_notice(title: str, subtitle: str = "", level: Level | None = None, hostname: str = "", now: float | None = None) -> Image.Image:
    """Full-screen single statement: starting, shutting down, no data."""
    image, draw = _canvas()
    if now is not None:
        _header(draw, None, now, hostname)
    color = FG if level is None else LEVEL_COLOR[level]
    if level is not None:
        draw.rectangle((0, 0, WIDTH, 8), fill=color)
    draw.text((WIDTH / 2, 170), title, font=font(56, True), fill=color, anchor="mm")
    if subtitle:
        draw.text((WIDTH / 2, 236), subtitle, font=font(28), fill=DIM, anchor="mm")
    return image


def render_status(status: Status, now: float, stale_age: float | None = None) -> Image.Image:
    """Pick the screen for a status: alarm beats job beats main."""
    if stale_age is None and status.alarm is not None:
        return render_alarm(status, now)
    if stale_age is None and status.job is not None:
        return render_job(status, now)
    return render_main(status, now, stale_age)
