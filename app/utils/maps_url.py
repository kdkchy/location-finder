from urllib.parse import urlencode

from app.schemas.places import Coordinate, TravelMode


def build_search_url(name: str, place_id: str | None = None) -> str:
    params = {
        "api": "1",
        "query": name,
    }
    if place_id:
        params["query_place_id"] = place_id

    return f"https://www.google.com/maps/search/?{urlencode(params)}"


def build_directions_url(
    destination_name: str,
    place_id: str | None,
    travel_mode: TravelMode,
    origin: Coordinate | None = None,
) -> str:
    params = {
        "api": "1",
        "destination": destination_name,
        "travelmode": travel_mode,
    }
    if place_id:
        params["destination_place_id"] = place_id
    if origin:
        params["origin"] = f"{origin.lat},{origin.lng}"

    return f"https://www.google.com/maps/dir/?{urlencode(params)}"
