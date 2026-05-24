import httpx

from app.core.config import Settings
from app.schemas.places import Coordinate


GOOGLE_PLACES_TEXT_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"


class GoogleMapsConfigError(RuntimeError):
    pass


async def text_search_places(
    client: httpx.AsyncClient,
    settings: Settings,
    text_query: str,
    max_results: int,
    origin: Coordinate | None = None,
) -> list[dict]:
    if not settings.google_maps_api_key:
        raise GoogleMapsConfigError("GOOGLE_MAPS_API_KEY is not configured.")

    payload: dict = {
        "textQuery": text_query,
        "maxResultCount": max_results,
        "languageCode": "en",
    }
    if origin:
        payload["locationBias"] = {
            "circle": {
                "center": {
                    "latitude": origin.lat,
                    "longitude": origin.lng,
                },
                "radius": settings.default_search_radius_meters,
            }
        }

    response = await client.post(
        GOOGLE_PLACES_TEXT_SEARCH_URL,
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": settings.google_maps_api_key,
            "X-Goog-FieldMask": (
                "places.id,"
                "places.displayName,"
                "places.formattedAddress,"
                "places.location,"
                "places.rating,"
                "places.googleMapsUri,"
                "places.businessStatus"
            ),
        },
        json=payload,
    )
    response.raise_for_status()
    return response.json().get("places", [])
