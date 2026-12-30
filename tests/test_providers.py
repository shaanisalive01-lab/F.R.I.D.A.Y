"""More AI providers, and an address of your own."""

import asyncio

import httpx
import pytest

from test_ultron import home  # noqa: F401
from ultron import config, llm


REAL = httpx.AsyncClient


@pytest.fixture(autouse=True)
def none(monkeypatch):
    for _, env, _ in config.PROVIDERS.values():
        monkeypatch.delenv(env, raising=False)
    for name in ("ULTRON_PROVIDER", "ULTRON_ORDER", "ULTRON_MODEL", "OWN_URL", *(f"{p.upper()}_MODEL" for p in config.PROVIDERS)):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)


def has(monkeypatch, *ids, status=200):
    asked = []

    def answer(request):
        asked.append((str(request.url), request.headers.get("authorization")))
        return httpx.Response(status, json={"data": [{"id": i} for i in ids]})

    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda **k: REAL(transport=httpx.MockTransport(answer)))
    return asked


@pytest.mark.parametrize("name", ["groq", "mistral", "glm", "deepseek"])
def test_each_new_provider_is_used(name):
    config.save_key(name, "k" * 20)
    first = config.models()[0]
    assert (first.base_url, first.name, first.key) == (config.PROVIDERS[name][0], config.PROVIDERS[name][2], "k" * 20)
    assert first.base_url.startswith("https://")


def test_a_model_that_is_gone_is_replaced(monkeypatch):
    config.save_key("groq", "gsk_" + "x" * 20)
    has(monkeypatch, "whisper-large-v4", "openai/gpt-oss-20b")
    asyncio.run(llm.find_model("groq"))
    assert config.models()[0].name == "openai/gpt-oss-20b" and "GROQ_MODEL" not in (config.HOME / ".env").read_text()
    has(monkeypatch, "whisper-small", "llama-guard-7b", "big-model-120b", "new-model-20b")
    asyncio.run(llm.find_model("groq"))
    assert config.models()[0].name == "new-model-20b"


def test_never_picks_where_a_pick_could_cost_money(monkeypatch):
    for name in ("openrouter", "glm", "openai", "claude", "gemini", "nvidia"):
        config.save_key(name, "k" * 20)
        asked = has(monkeypatch, "expensive")
        asyncio.run(llm.find_model(name))
        assert not asked and config.models()[0].name == config.PROVIDERS[name][2]


def test_your_own_address(monkeypatch):
    config.save_key("own", "", "http://localhost:1234/v1/chat/completions")
    asked = has(monkeypatch, "nomic-embed-text", "qwen-7b")
    asyncio.run(llm.find_model("own"))
    m = config.models()[0]
    assert (m.base_url, m.name, m.key, m.local) == ("http://localhost:1234/v1", "qwen-7b", "", True)
    assert asked == [("http://localhost:1234/v1/models", None)]
    config.save_key("own", "secret", "https://ai.example.com/v1/", "mine")
    m = config.models()[0]
    assert (m.base_url, m.name, m.key, m.local) == ("https://ai.example.com/v1", "mine", "secret", False)


def test_own_address_without_a_model_says_so(monkeypatch):
    config.save_key("own", "", "https://ai.example.com/v1")
    has(monkeypatch, status=404)
    asyncio.run(llm.find_model("own"))
    assert "name of one" in asyncio.run(llm.try_key())


@pytest.mark.parametrize("url", ["", "ai.example.com", "http://ai.example.com/v1", "http://8.8.8.8/v1", "https://me:pw@example.com", "file:///etc/passwd", "https://a b.com", "https://x.com/v1?key=1", "https://[bad", "https://x.com:pp/"])
def test_unsafe_addresses_are_refused(url):
    with pytest.raises(ValueError):
        config.save_key("own", "k", url)
    assert not (config.HOME / ".env").exists()


def test_a_lan_address_is_fine():
    config.save_key("own", "", "http://192.168.1.5:8080/v1", "m")
    assert config.models()[0].host == "192.168.1.5"
