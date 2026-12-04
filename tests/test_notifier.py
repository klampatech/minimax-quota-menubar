"""Notification formatting and the notifier's send contract."""

from __future__ import annotations

from mmquota.notifier import Notification, NotificationCenter, format_alert


def test_format_alert_names_the_key_window_and_percent():
    text = format_alert("bucket-b", "weekly", 10, "10%")

    assert "bucket-b" in text
    assert "weekly" in text
    assert "10%" in text


def test_format_alert_marks_exhaustion_clearly():
    text = format_alert("bucket-a", "5h interval", 0, "0%", exhausted=True)

    assert "EXHAUSTED" in text


def test_center_sends_each_notification_once():
    sent = []

    class FakeSender:
        def send(self, notification):
            sent.append(notification)

    center = NotificationCenter(FakeSender())

    center.notify(Notification(title="MiniMax quota", body="10% left"))
    center.notify(Notification(title="MiniMax quota", body="10% left"))

    assert len(sent) == 1


def test_center_sends_again_when_the_body_changes():
    sent = []

    class FakeSender:
        def send(self, notification):
            sent.append(notification)

    center = NotificationCenter(FakeSender())

    center.notify(Notification(title="MiniMax quota", body="10% left"))
    center.notify(Notification(title="MiniMax quota", body="5% left"))

    assert len(sent) == 2
