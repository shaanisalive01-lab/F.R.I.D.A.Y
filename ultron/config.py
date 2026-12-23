"""Settings. Everything personal lives in ~/.ultron, never in the repo."""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

HOME = Path(os.environ.get("ULTRON_HOME", Path.home() / ".ultron"))
PORT = int(os.environ.get("ULTRON_PORT", "8765"))

# name: (OpenAI-compatible base URL, environment variable with the key, default model)
PROVIDERS = {
    "nvidia": ("https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY", "nvidia/nemotron-3.5-lightning-30b-a3b"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "nvidia/nemotron-3.5-lightning:free"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "gemini-3.8-flash"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-6-luna"),
    "claude": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "claude-haiku-5-5"),
}

PILOT_MODELS = {"nvidia": "qwen/qwen4-35b-a3b"}
SEES = {"gemini", "openai", "claude"}  # their usual model can look at pictures


@dataclass(frozen=True)
class Model:
    base_url: str
    name: str
    key: str = ""

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""

    @property
    def local(self) -> bool:
        return self.host in ("127.0.0.1", "localhost", "::1")


def load_env() -> None:
    """Read KEY=value lines from ~/.ultron/.env; real environment variables win."""
    file = HOME / ".env"
    if not file.exists():
        return
    for line in file.read_text(encoding="utf-8").splitlines():
        key, eq, value = line.partition("=")
        if eq and not key.lstrip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def save_key(provider: str, key: str) -> None:
    """Put an AI key in ~/.ultron/.env and use it straight away."""
    key = key.strip()
    if provider not in PROVIDERS or not re.fullmatch(r"[\x21-\x7e]{16,400}", key):
        raise ValueError("That doesn't look like a key. Copy it again, without spaces.")
    new = {PROVIDERS[provider][1]: key, "ULTRON_PROVIDER": provider}
    HOME.mkdir(parents=True, exist_ok=True)
    file = HOME / ".env"
    old = file.read_text(encoding="utf-8").splitlines() if file.exists() else []
    gone = set()
    if os.environ.get("ULTRON_PROVIDER", "").lower() != provider:  # a model picked by hand belongs to the provider before
        gone = {"ULTRON_MODEL", "ULTRON_PILOT_MODEL", "ULTRON_VISION_MODEL"}
    lines = [x for x in old if x.partition("=")[0].strip() not in {*new, *gone}] + [f"{k}={v}" for k, v in new.items()]
    tmp = file.with_name(".env.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    tmp.replace(file)
    for name in gone:
        os.environ.pop(name, None)
    os.environ.update(new)


def models(pilot: bool = False) -> list[Model]:
    """The chosen provider (or the first one with a key), then local Ollama as backup.
    Using apps takes a stronger model than chatting, so `pilot` tries that one first."""
    wanted = os.environ.get("ULTRON_PROVIDER", "").lower()
    if wanted and wanted != "ollama" and wanted not in PROVIDERS:
        raise ValueError(f"Unknown ULTRON_PROVIDER {wanted!r}. Use one of: ollama, {', '.join(PROVIDERS)}")
    out = []
    for name, (url, env, default) in PROVIDERS.items():
        key = os.environ.get(env, "")
        if key and wanted in ("", name):
            strong = os.environ.get("ULTRON_PILOT_MODEL") or PILOT_MODELS.get(name)
            if pilot and strong:
                out.append(Model(url, strong, key))
            out.append(Model(url, os.environ.get("ULTRON_MODEL") or default, key))
            break
    local = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
    out.append(Model(f"{local}/v1", os.environ.get("ULTRON_LOCAL_MODEL", "qwen3.5:2b")))
    return out


def vision() -> Model:
    """Who looks at pictures of your screen. Unless your provider's model can, or you name one
    that does, that is the local Ollama model, and the picture never leaves this computer."""
    first, local = models()[0], models()[-1]
    named = os.environ.get("ULTRON_VISION_MODEL", "").strip()
    if named:
        return Model(first.base_url, named, first.key)
    return first if any(first.base_url == PROVIDERS[p][0] for p in SEES) else local


def token() -> str:
    """Shared secret between the backend and the island, so other pages can't talk to us."""
    HOME.mkdir(parents=True, exist_ok=True)
    file = HOME / "token"
    if not file.exists():
        fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32))
    return file.read_text().strip()
