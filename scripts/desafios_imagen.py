#!/usr/bin/env python3
"""Tarjeta del desafío litúrgico del día (1080 × 1350).

Inspirada en la tarjeta que usamos en Adviento: fondo pastel según el color
de la ornamenta del día, tarjeta redondeada, título serio, pastilla «Hoy · tu
desafío», el mensaje completo, la propuesta original del calendario y el pie
«Hecho con fe por ♥ JJ Genial Labs · © 2026».

El color se toma del leccionario de CatéGPT / Liturcal; si no responden se
deduce de la temporada (morado en Adviento y Cuaresma, rosa en Gaudete y
Laetare, blanco/dorado en Navidad y Pascua, verde en Tiempo Ordinario).

Uso:
    python scripts/desafios_imagen.py --fecha 2026-12-15 --tipo adviento
"""
from __future__ import annotations

import argparse
import io
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import cairosvg
import requests
from PIL import Image, ImageDraw, ImageFont

from qr_mini import imagen_qr

BASE = Path(__file__).resolve().parent.parent
ASSETS = BASE / "assets"
EMOJIS = ASSETS / "emojis"
DOCS = BASE / "docs"

ANCHO, ALTO = 1080, 1350      # WhatsApp / Telegram / Instagram (4:5)
ANCHO_PIN, ALTO_PIN = 1000, 1500  # Pinterest (2:3, formato nativo del feed)
MARGEN = 50

FUENTE = ASSETS / "fuente.ttf"
FUENTE_BOLD = ASSETS / "fuente-bold.ttf"
FUENTE_SEMIBOLD = ASSETS / "fuente-semibold.ttf"
FUENTE_ITALIC = ASSETS / "fuente-semibold-italic.ttf"
FUENTE_TITULO = ASSETS / "fuente-titulo.ttf"

EMOJI_FONT = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"
SITE = "https://genialedu.github.io/saludos-diarios"

# Cada desafío lleva a su propia checklist para registrar el avance.
PAGINAS = {
    "adviento": ("adviento.html", "Registra tu avance en Adviento"),
    "cuaresma": ("cuaresma.html", "Registra tu avance en Cuaresma"),
    "semanasanta": ("semanasanta.html", "Registra tu avance en Semana Santa"),
    "ordinario": ("tiempo-ordinario.html", "Registra tu avance en Tiempo Ordinario"),
}

# Cada paleta conserva el fondo pastel y usa tinta oscura encima: contraste
# alto sin perder la sensación de calma, serenidad, perdón y amor.
PALETAS = {
    "morado": {
        "lienzo": (248, 245, 252), "tarjeta": (243, 232, 255),
        "borde": (216, 180, 254), "fecha": (107, 33, 168),
        "titulo": (46, 16, 101), "texto": (30, 10, 60),
        "pastilla": (254, 240, 138), "pastilla_texto": (66, 32, 6),
        "propuesta": (233, 213, 255), "propuesta_texto": (88, 28, 135),
        "linea": (192, 132, 252), "pie": (107, 33, 168),
    },
    "rosa": {
        "lienzo": (253, 242, 248), "tarjeta": (252, 231, 243),
        "borde": (244, 114, 182), "fecha": (190, 24, 93),
        "titulo": (80, 7, 36), "texto": (50, 5, 25),
        "pastilla": (254, 240, 138), "pastilla_texto": (80, 7, 36),
        "propuesta": (251, 207, 232), "propuesta_texto": (157, 23, 77),
        "linea": (244, 114, 182), "pie": (190, 24, 93),
    },
    "rojo": {
        "lienzo": (254, 242, 242), "tarjeta": (254, 226, 226),
        "borde": (252, 165, 165), "fecha": (185, 28, 28),
        "titulo": (69, 10, 10), "texto": (40, 5, 5),
        "pastilla": (254, 240, 138), "pastilla_texto": (69, 10, 10),
        "propuesta": (254, 202, 202), "propuesta_texto": (153, 27, 27),
        "linea": (248, 113, 113), "pie": (185, 28, 28),
    },
    "blanco": {
        "lienzo": (255, 251, 235), "tarjeta": (254, 243, 199),
        "borde": (252, 211, 77), "fecha": (180, 83, 9),
        "titulo": (69, 26, 3), "texto": (50, 20, 2),
        "pastilla": (254, 240, 138), "pastilla_texto": (69, 26, 3),
        "propuesta": (253, 230, 138), "propuesta_texto": (146, 64, 14),
        "linea": (245, 158, 11), "pie": (180, 83, 9),
    },
    "verde": {
        "lienzo": (240, 253, 244), "tarjeta": (220, 252, 231),
        "borde": (110, 231, 183), "fecha": (4, 120, 87),
        "titulo": (6, 78, 59), "texto": (2, 44, 34),
        "pastilla": (254, 240, 138), "pastilla_texto": (54, 83, 20),
        "propuesta": (187, 247, 208), "propuesta_texto": (6, 95, 70),
        "linea": (52, 211, 153), "pie": (4, 120, 87),
    },
}

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio",
         "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def fecha_larga(iso: str) -> str:
    d = datetime.strptime(iso, "%Y-%m-%d")
    return (f"{DIAS[d.weekday()].capitalize()}, {d.day} de "
            f"{MESES[d.month - 1]} de {d.year}")


# ------------------------------------------------------------- temporada
def _pascua(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    return date(year, mes, ((h + l - 7 * m + 114) % 31) + 1)


def temporada_de(f: date) -> str:
    if (f.month == 11 and f.day >= 30) or (f.month == 12 and f.day <= 24):
        return "adviento"
    if (f.month == 12 and f.day >= 25) or (f.month == 1 and f.day <= 12):
        return "navidad"
    ceniza, pascua = _pascua(f.year) - timedelta(days=46), _pascua(f.year)
    if ceniza <= f <= pascua - timedelta(days=8):
        return "cuaresma"
    if pascua - timedelta(days=7) <= f <= pascua:
        return "semanasanta"
    if pascua < f <= pascua + timedelta(days=49):
        return "pascua"
    return "ordinario"


def _color_de_api(fecha: str) -> str:
    """Color litúrgico real (CatéGPT primero, Liturcal como respaldo)."""
    try:
        r = requests.get(
            f"https://categpt.chat/api/v1/feast?locale=es&date={fecha}",
            timeout=10)
        if r.ok:
            datos = r.json()
            for clave in ("nom", "vom"):
                color = (datos.get(clave) or {}).get("color")
                if color:
                    return str(color)
    except Exception as e:
        log(f"[desafios-imagen] categpt: {e}")
    try:
        r = requests.get(
            f"https://liturcal.org/api/v1/es/days/{fecha}.json", timeout=8)
        if r.ok:
            nombres = (r.json() or {}).get("colorNames") or []
            if nombres:
                return str(nombres[0])
    except Exception as e:
        log(f"[desafios-imagen] liturcal: {e}")
    return ""


def paleta_para(fecha: str, tipo: str = "") -> dict:
    color = _color_de_api(fecha).lower()
    reglas = (
        ("violet", "morado"), ("purple", "morado"),
        ("morado", "morado"), ("violeta", "morado"),
        ("rose", "rosa"), ("rosa", "rosa"), ("pink", "rosa"),
        ("rojo", "rojo"), ("red", "rojo"),
        ("blanc", "blanco"), ("white", "blanco"),
        ("dorad", "blanco"), ("gold", "blanco"), ("amarill", "blanco"),
        ("verd", "verde"), ("green", "verde"),
    )
    for palabra, clave in reglas:
        if palabra in color:
            return PALETAS[clave]

    # Sin API: color por temporada, con las excepciones del calendario.
    f = date.fromisoformat(fecha)
    t = temporada_de(f)
    if t == "adviento" and (f.month, f.day) == (12, 13):
        return PALETAS["rosa"]           # Gaudete
    if t == "cuaresma" and f == _pascua(f.year) - timedelta(days=21):
        return PALETAS["rosa"]           # Laetare
    if t == "semanasanta":
        offsets = {0: "rojo", -1: "blanco", -2: "rojo", -3: "blanco", -7: "rojo"}
        return PALETAS[offsets.get((f - _pascua(f.year)).days, "morado")]
    return PALETAS[{"adviento": "morado", "cuaresma": "morado",
                    "navidad": "blanco", "pascua": "blanco",
                    "ordinario": "verde"}.get(t, "verde")]


# ------------------------------------------------------------------- emoji
def _codigo_emoji(icono: str) -> str:
    return "-".join(f"{ord(c):x}" for c in icono
                    if ord(c) not in (0xfe0f, 0x200d))


def _emoji(icono: str, tam: int = 120) -> Image.Image | None:
    """Imagen del emoji: assets/emojis -> fuente local -> Twemoji -> None."""
    if not icono:
        return None
    codigo = _codigo_emoji(icono)
    ruta = EMOJIS / f"{codigo}.png"
    if ruta.exists():
        try:
            return Image.open(ruta).convert("RGBA").resize((tam, tam), Image.Resampling.LANCZOS)
        except Exception:
            pass
    # Noto Color Emoji solo renderiza a 109 px en Pillow.
    try:
        import os
        if os.path.exists(EMOJI_FONT):
            f = ImageFont.truetype(EMOJI_FONT, 109)
            lienzo = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
            ImageDraw.Draw(lienzo).text((12, 8), icono, font=f, embedded_color=True)
            if lienzo.getbbox():
                return lienzo.crop(lienzo.getbbox()).resize((tam, tam), Image.Resampling.LANCZOS)
    except Exception:
        pass
    try:
        url = (f"https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/"
               f"assets/svg/{codigo}.svg")
        r = requests.get(url, timeout=15)
        r.raise_for_status()
        png = cairosvg.svg2png(bytestring=r.content, output_width=tam, output_height=tam)
        return Image.open(io.BytesIO(png)).convert("RGBA")
    except Exception as e:
        log(f"[desafios-imagen] emoji {icono}: {e}")
        return None


# ------------------------------------------------------------------ texto
def _lineas(draw: ImageDraw.ImageDraw, texto: str, font: ImageFont.FreeTypeFont,
            ancho_max: int) -> list[str]:
    lineas, actual = [], ""
    for palabra in (texto or "").split():
        prueba = (actual + " " + palabra).strip()
        if draw.textlength(prueba, font=font) <= ancho_max:
            actual = prueba
        else:
            if actual:
                lineas.append(actual)
            actual = palabra
    if actual:
        lineas.append(actual)
    return lineas or [""]


def _alto_linea(font: ImageFont.FreeTypeFont, factor: float) -> int:
    bbox = font.getbbox("Ay")
    return int((bbox[3] - bbox[1]) * factor)


def _escribir(draw: ImageDraw.ImageDraw, lineas: list[str], x: int, y: int,
              font: ImageFont.FreeTypeFont, alto: int, color) -> int:
    for linea in lineas:
        draw.text((x, y), linea, font=font, fill=color)
        y += alto
    return y


def _fuente_corazon(tam: int) -> ImageFont.FreeTypeFont | None:
    for ruta in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                 "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(ruta, tam)
        except Exception:
            continue
    return None


# ------------------------------------------------------------- composición
def generar_imagen(fecha: str, ch: dict, ruta: Path, tipo: str = "",
                   ancho: int = ANCHO, alto: int = ALTO) -> Path:
    """Dibuja la tarjeta y la guarda en PNG. Devuelve la ruta escrita.

    `ancho`/`alto` por defecto son 1080 × 1350 (4:5, WA/TE/IG). La variante
    Pinterest pasa 1000 × 1500 (2:3): el diseño se reajusta solo porque
    todos los cálculos usan estos parámetros y los bucles de fuente.
    """
    ruta.parent.mkdir(parents=True, exist_ok=True)
    p = paleta_para(fecha, tipo)
    im = Image.new("RGB", (ancho, alto), p["lienzo"])
    d = ImageDraw.Draw(im)

    d.rounded_rectangle(
        [MARGEN, MARGEN, ancho - MARGEN, alto - MARGEN],
        radius=36, fill=p["tarjeta"], outline=p["borde"], width=2)

    x = MARGEN + 60
    ancho_texto = ancho - 2 * x
    y = MARGEN + 70

    f_fecha = ImageFont.truetype(str(FUENTE_SEMIBOLD), 36)
    d.text((x, y), fecha_larga(fecha), font=f_fecha, fill=p["fecha"])

    icono = _emoji(str(ch.get("icon") or ""), 120)
    if icono:
        im.paste(icono, (ancho - MARGEN - 175, y - 24), icono)

    titulo = str(ch.get("title") or "Desafío del día").strip()
    y += 78
    f_titulo = ImageFont.truetype(str(FUENTE_TITULO), 68)
    while d.textlength(titulo, font=f_titulo) > ancho_texto - 140 and f_titulo.size > 46:
        f_titulo = ImageFont.truetype(str(FUENTE_TITULO), f_titulo.size - 4)
    d.text((x, y), titulo, font=f_titulo, fill=p["titulo"])
    y += int(f_titulo.size * 1.35) + 10

    pastilla = "Hoy · tu desafío"
    f_pastilla = ImageFont.truetype(str(FUENTE_BOLD), 28)
    ancho_pastilla = int(d.textlength(pastilla, font=f_pastilla)) + 48
    alto_pastilla = 54
    d.rounded_rectangle([x, y, x + ancho_pastilla, y + alto_pastilla],
                        radius=27, fill=p["pastilla"])
    d.text((x + 24, y + 11), pastilla, font=f_pastilla, fill=p["pastilla_texto"])

    mensaje = str(ch.get("explanation") or ch.get("original") or "").strip()
    referencia = str(ch.get("referencia") or "").strip()

    pie_y = alto - MARGEN - 118
    f_ref = ImageFont.truetype(str(FUENTE), 28)
    ref_lineas = (_lineas(d, f"Evangelio del día: {referencia}",
                          f_ref, ancho_texto) if referencia else [])
    alto_ref = _alto_linea(f_ref, 1.3)

    pagina, cta_titulo = PAGINAS.get(tipo, ("", "Registra tu avance"))
    url = f"{SITE}/{pagina}" if pagina else SITE
    cta_alto = 196

    # El mensaje se agranda todo lo que quepa dejando sitio a la invitación
    # de registro (QR + enlace) y al pie de la tarjeta.
    for tam_cuerpo in (54, 50, 46, 42, 38, 34, 30):
        f_cuerpo = ImageFont.truetype(str(FUENTE), tam_cuerpo)
        lineas_cuerpo = _lineas(d, mensaje, f_cuerpo, ancho_texto)
        alto_cuerpo = _alto_linea(f_cuerpo, 1.5)
        y_cuerpo = y + alto_pastilla + 76
        y_fin = y_cuerpo + len(lineas_cuerpo) * alto_cuerpo
        if ref_lineas:
            y_fin += 30 + len(ref_lineas) * alto_ref
        cta_top = y_fin + 34
        if cta_top + cta_alto <= pie_y - 28:
            break

    y = _escribir(d, lineas_cuerpo, x, y_cuerpo, f_cuerpo, alto_cuerpo, p["texto"])

    if ref_lineas:
        y = _escribir(d, ref_lineas, x, y + 30, f_ref, alto_ref,
                      p["propuesta_texto"])

    # Invitación a registrar el avance en la checklist de la temporada.
    d.rounded_rectangle(
        [x, cta_top, ancho - x, cta_top + cta_alto],
        radius=20, fill=p["propuesta"], outline=p["borde"], width=2)

    qr = imagen_qr(url, 156)
    d.rounded_rectangle([x + 20, cta_top + 20, x + 184, cta_top + 184],
                        radius=12, fill="white")
    im.paste(qr, (x + 24, cta_top + 24))

    tx = x + 208
    ancho_txt = ancho - x - tx - 24
    f_cta = ImageFont.truetype(str(FUENTE_BOLD), 32)
    while d.textlength(cta_titulo, font=f_cta) > ancho_txt and f_cta.size > 24:
        f_cta = ImageFont.truetype(str(FUENTE_BOLD), f_cta.size - 2)
    d.text((tx, cta_top + 34), cta_titulo, font=f_cta, fill=p["propuesta_texto"])

    f_ayuda = ImageFont.truetype(str(FUENTE), 24)
    d.text((tx, cta_top + 84), "Escanea o visita:", font=f_ayuda,
           fill=p["propuesta_texto"])
    f_url = ImageFont.truetype(str(FUENTE), 20)
    lineas_url = _lineas(d, url, f_url, ancho_txt)
    _escribir(d, lineas_url, tx, cta_top + 122, f_url,
              _alto_linea(f_url, 1.25), p["propuesta_texto"])

    d.line([(x, pie_y), (ancho - x, pie_y)], fill=p["linea"], width=2)

    pie_izq = "Hecho con fe por "
    pie_der = " JJ Genial Labs · © 2026"
    f_pie = ImageFont.truetype(str(FUENTE_ITALIC), 24)
    f_cor = _fuente_corazon(22)
    ancho_pie = (d.textlength(pie_izq, font=f_pie)
                 + (d.textlength("♥", font=f_cor) if f_cor else 0)
                 + d.textlength(pie_der, font=f_pie))
    xp = (ancho - ancho_pie) / 2
    d.text((xp, pie_y + 26), pie_izq, font=f_pie, fill=p["pie"])
    xp += d.textlength(pie_izq, font=f_pie)
    if f_cor:
        d.text((xp, pie_y + 27), "♥", font=f_cor, fill=p["pie"])
        xp += d.textlength("♥", font=f_cor)
    d.text((xp, pie_y + 26), pie_der, font=f_pie, fill=p["pie"])

    im.save(ruta, optimize=True)
    return ruta


def limpiar_imagenes(dias: int = 30) -> None:
    hoy = datetime.now().date()
    carpeta = DOCS / "desafios"
    if not carpeta.exists():
        return
    for sub in carpeta.iterdir():
        if not sub.is_dir():
            continue
        try:
            antiguedad = (hoy - datetime.strptime(sub.name, "%Y-%m-%d").date()).days
        except ValueError:
            continue
        if antiguedad > dias:
            for archivo in sub.glob("*.png"):
                archivo.unlink(missing_ok=True)
            try:
                sub.rmdir()
            except OSError:
                pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fecha", default=datetime.now().date().isoformat())
    parser.add_argument("--tipo", default="")
    parser.add_argument("--titulo", default="Visítalo")
    parser.add_argument("--icono", default="⛪")
    parser.add_argument("--original", default="")
    parser.add_argument("--explicacion", default="")
    parser.add_argument("--referencia", default="")
    parser.add_argument("--salida", default="")
    parser.add_argument("--pinterest", action="store_true",
                        help="variante 1000 × 1500 (2:3) para Pinterest")
    args = parser.parse_args()

    ch = {
        "title": args.titulo,
        "icon": args.icono,
        "original": args.original or args.titulo,
        "explanation": args.explicacion or (
            "Dedica hoy un momento de silencio ante Dios y comparte "
            "una palabra de esperanza con quien lo necesite."),
        "referencia": args.referencia,
    }
    ruta = Path(args.salida) if args.salida else (
        DOCS / "desafios" / args.fecha / f"{args.tipo or 'desafio'}.png")
    if args.pinterest and not args.salida:
        ruta = ruta.with_name(f"{ruta.stem}-pinterest.png")
    generar_imagen(args.fecha, ch, ruta, args.tipo,
                   ancho=ANCHO_PIN if args.pinterest else ANCHO,
                   alto=ALTO_PIN if args.pinterest else ALTO)
    print(ruta)
    return 0


if __name__ == "__main__":
    sys.exit(main())
