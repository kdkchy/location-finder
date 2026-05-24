import asyncio
import json
import logging
import re
from typing import Any

import httpx

from app.core.config import Settings
from app.core.protection import prompt_fingerprint
from app.schemas.places import InterpretedCommand, TravelMode


VALID_TRAVEL_MODES: set[str] = {"driving", "walking", "bicycling", "transit"}
logger = logging.getLogger("location_finder.security")
_OLLAMA_SEMAPHORES: dict[int, asyncio.Semaphore] = {}


class OllamaBusyError(RuntimeError):
    pass


def _ollama_semaphore(settings: Settings) -> asyncio.Semaphore:
    limit = max(1, settings.ollama_max_concurrency)
    if limit not in _OLLAMA_SEMAPHORES:
        _OLLAMA_SEMAPHORES[limit] = asyncio.Semaphore(limit)
    return _OLLAMA_SEMAPHORES[limit]


async def _acquire_ollama_slot(settings: Settings, command: str) -> asyncio.Semaphore:
    semaphore = _ollama_semaphore(settings)
    try:
        await asyncio.wait_for(semaphore.acquire(), timeout=0.001)
    except TimeoutError as exc:
        logger.warning(
            "ollama_concurrency_exceeded command_len=%s command_hash=%s limit=%s",
            len(command),
            prompt_fingerprint(command),
            max(1, settings.ollama_max_concurrency),
        )
        raise OllamaBusyError("Ollama is busy. Please try again later.") from exc
    return semaphore


def _fallback_command(command: str, travel_mode: TravelMode, max_results: int) -> InterpretedCommand:
    return InterpretedCommand(
        query=command.strip(),
        location_text=None,
        travel_mode=travel_mode,
        max_results=max_results,
        used_fallback=True,
    )


def _extract_json(text: str) -> dict[str, Any]:
    clean = text.strip()
    clean = re.sub(r"^```(?:json)?", "", clean).strip()
    clean = re.sub(r"```$", "", clean).strip()

    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", clean, re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def _normalize_parsed(
    raw: dict[str, Any],
    command: str,
    default_travel_mode: TravelMode,
    default_max_results: int,
) -> InterpretedCommand:
    query = str(raw.get("query") or "").strip()
    location_text = raw.get("location_text")
    travel_mode = str(raw.get("travel_mode") or default_travel_mode).strip().lower()

    if travel_mode not in VALID_TRAVEL_MODES:
        travel_mode = default_travel_mode

    try:
        max_results = int(raw.get("max_results") or default_max_results)
    except (TypeError, ValueError):
        max_results = default_max_results

    return InterpretedCommand(
        query=query or command.strip(),
        location_text=str(location_text).strip() if location_text else None,
        travel_mode=travel_mode,  # type: ignore[arg-type]
        max_results=max(1, min(max_results, 20)),
        used_fallback=False,
    )


async def parse_place_command(
    client: httpx.AsyncClient,
    settings: Settings,
    command: str,
    default_travel_mode: TravelMode,
    default_max_results: int,
) -> InterpretedCommand:
    semaphore = await _acquire_ollama_slot(settings, command)
    prompt = (
        "You convert a user's place-search command into strict JSON.\n"
        "Return only JSON with these keys:\n"
        "- query: the place category or thing to search for\n"
        "- location_text: a city/area/address mentioned by the user, or null\n"
        "- travel_mode: one of driving, walking, bicycling, transit\n"
        "- max_results: integer from 1 to 20\n\n"
        f"Default travel_mode: {default_travel_mode}\n"
        f"Default max_results: {default_max_results}\n"
        f"User command: {command}"
    )

    try:
        response = await client.post(
            f"{settings.ollama_base_url}/api/chat",
            json={
                "model": settings.ollama_model,
                "stream": False,
                "format": "json",
                "options": {"temperature": 0},
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a JSON-only parser for location search commands.",
                    },
                    {"role": "user", "content": prompt},
                ],
            },
        )
        response.raise_for_status()
        content = response.json().get("message", {}).get("content", "")
        parsed = _extract_json(content)
        return _normalize_parsed(parsed, command, default_travel_mode, default_max_results)
    except Exception:
        return _fallback_command(command, default_travel_mode, default_max_results)
    finally:
        semaphore.release()
