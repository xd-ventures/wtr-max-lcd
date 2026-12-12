import logging
import sys
from urllib.error import HTTPError, URLError

import pytest

from wtrlcd import __main__ as cli
from wtrlcd.ntfy import Subscriber
from wtrlcd.source import WebSocketClient


def test_api_key_requires_encrypted_websocket():
    with pytest.raises(ValueError, match="wss://"):
        WebSocketClient("ws://nas.example/api/current", api_key="sample-key")


def test_verbose_logging_excludes_websocket_frames(monkeypatch, capsys, caplog):
    caplog.set_level(logging.WARNING)
    caplog.set_level(logging.NOTSET, logger="wtrlcd")
    monkeypatch.setattr(logging.getLogger(), "handlers", [])
    monkeypatch.setattr(sys, "argv", ["wtrlcd", "-v", "preview"])

    def emit_logs(args):
        logging.getLogger("wtrlcd.app").debug("frame sent")
        logging.getLogger("websockets.client").debug("private frame")

    monkeypatch.setattr(cli, "cmd_preview", emit_logs)
    cli.main()
    output = capsys.readouterr().err
    assert "frame sent" in output
    assert "private frame" not in output


@pytest.mark.parametrize(
    ("error", "diagnostic"),
    [
        (HTTPError("https://ntfy.example", 403, "private-topic", {}, None), "HTTP 403"),
        (URLError("private-topic"), "URLError"),
    ],
)
def test_ntfy_errors_keep_topic_private(monkeypatch, caplog, error, diagnostic):
    subscriber = Subscriber("https://ntfy.example", "private-topic")

    def fail():
        subscriber.stop()
        raise error

    monkeypatch.setattr(subscriber, "_follow", fail)
    subscriber.run()
    assert diagnostic in caplog.text
    assert "private-topic" not in caplog.text
