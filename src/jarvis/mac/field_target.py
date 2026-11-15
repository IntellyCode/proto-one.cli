from typing import Any

from pydantic import BaseModel, ConfigDict


class FieldTarget(BaseModel):
    """The focused element of the front app.

    The app's name, pid and bundle id, the element, its role and subrole, whether its selected
    text is settable, and its text when readable. `label` joins the element's title, description
    and role description. `known` is true when the role and subrole reads succeeded.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    app: str
    pid: int
    bundle_id: str
    element: Any
    role: str
    subrole: str
    known: bool
    label: str
    settable: bool
    value: str | None
