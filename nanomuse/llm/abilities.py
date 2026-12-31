"""What a model is good for, as far as it can be known: ``talk``, ``see`` (reads pictures),
``recall`` (compares texts by meaning), ``image``, ``video``, ``hear`` (speech to text) and
``voice`` (text to speech).

What the server says about its models counts first (:func:`read_facts`), then the name. A name
that says nothing stays unknown: such a model is offered with that remark, never as fitting.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

import httpx

from nanomuse.llm import catalogue, effort
from nanomuse.llm.vision import model_takes_images

KINDS = ("talk", "see", "recall", "image", "video", "hear", "voice")

_RECALL = re.compile(
    r"embed|(^|[/_.:-])(bge|gte|e5|minilm|all-minilm|arctic|jina-clip)([-_.:]|\d|$)|(^|/)voyage-"
)
#: listed next to the others, but for none of the jobs here
_OTHER = re.compile(r"rerank|moderation|guard|(^|/)(babbage|davinci|omni-mod)")
_HEARS = re.compile(
    r"whisper|transcri|parakeet|canary|speech-?to-?text|(^|[/_.:-])(asr|stt)([-_.:]|\d|$)"
)
_SPEAKS = re.compile(r"speech|kokoro|piper|phonon|(^|[/_.:-])tts([-_.:]|\d|$)")
_IMAGE = re.compile(
    r"image|dall-e|flux|stable-?diffusion|sdxl|(^|[/_.:-])sd3|seedream|kolors|imagen|ideogram"
    r"|recraft|hidream|cogview"
)
_VIDEO = re.compile(r"i2v|t2v|video|(^|/)(sora|veo)([-_.]|\d|$)|kling|hailuo|seedance")
_SEES = re.compile(
    r"-vl|vision|llava|pixtral|(^|/)(claude|gemini|gpt-(4o|4\.1|[5-9])|o[34]|gemma-?[34]"
    r"|llama-?4|grok-[4-9]|minicpm-v|internvl|qwen-?3\.[5-9])|glm-\d(\.\d)?v"
)
_TALKS = re.compile(
    r"(^|/)(gpt|chatgpt|o[134]|claude|gemini|gemma|llama|codellama|qwen|qwq|deepseek|mistral"
    r"|mixtral|ministral|magistral|devstral|codestral|pixtral|glm|kimi|moonshot|minimax|grok|phi"
    r"|command|doubao|ernie|hunyuan|yi|granite|smollm|nemotron|olmo|falcon|llava|hermes|solar"
    r"|internlm|internvl|minicpm|exaone|seed-oss|lfm)([-_.:\d]|$)"
)


def abilities(model: str, facts: Iterable[str] | None = None) -> dict[str, str]:
    """``{kind: "yes" | "unknown"}``; a kind that is missing does not fit."""
    if facts is not None:
        return {k: "yes" for k in KINDS if k in set(facts)}
    name = model.lower().strip()
    if _OTHER.search(name):
        return {}
    if _HEARS.search(name):
        return {"hear": "yes"}
    if _SPEAKS.search(name):
        return {"voice": "yes"}
    if _RECALL.search(name):
        return {"recall": "yes"}
    if _VIDEO.search(name):
        return {"video": "yes"}
    if _IMAGE.search(name):
        # one that only edits needs a picture to begin with
        return {} if "edit" in name or "caption" in name else {"image": "yes"}
    if not _TALKS.search(name):
        return {k: "unknown" for k in KINDS}
    sees = model_takes_images(model)
    if sees is None and _SEES.search(name):
        sees = True
    out = {"talk": "yes"}
    if sees is not False:
        out["see"] = "yes" if sees else "unknown"
    return out


#: what the catalogue says of a vendor
_VENDOR = {"see": "vision", "image": "image", "video": "video"}


def narrowed(found: dict[str, str], address: str) -> dict[str, str]:
    """Without what the vendor at the address does not have, by the catalogue."""
    entry = catalogue.load().by_base_url(address)
    if entry is None or entry.user_capabilities or entry.hosts() & {"127.0.0.1", "localhost"}:
        return found
    lacks = {k for k, has in _VENDOR.items() if not entry.has(has)}
    return {k: v for k, v in found.items() if k not in lacks}


#: what the servers call it → what it is here
_WORDS = {
    "completion": "talk",
    "chat": "talk",
    "llm": "talk",
    "text": "talk",
    "vlm": "see",
    "vision": "see",
    "embedding": "recall",
    "embeddings": "recall",
    "image": "image",
    "video": "video",
    "audio_stt": "hear",
    "stt": "hear",
    "asr": "hear",
    "transcription": "hear",
    "automatic-speech-recognition": "hear",
    "audio_tts": "voice",
    "tts": "voice",
    "speech": "voice",
    "text-to-speech": "voice",
}
_SHOWN = 40


def _row_facts(row: dict[str, Any]) -> list[str] | None:
    """From one row of a model list: OpenRouter's ``architecture``, LM Studio's ``type``,
    Speaches' ``task``, ``capabilities`` as Ollama writes them."""
    said: set[str] = set()
    arch = row.get("architecture")
    if isinstance(arch, dict) and isinstance(arch.get("output_modalities"), list):
        said |= {str(m) for m in arch["output_modalities"]}
        if "text" in said and "image" in (arch.get("input_modalities") or []):
            said.add("vision")
    said |= {k for k in (str(row.get(f) or "").lower() for f in ("type", "task")) if k in _WORDS}
    if isinstance(row.get("capabilities"), list):
        said |= {str(c).lower() for c in row["capabilities"]}
    found = {_WORDS[w] for w in said if w in _WORDS}
    if "see" in found:
        found.add("talk")
    return [*sorted(found), *effort.listed(row)] or None if found else None


async def read_facts(
    base_url: str, key: str, models: list[str], client: httpx.AsyncClient
) -> dict[str, list[str]]:
    """What the server itself says about its models, for those it says something about.
    Never raises; asks only the address the key belongs to and follows no redirect."""
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    parts = urlsplit(base_url)
    root = f"{parts.scheme}://{parts.netloc}"
    out: dict[str, list[str]] = {}

    async def ask(method: str, url: str, body: Any = None) -> Any:
        try:
            r = await client.request(method, url, headers=headers, json=body, timeout=5.0)
            return r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    lists = [f"{base_url}/models"]
    if parts.port == 1234:
        lists.append(f"{root}/api/v0/models")
    for url in lists:
        data = await ask("GET", url)
        rows = data.get("data") if isinstance(data, dict) else None
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, dict) and (facts := _row_facts(row)):
                out[str(row.get("id") or "")] = facts
    if parts.port == 11434:
        gate = asyncio.Semaphore(4)

        async def show(model: str) -> None:
            async with gate:
                data = await ask("POST", f"{root}/api/show", {"model": model})
            if isinstance(data, dict) and (facts := _row_facts(data)):
                out[model] = facts

        await asyncio.gather(*(show(m) for m in models[:_SHOWN]))
    return {m: f for m, f in out.items() if m in models}


__all__ = ["KINDS", "abilities", "narrowed", "read_facts"]
