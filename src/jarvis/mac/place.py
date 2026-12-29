from typing import Annotated, Literal

from pydantic import BaseModel, Field


class Place(BaseModel):
    """A place on the map as the calendar and reminder tools take it, and as EventKit holds it."""

    title: str = Field(description="The place's name or address.")
    lat: float = Field(ge=-90, le=90, description="Latitude.")
    lon: float = Field(ge=-180, le=180, description="Longitude.")
    radius_m: float = Field(
        None, gt=0, description="The radius in metres of an arrive or leave alert."
    )


PlaceArg = Annotated[
    Place,
    Field(
        description="A place on the map: its name, latitude and longitude in degrees, and the "
        "radius in metres of an arrive or leave alert, for example {'title': 'Office', 'lat': "
        "48.1374, 'lon': 11.5755, 'radius_m': 150}."
    ),
]
AlarmOn = Annotated[
    Literal["arrive", "leave"],
    Field(
        description="Whether the alert at alarm_place fires on arriving there or on leaving; "
        "arrive by default."
    ),
]
