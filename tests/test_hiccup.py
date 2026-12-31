"""The only provider has a hiccup: asked once more, and an honest word when that doesn't help. Seen with a real free key on 31 December."""

import httpx
import pytest

from test_ultron import NV, go, home, make, providers, sse  # noqa: F401
from ultron import llm


@pytest.fixture
def alone(providers, monkeypatch):
    for env in ("OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(env)
    monkeypatch.setattr(llm, "AGAIN", 0)
    answers, asked = providers
    answers["127.0.0.1"] = httpx.ConnectError("no Ollama here")
    return answers, lambda: [host for host, *_ in asked].count(NV)


@pytest.mark.parametrize("trouble", [502, 503, httpx.ConnectError("x")])
def test_the_only_one_is_asked_once_more(alone, trouble):
    answers, times = alone
    answers[NV] = [trouble, sse({"content": "Forces come in pairs."})]
    b, _ = make()
    assert go(b.say("tell me about forces")) == "Forces come in pairs." and times() == 2


@pytest.mark.parametrize("trouble,n,words", [(502, 2, "has trouble"), (429, 1, "too many questions"), (401, 1, "didn't accept the key"), (httpx.ConnectError("x"), 2, "Check your internet")])
def test_when_that_does_not_help_it_says_what_is_wrong(alone, trouble, n, words):
    answers, times = alone
    answers[NV] = trouble
    b, _ = make()
    assert words in go(b.say("tell me about forces")) and times() == n


def test_with_a_second_provider_that_one_takes_over(providers):
    from test_ultron import OA

    answers, asked = providers
    answers.update({NV: 502, OA: sse({"content": "Hi."})})
    b, _ = make()
    assert go(b.say("tell me about forces")) == "Hi." and [h for h, *_ in asked] == [NV, OA]
