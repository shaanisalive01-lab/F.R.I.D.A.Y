"""What the installer shows is the whole privacy policy."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_the_whole_policy_is_shown():
    spec = importlib.util.spec_from_file_location("bundle", ROOT / "shell" / "bundle.py")
    bundle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bundle)
    text, policy = bundle.privacy(), (ROOT / "PRIVACY.md").read_text(encoding="utf-8")
    rows = [line for line in policy.splitlines() if line.startswith("|")][2:]
    assert len(rows) >= 9 and text.count("Goes to:") == len(rows)
    left_out = lambda s: re.findall(r"\w+", re.sub(r"\]\([^)]*\)", "]", s))  # noqa: E731
    assert not set(left_out(policy)) - set(left_out(text)) - {"What", "leaves", "Where", "to", "How"}
    assert "|" not in text and "](" not in text and "`" not in text


def test_the_answer_is_used():
    main, nsh = (ROOT / "shell/main.js").read_text(encoding="utf-8"), (ROOT / "shell/installer.nsh").read_text(encoding="utf-8")
    assert "'start-with-windows'" in main and "\\resources\\start-with-windows" in nsh
