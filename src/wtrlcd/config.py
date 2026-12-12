"""Configuration: a TOML file for settings, environment variables for secrets."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .model import Rules
from .panel import DEFAULT_DEVICE


@dataclass
class Config:
    # Panel
    device: str = DEFAULT_DEVICE
    preview_file: str | None = None  # write frames to this PNG instead of the panel
    rotate: int = 0  # 0 or 180
    # TrueNAS
    truenas_url: str = "wss://localhost/api/current"
    truenas_verify_tls: bool = True
    truenas_api_key: str = ""  # env WTRLCD_TRUENAS_API_KEY
    truenas_ssh: str | None = None  # development: user@host, uses midclt over SSH
    poll_seconds: float = 10.0
    stale_after: float = 30.0
    no_data_after: float = 300.0
    # Behaviour
    quiet_hours: tuple[int, int] | None = (23, 7)  # local time, [start, end)
    wake_level: str = "warning"  # alarms at or above this level wake the screen at night
    # ntfy
    ntfy_server: str = "https://ntfy.sh"
    ntfy_topic: str = ""  # env WTRLCD_NTFY_TOPIC
    ntfy_token: str = ""  # env WTRLCD_NTFY_TOKEN
    ntfy_wake_priority: int = 4  # messages at or above this priority show during quiet hours
    # seconds a message stays on screen, by ntfy priority 1..5
    message_seconds: dict[int, int] = field(default_factory=lambda: {1: 30, 2: 30, 3: 60, 4: 300, 5: 900})
    rules: Rules = field(default_factory=lambda: Rules(bays={}))


_SECRETS = {
    "WTRLCD_TRUENAS_API_KEY": "truenas_api_key",
    "WTRLCD_NTFY_TOPIC": "ntfy_topic",
    "WTRLCD_NTFY_TOKEN": "ntfy_token",
}


def load(path: str | os.PathLike | None, env: dict[str, str] | None = None) -> Config:
    env = os.environ if env is None else env
    data = tomllib.loads(Path(path).read_text()) if path else {}
    config = Config()
    for section in ("panel", "truenas", "display", "ntfy"):
        for key, value in data.get(section, {}).items():
            name = key if hasattr(config, key) else f"{section}_{key}"
            if not hasattr(config, name):
                raise ValueError(f"unknown setting [{section}] {key}")
            if name == "quiet_hours":
                value = tuple(value) if value else None
            if name == "message_seconds":
                value = {int(k): int(v) for k, v in value.items()}
            setattr(config, name, value)
    alarms = data.get("alarms", {})
    config.rules = Rules(
        bays={str(serial): int(bay) for serial, bay in data.get("bays", {}).items()},
        bay_count=int(alarms.get("bay_count", 6)),
        disk_temp_warning=float(alarms.get("disk_temp_warning", 50)),
        pool_usage_warning=float(alarms.get("pool_usage_warning", 0.85)),
    )
    for variable, name in _SECRETS.items():
        if env.get(variable):
            setattr(config, name, env[variable])
    if config.rotate not in (0, 180):
        raise ValueError("rotate must be 0 or 180")
    return config
