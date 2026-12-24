"""Start the backend:  ultron [--no-voice | --mic-test | --screen-test]"""

from __future__ import annotations

import argparse
import importlib.util
import logging
import os
from logging.handlers import RotatingFileHandler

import uvicorn

from ultron import config


def main() -> None:
    ap = argparse.ArgumentParser(prog="ultron")
    ap.add_argument("--no-voice", action="store_true", help="type instead of talking")
    ap.add_argument("--mic-test", action="store_true", help="show what the microphone hears, then quit")
    ap.add_argument("--screen-test", action="store_true", help="show what can be read in the window in front, then quit")
    args = ap.parse_args()
    if args.screen_test:
        from ultron.screen import screen_test

        screen_test()
        return
    config.HOME.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(),
                  RotatingFileHandler(config.HOME / "ultron.log", maxBytes=500_000, backupCount=1, encoding="utf-8")])
    from ultron.report import errors

    logging.getLogger().addHandler(errors)
    for name in ("httpx", "httpx2", "mcp"):
        logging.getLogger(name).setLevel(logging.WARNING)
    config.load_env()
    have = all(importlib.util.find_spec(m) for m in ("sherpa_onnx", "sounddevice", "numpy"))
    voice, problem = have and not args.no_voice, ""
    if not have and (args.mic_test or not args.no_voice):
        problem = "Voice isn't installed"
        print("Voice isn't installed. In the project folder run:  uv sync --extra voice")
    if args.mic_test:
        if have:
            from ultron.voice import mic_test

            mic_test()
        return

    from ultron.server import create_app

    app = create_app(voice=voice, voice_problem=problem)
    if not os.environ.get("ULTRON_VERSION"):  # the installed app keeps this output in a file, and the link holds a secret
        print(f"Island in a browser: http://127.0.0.1:{config.PORT}/island#{config.token()}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=config.PORT, log_level="warning")


if __name__ == "__main__":
    main()
