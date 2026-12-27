"""Kuwo custom DES (from app cn.kuwo.base.util.crypt.c; key 'ylzsxkwm').
Port of KuwoDES used for mobi.s?f=kuwo&q=... parameter encryption."""

_BITS = [1 << i for i in range(64)]
_BITS[63] = -(1 << 63)

_IP = [57, 49, 41, 33, 25, 17, 9, 1, 59, 51, 43, 35, 27, 19, 11, 3,
       61, 53, 45, 37, 29, 21, 13, 5, 63, 55, 47, 39, 31, 23, 15, 7,
       56, 48, 40, 32, 24, 16, 8, 0, 58, 50, 42, 34, 26, 18, 10, 2,
       60, 52, 44, 36, 28, 20, 12, 4, 62, 54, 46, 38, 30, 22, 14, 6]

_E = [31, 0, 1, 2, 3, 4, -1, -1, 3, 4, 5, 6, 7, 8, -1, -1,
      7, 8, 9, 10, 11, 12, -1, -1, 11, 12, 13, 14, 15, 16, -1, -1,
      15, 16, 17, 18, 19, 20, -1, -1, 19, 20, 21, 22, 23, 24, -1, -1,
      23, 24, 25, 26, 27, 28, -1, -1, 27, 28, 29, 30, 31, 30, -1, -1]

_SBOX = [
    [14, 4, 3, 15, 2, 13, 5, 3, 13, 14, 6, 9, 11, 2, 0, 5, 4, 1, 10, 12, 15, 6, 9, 10, 1, 8, 12, 7, 8, 11, 7, 0,
     0, 15, 10, 5, 14, 4, 9, 10, 7, 8, 12, 3, 13, 1, 3, 6, 15, 12, 6, 11, 2, 9, 5, 0, 4, 2, 11, 14, 1, 7, 8, 13],
    [15, 0, 9, 5, 6, 10, 12, 9, 8, 7, 2, 12, 3, 13, 5, 2, 1, 14, 7, 8, 11, 4, 0, 3, 14, 11, 13, 6, 4, 1, 10, 15,
     3, 13, 12, 11, 15, 3, 6, 0, 4, 10, 1, 7, 8, 4, 11, 14, 13, 8, 0, 6, 2, 15, 9, 5, 7, 1, 10, 12, 14, 2, 5, 9],
    [10, 13, 1, 11, 6, 8, 11, 5, 9, 4, 12, 2, 15, 3, 2, 14, 0, 6, 13, 1, 3, 15, 4, 10, 14, 9, 7, 12, 5, 0, 8, 7,
     13, 1, 2, 4, 3, 6, 12, 11, 0, 13, 5, 14, 6, 8, 15, 2, 7, 10, 8, 15, 4, 9, 11, 5, 9, 0, 14, 3, 10, 7, 1, 12],
    [7, 10, 1, 15, 0, 12, 11, 5, 14, 9, 8, 3, 9, 7, 4, 8, 13, 6, 2, 1, 6, 11, 12, 2, 3, 0, 5, 14, 10, 13, 15, 4,
     13, 3, 4, 9, 6, 10, 1, 12, 11, 0, 2, 5, 0, 13, 14, 2, 8, 15, 7, 4, 15, 1, 10, 7, 5, 6, 12, 11, 3, 8, 9, 14],
    [2, 4, 8, 15, 7, 10, 13, 6, 4, 1, 3, 12, 11, 7, 14, 0, 12, 2, 5, 9, 10, 13, 0, 3, 1, 11, 15, 5, 6, 8, 9, 14,
     14, 11, 5, 6, 4, 1, 3, 10, 2, 12, 15, 0, 13, 2, 8, 5, 11, 8, 0, 15, 7, 14, 9, 4, 12, 7, 10, 9, 1, 13, 6, 3],
    [12, 9, 0, 7, 9, 2, 14, 1, 10, 15, 3, 4, 6, 12, 5, 11, 1, 14, 13, 0, 2, 8, 7, 13, 15, 5, 4, 10, 8, 3, 11, 6,
     10, 4, 6, 11, 7, 9, 0, 6, 4, 2, 13, 1, 9, 15, 3, 8, 15, 3, 1, 14, 12, 5, 11, 0, 2, 12, 14, 7, 5, 10, 8, 13],
    [4, 1, 3, 10, 15, 12, 5, 0, 2, 11, 9, 6, 8, 7, 6, 9, 11, 4, 12, 15, 0, 3, 10, 5, 14, 13, 7, 8, 13, 14, 1, 2,
     13, 6, 14, 9, 4, 1, 2, 14, 11, 13, 5, 0, 1, 10, 8, 3, 0, 11, 3, 5, 9, 4, 15, 2, 7, 8, 12, 15, 10, 7, 6, 12],
    [13, 7, 10, 0, 6, 9, 5, 15, 8, 4, 3, 10, 11, 14, 12, 5, 2, 11, 9, 6, 15, 12, 0, 3, 4, 1, 14, 13, 1, 2, 7, 8,
     1, 2, 12, 15, 10, 4, 0, 3, 13, 14, 6, 9, 7, 8, 9, 6, 15, 1, 5, 12, 3, 10, 14, 5, 8, 7, 11, 0, 4, 13, 2, 11],
]

_P = [15, 6, 19, 20, 28, 11, 27, 16, 0, 14, 22, 25, 4, 17, 30, 9,
      1, 7, 23, 13, 31, 26, 2, 8, 18, 12, 29, 5, 21, 10, 3, 24]

_FP = [39, 7, 47, 15, 55, 23, 63, 31, 38, 6, 46, 14, 54, 22, 62, 30,
       37, 5, 45, 13, 53, 21, 61, 29, 36, 4, 44, 12, 52, 20, 60, 28,
       35, 3, 43, 11, 51, 19, 59, 27, 34, 2, 42, 10, 50, 18, 58, 26,
       33, 1, 41, 9, 49, 17, 57, 25, 32, 0, 40, 8, 48, 16, 56, 24]

_PC1 = [56, 48, 40, 32, 24, 16, 8, 0, 57, 49, 41, 33, 25, 17, 9, 1,
        58, 50, 42, 34, 26, 18, 10, 2, 59, 51, 43, 35, 62, 54, 46, 38,
        30, 22, 14, 6, 61, 53, 45, 37, 29, 21, 13, 5, 60, 52, 44, 36,
        28, 20, 12, 4, 27, 19, 11, 3]

_PC2 = [13, 16, 10, 23, 0, 4, -1, -1, 2, 27, 14, 5, 20, 9, -1, -1,
        22, 18, 11, 3, 25, 7, -1, -1, 15, 6, 26, 19, 12, 1, -1, -1,
        40, 51, 30, 36, 46, 54, -1, -1, 29, 39, 50, 44, 32, 47, -1, -1,
        43, 48, 38, 55, 33, 52, -1, -1, 45, 41, 49, 35, 28, 31, -1, -1]

_SHIFTS = [1, 1, 2, 2, 2, 2, 2, 2, 1, 2, 2, 2, 2, 2, 2, 1]
_LMASK = [0, 1048577, 3145731]

MASK64 = (1 << 64) - 1
MASK32 = (1 << 32) - 1


def _to_signed64(v):
    v &= MASK64
    if v >= (1 << 63):
        v -= (1 << 64)
    return v


def _bit_transform(table, n, val):
    out = 0
    for i in range(n):
        idx = table[i]
        if idx < 0:
            continue
        if val & _BITS[idx]:
            out |= _BITS[i]
    return _to_signed64(out)


def _key_schedule(key_long, subkeys, mode):
    j1 = _bit_transform(_PC1, 56, key_long)
    for i in range(16):
        shift = _SHIFTS[i]
        mask_val = _LMASK[shift]
        wrapped = (mask_val & j1) << (28 - shift)
        j1 = _to_signed64(((j1 & (mask_val ^ _to_signed64(-1))) >> shift) | wrapped)
        subkeys[i] = _bit_transform(_PC2, 64, j1)
    if mode == 1:
        for i in range(8):
            j = 15 - i
            subkeys[i], subkeys[j] = subkeys[j], subkeys[i]


def _process_block(subkeys, block):
    m = _bit_transform(_IP, 64, block)
    p = [m & MASK32, (m >> 32) & MASK32]
    for i in range(16):
        R = p[1]
        R = _bit_transform(_E, 64, R)
        R = _to_signed64(R ^ subkeys[i])
        q = [(R >> (j * 8)) & 0xFF for j in range(8)]
        s_out = 0
        for j in range(7, -1, -1):
            s_out = (s_out << 4) | _SBOX[j][q[j]]
        R = _bit_transform(_P, 32, _to_signed64(s_out))
        new_r = (p[0] ^ R) & MASK32
        p[0] = p[1]
        p[1] = new_r
    p[0], p[1] = p[1], p[0]
    combined = ((p[1] << 32) & (MASK64 ^ MASK32)) | (p[0] & MASK32)
    return _bit_transform(_FP, 64, _to_signed64(combined))


def _bytes_to_long(data):
    val = 0
    for i in range(min(len(data), 8)):
        val |= (data[i] & 0xFF) << (i * 8)
    return _to_signed64(val)


def _long_to_bytes(val):
    return bytes(((val >> (i * 8)) & 0xFF) for i in range(8))


def encrypt(plaintext: bytes, key: bytes) -> bytes:
    key_long = _bytes_to_long(key)
    n_blocks = len(plaintext) // 8
    subkeys = [0] * 16
    _key_schedule(key_long, subkeys, 0)
    blocks = []
    for i in range(n_blocks):
        blocks.append(_process_block(subkeys, _bytes_to_long(plaintext[i * 8:(i + 1) * 8])))
    rem = len(plaintext) % 8
    if rem:
        blocks.append(_process_block(subkeys, _bytes_to_long(plaintext[n_blocks * 8:])))
    out = bytearray()
    for b in blocks:
        out.extend(_long_to_bytes(b))
    return bytes(out)


KEY_PRIMARY = b"ylzsxkwm"
KEY_SECONDARY = b"kwks&@69"


if __name__ == "__main__":
    import base64
    msg = b"user=0&corp=kuwo&type=convert_url2&sig=0&format=mp3&rid=228908"
    enc = encrypt(msg, KEY_PRIMARY)
    print("blocks", len(enc) // 8, "b64len", len(base64.b64encode(enc)))
    print(base64.b64encode(enc).decode())
