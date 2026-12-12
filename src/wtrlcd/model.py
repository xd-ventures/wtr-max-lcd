"""Turn a raw TrueNAS snapshot into what the screen needs to say."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any


class Level(IntEnum):
    OK = 0
    WARNING = 1
    FAILURE = 2


@dataclass
class Bay:
    number: int
    state: str  # "empty" | "ok" | "problem"
    serial: str | None = None
    temperature: float | None = None


@dataclass
class Pool:
    name: str
    status: str
    healthy: bool
    used: int
    total: int

    @property
    def fraction(self) -> float:
        return self.used / self.total if self.total else 0.0


@dataclass
class Job:
    title: str
    fraction: float
    seconds_left: int | None


@dataclass
class Alarm:
    level: Level
    headline: str
    details: list[str] = field(default_factory=list)
    since: float | None = None  # unix time


@dataclass
class Status:
    hostname: str
    address: str | None
    uptime_seconds: float
    pools: list[Pool]
    bays: list[Bay]
    cpu_percent: float | None
    ram_percent: float | None
    max_disk_temp: float | None
    alarms: list[Alarm]
    job: Job | None
    notices: int  # TrueNAS alerts below alarm level

    @property
    def level(self) -> Level:
        return max((a.level for a in self.alarms), default=Level.OK)

    @property
    def alarm(self) -> Alarm | None:
        return max(self.alarms, key=lambda a: a.level, default=None)


@dataclass
class Rules:
    bays: dict[str, int]  # disk serial -> bay number (1-based, left to right)
    bay_count: int = 6
    disk_temp_warning: float = 50.0
    pool_usage_warning: float = 0.85


FAILURE_ALERTS = {"CRITICAL", "ALERT", "EMERGENCY"}
WARNING_ALERTS = {"ERROR"}
SCAN_NAMES = {"SCRUB": "Scrub", "RESILVER": "Rebuild"}


def _date(value: Any) -> float | None:
    if isinstance(value, dict) and "$date" in value:
        return value["$date"] / 1000
    return None


def _leaf_vdevs(node: dict) -> list[dict]:
    children = node.get("children") or []
    if not children:
        return [node]
    return [leaf for child in children for leaf in _leaf_vdevs(child)]


def _short_serial(serial: str | None) -> str:
    return f"S/N …{serial[-4:]}" if serial else "serial unknown"


def build_status(raw: dict[str, Any], rules: Rules) -> Status:
    info = raw["info"]
    disks = {d["name"]: d for d in raw["disks"]}
    by_serial = {d["serial"]: d for d in raw["disks"] if d.get("serial")}
    temps = raw.get("temperatures") or {}
    datasets = {d["id"]: d for d in raw.get("datasets") or []}
    alarms: list[Alarm] = []
    problem_serials: set[str] = set()

    def bay_label(serial: str | None) -> str:
        bay = rules.bays.get(serial or "")
        return f"Disk in bay {bay}" if bay else "A disk"

    pools: list[Pool] = []
    job: Job | None = None
    for p in raw["pools"]:
        root = datasets.get(p["name"])
        if root:
            used = root["used"]["parsed"]
            total = used + root["available"]["parsed"]
        else:
            used, total = p.get("allocated") or 0, p.get("size") or 0
        pool = Pool(p["name"], p["status"], bool(p["healthy"]), used, total)
        pools.append(pool)

        members = {d["serial"] for d in raw["disks"] if d.get("pool") == p["name"] and d.get("serial")}
        expected = {s for s in rules.bays if s in members or s not in by_serial}
        bad: list[str | None] = []
        for group in (p.get("topology") or {}).values():
            for vdev in group or []:
                for leaf in _leaf_vdevs(vdev):
                    if leaf.get("status") in (None, "ONLINE"):
                        continue
                    disk = disks.get(leaf.get("disk") or "")
                    bad.append(disk["serial"] if disk else None)
        # A disk that vanished has no name in the topology; find it among the configured bays.
        missing = sorted(s for s in expected if s not in by_serial)
        known = [s for s in bad if s]
        unknown = len(bad) - len(known)
        known += missing[:unknown] if unknown else []
        problem_serials.update(known)

        if p["status"] == "ONLINE" and p["healthy"]:
            pass
        elif p["status"] == "DEGRADED":
            n = max(len(bad), 1)
            details = [f"{bay_label(s)} is not responding ({_short_serial(s)})" for s in known[:2]]
            details.append("Data is safe, but there is no spare redundancy.")
            alarms.append(Alarm(Level.WARNING, f"Pool {p['name']} is running without {'one disk' if n == 1 else f'{n} disks'}", details))
        elif p["status"] == "ONLINE":
            detail = p.get("status_detail") or "TrueNAS reports a problem with this pool."
            alarms.append(Alarm(Level.WARNING, f"Pool {p['name']} needs attention", [detail]))
        else:
            alarms.append(Alarm(Level.FAILURE, f"Pool {p['name']} is {p['status'].lower()}", ["Data on this pool is not available."]))

        if pool.fraction >= rules.pool_usage_warning:
            alarms.append(Alarm(Level.WARNING, f"Pool {p['name']} is {pool.fraction:.0%} full", ["Free up space or add capacity."]))

        scan = p.get("scan") or {}
        if scan.get("state") == "SCANNING" and job is None:
            name = SCAN_NAMES.get(scan.get("function"), "Scan")
            job = Job(f"{name} of pool {p['name']}", (scan.get("percentage") or 0) / 100, scan.get("total_secs_left"))

    for name, temp in temps.items():
        disk = disks.get(name)
        if temp is not None and disk and disk.get("serial") in rules.bays and temp >= rules.disk_temp_warning:
            problem_serials.add(disk["serial"])
            alarms.append(Alarm(Level.WARNING, f"{bay_label(disk['serial'])} is hot: {temp:.0f}°C", ["Check the fans and the room temperature."]))

    # TrueNAS raises its own alert for an unhealthy pool. We already say that in
    # plainer words and with the bay number, so use it only for the start time.
    pool_alarms = [a for a in alarms if a.headline.startswith("Pool ")]
    notices = 0
    for alert in raw.get("alerts") or []:
        if alert.get("dismissed"):
            continue
        if alert.get("klass") == "VolumeStatus" and pool_alarms:
            for alarm in pool_alarms:
                alarm.since = alarm.since or _date(alert.get("datetime"))
            continue
        level = alert.get("level")
        text = " ".join(str(alert.get("formatted") or alert.get("klass") or "TrueNAS alert").split())
        if level in FAILURE_ALERTS:
            alarms.append(Alarm(Level.FAILURE, "TrueNAS reports a critical problem", [text], _date(alert.get("datetime"))))
        elif level in WARNING_ALERTS:
            alarms.append(Alarm(Level.WARNING, "TrueNAS reports an error", [text], _date(alert.get("datetime"))))
        else:
            notices += 1

    bays = []
    by_bay = {n: s for s, n in rules.bays.items()}
    for number in range(1, rules.bay_count + 1):
        serial = by_bay.get(number)
        if serial is None:
            bays.append(Bay(number, "empty"))
            continue
        disk = by_serial.get(serial)
        state = "problem" if serial in problem_serials or disk is None else "ok"
        bays.append(Bay(number, state, serial, temps.get(disk["name"]) if disk else None))

    address = None
    for iface in raw.get("interfaces") or []:
        state = iface.get("state") or {}
        if state.get("link_state") != "LINK_STATE_UP":
            continue
        address = next((a["address"] for a in state.get("aliases") or [] if a.get("type") == "INET"), None)
        if address:
            break

    cpu = ram = None
    for graph in raw.get("reporting") or []:
        rows = [r for r in graph.get("data") or [] if r and all(v is not None for v in r)]
        if not rows:
            continue
        legend = graph.get("legend") or []
        last = dict(zip(legend, rows[-1]))
        if graph.get("name") == "cpu" and "cpu" in legend:
            # Average the last 30 samples so the number does not jitter.
            recent = [r[legend.index("cpu")] for r in rows[-30:]]
            cpu = sum(recent) / len(recent)
        if graph.get("name") == "memory" and "available" in last and info.get("physmem"):
            ram = 100 * (1 - last["available"] / info["physmem"])

    bay_temps = [b.temperature for b in bays if b.temperature is not None]
    return Status(
        hostname=info.get("hostname") or "truenas",
        address=address,
        uptime_seconds=info.get("uptime_seconds") or 0,
        pools=pools,
        bays=bays,
        cpu_percent=cpu,
        ram_percent=ram,
        max_disk_temp=max(bay_temps, default=None),
        alarms=alarms,
        job=job,
        notices=notices,
    )
