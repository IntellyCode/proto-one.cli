import math

from jarvis.ui.die_part import FRAMES, HEIGHT, PARTS, WIDTH, DiePart
from jarvis.ui.palette import BRASS, BRASS_HI, INK, INK_DIM, INK_FAINT, STEEL, WARM

BITS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))
PRIORITY = {STEEL: 0, WARM: 1, BRASS: 2, BRASS_HI: 2, INK: 3, INK_DIM: 4, INK_FAINT: 5}

type Interior = list[tuple[int, int, float, float]]


class DieGeometry:
    """The system-on-chip floorplan rasterised into braille cells for one widget size.

    A cell holds eight sub-pixels, two wide and four tall. `bits` and `colors` hold the static
    engraving of every cell: block textures, and the dotted
    leader of every primary block; a cell takes the most prominent colour of its sub-pixels.
    `interior[i]` lists the inner sub-pixels of `PARTS[i]` with their plate coordinates.
    `cell_fn` maps each cell to the function whose blocks cover most of it. `frames` maps the
    border cells of each block, and of the die (index -1), to the character of its rounded frame
    and its part index, and `labels[row]` maps the columns of each block name on the frame's top
    edge to its character and part index. `anchor` holds the centre cell of each function's
    primary block, `side` the margin of its caption and `leaders` the cells its leader line
    crosses, ordered from the block outwards.
    """

    def __init__(self, cols: int, rows: int) -> None:
        self.cols = cols
        self.rows = rows
        self.scale = min(cols / WIDTH, rows * 2 / HEIGHT)
        self.ox = (cols / self.scale - WIDTH) / 2
        self.oy = (rows * 2 / self.scale - HEIGHT) / 2
        self.bits = [[0] * cols for _ in range(rows)]
        self.colors = [[INK_FAINT] * cols for _ in range(rows)]
        self.interior: list[Interior] = [[] for _ in PARTS]
        self.labels: dict[int, dict[int, tuple[str, int]]] = {}
        self.anchor: dict[str, tuple[int, int]] = {}
        self.frames: dict[tuple[int, int], tuple[str, int]] = {}
        self._outline()
        self._part_at = self._cover()
        self.cell_fn = [[self._majority(col, row) for col in range(cols)] for row in range(rows)]
        self._place_labels()
        self.side = {
            f: "left" if col < cols / 2 else "right" for f, (col, _) in self.anchor.items()
        }
        self.leaders = {f: self._leader_cells(f) for f in self.anchor}
        self._rasterise()

    def plate_xy(self, sx: int, sy: int) -> tuple[float, float]:
        """Returns the plate coordinates of the centre of sub-pixel `(sx, sy)`."""
        return (sx + 0.5) / 2 / self.scale - self.ox, (sy + 0.5) / 2 / self.scale - self.oy

    def _cell(self, x: float, y: float) -> tuple[int, int]:
        return int((x + self.ox) * self.scale), int((y + self.oy) * self.scale / 2)

    def _span(self, lo: float, hi: float, offset: float, limit: int) -> range:
        start = math.ceil((lo + offset) * 2 * self.scale - 0.5)
        stop = math.ceil((hi + offset) * 2 * self.scale - 0.5)
        return range(max(0, start), min(limit, stop))

    def _cover(self) -> list[list[int | None]]:
        part_at: list[list[int | None]] = [[None] * (self.cols * 2) for _ in range(self.rows * 4)]
        for i, part in enumerate(PARTS):
            x0, y0, x1, y1 = part.rect
            for sy in self._span(y0, y1, self.oy, self.rows * 4):
                row = part_at[sy]
                for sx in self._span(x0, x1, self.ox, self.cols * 2):
                    if row[sx] is None:
                        row[sx] = i
        return part_at

    def _majority(self, col: int, row: int) -> str | None:
        counts: dict[str, int] = {}
        for sy in range(row * 4, row * 4 + 4):
            for sx in (col * 2, col * 2 + 1):
                i = self._part_at[sy][sx]
                if i is not None:
                    function = PARTS[i].function
                    counts[function] = counts.get(function, 0) + 1
        return max(counts, key=counts.__getitem__) if counts else None

    def _place_labels(self) -> None:
        for i, part in enumerate(PARTS):
            x0, y0, x1, y1 = part.rect
            c0, r0 = self._cell(x0, y0)
            c1 = int((x1 + self.ox) * self.scale - 0.01)
            r1 = max(int((y1 + self.oy) * self.scale / 2 - 0.01), r0 + 1)
            self._frame_cells(i, c0, r0, c1, r1)
            text = part.label[: max(0, c1 - c0 - 3)]
            line = self.labels.setdefault(r0, {})
            for k, char in enumerate(f" {text} "):
                line[c0 + 1 + k] = (char, i)
            if part.primary:
                self.anchor[part.function] = ((c0 + c1) // 2, (r0 + r1) // 2)

    def _outline(self) -> None:
        """Records the rounded frame of the die, part index -1, around the blocks."""
        x0, y0, x1, y1 = FRAMES[0]
        c0, r0 = self._cell(x0, y0)
        c1 = int((x1 + self.ox) * self.scale - 0.01)
        r1 = int((y1 + self.oy) * self.scale / 2 - 0.01)
        self._frame_cells(-1, c0, r0, c1, r1)

    def _frame_cells(self, i: int, c0: int, r0: int, c1: int, r1: int) -> None:
        """Records the rounded frame of block `i` as one character per border cell."""
        for col in range(c0, c1 + 1):
            self.frames[(r0, col)] = ("─", i)
            self.frames[(r1, col)] = ("─", i)
        for row in range(r0, r1 + 1):
            self.frames[(row, c0)] = ("│", i)
            self.frames[(row, c1)] = ("│", i)
        for (row, col), char in (
            ((r0, c0), "╭"),
            ((r0, c1), "╮"),
            ((r1, c0), "╰"),
            ((r1, c1), "╯"),
        ):
            self.frames[(row, col)] = (char, i)

    def _leader_cells(self, function: str) -> list[int]:
        col, _ = self.anchor[function]
        if self.side[function] == "left":
            return list(range(col - 5, -1, -1))
        return list(range(col + 5, self.cols))

    def _rasterise(self) -> None:
        leader_rows: dict[int, list[str]] = {}
        for function, (_, row) in self.anchor.items():
            leader_rows.setdefault(row, []).append(function)
        for sy in range(self.rows * 4):
            for sx in range(self.cols * 2):
                i = self._part_at[sy][sx]
                if i is not None:
                    color = self._block(i, sx, sy)
                else:
                    color = None
                    for function in leader_rows.get(sy // 4, []):
                        if color is None:
                            color = self._leader(function, sx, sy)
                if color is not None:
                    self._mark(sx, sy, color)

    def _mark(self, sx: int, sy: int, color: str) -> None:
        row, col = sy // 4, sx // 2
        first = self.bits[row][col] == 0
        self.bits[row][col] |= BITS[sy % 4][sx % 2]
        if first or PRIORITY[color] < PRIORITY[self.colors[row][col]]:
            self.colors[row][col] = color

    def _block(self, i: int, sx: int, sy: int) -> str | None:
        part = PARTS[i]
        neighbours = ((sx + 1, sy), (sx - 1, sy), (sx, sy + 1), (sx, sy - 1))
        for nx, ny in neighbours:
            inside = 0 <= nx < self.cols * 2 and 0 <= ny < self.rows * 4
            if not inside or self._part_at[ny][nx] != i:
                return None
        x, y = self.plate_xy(sx, sy)
        self.interior[i].append((sx, sy, x, y))
        return _texture(part, x, y, sx, sy)

    def _leader(self, function: str, sx: int, sy: int) -> str | None:
        if sy % 4 != 1 or sx % 3:
            return None
        col = sx // 2
        cells = self.leaders[function]
        if cells and min(cells[0], cells[-1]) <= col <= max(cells[0], cells[-1]):
            return INK_DIM
        return None


def _texture(part: DiePart, x: float, y: float, sx: int, sy: int) -> str | None:
    match part.texture:
        case "sram":
            return INK_FAINT if sx % 3 == 0 and sy % 2 == 0 else None
        case "logic":
            return INK_FAINT if (sx * 7919 + sy * 104729) % 100 < 9 else None
        case "analog":
            return INK_FAINT if (sx + sy) % 7 == 0 else None
        case "stack":
            return INK_FAINT if sy % 4 == 0 else None
    x0, y0, x1, y1 = part.rect
    columns, rows = part.tiles or (1, 1)
    fx = (x - x0) / (x1 - x0) * columns
    fy = (y - y0) / (y1 - y0) * rows
    edge = 0.07 * columns
    if fx % 1 < edge or fy % 1 < edge * rows / columns * 1.6:
        return INK_DIM
    if part.texture == "cores" and (sx + sy) % 9 == 0:
        return INK_FAINT
    return None
