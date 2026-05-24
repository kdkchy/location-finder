import asyncio
import hashlib
import json
import time

import httpx

from app.core.config import Settings
from app.schemas.places import InterpretedCommand, PlaceResult, PlaceSearchRequest, PlaceSearchResponse
from app.services.google_maps import text_search_places
from app.services.ollama import parse_place_command
from app.utils.maps_url import build_directions_url, build_search_url


_SEARCH_CACHE: dict[str, tuple[float, PlaceSearchResponse]] = {}
_SEARCH_CACHE_LOCK = asyncio.Lock()


def _cache_key(settings: Settings, request: PlaceSearchRequest) -> str:
    payload = {
        "request": request.model_dump(mode="json"),
        "ollama_model": settings.ollama_model,
        "search_radius_meters": settings.default_search_radius_meters,
    }
    raw_key = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


async def _cached_response(settings: Settings, request: PlaceSearchRequest) -> PlaceSearchResponse | None:
    ttl = settings.search_cache_ttl_seconds
    if ttl <= 0:
        return None

    key = _cache_key(settings, request)
    now = time.monotonic()
    async with _SEARCH_CACHE_LOCK:
        cached = _SEARCH_CACHE.get(key)
        if not cached:
            return None

        cached_at, response = cached
        if now - cached_at >= ttl:
            _SEARCH_CACHE.pop(key, None)
            return None

        return response.model_copy(deep=True)


async def _store_cached_response(settings: Settings, request: PlaceSearchRequest, response: PlaceSearchResponse) -> None:
    ttl = settings.search_cache_ttl_seconds
    if ttl <= 0:
        return

    key = _cache_key(settings, request)
    now = time.monotonic()
    async with _SEARCH_CACHE_LOCK:
        _SEARCH_CACHE[key] = (now, response.model_copy(deep=True))
        expired_keys = [cache_key for cache_key, (cached_at, _) in _SEARCH_CACHE.items() if now - cached_at >= ttl]
        for cache_key in expired_keys:
            _SEARCH_CACHE.pop(cache_key, None)


def _build_text_query(interpreted: InterpretedCommand) -> str:
    if interpreted.location_text:
        return f"{interpreted.query} near {interpreted.location_text}"
    return interpreted.query


def _place_to_result(raw_place: dict, interpreted: InterpretedCommand, request: PlaceSearchRequest) -> PlaceResult:
    place_id = raw_place.get("id") or ""
    display_name = raw_place.get("displayName") or {}
    name = display_name.get("text") or "Unknown place"
    location = raw_place.get("location") or {}
    maps_url = raw_place.get("googleMapsUri") or build_search_url(name, place_id)

    return PlaceResult(
        id=place_id,
        name=name,
        address=raw_place.get("formattedAddress"),
        rating=raw_place.get("rating"),
        lat=location.get("latitude"),
        lng=location.get("longitude"),
        maps_url=maps_url,
        directions_url=build_directions_url(
            destination_name=name,
            place_id=place_id,
            travel_mode=interpreted.travel_mode,
            origin=request.origin,
        ),
        business_status=raw_place.get("businessStatus"),
    )


async def search_places(settings: Settings, request: PlaceSearchRequest) -> PlaceSearchResponse:
    cached = await _cached_response(settings, request)
    if cached:
        return cached

    async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
        interpreted = await parse_place_command(
            client=client,
            settings=settings,
            command=request.command,
            default_travel_mode=request.travel_mode,
            default_max_results=request.max_results,
        )
        text_query = _build_text_query(interpreted)
        places = await text_search_places(
            client=client,
            settings=settings,
            text_query=text_query,
            max_results=interpreted.max_results,
            origin=request.origin,
        )

    response = PlaceSearchResponse(
        interpreted=interpreted,
        places=[_place_to_result(place, interpreted, request) for place in places],
    )
    await _store_cached_response(settings, request, response)
    return response
