"""Made-up TrueNAS snapshots for previews and tests. No real serials or addresses."""

from __future__ import annotations

import copy
from typing import Any

from .model import Rules

TIB = 2**40
RULES = Rules(bays={"WD-AAAA1111": 1, "WD-BBBB2222": 2})


def _leaf(disk: str | None, status: str = "ONLINE") -> dict:
    return {"type": "DISK", "disk": disk, "status": status, "children": []}


def healthy() -> dict[str, Any]:
    return {
        "info": {"hostname": "truenas", "uptime_seconds": 3 * 86400 + 4 * 3600, "physmem": 32 * 2**30},
        "pools": [{
            "name": "tank", "status": "ONLINE", "healthy": True, "status_detail": None,
            "size": 16 * TIB, "allocated": 6 * TIB,
            "scan": {"function": None, "state": None, "percentage": None, "total_secs_left": None},
            "topology": {"data": [{"type": "MIRROR", "status": "ONLINE", "children": [_leaf("sda"), _leaf("sdb")]}]},
        }],
        "datasets": [{"id": "tank", "used": {"parsed": int(5.8 * TIB)}, "available": {"parsed": int(8.7 * TIB)}}],
        "disks": [
            {"name": "sda", "serial": "WD-BBBB2222", "pool": "tank"},
            {"name": "sdb", "serial": "WD-AAAA1111", "pool": "tank"},
            {"name": "nvme0n1", "serial": "NVME-0001", "pool": "boot-pool"},
        ],
        "temperatures": {"sda": 37.0, "sdb": 38.0, "nvme0n1": 31.0},
        "alerts": [],
        "interfaces": [{"name": "eth0", "state": {"link_state": "LINK_STATE_UP", "aliases": [{"type": "INET", "address": "192.0.2.10"}]}}],
        "reporting": [
            {"name": "cpu", "legend": ["time", "cpu", "cpu0"], "data": [[1, 7, 5]]},
            {"name": "memory", "legend": ["time", "available"], "data": [[1, int(0.59 * 32 * 2**30)]]},
        ],
    }


def degraded() -> dict[str, Any]:
    raw = healthy()
    pool = raw["pools"][0]
    pool.update(status="DEGRADED", healthy=False)
    pool["topology"]["data"][0]["status"] = "DEGRADED"
    pool["topology"]["data"][0]["children"][1] = _leaf(None, "UNAVAIL")
    raw["disks"] = [d for d in raw["disks"] if d["name"] != "sdb"]
    del raw["temperatures"]["sdb"]
    raw["alerts"] = [{"level": "CRITICAL", "klass": "VolumeStatus", "dismissed": False,
                      "formatted": "Pool tank state is DEGRADED: One or more devices could not be used.",
                      "datetime": {"$date": 1795960320000}}]
    return raw


def offline() -> dict[str, Any]:
    raw = healthy()
    raw["pools"][0].update(status="OFFLINE", healthy=False)
    return raw


def hot_disk() -> dict[str, Any]:
    raw = healthy()
    raw["temperatures"]["sda"] = 53.0
    return raw


def nearly_full() -> dict[str, Any]:
    raw = healthy()
    raw["datasets"][0] = {"id": "tank", "used": {"parsed": int(12.8 * TIB)}, "available": {"parsed": int(1.7 * TIB)}}
    return raw


def scrubbing() -> dict[str, Any]:
    raw = healthy()
    raw["pools"][0]["scan"] = {"function": "SCRUB", "state": "SCANNING", "percentage": 58.2, "total_secs_left": 6 * 3600 + 300}
    raw["reporting"][0]["data"] = [[1, 22, 20]]
    raw["temperatures"].update(sda=41.0, sdb=40.0)
    return raw


def with_notices() -> dict[str, Any]:
    raw = copy.deepcopy(healthy())
    raw["alerts"] = [{"level": "WARNING", "klass": "X", "dismissed": False, "formatted": "An update is available."}]
    return raw
