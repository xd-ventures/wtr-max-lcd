"""Read-only data collection from the TrueNAS middleware API.

Two transports are provided:

* ``WebSocketClient`` talks JSON-RPC 2.0 to ``wss://<host>/api/current`` with an
  API key. This is what the container uses.
* ``SshMidcltClient`` runs ``midclt call`` over SSH. It needs no API key and is
  meant for development from a workstation.
"""

from __future__ import annotations

import json
import shlex
import time
import ssl
import subprocess
from typing import Any, Protocol

Call = tuple[str, list[Any]]

# Every call below is a read. Nothing in this project writes to TrueNAS.
SNAPSHOT_CALLS: dict[str, Call] = {
    "info": ("system.info", []),
    "pools": ("pool.query", []),
    "datasets": ("pool.dataset.query", [[], {"extra": {"retrieve_children": False, "flat": False}}]),
    "disks": ("disk.query", [[], {"extra": {"pools": True}}]),
    "temperatures": ("disk.temperatures", []),
    "alerts": ("alert.list", []),
    "interfaces": ("interface.query", []),
}


def snapshot_calls(now: float) -> dict[str, Call]:
    """All calls for one poll. CPU and memory are read for the last 90 seconds only."""
    window = {"start": int(now) - 90, "end": int(now), "aggregate": False}
    reporting = ("reporting.netdata_get_data", [[{"name": "cpu"}, {"name": "memory"}], window])
    return {**SNAPSHOT_CALLS, "reporting": reporting}


class ApiError(Exception):
    pass


class Client(Protocol):
    def call_many(self, calls: dict[str, Call]) -> dict[str, Any]: ...
    def close(self) -> None: ...


class WebSocketClient:
    def __init__(self, url: str, api_key: str, verify_tls: bool = True, timeout: float = 15.0):
        if api_key and not url.startswith("wss://"):
            raise ValueError("TrueNAS API keys require a wss:// URL")
        self.url, self.api_key, self.verify_tls, self.timeout = url, api_key, verify_tls, timeout
        self._ws = None
        self._id = 0

    def _connect(self):
        from websockets.sync.client import connect

        context = None
        if self.url.startswith("wss://"):
            context = ssl.create_default_context()
            if not self.verify_tls:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
        self._ws = connect(self.url, ssl=context, open_timeout=self.timeout, max_size=32 * 2**20)
        if self.api_key and self._rpc("auth.login_with_api_key", [self.api_key]) is not True:
            raise ApiError("API key rejected")

    def _rpc(self, method: str, params: list[Any]) -> Any:
        self._id += 1
        self._ws.send(json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}))
        while True:
            reply = json.loads(self._ws.recv(timeout=self.timeout))
            if reply.get("id") != self._id:
                continue  # notification or stale reply
            if "error" in reply:
                err = reply["error"]
                reason = (err.get("data") or {}).get("reason") or err.get("message")
                raise ApiError(f"{method}: {reason}")
            return reply.get("result")

    def call(self, method: str, params: list[Any]) -> Any:
        try:
            if self._ws is None:
                self._connect()
            return self._rpc(method, params)
        except ApiError:
            raise
        except Exception:
            self.close()
            raise

    def call_many(self, calls: dict[str, Call]) -> dict[str, Any]:
        return {name: self.call(method, params) for name, (method, params) in calls.items()}

    def close(self) -> None:
        if self._ws is not None:
            try:
                self._ws.close()
            finally:
                self._ws = None


class SshMidcltClient:
    _MARK = "@@wtrlcd@@"

    def __init__(self, target: str, timeout: float = 30.0):
        self.target, self.timeout = target, timeout

    def call_many(self, calls: dict[str, Call]) -> dict[str, Any]:
        parts = []
        for method, params in calls.values():
            args = " ".join(shlex.quote(json.dumps(p)) for p in params)
            parts.append(f"midclt call {shlex.quote(method)} {args}; echo; echo {self._MARK}")
        proc = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", self.target, "; ".join(parts)],
            capture_output=True, text=True, timeout=self.timeout,
        )
        if proc.returncode != 0:
            raise ApiError(f"ssh failed: {proc.stderr.strip()[:200]}")
        chunks = proc.stdout.split(self._MARK)[: len(calls)]
        if len(chunks) != len(calls):
            raise ApiError("unexpected midclt output")
        return {name: json.loads(chunk) for name, chunk in zip(calls, chunks)}

    def close(self) -> None:
        pass


def fetch_snapshot(client: Client) -> dict[str, Any]:
    return client.call_many(snapshot_calls(time.time()))
