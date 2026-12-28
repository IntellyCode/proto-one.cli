from typing import Literal

from pydantic import BaseModel

Texture = Literal["cores", "tiles", "sram", "logic", "analog", "stack"]

WIDTH = 60.0
HEIGHT = 70.0
FRAMES = [(4.0, 6.0, 56.0, 65.0), (5.0, 7.0, 55.0, 64.0)]


class DiePart(BaseModel):
    """One block of the system-on-chip floorplan, owned by one of Jarvis's functions.

    `rect` is `(x0, y0, x1, y1)` in plate units, where a terminal cell is 1 wide and 2 tall.
    `primary` marks the block that carries the function's leader line and caption.
    """

    model_config = {"frozen": True}

    function: str
    label: str
    rect: tuple[float, float, float, float]
    texture: Texture
    tiles: tuple[int, int] | None = None
    primary: bool = True


PARTS = [
    DiePart(
        function="responder", label="P-CORES", rect=(7, 9, 29, 27), texture="cores", tiles=(2, 2)
    ),
    DiePart(function="hands", label="GPU", rect=(31, 9, 53, 33), texture="tiles", tiles=(4, 4)),
    DiePart(function="memory", label="SYSTEM CACHE", rect=(7, 29, 29, 45), texture="sram"),
    DiePart(
        function="memory",
        label="LPDDR PHY",
        rect=(7, 59.5, 53, 62.5),
        texture="sram",
        primary=False,
    ),
    DiePart(function="self", label="ENCLAVE", rect=(31, 35, 53, 45), texture="logic"),
    DiePart(function="ear", label="ADC", rect=(7, 47, 18, 57), texture="analog"),
    DiePart(function="voice", label="DAC", rect=(20, 47, 31, 57), texture="analog"),
    DiePart(function="sleep", label="PMU", rect=(33, 47, 53, 57), texture="stack"),
]
CAPTIONS = {
    "responder": "PERFORMANCE CORES",
    "hands": "GPU CLUSTER",
    "memory": "SYSTEM CACHE",
    "self": "SECURE ENCLAVE",
    "ear": "AUDIO ADC",
    "voice": "AUDIO DAC",
    "sleep": "POWER MANAGER",
}
