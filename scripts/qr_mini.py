#!/usr/bin/env python3
"""Generador QR mínimo (modo bytes, ECC L, versiones 1-5) sin dependencias.

Solo necesitamos codificar URLs cortas del sitio (≤ 80 bytes), así que basta
con una implementación compacta y autocontenida: evita instalar `qrcode` en
los runners de GitHub Actions.
"""
from __future__ import annotations

from PIL import Image, ImageDraw

# (total de codewords, codewords de corrección) por versión, nivel L.
_VERSIONES = {
    1: (26, 7),
    2: (44, 10),
    3: (70, 15),
    4: (100, 20),
    5: (134, 26),
}
_FMT_L = (0x77C4, 0x72F3, 0x7DAA, 0x789D,
          0x662F, 0x6318, 0x6C41, 0x6976)  # máscaras 0-7, nivel L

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


def _mul(a: int, b: int) -> int:
    if not a or not b:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _divisor(grado: int) -> list[int]:
    """Polinomio generador Reed-Solomon de `grado` coeficientes."""
    resultado = [0] * (grado - 1) + [1]
    raiz = 1
    for _ in range(grado):
        for j in range(grado):
            resultado[j] = _mul(resultado[j], raiz)
            if j + 1 < grado:
                resultado[j] ^= resultado[j + 1]
        raiz = _mul(raiz, 2)
    return resultado


def _resto(datos: list[int], divisor: list[int]) -> list[int]:
    resultado = [0] * len(divisor)
    for byte in datos:
        factor = byte ^ resultado[0]
        resultado.pop(0)
        resultado.append(0)
        for i, coef in enumerate(divisor):
            resultado[i] ^= _mul(coef, factor)
    return resultado


def _bit(bits: int, i: int) -> bool:
    return ((bits >> i) & 1) == 1


def generar_matriz(texto: str) -> list[list[bool]]:
    """Matriz booleana del QR; True = módulo oscuro."""
    datos = texto.encode("utf-8")
    version = None
    for v, (total, ecc) in _VERSIONES.items():
        capacidad = (total - ecc) * 8
        # 4 bits de modo + 8 de longitud + datos + 4 de terminador
        if 16 + len(datos) * 8 + 4 <= capacidad:
            version = v
            break
    if version is None:
        raise ValueError("URL demasiado larga para el QR (máx. versión 5)")

    total, ecc_len = _VERSIONES[version]
    capacidad_bytes = total - ecc_len

    bits: list[int] = []

    def anadir(valor: int, longitud: int) -> None:
        for i in range(longitud - 1, -1, -1):
            bits.append((valor >> i) & 1)

    anadir(0b0100, 4)              # modo bytes
    anadir(len(datos), 8)          # conteo (versión 1-9)
    for byte in datos:
        anadir(byte, 8)
    for _ in range(min(4, capacidad_bytes * 8 - len(bits))):
        bits.append(0)
    while len(bits) % 8:
        bits.append(0)
    codewords = [int("".join(map(str, bits[i:i + 8])), 2)
                 for i in range(0, len(bits), 8)]
    relleno = (0xEC, 0x11)
    while len(codewords) < capacidad_bytes:
        codewords.append(relleno[(len(codewords) - len(bits) // 8) % 2])
    ecc = _resto(codewords, _divisor(ecc_len))
    todos = codewords + ecc

    tam = 17 + version * 4
    modulo = [[False] * tam for _ in range(tam)]
    funcion = [[False] * tam for _ in range(tam)]

    def marcar(x: int, y: int, oscuro: bool) -> None:
        if 0 <= x < tam and 0 <= y < tam:
            modulo[y][x] = oscuro
            funcion[y][x] = True

    def finder(x: int, y: int) -> None:
        for dy in range(-1, 8):
            for dx in range(-1, 8):
                dist = max(abs(dx - 3), abs(dy - 3))
                marcar(x + dx, y + dy, dist <= 1 or dist == 3)

    # Patrones de sincronización (antes de los buscadores: el buscador y su
    # separador ganan sobre la sincronización en las esquinas).
    for i in range(tam):
        marcar(6, i, i % 2 == 0)
        marcar(i, 6, i % 2 == 0)

    finder(0, 0)
    finder(tam - 7, 0)
    finder(0, tam - 7)

    # Patrón de alineación (una sola posición en versiones 2-5).
    if version >= 2:
        c = 18 + (version - 2) * 4  # 18, 22, 26, 30
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                dist = max(abs(dx), abs(dy))
                marcar(c + dx, c + dy, dist != 1)

    # Información de formato (nivel L, máscara 0) — dos copias.
    datos_fmt = (1 << 3) | 0
    rem = datos_fmt
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    fmt = ((datos_fmt << 10) | rem) ^ 0x5412
    for i in range(6):
        marcar(8, i, _bit(fmt, i))
    marcar(8, 7, _bit(fmt, 6))
    marcar(8, 8, _bit(fmt, 7))
    marcar(7, 8, _bit(fmt, 8))
    for i in range(9, 15):
        marcar(14 - i, 8, _bit(fmt, i))
    for i in range(8):
        marcar(tam - 1 - i, 8, _bit(fmt, i))
    for i in range(8, 15):
        marcar(8, tam - 15 + i, _bit(fmt, i))
    marcar(8, tam - 8, True)  # módulo oscuro fijo

    # Colocación zigzag de los codewords. Ojo: al saltar la columna 6 hay que
    # restar desde la columna ya ajustada (5 -> 3), por eso es un mientras y
    # no un `for` sobre range (ahí la reasignación no afecta al iterador y la
    # columna 4 se repetiría).
    idx = 0
    total_bits = len(todos) * 8
    right = tam - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = ((right + 1) & 2) == 0
        for vert in range(tam):
            for j in range(2):
                x = right - j
                y = tam - 1 - vert if upward else vert
                if funcion[y][x]:
                    continue
                if idx < total_bits:
                    modulo[y][x] = _bit(todos[idx // 8], 7 - (idx % 8))
                    idx += 1
        right -= 2

    # Máscara 0: (x + y) par se invierte.
    for y in range(tam):
        for x in range(tam):
            if not funcion[y][x] and (x + y) % 2 == 0:
                modulo[y][x] = not modulo[y][x]
    return modulo


def imagen_qr(texto: str, tam_px: int = 180, borde: int = 4) -> Image.Image:
    """QR en imagen RGBA, con zona tranquila y fondo blanco."""
    matriz = generar_matriz(texto)
    n = len(matriz)
    lado = n + borde * 2
    escala = max(1, tam_px // lado)
    pix = lado * escala
    img = Image.new("RGB", (pix, pix), "white")
    d = ImageDraw.Draw(img)
    for y, fila in enumerate(matriz):
        for x, oscuro in enumerate(fila):
            if oscuro:
                x0, y0 = (x + borde) * escala, (y + borde) * escala
                d.rectangle([x0, y0, x0 + escala - 1, y0 + escala - 1],
                            fill="black")
    return img.resize((tam_px, tam_px), Image.Resampling.NEAREST)
