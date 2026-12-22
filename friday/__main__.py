"""Start the backend:  friday [--no-voice]"""

from __future__ import annotations

import argparse
import importlib.util
import logging

import uvicorn

from friday import config


def main() -> None:
    ap = argparse.ArgumentParser(prog="friday")
    ap.add_argument("--no-voice", action="store_true", help="type instead of talking")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config.load_env()
    voice = not args.no_voice and all(
        importlib.util.find_spec(m) for m in ("faster_whisper", "sounddevice", "pyttsx3"))
    if not voice and not args.no_voice:
        print("Voice extras aren't installed, so this run is typing only. See the README.")

    from friday.server import create_app

    app = create_app(voice=voice)
    print(f"Island in a browser: http://127.0.0.1:{config.PORT}/island#{config.token()}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=config.PORT, log_level="warning")


if __name__ == "__main__":
    main()
