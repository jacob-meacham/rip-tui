"""Tests for makemkvcon commands and robot output parsing."""

from pathlib import Path

from ripper.core.makemkv import (
    RobotMessage,
    describe_errors,
    info_command,
    mkv_command,
    parse_message,
)


def test_scan_and_rip_use_the_same_minimum_length(settings):
    # makemkvcon numbers titles after applying this, so it must not differ
    scan = info_command(settings, "file:/b")
    rip = mkv_command(settings, "file:/b", "3", Path("/out"))
    assert "--minlength=30" in scan
    assert "--minlength=30" in rip


def test_parse_message_returns_code_and_unescaped_text():
    line = 'MSG:5003,0,2,"Failed to save \\"A\\"","Failed to save %1","A"'
    assert parse_message(line) == RobotMessage(5003, 'Failed to save "A"')


def test_parse_message_ignores_other_lines():
    assert parse_message("PRGV:1,2,3") is None


def test_describe_errors_keeps_only_error_codes_once_each():
    messages = [
        RobotMessage(1005, "MakeMKV started"),
        RobotMessage(5010, "Failed to open disc"),
        RobotMessage(5010, "Failed to open disc"),
    ]
    assert describe_errors(messages) == ": Failed to open disc"
    assert describe_errors(messages[:1]) == ""
