"""週間23時間前通知と再起動後の回復判定。"""
import pytest

from codex_rate_manager.monitor import Monitor
from codex_rate_manager.state import Engine, RateWindow, Snapshot
from codex_rate_manager.storage import Config, Database


def payload(weekly_remaining, reset_at, five_remaining=42):
    return {"rateLimits": {
        "primary": {"usedPercent": 100 - five_remaining, "windowDurationMins": 300, "resetsAt": reset_at},
        "secondary": {"usedPercent": 100 - weekly_remaining, "windowDurationMins": 10080, "resetsAt": reset_at},
    }}


def monitor_at(tmp_path, monkeypatch, now, reset_at, weekly_remaining=0):
    monitor = Monitor(tmp_path, mock=True)
    monitor.db = Database(tmp_path)
    monitor.config = Config(discord_enabled=True)
    monitor.mock_payload = lambda: payload(weekly_remaining, reset_at)
    monkeypatch.setattr("codex_rate_manager.monitor.time.time", lambda: now)
    monitor.fetch()
    return monitor


@pytest.mark.parametrize("hours,expected", [(24, 0), (23 + 5/60, 0), (22 + 59/60, 1), (0, 0), (-1, 0)])
def test_weekly_pre_reset_boundary(tmp_path, monkeypatch, hours, expected):
    reset_at = 1_800_000_000.0
    monitor = monitor_at(tmp_path, monkeypatch, reset_at - hours * 3600, reset_at)
    try:
        assert monitor.notify_queues["WINDOWS"].qsize() == expected
        assert monitor.notify_queues["DISCORD"].qsize() == expected
        if expected:
            event, _ = monitor.notify_queues["DISCORD"].get_nowait()
            assert event.event_type == "RATE_WEEKLY_PRE_RESET_23H"
            assert "5時間残量：42%" in event.message
            assert "週間残量：0%" in event.message
    finally:
        monitor.db.close()


def test_pre_reset_once_across_polls_restart_and_new_week(tmp_path, monkeypatch):
    reset_at = 1_800_000_000.0
    monitor = monitor_at(tmp_path, monkeypatch, reset_at - 22 * 3600 - 59 * 60, reset_at)
    assert monitor.notify_queues["DISCORD"].qsize() == 1
    monkeypatch.setattr("codex_rate_manager.monitor.time.time", lambda: reset_at - 22 * 3600)
    monitor.fetch()
    assert monitor.notify_queues["DISCORD"].qsize() == 1
    monitor.db.close()

    restarted = monitor_at(tmp_path, monkeypatch, reset_at - 20 * 3600, reset_at)
    assert restarted.notify_queues["DISCORD"].qsize() == 0
    restarted.db.close()

    next_reset = reset_at + 7 * 86400
    next_week = monitor_at(tmp_path, monkeypatch, next_reset - 18 * 3600, next_reset)
    assert next_week.notify_queues["DISCORD"].qsize() == 1
    next_week.db.close()


def test_pre_reset_catch_up_and_settings(tmp_path, monkeypatch):
    reset_at = 1_800_000_000.0
    monitor = monitor_at(tmp_path, monkeypatch, reset_at - 18 * 3600, reset_at)
    assert monitor.notify_queues["WINDOWS"].qsize() == 1
    monitor.db.close()

    disabled = Monitor(tmp_path / "disabled", mock=True)
    disabled.db = Database(tmp_path / "disabled")
    disabled.config = Config(discord_enabled=True, weekly_pre_reset_23h_notification_enabled=False)
    disabled.mock_payload = lambda: payload(0, reset_at)
    disabled.fetch()
    assert disabled.notify_queues["WINDOWS"].empty()
    assert disabled.notify_queues["DISCORD"].empty()
    disabled.db.close()


def test_weekly_recovery_after_restart_uses_saved_remaining(tmp_path):
    db = Database(tmp_path)
    engine = Engine()
    engine.accept(Snapshot(RateWindow(58, None, 300), RateWindow(100, None, 10080)))
    db.save_state(engine.export_state())
    restored = Engine()
    restored.restore_state(db.load_state())
    events = restored.accept(Snapshot(RateWindow(58, None, 300), RateWindow(0, None, 10080)))
    assert [event.event_type for event in events if event.recovery] == ["RATE_WEEKLY_RECOVERED"]
    assert "5時間残量：42%" in next(event for event in events if event.recovery).message
    db.close()
