"""Nothing private may reach the problem report."""

import logging
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_ultron import home  # noqa: F401

from ultron import checks, config, memory, report, settings, store
from ultron.server import create_app

PRIVATE = ["Rahul Sharma", "+91 98765 43210", "9876543210", "rahul@example.com", "nvapi-abcdefghijklmnopqrstuvwx", "sk-secretsecretsecret",
           "meet me at the station", "my salary is 40 lakh", "C:\\Users\\someone\\diary.txt", "Dear diary", "allergic to nuts", "Someone's Headset"]


@pytest.fixture
def filled(tmp_path, monkeypatch):
    """Every way private words get into the log, through the same setup the app uses."""
    handler = report.Errors()
    monkeypatch.setattr(report, "errors", handler)
    file = logging.FileHandler(tmp_path / "ultron.log", encoding="utf-8")
    log, other = logging.getLogger("ultron.voice"), logging.getLogger("somelibrary")
    root = logging.getLogger()
    level = root.level
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    root.addHandler(file)
    said = " / ".join(PRIVATE)
    log.info("Heard %r", said)
    log.info("Interrupted: you said %r", said)
    log.warning("%s failed: %s", "send_message", ValueError(said))
    log.warning("Couldn't reach %s", said)
    other.error(f"request failed for {said}")
    other.warning(said)
    for lib in (log, other):
        try:
            raise RuntimeError(said)
        except RuntimeError:
            lib.exception("It broke")
            lib.info("Quietly broke", exc_info=True)
    try:
        raise type(PRIVATE[2], (Exception,), {})(said) from KeyError(said)
    except Exception:
        log.exception("Odd one %s", said)
    monkeypatch.setenv("NVIDIA_API_KEY", PRIVATE[4])
    monkeypatch.setenv("ULTRON_PROVIDER", "nvidia")
    settings.save({"mic": "Someone's Headset", "folders": ["C:\\Users\\someone\\diary.txt"]})
    memory.add("I am allergic to nuts")
    store.save_chat("meet me at the station", "Dear diary")
    checks.last[:] = [{"name": "AI", "state": "not working", "found": said, "fix": said}]
    yield tmp_path / "ultron.log"
    root.removeHandler(handler)
    root.removeHandler(file)
    root.setLevel(level)
    checks.last.clear()


def test_nothing_private_reaches_the_report(filled):
    assert all(p in filled.read_text(encoding="utf-8") for p in PRIVATE[:9])  # it really was in the log
    with TestClient(create_app()) as c:
        assert c.get("/report").status_code == 403
        text = c.get("/report", headers={"x-ultron-token": config.token()}).json()["text"]
    for p in PRIVATE + [config.token(), str(Path.home()), str(config.HOME)]:
        assert p.lower() not in text.lower(), p
    assert not re.search(r"@|\d{7,}", text.split("CHECK ULTRON")[1])


def test_it_still_says_what_went_wrong(filled):
    text = report.text()
    assert "ultron.voice: %s failed: %s  [ValueError]" in text and "RuntimeError" in text
    assert "AI: not working" in text and "integrate.api.nvidia.com" in text and "Python " in text and "listening: on" in text


def test_our_warnings_are_fixed_wording():
    """An f-string in a log call would put private words in the part the report keeps."""
    for file in (Path(__file__).parent.parent / "ultron").glob("*.py"):
        for m in re.finditer(r"\blog\.(?:debug|info|warning|error|exception|critical)\(\s*(.{0,12})", file.read_text(encoding="utf-8")):
            assert m[1][0] == '"' or file.name == "voice.py" and "if problem" in m[0], (file.name, m[0])


def test_a_failed_check_leaves_its_kind_of_error(filled, monkeypatch):
    def broken():
        raise PermissionError("Rahul's screen")

    monkeypatch.setattr(checks.screen, "AVAILABLE", True)
    monkeypatch.setattr(checks.screen, "desktop", broken)
    checks.screen_reading()
    text = report.text()
    assert "Check: screen failed: %r  [PermissionError]" in text and "Rahul" not in text
