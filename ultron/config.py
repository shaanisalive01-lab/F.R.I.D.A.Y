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
    """Put an AI key in ~/.ultron/.env and use it straight away, before the others."""
    key = key.strip()
    if provider not in PROVIDERS or not re.fullmatch(r"[\x21-\x7e]{16,400}", key):
        raise ValueError("That doesn't look like a key. Copy it again, without spaces.")
    _put({PROVIDERS[provider][1]: key}, [provider, *(p for p in order() if p != provider)])


def save_order(names: list[str]) -> None:
    """Which provider to ask first, and who takes over when it fails."""
    if not names or sorted(names) != sorted(order()):
        raise ValueError("That isn't a list of the providers you have a key for.")
    _put({}, names)


def order() -> list[str]:
    """The providers you have a key for, the first choice first."""
    have = [p for p, (_, env, _) in PROVIDERS.items() if os.environ.get(env)]
    wanted = [os.environ.get("ULTRON_PROVIDER", "").lower(), *re.split(r"[\s,]+", os.environ.get("ULTRON_ORDER", "").lower())]
    return list(dict.fromkeys(p for p in [*wanted, *have] if p in have))


def _put(new: dict[str, str], names: list[str]) -> None:
    """Change lines in ~/.ultron/.env, and what is in use now."""
    new = {**new, "ULTRON_PROVIDER": names[0], "ULTRON_ORDER": ",".join(names)}
    gone = set()
    if (order() or [""])[0] != names[0]:  # a model picked by hand belongs to the provider before
        gone = {"ULTRON_MODEL", "ULTRON_PILOT_MODEL", "ULTRON_VISION_MODEL"}
    write_env(new, gone)


def write_env(new: dict[str, str], gone: set[str] | frozenset[str] = frozenset()) -> None:
    """Change these lines in ~/.ultron/.env and leave the rest as they are."""
    HOME.mkdir(parents=True, exist_ok=True)
    file = HOME / ".env"
    old = file.read_text(encoding="utf-8").splitlines() if file.exists() else []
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
    """Your providers in your order, then local Ollama as the last backup.
    Using apps takes a stronger model than chatting, so `pilot` tries that one first."""
    wanted = os.environ.get("ULTRON_PROVIDER", "").lower()
    if wanted and wanted != "ollama" and wanted not in PROVIDERS:
        raise ValueError(f"Unknown ULTRON_PROVIDER {wanted!r}. Use one of: ollama, {', '.join(PROVIDERS)}")
    out = []
    for i, name in enumerate([] if wanted == "ollama" else order()):  # Ollama by choice: nothing leaves this computer
        url, env, usual = PROVIDERS[name]
        mine = os.environ if i == 0 else {}  # a model picked by hand is only for your first choice
        strong = mine.get("ULTRON_PILOT_MODEL") or PILOT_MODELS.get(name)
        if pilot and strong:
            out.append(Model(url, strong, os.environ[env]))
        out.append(Model(url, mine.get("ULTRON_MODEL") or usual, os.environ[env]))
    local = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
    out.append(Model(f"{local}/v1", os.environ.get("ULTRON_LOCAL_MODEL", "qwen3.5:2b")))
    return out


def vision() -> Model:
    """Who looks at pictures of your screen: the model you name for it, or the first of your providers whose
    model can. Otherwise the local Ollama model, and the picture never leaves this computer."""
    first, local = models()[0], models()[-1]
    named = os.environ.get("ULTRON_VISION_MODEL", "").strip()
    if named:
        return Model(first.base_url, named, first.key)
    return next((m for m in models() if any(m.base_url == PROVIDERS[p][0] for p in SEES)), local)


def token() -> str:
    """Shared secret between the backend and the island, so other pages can't talk to us."""
    HOME.mkdir(parents=True, exist_ok=True)
    file = HOME / "token"
    if not file.exists():
        fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32))
    return file.read_text().strip()
