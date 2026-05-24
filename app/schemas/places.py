from typing import Literal

from pydantic import BaseModel, Field

from app.core.config import get_settings


TravelMode = Literal["driving", "walking", "bicycling", "transit"]
COMMAND_MAX_LENGTH = get_settings().command_max_length


class Coordinate(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)


class PlaceSearchRequest(BaseModel):
    command: str = Field(..., min_length=2, max_length=COMMAND_MAX_LENGTH, examples=["find coffee shops near Canggu"])
    origin: Coordinate | None = None
    travel_mode: TravelMode = "driving"
    max_results: int = Field(default=10, ge=1, le=20)


class CommandInterpretRequest(BaseModel):
    command: str = Field(..., min_length=2, max_length=COMMAND_MAX_LENGTH, examples=["find coffee shops near Canggu"])
    travel_mode: TravelMode = "driving"
    max_results: int = Field(default=10, ge=1, le=20)


class InterpretedCommand(BaseModel):
    query: str
    location_text: str | None = None
    travel_mode: TravelMode = "driving"
    max_results: int = Field(default=10, ge=1, le=20)
    used_fallback: bool = False


class PlaceResult(BaseModel):
    id: str
    name: str
    address: str | None = None
    rating: float | None = None
    lat: float | None = None
    lng: float | None = None
    maps_url: str
    directions_url: str
    business_status: str | None = None


class PlaceSearchResponse(BaseModel):
    interpreted: InterpretedCommand
    places: list[PlaceResult]
