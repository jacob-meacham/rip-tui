"""Tests for drive status."""

import fcntl

import pytest

from ripper.utils import drive


@pytest.mark.parametrize(("status", "present"), [(4, True), (1, False), (3, False)])
def test_disc_presence_follows_kernel_drive_status(monkeypatch, status, present):
    monkeypatch.setattr(fcntl, "ioctl", lambda *_: status)
    assert drive.check_drive("/dev/null") is present


def test_missing_or_unsuitable_device_has_no_disc(tmp_path):
    placeholder = tmp_path / "sr0"
    placeholder.touch()
    assert drive.check_drive(str(tmp_path / "missing")) is False
    assert drive.check_drive(str(placeholder)) is False
