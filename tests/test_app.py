import time

from wtrlcd import samples
from wtrlcd.app import Controller, in_quiet_hours
from wtrlcd.config import Config, load
from wtrlcd.ntfy import Message, parse_event


def at(hour, minute=0):
    return time.mktime((2026, 11, 29, hour, minute, 0, 0, 0, -1))


def controller(**kw):
    cfg = Config(rules=samples.RULES, **kw)
    return Controller(cfg, at(12))


def test_quiet_hours_wrap_midnight():
    assert in_quiet_hours((23, 7), at(23, 30)) and in_quiet_hours((23, 7), at(3))
    assert not in_quiet_hours((23, 7), at(7)) and not in_quiet_hours(None, at(3))


def test_screen_is_off_at_night_unless_alarm():
    c = controller()
    c.update(samples.healthy(), at(2))
    assert c.frame(at(2)) is None
    c.update(samples.degraded(), at(2))
    assert c.frame(at(2)) is not None


def test_stale_and_no_data():
    c = controller()
    assert c.frame(at(12)) is not None  # "Starting…"
    c.update(samples.healthy(), at(12))
    fresh = c.frame(at(12)).tobytes()
    assert c.frame(at(12, 1)).tobytes() != fresh  # stale, dimmed
    c.update(samples.degraded(), at(12))
    # after no_data_after the last known status is not shown at all
    assert c.frame(at(12, 10)).tobytes() != c.frame(at(12, 1)).tobytes()


def test_message_shows_then_expires_and_respects_quiet_hours():
    c = controller()
    c.update(samples.healthy(), at(12))
    base = c.frame(at(12)).tobytes()
    c.add_message(Message("a", at(12), "", "hello", 3), at(12))
    assert c.frame(at(12)).tobytes() != base
    c.update(samples.healthy(), at(12, 2))
    assert c.current is not None and c.frame(at(12, 2)) is not None and c.current is None
    c.add_message(Message("b", at(2), "", "low", 3), at(2))
    assert not c.queue
    c.add_message(Message("c", at(2), "", "urgent", 5), at(2))
    assert c.frame(at(2)) is not None


def test_parse_event():
    line = b'{"id":"abc","time":1700000000,"event":"message","topic":"t","title":"Hi","message":"a\\nb\\u0007c","priority":5}'
    m = parse_event(line)
    assert (m.id, m.title, m.body, m.priority) == ("abc", "Hi", "a b c", 5)
    assert parse_event(b'{"event":"keepalive"}') is None
    assert parse_event(b"not json") is None
    assert parse_event(b'{"event":"message","message":"x","priority":"99"}').priority == 5
    assert len(parse_event(('{"event":"message","message":"%s"}' % ("x" * 1000)).encode()).body) == 280


def test_config(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('[display]\nquiet_hours = [22, 6]\n[ntfy]\nserver = "https://ntfy.example"\n[bays]\nSER1 = 3\n[alarms]\ndisk_temp_warning = 45\n')
    cfg = load(f, {"WTRLCD_NTFY_TOPIC": "secret-topic"})
    assert cfg.quiet_hours == (22, 6) and cfg.ntfy_server == "https://ntfy.example"
    assert cfg.ntfy_topic == "secret-topic" and cfg.rules.bays == {"SER1": 3} and cfg.rules.disk_temp_warning == 45
