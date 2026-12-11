"""Minimal QR Code encoder (byte mode, versions 1-10, EC levels L and M).

Pure standard-library implementation written for SolInvoice so payment
QR codes can be rendered as inline SVG with zero dependencies.
Algorithm follows the QR specification (ISO/IEC 18004): Galois-field
Reed-Solomon error correction, block interleaving, mask evaluation with
the four penalty rules, and BCH format/version information.
"""

# (ec_codewords_per_block, [(num_blocks, data_codewords_per_block), ...])
_EC_TABLE = {
    "L": [
        (7, [(1, 19)]), (10, [(1, 34)]), (15, [(1, 55)]), (20, [(1, 80)]),
        (26, [(1, 108)]), (18, [(2, 68)]), (20, [(2, 78)]), (24, [(2, 97)]),
        (30, [(2, 116)]), (18, [(2, 68), (2, 69)]),
    ],
    "M": [
        (10, [(1, 16)]), (16, [(1, 28)]), (26, [(1, 44)]), (18, [(2, 32)]),
        (24, [(2, 43)]), (16, [(4, 27)]), (18, [(4, 31)]), (22, [(2, 38), (2, 39)]),
        (22, [(3, 36), (2, 37)]), (26, [(4, 43), (1, 44)]),
    ],
}
_ALIGNMENT = [
    [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34],
    [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50],
]
_REMAINDER_BITS = [0, 7, 7, 7, 7, 7, 0, 0, 0, 0]
_EC_FORMAT_BITS = {"L": 0b01, "M": 0b00}

# Galois field GF(256) with primitive polynomial x^8+x^4+x^3+x^2+1 (0x11D)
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


def _gf_mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree):
    poly = [1]
    for i in range(degree):
        poly = _poly_mul(poly, [1, _EXP[i]])
    return poly


def _poly_mul(p, q):
    out = [0] * (len(p) + len(q) - 1)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            out[i + j] ^= _gf_mul(a, b)
    return out


def _rs_encode(data, ec_len):
    gen = _rs_generator(ec_len)
    res = [0] * ec_len
    for byte in data:
        factor = byte ^ res.pop(0)
        res.append(0)
        for i in range(ec_len):
            res[i] ^= _gf_mul(gen[i + 1], factor)
    return res


def _data_capacity_bits(version, ec_level):
    _, groups = _EC_TABLE[ec_level][version - 1]
    return sum(n * d for n, d in groups) * 8


def _encode_data_codewords(payload: bytes, version, ec_level):
    capacity = _data_capacity_bits(version, ec_level)
    bits = []

    def put(value, length):
        for i in range(length - 1, -1, -1):
            bits.append((value >> i) & 1)

    put(0b0100, 4)  # byte mode
    put(len(payload), 8 if version <= 9 else 16)
    for byte in payload:
        put(byte, 8)
    # terminator + byte alignment + pad bytes
    put(0, min(4, capacity - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    codewords = []
    for i in range(0, len(bits), 8):
        byte = 0
        for bit in bits[i:i + 8]:
            byte = (byte << 1) | bit
        codewords.append(byte)
    pad = [0xEC, 0x11]
    i = 0
    while len(codewords) * 8 < capacity:
        codewords.append(pad[i % 2])
        i += 1
    return codewords


def _interleave(data_codewords, version, ec_level):
    ec_len, groups = _EC_TABLE[ec_level][version - 1]
    blocks, ec_blocks = [], []
    offset = 0
    for count, size in groups:
        for _ in range(count):
            block = data_codewords[offset:offset + size]
            offset += size
            blocks.append(block)
            ec_blocks.append(_rs_encode(block, ec_len))
    out = []
    for i in range(max(len(b) for b in blocks)):
        for block in blocks:
            if i < len(block):
                out.append(block[i])
    for i in range(ec_len):
        for block in ec_blocks:
            out.append(block[i])
    return out


class _Matrix:
    def __init__(self, version):
        self.version = version
        self.size = version * 4 + 17
        self.modules = [[None] * self.size for _ in range(self.size)]

    def set(self, x, y, value):
        if 0 <= x < self.size and 0 <= y < self.size:
            self.modules[y][x] = value

    def function_patterns(self):
        size = self.size
        # timing patterns
        for i in range(size):
            self.set(i, 6, i % 2 == 0)
            self.set(6, i, i % 2 == 0)
        # finder patterns + separators
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    dist = max(abs(dx), abs(dy))
                    self.set(cx + dx, cy + dy, dist != 2 and dist != 4)
        # alignment patterns
        centers = _ALIGNMENT[self.version - 1]
        finder_corners = {(centers[0], centers[0]), (centers[-1], centers[0]),
                          (centers[0], centers[-1])} if centers else set()
        for cy in centers:
            for cx in centers:
                if (cx, cy) in finder_corners:
                    continue  # overlaps a finder pattern
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.set(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
        # reserve format information areas (filled later) + dark module
        for i in range(9):
            if self.modules[8][i] is None:
                self.set(i, 8, False)
            if self.modules[i][8] is None:
                self.set(8, i, False)
        for i in range(8):
            self.set(size - 1 - i, 8, False)
            self.set(8, size - 1 - i, False)
        self.set(8, size - 8, True)  # dark module
        # version information (versions >= 7)
        if self.version >= 7:
            rem = self.version
            for _ in range(12):
                rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
            bits = (self.version << 12) | rem
            for i in range(18):
                bit = ((bits >> i) & 1) == 1
                self.set(size - 11 + i % 3, i // 3, bit)
                self.set(i // 3, size - 11 + i % 3, bit)

    def place_data(self, codewords, mask):
        bits = []
        for byte in codewords:
            for i in range(7, -1, -1):
                bits.append((byte >> i) & 1)
        bits.extend([0] * _REMAINDER_BITS[self.version - 1])
        idx = 0
        upward = True
        x = self.size - 1
        while x > 0:
            if x == 6:
                x -= 1  # skip vertical timing column
            ys = range(self.size - 1, -1, -1) if upward else range(self.size)
            for y in ys:
                for dx in (0, -1):
                    if self.modules[y][x + dx] is None:
                        bit = bits[idx] if idx < len(bits) else 0
                        idx += 1
                        if _mask_bit(mask, x + dx, y):
                            bit ^= 1
                        self.modules[y][x + dx] = bool(bit)
            upward = not upward
            x -= 2

    def format_info(self, mask, ec_level):
        data = (_EC_FORMAT_BITS[ec_level] << 3) | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = ((data << 10) | rem) ^ 0x5412
        size = self.size

        def bit(i):
            return ((bits >> i) & 1) == 1

        # first copy (around top-left finder)
        for i in range(6):
            self.set(8, i, bit(i))
        self.set(8, 7, bit(6))
        self.set(8, 8, bit(7))
        self.set(7, 8, bit(8))
        for i in range(9, 15):
            self.set(14 - i, 8, bit(i))
        # second copy (split along the other finders)
        for i in range(8):
            self.set(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.set(8, size - 15 + i, bit(i))
        self.set(8, size - 8, True)  # dark module


def _mask_bit(mask, x, y):
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return (x // 3 + y // 2) % 2 == 0
    if mask == 5:
        return (x * y) % 2 + (x * y) % 3 == 0
    if mask == 6:
        return ((x * y) % 2 + (x * y) % 3) % 2 == 0
    return ((x + y) % 2 + (x * y) % 3) % 2 == 0


def _penalty(modules):
    size = len(modules)
    score = 0
    lines = [row[:] for row in modules] + [[modules[y][x] for y in range(size)]
                                           for x in range(size)]
    # Rule 1: runs of >= 5 same-colour modules
    for line in lines:
        run_color, run_len = line[0], 1
        for cell in line[1:]:
            if cell == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    score += 3 + (run_len - 5)
                run_color, run_len = cell, 1
        if run_len >= 5:
            score += 3 + (run_len - 5)
    # Rule 2: 2x2 blocks
    for y in range(size - 1):
        for x in range(size - 1):
            if (modules[y][x] == modules[y][x + 1] == modules[y + 1][x]
                    == modules[y + 1][x + 1]):
                score += 3
    # Rule 3: finder-like patterns with 4-module light zone
    patterns = ([True, False, True, True, True, False, True,
                 False, False, False, False],
                [False, False, False, False, True, False, True,
                 True, True, False, True])
    for line in lines:
        for i in range(size - 10):
            if line[i:i + 11] in patterns:
                score += 40
    # Rule 4: proportion of dark modules
    dark = sum(sum(1 for c in row if c) for row in modules)
    percent = dark * 100 / (size * size)
    lower = int(percent // 5) * 5
    upper = lower + 5
    score += min(abs(lower - 50) // 5, abs(upper - 50) // 5) * 10
    return score


def encode(text: str, ec_level: str = "M"):
    """Encode text as a QR matrix (list of rows of booleans).

    Picks the smallest version (1-10) that fits; if the payload does not
    fit at the requested EC level, falls back to level L for long payment
    URLs. Raises ValueError if it still does not fit.
    """
    payload = text.encode("utf-8")
    for level in (ec_level, "L") if ec_level != "L" else ("L",):
        for version in range(1, 11):
            header_bits = 4 + (8 if version <= 9 else 16)
            if header_bits + len(payload) * 8 <= _data_capacity_bits(version, level):
                codewords = _interleave(
                    _encode_data_codewords(payload, version, level), version, level)
                best, best_score = None, None
                for mask in range(8):
                    matrix = _Matrix(version)
                    matrix.function_patterns()
                    matrix.place_data(codewords, mask)
                    matrix.format_info(mask, level)
                    score = _penalty(matrix.modules)
                    if best_score is None or score < best_score:
                        best, best_score = matrix.modules, score
                return best
    raise ValueError(f"payload of {len(payload)} bytes too large for QR v10-L")


def to_svg(text: str, ec_level: str = "M", border: int = 4, dark: str = "#0b1220") -> str:
    """Render the QR code for `text` as a compact inline SVG string."""
    modules = encode(text, ec_level)
    size = len(modules)
    total = size + border * 2
    path = []
    for y, row in enumerate(modules):
        x = 0
        while x < size:
            if row[x]:
                start = x
                while x < size and row[x]:
                    x += 1
                path.append(f"M{start + border} {y + border}h{x - start}v1h{start - x}z")
            else:
                x += 1
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'role="img" aria-label="QR code" shape-rendering="crispEdges">'
        f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
        f'<path d="{"".join(path)}" fill="{dark}"/></svg>'
    )
