"""Minimal QR code generator (byte mode, error correction level M).

Pure Python, no dependencies: the café PC installs nothing extra to
print table QR codes. Supports versions 1-10, which covers URLs up to
213 bytes — far more than http://<LAN-IP>:8000/menu?table=N needs.

qr_matrix(text) -> list[list[bool]] (True = dark module, no quiet zone)
qr_svg(text)    -> standalone SVG string with a 4-module quiet zone
"""

# version -> (total codewords, EC codewords per block,
#             [(block count, data codewords per block), ...]) for EC level M
_TABLE_M = {
    1: (26, 10, [(1, 16)]),
    2: (44, 16, [(1, 28)]),
    3: (70, 26, [(1, 44)]),
    4: (100, 18, [(2, 32)]),
    5: (134, 24, [(2, 43)]),
    6: (172, 16, [(4, 27)]),
    7: (196, 18, [(4, 31)]),
    8: (242, 22, [(2, 38), (2, 39)]),
    9: (292, 22, [(3, 36), (2, 37)]),
    10: (346, 26, [(4, 43), (1, 44)]),
}
_ALIGNMENT = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
    7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50],
}
_REMAINDER_BITS = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7, 7: 0, 8: 0, 9: 0, 10: 0}

# GF(256) tables, primitive polynomial x^8+x^4+x^3+x^2+1 (0x11D), generator 2.
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        poly = _poly_mul(poly, [1, _EXP[i]])
    return poly


def _poly_mul(p: list[int], q: list[int]) -> list[int]:
    out = [0] * (len(p) + len(q) - 1)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            out[i + j] ^= _gf_mul(a, b)
    return out


def _rs_ec(data: list[int], degree: int) -> list[int]:
    gen = _rs_generator(degree)
    res = [0] * degree
    for byte in data:
        factor = byte ^ res.pop(0)
        res.append(0)
        for i in range(degree):
            res[i] ^= _gf_mul(gen[i + 1], factor)
    return res


def _data_codewords(payload: bytes, version: int) -> list[int]:
    _, _, groups = _TABLE_M[version]
    capacity = sum(count * size for count, size in groups)
    bits: list[int] = []

    def put(value: int, length: int) -> None:
        for i in range(length - 1, -1, -1):
            bits.append((value >> i) & 1)

    put(0b0100, 4)  # byte mode
    put(len(payload), 8 if version <= 9 else 16)
    for byte in payload:
        put(byte, 8)
    # Terminator + byte alignment + pad bytes EC 11 EC 11...
    bits.extend([0] * min(4, capacity * 8 - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    pads = (0xEC, 0x11)
    i = 0
    while len(bits) < capacity * 8:
        put(pads[i % 2], 8)
        i += 1
    return [
        int("".join(str(b) for b in bits[i:i + 8]), 2)
        for i in range(0, len(bits), 8)
    ]


def _final_bits(payload: bytes, version: int) -> list[int]:
    _, ec_len, groups = _TABLE_M[version]
    data = _data_codewords(payload, version)
    blocks, pos = [], 0
    for count, size in groups:
        for _ in range(count):
            block = data[pos:pos + size]
            pos += size
            blocks.append((block, _rs_ec(block, ec_len)))
    codewords: list[int] = []
    for i in range(max(len(b) for b, _ in blocks)):
        codewords.extend(b[i] for b, _ in blocks if i < len(b))
    for i in range(ec_len):
        codewords.extend(ec[i] for _, ec in blocks)
    bits: list[int] = []
    for cw in codewords:
        bits.extend((cw >> i) & 1 for i in range(7, -1, -1))
    bits.extend([0] * _REMAINDER_BITS[version])
    return bits


class _Canvas:
    def __init__(self, version: int):
        self.version = version
        self.size = version * 4 + 17
        self.modules: list[list[bool | None]] = [
            [None] * self.size for _ in range(self.size)
        ]

    def set(self, x: int, y: int, dark: bool) -> None:
        if 0 <= x < self.size and 0 <= y < self.size:
            self.modules[y][x] = dark

    def function_patterns(self) -> None:
        size = self.size
        # Timing patterns.
        for i in range(size):
            self.set(i, 6, i % 2 == 0)
            self.set(6, i, i % 2 == 0)
        # Finder patterns + separators.
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    dist = max(abs(dx), abs(dy))
                    self.set(cx + dx, cy + dy, dist != 2 and dist != 4)
        # Alignment patterns (skip the three finder corners).
        centers = _ALIGNMENT[self.version]
        for cy in centers:
            for cx in centers:
                if (cx, cy) in ((centers[0], centers[0]),
                                (centers[0], centers[-1]),
                                (centers[-1], centers[0])):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.set(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
        # Reserve format information areas (filled after masking).
        for i in range(9):
            if self.modules[8][i] is None:
                self.set(i, 8, False)
            if self.modules[i][8] is None:
                self.set(8, i, False)
        for i in range(8):
            self.set(size - 1 - i, 8, False)
            self.set(8, size - 1 - i, False)
        self.set(8, size - 8, True)  # dark module
        # Version information for version >= 7.
        if self.version >= 7:
            rem = self.version
            for _ in range(12):
                rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
            bits = self.version << 12 | rem
            for i in range(18):
                dark = bool((bits >> i) & 1)
                self.set(size - 11 + i % 3, i // 3, dark)
                self.set(i // 3, size - 11 + i % 3, dark)

    def place_data(self, bits: list[int]) -> None:
        size, i = self.size, 0
        upward, x = True, size - 1
        while x > 0:
            if x == 6:
                x -= 1
            rows = range(size - 1, -1, -1) if upward else range(size)
            for y in rows:
                for dx in (0, -1):
                    if self.modules[y][x + dx] is None:
                        self.modules[y][x + dx] = bool(bits[i]) if i < len(bits) else False
                        i += 1
            upward = not upward
            x -= 2

    def apply_mask(self, mask: int) -> list[list[bool]]:
        size = self.size
        out = [[bool(c) for c in row] for row in self.modules]
        for y in range(size):
            for x in range(size):
                if self.modules[y][x] is not None and self._is_data(x, y):
                    if _mask_bit(mask, x, y):
                        out[y][x] = not out[y][x]
        return out

    def _is_data(self, x: int, y: int) -> bool:
        # Data modules are exactly the ones place_data filled; tracked via
        # a parallel set built in qr_matrix.
        return (x, y) in self.data_cells

    def draw_format(self, grid: list[list[bool]], mask: int) -> None:
        # EC level M indicator bits = 00.
        data = mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = ((data << 10) | rem) ^ 0x5412
        size = self.size
        def bit(i: int) -> bool:
            return bool((bits >> i) & 1)
        # First copy: around the top-left finder (grid is [y][x]).
        for i in range(6):
            grid[i][8] = bit(i)
        grid[7][8] = bit(6)
        grid[8][8] = bit(7)
        grid[8][7] = bit(8)
        for i in range(9, 15):
            grid[8][14 - i] = bit(i)
        # Second copy: split along the other two finders.
        for i in range(8):
            grid[8][size - 1 - i] = bit(i)
        for i in range(8, 15):
            grid[size - 15 + i][8] = bit(i)
        grid[size - 8][8] = True  # dark module


def _mask_bit(mask: int, x: int, y: int) -> bool:
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return (y // 2 + x // 3) % 2 == 0
    if mask == 5:
        return (x * y) % 2 + (x * y) % 3 == 0
    if mask == 6:
        return ((x * y) % 2 + (x * y) % 3) % 2 == 0
    return ((x + y) % 2 + (x * y) % 3) % 2 == 0


def _penalty(grid: list[list[bool]]) -> int:
    size = len(grid)
    score = 0
    lines = grid + [[grid[y][x] for y in range(size)] for x in range(size)]
    for line in lines:
        run, prev = 1, line[0]
        for cell in line[1:]:
            if cell == prev:
                run += 1
            else:
                if run >= 5:
                    score += run - 2  # 3 + (run - 5)
                run, prev = 1, cell
        if run >= 5:
            score += run - 2
        # Finder-like patterns BWBWBWB with 4-module light run either side.
        s = "".join("1" if c else "0" for c in line)
        for pat in ("10111010000", "00001011101"):
            start = 0
            while (idx := s.find(pat, start)) >= 0:
                score += 40
                start = idx + 1
    for y in range(size - 1):
        for x in range(size - 1):
            if grid[y][x] == grid[y][x + 1] == grid[y + 1][x] == grid[y + 1][x + 1]:
                score += 3
    dark = sum(sum(row) for row in grid)
    percent = dark * 100 / (size * size)
    score += int(abs(percent - 50) // 5) * 10
    return score


def qr_matrix(text: str) -> list[list[bool]]:
    payload = text.encode("utf-8")
    version = None
    for v in range(1, 11):
        _, _, groups = _TABLE_M[v]
        capacity_bits = sum(c * s for c, s in groups) * 8
        needed = 4 + (8 if v <= 9 else 16) + len(payload) * 8
        if needed <= capacity_bits:
            version = v
            break
    if version is None:
        raise ValueError("Texte trop long pour un QR code (max 213 octets)")
    canvas = _Canvas(version)
    canvas.function_patterns()
    canvas.data_cells = {
        (x, y)
        for y in range(canvas.size) for x in range(canvas.size)
        if canvas.modules[y][x] is None
    }
    canvas.place_data(_final_bits(payload, version))
    best, best_score = None, None
    for mask in range(8):
        grid = canvas.apply_mask(mask)
        canvas.draw_format(grid, mask)
        score = _penalty(grid)
        if best_score is None or score < best_score:
            best, best_score = grid, score
    return best


def qr_svg(text: str, dark: str = "#0F3D2E", light: str = "#FFFFFF") -> str:
    grid = qr_matrix(text)
    size = len(grid)
    quiet = 4
    total = size + quiet * 2
    path = "".join(
        f"M{x + quiet} {y + quiet}h1v1h-1z"
        for y, row in enumerate(grid) for x, cell in enumerate(row) if cell
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'shape-rendering="crispEdges" role="img" aria-label="QR code">'
        f'<rect width="{total}" height="{total}" fill="{light}"/>'
        f'<path d="{path}" fill="{dark}"/></svg>'
    )
