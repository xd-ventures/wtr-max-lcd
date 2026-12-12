from wtrlcd import samples
from wtrlcd.model import Level, build_status


def status(raw):
    return build_status(raw, samples.RULES)


def test_healthy():
    s = status(samples.healthy())
    assert s.level is Level.OK and s.alarm is None and s.job is None
    assert [b.state for b in s.bays] == ["ok", "ok", "empty", "empty", "empty", "empty"]
    assert s.address == "192.0.2.10"
    assert round(s.ram_percent) == 41 and s.cpu_percent == 7 and s.max_disk_temp == 38
    assert round(s.pools[0].fraction, 2) == 0.40


def test_degraded_names_the_bay_and_drops_duplicate_alert():
    s = status(samples.degraded())
    assert s.level is Level.WARNING and len(s.alarms) == 1
    assert s.alarm.headline == "Pool tank is running without one disk"
    assert "bay 1" in s.alarm.details[0] and "1111" in s.alarm.details[0]
    assert s.alarm.since is not None
    assert [b.state for b in s.bays][:2] == ["problem", "ok"]


def test_offline_pool_is_failure():
    assert status(samples.offline()).level is Level.FAILURE


def test_hot_disk_and_full_pool_warn():
    hot = status(samples.hot_disk())
    assert hot.level is Level.WARNING and "bay 2" in hot.alarm.headline
    assert hot.bays[1].state == "problem"
    assert "88% full" in status(samples.nearly_full()).alarm.headline


def test_scrub_is_a_job_not_an_alarm():
    s = status(samples.scrubbing())
    assert s.level is Level.OK and s.job.title == "Scrub of pool tank" and round(s.job.fraction, 2) == 0.58


def test_low_level_alerts_are_only_counted():
    s = status(samples.with_notices())
    assert s.level is Level.OK and s.notices == 1


def test_critical_truenas_alert_is_failure():
    raw = samples.healthy()
    raw["alerts"] = [{"level": "CRITICAL", "klass": "Other", "dismissed": False, "formatted": "Boot pool\nis degraded"}]
    s = status(raw)
    assert s.level is Level.FAILURE and s.alarm.details == ["Boot pool is degraded"]
