from fastapi import APIRouter, Depends, HTTPException, Request
import httpx
from httpx import HTTPStatusError, RequestError

from app.core.config import get_settings
from app.core.protection import require_api_key
from app.schemas.places import CommandInterpretRequest, InterpretedCommand, PlaceSearchRequest, PlaceSearchResponse
from app.services.google_maps import GoogleMapsConfigError
from app.services.ollama import OllamaBusyError, parse_place_command
from app.services.place_search import search_places


router = APIRouter(prefix="/api", dependencies=[Depends(require_api_key)])


@router.get("/", tags=["system"], summary="API metadata")
async def api_index(request: Request) -> dict:
    return {
        "name": "Location Finder API",
        "version": request.app.version,
        "docs_url": "/api/docs",
        "openapi_url": "/api/openapi.json",
        "endpoints": {
            "health": "GET /api/health",
            "interpret_command": "POST /api/commands/interpret",
            "search_places": "POST /api/places/search",
            "app": "GET /",
        },
    }


@router.get("/health", tags=["system"], summary="Health and configuration status")
async def health() -> dict:
    settings = get_settings()

    return {
        "status": "ok",
        "google_maps_configured": bool(settings.google_maps_api_key),
        "ollama_base_url": settings.ollama_base_url,
        "ollama_model": settings.ollama_model,
    }


@router.post(
    "/commands/interpret",
    response_model=InterpretedCommand,
    tags=["commands"],
    summary="Interpret a natural-language place command",
    operation_id="interpret_place_command",
)
async def api_interpret_command(payload: CommandInterpretRequest) -> InterpretedCommand:
    settings = get_settings()

    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
            return await parse_place_command(
                client=client,
                settings=settings,
                command=payload.command,
                default_travel_mode=payload.travel_mode,
                default_max_results=payload.max_results,
            )
    except OllamaBusyError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc


@router.post(
    "/places/search",
    response_model=PlaceSearchResponse,
    tags=["places"],
    summary="Search places from a natural-language command",
    operation_id="search_places_from_command",
)
async def api_search_places(payload: PlaceSearchRequest) -> PlaceSearchResponse:
    try:
        return await search_places(get_settings(), payload)
    except OllamaBusyError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except GoogleMapsConfigError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except HTTPStatusError as exc:
        detail = exc.response.text or "Upstream Google Maps request failed."
        raise HTTPException(status_code=exc.response.status_code, detail=detail) from exc
    except RequestError as exc:
        raise HTTPException(status_code=502, detail=f"External request failed: {exc}") from exc
