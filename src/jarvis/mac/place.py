from typing import Annotated

from pydantic import BaseModel, Field, PositiveFloat


class Place(BaseModel):
    """A place on the map as the calendar and reminder tools take it.

    `title` names the place, `lat` and `lon` are its latitude and longitude in degrees, and
    `radius_m` is the distance in metres within which an arrive or leave alert fires; the
    system's own distance applies when it is None.
    """

    title: str
    lat: Annotated[float, Field(ge=-90.0, le=90.0)]
    lon: Annotated[float, Field(ge=-180.0, le=180.0)]
    radius_m: PositiveFloat | None = None


PLACE = {
    "type": "object",
    "description": "A place on the map: its name, latitude and longitude in degrees, and the "
    "radius in metres of an arrive or leave alert, for example {'title': 'Office', 'lat': "
    "48.1374, 'lon': 11.5755, 'radius_m': 150}.",
    "properties": {
        "title": {"type": "string", "description": "The place's name or address."},
        "lat": {"type": "number", "minimum": -90, "maximum": 90, "description": "Latitude."},
        "lon": {"type": "number", "minimum": -180, "maximum": 180, "description": "Longitude."},
        "radius_m": {
            "type": "number",
            "exclusiveMinimum": 0,
            "description": "The radius in metres of an arrive or leave alert.",
        },
    },
    "required": ["title", "lat", "lon"],
}
ALARM_ON = {
    "type": "string",
    "enum": ["arrive", "leave"],
    "description": "Whether the alert at alarm_place fires on arriving there or on leaving; "
    "arrive by default.",
}
