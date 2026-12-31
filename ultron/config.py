"""Settings. Everything personal lives in ~/.ultron, never in the repo."""

from __future__ import annotations

import ipaddress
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
    "nvidia": ("https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY", "nvidia/nemotron-3-ultra-550b-a55b"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "nvidia/nemotron-3.5-lightning:free"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "gemini-3.8-flash"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "openai/gpt-oss-20b"),
    "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY", "mistral-small-latest"),
    "glm": ("https://api.z.ai/api/paas/v4", "ZAI_API_KEY", "glm-4.7-flash"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-6-luna"),
    "claude": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "claude-haiku-5-5"),
    "deepseek": ("https://api.deepseek.com", "DEEPSEEK_API_KEY", "deepseek-v4-flash"),
    "own": ("", "OWN_API_KEY", ""),  # any other address that speaks the same language: OWN_URL and OWN_MODEL
}
NO_KEY = "no-key-needed"  # for your own address

PILOT_MODELS: dict[str, str] = {}  # a stronger one for using apps. None now: the one that was here often gave no answer at all
# A second model with the same key, for when the usual one has trouble or is slow to begin.
BACKUPS = {"nvidia": "nvidia/nemotron-3.5-lightning-30b-a3b"}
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


def address(provider: str) -> str:
    return os.environ.get("OWN_URL", "") if provider == "own" else PROVIDERS[provider][0]


def _own(url: str) -> str:
    """Your key goes to this address, so it has to be a safe one: https, or a computer in your own house."""
    url = re.sub(r"/(?:chat/completions/?)?$", "", url.strip())
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname or "", parts.port
    except ValueError:
        host = ""
    if not host or re.search(r"\s", url) or parts.username or parts.password or parts.query or parts.fragment or parts.scheme not in ("http", "https"):
        raise ValueError("That doesn't look like an address. It looks like https://example.com/v1")
    if parts.scheme == "http":
        try:
            near = ipaddress.ip_address(host).is_private
        except ValueError:
            near = host == "localhost" or host.endswith(".local")
        if not near:
            raise ValueError("That address starts with http, so others could read your key on the way. Use the one with https.")
    return url


def save_key(provider: str, key: str, url: str = "", model: str = "") -> None:
    """Put an AI key in ~/.ultron/.env and use it straight away, before the others."""
    key, model = key.strip(), model.strip()
    if provider == "own":
        url, key = _own(url), key or NO_KEY
        if not re.fullmatch(r"[\x21-\x7e]{0,120}", model):
            raise ValueError("That doesn't look like the name of a model.")
        if not re.fullmatch(r"[\x21-\x7e]{1,400}", key):
            raise ValueError("That doesn't look like a key. Copy it again, without spaces.")
        _put({"OWN_API_KEY": key, "OWN_URL": url, "OWN_MODEL": model}, ["own", *(p for p in order() if p != "own")])
        return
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
    have = [p for p, (_, env, _) in PROVIDERS.items() if os.environ.get(env) and address(p)]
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
        _, env, usual = PROVIDERS[name]
        url, usual = address(name), os.environ.get(f"{name.upper()}_MODEL") or usual
        key = os.environ[env] if os.environ[env] != NO_KEY else ""
        mine = os.environ if i == 0 else {}  # a model picked by hand is only for your first choice
        strong = mine.get("ULTRON_PILOT_MODEL") or PILOT_MODELS.get(name)
        if pilot and strong:
            out.append(Model(url, strong, key))
        out.append(Model(url, mine.get("ULTRON_MODEL") or usual, key))
        if name in BACKUPS and out[-1].name == PROVIDERS[name][2]:
            out.append(Model(url, BACKUPS[name], key))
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
