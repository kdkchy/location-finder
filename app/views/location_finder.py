from html import escape
from typing import Any
from urllib.parse import parse_qs, quote_plus

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from httpx import HTTPStatusError, RequestError
from pydantic import ValidationError

from app.core.config import get_settings
from app.schemas.places import Coordinate, PlaceSearchRequest, PlaceSearchResponse, TravelMode
from app.services.google_maps import GoogleMapsConfigError
from app.services.ollama import OllamaBusyError
from app.services.place_search import search_places


router = APIRouter(include_in_schema=False)

TRAVEL_MODES: tuple[TravelMode, ...] = ("driving", "walking", "bicycling", "transit")


def _h(value: Any) -> str:
    return escape(str(value), quote=True)


def _form_value(form: dict[str, str], key: str, default: str = "") -> str:
    return form.get(key, default).strip()


def _parse_optional_float(value: str) -> float | None:
    value = value.strip()
    if not value:
        return None
    return float(value)


def _parse_max_results(value: str) -> int:
    if not value.strip():
        return 10
    return int(value)


async def _read_urlencoded_form(request: Request) -> dict[str, str]:
    body = (await request.body()).decode("utf-8")
    parsed = parse_qs(body, keep_blank_values=True)
    return {key: values[-1] if values else "" for key, values in parsed.items()}


def _build_request_from_form(form: dict[str, str]) -> PlaceSearchRequest:
    origin_lat = _parse_optional_float(_form_value(form, "origin_lat"))
    origin_lng = _parse_optional_float(_form_value(form, "origin_lng"))
    origin = None
    if origin_lat is not None or origin_lng is not None:
        if origin_lat is None or origin_lng is None:
            raise ValueError("Origin latitude and longitude must be provided together.")
        origin = Coordinate(lat=origin_lat, lng=origin_lng)

    travel_mode = _form_value(form, "travel_mode", "driving")
    if travel_mode not in TRAVEL_MODES:
        travel_mode = "driving"

    return PlaceSearchRequest(
        command=_form_value(form, "command"),
        origin=origin,
        travel_mode=travel_mode,
        max_results=_parse_max_results(_form_value(form, "max_results", "10")),
    )


def _render_empty_results() -> str:
    return """
    <section class="border border-dashed border-slate-300 bg-white p-6 text-sm text-slate-600">
      Search for a place to see map previews and directions.
    </section>
    """


def _render_error(message: str) -> str:
    return f"""
    <section class="border border-red-200 bg-red-50 p-5 text-sm text-red-800">
      {_h(message)}
    </section>
    """


def _render_status(status: str) -> str:
    if not status:
        return ""
    return f'<p class="mt-3 text-xs font-semibold uppercase tracking-wide text-slate-500">{_h(status)}</p>'


def _render_place_card(place: Any, index: int) -> str:
    name = place.name or "Unknown place"
    address = place.address or "Address unavailable"
    rating = f"{place.rating:.1f}" if place.rating is not None else "No rating"
    status = place.business_status.replace("_", " ").title() if place.business_status else ""
    has_coordinates = place.lat is not None and place.lng is not None
    maps_query = quote_plus(f"{place.lat},{place.lng}") if has_coordinates else quote_plus(name)
    embed_url = f"https://www.google.com/maps?q={maps_query}&z=15&output=embed"

    map_markup = f"""
      <iframe
        title="Map preview for {_h(name)}"
        class="h-56 w-full border-0"
        loading="lazy"
        referrerpolicy="no-referrer-when-downgrade"
        src="{_h(embed_url)}">
      </iframe>
    """
    if not has_coordinates:
        map_markup = """
        <div class="flex h-56 items-center justify-center bg-slate-100 text-sm text-slate-500">
          Map preview unavailable for this result.
        </div>
        """

    return f"""
    <article class="grid overflow-hidden border border-slate-200 bg-white md:grid-cols-[minmax(0,1fr)_minmax(280px,420px)]">
      <div class="p-5">
        <div class="mb-3 flex items-start justify-between gap-4">
          <div>
            <p class="text-xs font-semibold uppercase tracking-wide text-emerald-700">Result {index}</p>
            <h2 class="mt-1 text-xl font-semibold text-slate-950">{_h(name)}</h2>
          </div>
          <span class="shrink-0 border border-slate-200 px-2 py-1 text-sm font-medium text-slate-700">{_h(rating)}</span>
        </div>
        <p class="text-sm leading-6 text-slate-600">{_h(address)}</p>
        {_render_status(status)}
        <div class="mt-5 flex flex-wrap gap-3">
          <a class="inline-flex items-center justify-center bg-slate-950 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-800"
             href="{_h(place.directions_url)}"
             target="_blank"
             rel="noopener noreferrer">
            Open directions
          </a>
          <a class="inline-flex items-center justify-center border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50"
             href="{_h(place.maps_url)}"
             target="_blank"
             rel="noopener noreferrer">
            View location
          </a>
        </div>
      </div>
      <div class="border-t border-slate-200 md:border-l md:border-t-0">
        {map_markup}
      </div>
    </article>
    """


def _render_results(response: PlaceSearchResponse) -> str:
    query = response.interpreted.query
    location = response.interpreted.location_text
    fallback = response.interpreted.used_fallback
    location_text = f" near {location}" if location else ""
    fallback_text = "Fallback parsing used." if fallback else "Parsed by the local model."

    if not response.places:
        return f"""
        <section class="border border-slate-200 bg-white p-5">
          <p class="font-semibold text-slate-950">No places found for {_h(query)}{_h(location_text)}.</p>
          <p class="mt-2 text-sm text-slate-600">{_h(fallback_text)}</p>
        </section>
        """

    cards = "\n".join(_render_place_card(place, index) for index, place in enumerate(response.places, start=1))
    return f"""
    <section class="space-y-4">
      <div class="border border-slate-200 bg-white p-4">
        <p class="text-sm text-slate-600">Showing {len(response.places)} result(s) for <span class="font-semibold text-slate-950">{_h(query)}{_h(location_text)}</span>.</p>
        <p class="mt-1 text-xs font-semibold uppercase tracking-wide text-slate-500">{_h(fallback_text)}</p>
      </div>
      {cards}
    </section>
    """


def _render_page() -> str:
    command_max_length = get_settings().command_max_length

    return f"""
    <!doctype html>
    <html lang="en">
      <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Location Finder</title>
        <script src="https://cdn.tailwindcss.com"></script>
        <script src="https://unpkg.com/htmx.org@2.0.4"></script>
      </head>
      <body class="min-h-screen bg-slate-50 text-slate-950">
        <main class="mx-auto grid min-h-screen max-w-6xl gap-6 px-4 py-6 lg:grid-cols-[360px_minmax(0,1fr)] lg:px-6">
          <section class="h-fit border border-slate-200 bg-white p-5">
            <div class="mb-5">
              <p class="text-sm font-semibold uppercase tracking-wide text-emerald-700">Location Finder</p>
              <h1 class="mt-2 text-2xl font-semibold text-slate-950">Find a nearby place</h1>
            </div>

            <form
              class="space-y-4"
              hx-post="/search"
              hx-target="#results"
              hx-swap="innerHTML"
              hx-indicator="#search-indicator">
              <label class="block">
                <span class="text-sm font-medium text-slate-800">Search</span>
                <input
                  name="command"
                  required
                  minlength="2"
                  maxlength="{command_max_length}"
                  placeholder="find coffee shops near Canggu"
                  class="mt-2 w-full border border-slate-300 px-3 py-2 text-sm outline-none focus:border-emerald-600 focus:ring-2 focus:ring-emerald-100">
              </label>

              <div class="grid grid-cols-2 gap-3">
                <label class="block">
                  <span class="text-sm font-medium text-slate-800">Travel mode</span>
                  <select
                    name="travel_mode"
                    class="mt-2 w-full border border-slate-300 px-3 py-2 text-sm outline-none focus:border-emerald-600 focus:ring-2 focus:ring-emerald-100">
                    <option value="driving">Driving</option>
                    <option value="walking">Walking</option>
                    <option value="bicycling">Bicycling</option>
                    <option value="transit">Transit</option>
                  </select>
                </label>

                <label class="block">
                  <span class="text-sm font-medium text-slate-800">Results</span>
                  <input
                    name="max_results"
                    type="number"
                    min="1"
                    max="20"
                    value="10"
                    class="mt-2 w-full border border-slate-300 px-3 py-2 text-sm outline-none focus:border-emerald-600 focus:ring-2 focus:ring-emerald-100">
                </label>
              </div>

              <div class="border border-slate-200 p-3">
                <div class="mb-3 flex items-center justify-between gap-3">
                  <span class="text-sm font-medium text-slate-800">Origin</span>
                  <button
                    type="button"
                    id="use-location"
                    class="border border-slate-300 px-3 py-1.5 text-sm font-semibold text-slate-800 hover:bg-slate-50">
                    Use my location
                  </button>
                </div>
                <div class="grid grid-cols-2 gap-3">
                  <label class="block">
                    <span class="text-xs font-medium uppercase tracking-wide text-slate-500">Latitude</span>
                    <input
                      id="origin-lat"
                      name="origin_lat"
                      type="number"
                      step="any"
                      min="-90"
                      max="90"
                      placeholder="-8.6500"
                      class="mt-2 w-full border border-slate-300 px-3 py-2 text-sm outline-none focus:border-emerald-600 focus:ring-2 focus:ring-emerald-100">
                  </label>
                  <label class="block">
                    <span class="text-xs font-medium uppercase tracking-wide text-slate-500">Longitude</span>
                    <input
                      id="origin-lng"
                      name="origin_lng"
                      type="number"
                      step="any"
                      min="-180"
                      max="180"
                      placeholder="115.1380"
                      class="mt-2 w-full border border-slate-300 px-3 py-2 text-sm outline-none focus:border-emerald-600 focus:ring-2 focus:ring-emerald-100">
                  </label>
                </div>
                <p id="location-status" class="mt-3 min-h-5 text-xs text-slate-500" role="status"></p>
              </div>

              <button
                type="submit"
                class="w-full bg-emerald-700 px-4 py-3 text-sm font-semibold text-white hover:bg-emerald-800">
                Search places
              </button>
              <p id="search-indicator" class="htmx-indicator text-sm text-slate-500">Searching...</p>
            </form>
          </section>

          <section id="results" class="space-y-4" aria-live="polite">
            {_render_empty_results()}
          </section>
        </main>

        <script>
          const button = document.getElementById("use-location");
          const statusEl = document.getElementById("location-status");
          const latEl = document.getElementById("origin-lat");
          const lngEl = document.getElementById("origin-lng");

          button.addEventListener("click", () => {{
            if (!navigator.geolocation) {{
              statusEl.textContent = "Geolocation is not available in this browser.";
              return;
            }}

            statusEl.textContent = "Requesting location access...";
            navigator.geolocation.getCurrentPosition(
              (position) => {{
                latEl.value = position.coords.latitude.toFixed(6);
                lngEl.value = position.coords.longitude.toFixed(6);
                statusEl.textContent = "Origin set from your current location.";
              }},
              () => {{
                statusEl.textContent = "Location access was not allowed. You can enter coordinates manually.";
              }},
              {{
                enableHighAccuracy: true,
                timeout: 10000,
                maximumAge: 60000
              }}
            );
          }});
        </script>
      </body>
    </html>
    """


@router.get("/", response_class=HTMLResponse)
async def app_page() -> HTMLResponse:
    return HTMLResponse(_render_page())


@router.post("/search", response_class=HTMLResponse)
@router.post("/ui/search", response_class=HTMLResponse)
async def ui_search(request: Request) -> HTMLResponse:
    try:
        form = await _read_urlencoded_form(request)
        payload = _build_request_from_form(form)
        response = await search_places(get_settings(), payload)
        return HTMLResponse(_render_results(response))
    except (ValueError, ValidationError) as exc:
        return HTMLResponse(_render_error(f"Please check the search form: {exc}"), status_code=400)
    except OllamaBusyError as exc:
        return HTMLResponse(_render_error(str(exc)), status_code=429)
    except GoogleMapsConfigError as exc:
        return HTMLResponse(_render_error(str(exc)), status_code=500)
    except HTTPStatusError as exc:
        detail = exc.response.text or "Upstream Google Maps request failed."
        return HTMLResponse(_render_error(detail), status_code=exc.response.status_code)
    except RequestError as exc:
        return HTMLResponse(_render_error(f"External request failed: {exc}"), status_code=502)
