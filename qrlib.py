"""
qrlib —— 纯标准库的 QR Code 生成器（Byte 模式，纠错等级 M / L，版本 1~10）

为什么自己写：这个项目跑在 python:3.12-alpine 的精简镜像里，没有 pip、没有第三方包；
而二维码又必须离线生成（把内网地址发去公网二维码服务等于把门牌号送出去）。
版本 1~10 最多能装 213 字节（M 级），装一个 http://域名:端口 的地址绰绰有余。

对外只有一个函数：
    svg(text, scale=8, border=4, dark="#1a1a1a", light="#ffffff") -> str
"""

MODE_BYTE = 0b0100
ECL_M = 0b00   # 格式信息里 M 的编码是 00
ECL_L = 0b01

# version: (每块纠错码字数, [(块数, 每块数据码字数), ...])
# 同一版本里各组块总码字数相同，所以纠错码字数 = 总 - 数据
_ECC = {
    1:  (10, [(1, 16)]),
    2:  (16, [(1, 28)]),
    3:  (26, [(1, 44)]),
    4:  (18, [(2, 32)]),
    5:  (24, [(2, 43)]),
    6:  (16, [(4, 27)]),
    7:  (18, [(4, 31)]),
    8:  (22, [(2, 38), (2, 39)]),
    9:  (22, [(3, 36), (2, 37)]),
    10: (26, [(4, 43), (1, 44)]),
}

# 对齐图案中心坐标（已去掉与三个定位角重叠的部分由调用方处理）
_ALIGN = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
    9: [6, 26, 46],
    10: [6, 30, 50],
}

_EXP = [0] * 512
_LOG = [0] * 256


def _gf_init():
    x = 1
    for i in range(255):
        _EXP[i] = x
        _LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        _EXP[i] = _EXP[i - 255]


_gf_init()


def _gf_mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _poly_mul(a, b):
    r = [0] * (len(a) + len(b) - 1)
    for i, av in enumerate(a):
        if av:
            for j, bv in enumerate(b):
                r[i + j] ^= _gf_mul(av, bv)
    return r


def _gen_poly(n):
    """生成多项式 g(x) = (x-α^0)(x-α^1)...(x-α^(n-1))，高位在前"""
    poly = [1]
    for i in range(n):
        poly = _poly_mul(poly, [1, _EXP[i]])
    return poly


def _rs_ec(data, ec_len):
    gen = _gen_poly(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = rem[i]
        if coef:
            for j, g in enumerate(gen):
                rem[i + j] ^= _gf_mul(g, coef)
    return rem[len(data):]


def _data_capacity(version):
    total = 0
    for blocks, per in _ECC[version][1]:
        total += blocks * per
    return total


def _pick_version(nbytes, ecl):
    # 只要 M 级（更耐污损）；数据量小的时候照样能用 L 装更多，这里统一用 M
    for v in range(1, 11):
        cap = _data_capacity(v)
        cnt_bits = 8 if v <= 9 else 16
        avail = cap * 8 - 4 - cnt_bits
        if avail // 8 >= nbytes:
            return v
    raise ValueError("内容太长：最多 %d 字节，当前 %d" % (
        (_data_capacity(10) * 8 - 4 - 16) // 8, nbytes))


def _encode_data(payload, version):
    cap = _data_capacity(version)
    bits = []

    def put(val, n):
        for i in range(n - 1, -1, -1):
            bits.append((val >> i) & 1)

    put(MODE_BYTE, 4)
    put(len(payload), 8 if version <= 9 else 16)
    for b in payload:
        put(b, 8)

    # 终止符
    room = cap * 8 - len(bits)
    put(0, min(4, room))
    # 补齐到字节
    while len(bits) % 8:
        bits.append(0)
    # 补齐字节 0xEC / 0x11
    pads = [0xEC, 0x11]
    i = 0
    while len(bits) // 8 < cap:
        put(pads[i % 2], 8)
        i += 1

    out = bytearray()
    for i in range(0, len(bits), 8):
        b = 0
        for j in range(8):
            b = (b << 1) | bits[i + j]
        out.append(b)
    return bytes(out)


def _interleave(codewords, version):
    ec_len, groups = _ECC[version]
    blocks = []
    pos = 0
    for nblocks, per in groups:
        for _ in range(nblocks):
            d = codewords[pos:pos + per]
            pos += per
            blocks.append([list(d), _rs_ec(d, ec_len)])

    data_part = []
    maxd = max(len(b[0]) for b in blocks)
    for i in range(maxd):
        for b in blocks:
            if i < len(b[0]):
                data_part.append(b[0][i])
    ec_part = []
    for i in range(ec_len):
        for b in blocks:
            ec_part.append(b[1][i])
    return bytes(data_part + ec_part)


def _mask_bit(mask, i, j):
    if mask == 0:
        return (i + j) % 2 == 0
    if mask == 1:
        return i % 2 == 0
    if mask == 2:
        return j % 3 == 0
    if mask == 3:
        return (i + j) % 3 == 0
    if mask == 4:
        return (i // 2 + j // 3) % 2 == 0
    if mask == 5:
        return (i * j) % 2 + (i * j) % 3 == 0
    if mask == 6:
        return ((i * j) % 2 + (i * j) % 3) % 2 == 0
    return ((i + j) % 2 + (i * j) % 3) % 2 == 0


def _bch_format(ecl_bits, mask):
    data = (ecl_bits << 3) | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return (data << 10 | rem) ^ 0x5412


def _bch_version(version):
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return version << 12 | rem


class _Grid:
    def __init__(self, size):
        self.size = size
        self.m = [[0] * size for _ in range(size)]
        self.fixed = [[False] * size for _ in range(size)]

    def set(self, row, col, val, fixed=True):
        self.m[row][col] = 1 if val else 0
        if fixed:
            self.fixed[row][col] = True

    def is_fixed(self, row, col):
        return self.fixed[row][col]


def _draw_function_patterns(g, version):
    size = g.size

    # 定位图案 + 分隔符（三个角）
    for (r0, c0) in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                inside = 0 <= dr <= 6 and 0 <= dc <= 6
                ring = dr in (0, 6) or dc in (0, 6)
                core = 2 <= dr <= 4 and 2 <= dc <= 4
                g.set(r, c, 1 if (inside and (ring or core)) else 0)

    # 定时图案
    for i in range(8, size - 8):
        g.set(6, i, i % 2 == 0)
        g.set(i, 6, i % 2 == 0)

    # 对齐图案
    pos = _ALIGN.get(version, [])
    for r0 in pos:
        for c0 in pos:
            if (r0 <= 8 and c0 <= 8) or (r0 <= 8 and c0 >= size - 9) or (
                    r0 >= size - 9 and c0 <= 8):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    ring = max(abs(dr), abs(dc))
                    g.set(r0 + dr, c0 + dc, 1 if ring in (0, 2) or (ring == 1 and dr == 0 and dc == 0) else 0)

    # 预留格式信息区域：只标 fixed，不覆盖已经有值的定时图案
    # （第 8 行 / 第 8 列 与定时图案交叉的 (8,6)、(6,8) 必须留着）
    for i in range(9):
        if i != 6:
            g.fixed[8][i] = True
            g.fixed[i][8] = True
    for i in range(8):
        g.fixed[8][size - 1 - i] = True
    for i in range(7):
        g.fixed[size - 1 - i][8] = True
    g.set(size - 8, 8, 1)   # 固定暗模块

    # 版本信息（v>=7）
    if version >= 7:
        bits = _bch_version(version)
        for i in range(18):
            bit = (bits >> i) & 1
            a = size - 11 + i % 3
            b = i // 3
            g.set(b, a, bit)
            g.set(a, b, bit)


def _draw_data(g, bits):
    """从右下角开始，两列一组，蛇形向上/向下填"""
    size = g.size
    idx = 0
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:            # 跳过定时图案那一列
            col -= 1
        for k in range(size):
            row = size - 1 - k if upward else k
            for c in (col, col - 1):
                if not g.is_fixed(row, c) and idx < len(bits):
                    g.m[row][c] = bits[idx]
                    idx += 1
        upward = not upward
        col -= 2
    return idx


def _apply_mask(g, mask):
    for r in range(g.size):
        for c in range(g.size):
            if not g.is_fixed(r, c) and _mask_bit(mask, r, c):
                g.m[r][c] ^= 1


def _penalty(g):
    size = g.size
    m = g.m
    score = 0

    # N1：行/列连续同色 5 个以上
    for line in range(size):
        for orient in (0, 1):
            run = 1
            prev = m[line][0] if orient == 0 else m[0][line]
            for i in range(1, size):
                cur = m[line][i] if orient == 0 else m[i][line]
                if cur == prev:
                    run += 1
                else:
                    if run >= 5:
                        score += 3 + (run - 5)
                    run = 1
                    prev = cur
            if run >= 5:
                score += 3 + (run - 5)

    # N2：2x2 同色块
    for r in range(size - 1):
        for c in range(size - 1):
            if m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                score += 3

    # N3：类似定位图案的 1:1:3:1:1 序列
    pat1 = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0]
    pat2 = [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1]
    for line in range(size):
        for start in range(size - 10):
            ok1 = ok2 = True
            for k in range(11):
                v = m[line][start + k]
                if v != pat1[k]:
                    ok1 = False
                if v != pat2[k]:
                    ok2 = False
                if not ok1 and not ok2:
                    break
            if ok1:
                score += 40
            if ok2:
                score += 40
    for col in range(size):
        for start in range(size - 10):
            ok1 = ok2 = True
            for k in range(11):
                v = m[start + k][col]
                if v != pat1[k]:
                    ok1 = False
                if v != pat2[k]:
                    ok2 = False
                if not ok1 and not ok2:
                    break
            if ok1:
                score += 40
            if ok2:
                score += 40

    # N4：暗模块比例
    dark = sum(1 for r in range(size) for c in range(size) if m[r][c])
    ratio = dark * 100 // (size * size)
    score += (abs(ratio - 50) // 5) * 10
    return score


def matrix(text):
    """返回 (矩阵, 版本, 掩码)；矩阵是 [[0/1]]，不含静区"""
    payload = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    version = _pick_version(len(payload), ECL_M)
    codewords = _encode_data(payload, version)
    final = _interleave(codewords, version)

    bits = []
    for byte in final:
        for i in range(7, -1, -1):
            bits.append((byte >> i) & 1)

    size = version * 4 + 17
    best = None
    for mask in range(8):
        g = _Grid(size)
        _draw_function_patterns(g, version)
        used = _draw_data(g, bits)
        _apply_mask(g, mask)
        fmt = _bch_format(ECL_M, mask)
        for i in range(15):
            bit = (fmt >> i) & 1
            # 第一份：左上
            if i < 6:
                g.set(i, 8, bit)
            elif i == 6:
                g.set(7, 8, bit)
            elif i == 7:
                g.set(8, 8, bit)
            elif i == 8:
                g.set(8, 7, bit)
            else:
                g.set(8, 14 - i, bit)
            # 第二份：右上 + 左下
            if i < 8:
                g.set(8, size - 1 - i, bit)
            else:
                g.set(size - 15 + i, 8, bit)
        g.set(size - 8, 8, 1)      # 暗模块（被格式信息覆盖后要补回）

        p = _penalty(g)
        if best is None or p < best[0]:
            best = (p, g.m, mask)
    return best[1], version, best[2]


def svg(text, scale=8, border=4, dark="#111827", light="#ffffff", radius=0):
    m, version, mask = matrix(text)
    size = len(m)
    total = (size + border * 2) * scale
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
        'viewBox="0 0 %d %d" shape-rendering="crispEdges">' % (total, total, total, total),
        '<rect width="100%%" height="100%%" fill="%s"/>' % light,
    ]
    for r in range(size):
        c = 0
        while c < size:
            if m[r][c]:
                start = c
                while c < size and m[r][c]:
                    c += 1
                parts.append('<rect x="%d" y="%d" width="%d" height="%d" fill="%s"/>' % (
                    (start + border) * scale, (r + border) * scale,
                    (c - start) * scale, scale, dark))
            else:
                c += 1
    parts.append("</svg>")
    return "".join(parts)
