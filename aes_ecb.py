"""纯标准库 AES-128-ECB 加解密

微信 CDN 传媒体要求 AES-128-ECB + PKCS7 填充，而这套工坊坚持不用 pip，
所以这里手写一份。速度够用：640px 的图几毫秒就过。

发图要 encrypt，收图/收语音要 decrypt —— 两边都在这一个文件里，别分家。
"""


def _build_sbox():
    sbox = [0] * 256
    p = 1
    q = 1
    while True:
        p = (p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)) & 0xFF
        q ^= (q << 1) & 0xFF
        q ^= (q << 2) & 0xFF
        q ^= (q << 4) & 0xFF
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = (q ^ (((q << 1) | (q >> 7)) & 0xFF) ^ (((q << 2) | (q >> 6)) & 0xFF)
             ^ (((q << 3) | (q >> 5)) & 0xFF) ^ (((q << 4) | (q >> 4)) & 0xFF))
        sbox[p] = (x ^ 0x63) & 0xFF
        if p == 1:
            break
    sbox[0] = 0x63
    return sbox


SBOX = _build_sbox()
RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36]


def _xtime(a):
    a <<= 1
    if a & 0x100:
        a = (a ^ 0x1B) & 0xFF
    return a & 0xFF


def _expand_key(key):
    if len(key) != 16:
        raise ValueError("AES-128 的密钥必须 16 字节")
    w = [list(key[i * 4:i * 4 + 4]) for i in range(4)]
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = t[1:] + t[:1]
            t = [SBOX[b] for b in t]
            t[0] ^= RCON[i // 4 - 1]
        w.append([w[i - 4][j] ^ t[j] for j in range(4)])
    return [sum(w[r * 4:r * 4 + 4], []) for r in range(11)]


def _add_round_key(s, rk):
    for i in range(16):
        s[i] ^= rk[i]


def _shift_rows(s):
    out = list(s)
    for r in range(1, 4):
        for c in range(4):
            out[r + 4 * c] = s[r + 4 * ((c + r) % 4)]
    return out


def _mix_columns(s):
    out = list(s)
    for c in range(4):
        i = 4 * c
        a0, a1, a2, a3 = s[i], s[i + 1], s[i + 2], s[i + 3]
        out[i] = _xtime(a0) ^ (_xtime(a1) ^ a1) ^ a2 ^ a3
        out[i + 1] = a0 ^ _xtime(a1) ^ (_xtime(a2) ^ a2) ^ a3
        out[i + 2] = a0 ^ a1 ^ _xtime(a2) ^ (_xtime(a3) ^ a3)
        out[i + 3] = (_xtime(a0) ^ a0) ^ a1 ^ a2 ^ _xtime(a3)
    return out


def encrypt_block(block, round_keys):
    s = list(block)
    _add_round_key(s, round_keys[0])
    for r in range(1, 10):
        s = [SBOX[b] for b in s]
        s = _shift_rows(s)
        s = _mix_columns(s)
        _add_round_key(s, round_keys[r])
    s = [SBOX[b] for b in s]
    s = _shift_rows(s)
    _add_round_key(s, round_keys[10])
    return bytes(s)


def pkcs7_pad(data):
    n = 16 - (len(data) % 16)
    return data + bytes([n]) * n


def padded_size(n):
    """加密后的字节数：ceil((n+1)/16)*16"""
    return ((n // 16) + 1) * 16


def encrypt(data, key):
    """AES-128-ECB + PKCS7，返回密文"""
    rks = _expand_key(key)
    buf = pkcs7_pad(bytes(data))
    out = bytearray()
    for i in range(0, len(buf), 16):
        out += encrypt_block(buf[i:i + 16], rks)
    return bytes(out)


# ---------------------------------------------------------------- 解密（收微信图片/语音用）

def _build_inv_sbox():
    inv = [0] * 256
    for i, v in enumerate(SBOX):
        inv[v] = i
    return inv


INV_SBOX = _build_inv_sbox()


def _gmul(a, b):
    """GF(2^8) 上的乘法，模 0x11B"""
    r = 0
    for _ in range(8):
        if b & 1:
            r ^= a
        b >>= 1
        a = _xtime(a)
    return r & 0xFF


def _inv_shift_rows(s):
    out = list(s)
    for r in range(1, 4):
        for c in range(4):
            out[r + 4 * c] = s[r + 4 * ((c - r) % 4)]
    return out


def _inv_mix_columns(s):
    out = list(s)
    for c in range(4):
        i = 4 * c
        a0, a1, a2, a3 = s[i], s[i + 1], s[i + 2], s[i + 3]
        out[i] = _gmul(a0, 14) ^ _gmul(a1, 11) ^ _gmul(a2, 13) ^ _gmul(a3, 9)
        out[i + 1] = _gmul(a0, 9) ^ _gmul(a1, 14) ^ _gmul(a2, 11) ^ _gmul(a3, 13)
        out[i + 2] = _gmul(a0, 13) ^ _gmul(a1, 9) ^ _gmul(a2, 14) ^ _gmul(a3, 11)
        out[i + 3] = _gmul(a0, 11) ^ _gmul(a1, 13) ^ _gmul(a2, 9) ^ _gmul(a3, 14)
    return out


def decrypt_block(block, round_keys):
    s = list(block)
    _add_round_key(s, round_keys[10])
    for r in range(9, 0, -1):
        s = _inv_shift_rows(s)
        s = [INV_SBOX[b] for b in s]
        _add_round_key(s, round_keys[r])
        s = _inv_mix_columns(s)
    s = _inv_shift_rows(s)
    s = [INV_SBOX[b] for b in s]
    _add_round_key(s, round_keys[0])
    return bytes(s)


def unpad(data):
    """去掉 PKCS7 填充；填充不合法就原样返回（宁可不裁，也别把文件截坏）"""
    if not data:
        return data
    n = data[-1]
    if n < 1 or n > 16 or n > len(data):
        return data
    if data[-n:] != bytes([n]) * n:
        return data
    return data[:-n]


def decrypt(cipher, key):
    """AES-128-ECB 解密 + 去 PKCS7。密文长度不是 16 的倍数时会截掉尾巴"""
    if len(cipher) % 16:
        cipher = cipher[:len(cipher) - (len(cipher) % 16)]
    rks = _expand_key(key)
    out = bytearray()
    for i in range(0, len(cipher), 16):
        out += decrypt_block(cipher[i:i + 16], rks)
    return unpad(bytes(out))