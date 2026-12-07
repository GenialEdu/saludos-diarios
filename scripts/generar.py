#!/usr/bin/env python3
"""Saludo diario: evangelio -> texto -> ilustración SVG -> imagen PNG.

Uso:
    python scripts/generar.py [--fecha YYYY-MM-DD] [--regenerar]

Depende de GEMINI_API_KEY para el texto y la ilustración. Si no hay clave o
falla, usa respaldos deterministas para que el flujo nunca se rompa.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import random
import re
import shutil
import sys
import textwrap
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import cairosvg
import requests
from PIL import Image, ImageDraw, ImageFont

TZ = ZoneInfo("America/Mexico_City")
BASE = Path(__file__).resolve().parent.parent
DOCS = BASE / "docs"
HIST = DOCS / "historial"
ASSETS = BASE / "assets"
HISTORIA_DIAS_PNG = 30   # PNG en resolución completa
HISTORIA_DIAS_JPG = 90   # JPG comprimido

FUENTE = ASSETS / "fuente.ttf"
FUENTE_BOLD = ASSETS / "fuente-bold.ttf"

EVANGELIO_PRIMARY = "https://evangelium.manuelsanchez.dev/api/es/days/{fecha}"
EVANGELIO_FALLBACK = "https://categpt.chat/api/v1/feast?locale=es&date={fecha}"
LITURCAL = "https://liturcal.org/api/v1/es/days/{fecha}.json"

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODELS = ["gemini-2.5-flash", "gemini-flash-latest", "gemini-2.0-flash"]
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"

ANCHO = 1080
ALTO = 1350
BANDA_Y = 940  # inicio de la franja blanca inferior

COLOR_TEMPORADA = {
    "adviento": "#6d4c9b",
    "cuaresma": "#6d4c9b",
    "navidad": "#b8860b",
    "pascua": "#2e7d32",
    "tiempo ordinary": "#2e7d32",
    "tiempo ordinario": "#2e7d32",
    "cuaresma": "#6d4c9b",
}


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- evangelio
def _get_json(url: str, timeout: int = 30) -> dict:
    r = requests.get(url, timeout=timeout, headers={"User-Agent": "saludos-diarios/1.0"})
    r.raise_for_status()
    return r.json()


def _buscar_gospel(obj, texto=""):
    """Busca recursivamente la entrada del Evangelio en una estructura JSON."""
    if isinstance(obj, dict):
        if obj.get("key") == "gospel" and obj.get("text"):
            return obj
        for v in obj.values():
            res = _buscar_gospel(v)
            if res:
                return res
    elif isinstance(obj, list):
        for v in obj:
            res = _buscar_gospel(v)
            if res:
                return res
    return None


def _limpiar_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return html.unescape(re.sub(r"\s+", " ", s)).strip()


def obtener_evangelio(fecha: str) -> dict:
    """Devuelve {texto, referencia, temporada, color, celebracion}."""
    data = {"texto": "", "referencia": "", "temporada": "", "color": "", "celebracion": ""}

    # Fuente principal: texto completo del Evangelio.
    try:
        d = _get_json(EVANGELIO_PRIMARY.format(fecha=fecha))
        g = d.get("gospel") or {}
        if g.get("text"):
            data["texto"] = g["text"].strip()
            data["referencia"] = (g.get("reference_displayed") or "").strip()
    except Exception as e:
        log(f"[evangelio] principal falló: {e}")

    # Respaldo: CatéGPT (busca la entrada del evangelio en cualquier estructura).
    if not data["texto"]:
        try:
            d = _get_json(EVANGELIO_FALLBACK.format(fecha=fecha))
            g = _buscar_gospel(d)
            if g:
                data["texto"] = _limpiar_html(g.get("text", ""))
                data["referencia"] = _limpiar_html(g.get("ref", ""))
        except Exception as e:
            log(f"[evangelio] respaldo falló: {e}")

    # Metadatos litúrgicos (temporada y color) para la paleta del SVG.
    try:
        d = _get_json(LITURCAL.format(fecha=fecha))
        data["temporada"] = d.get("seasonLabel") or ""
        data["celebracion"] = d.get("name") or ""
        nombres = d.get("colorNames") or []
        if nombres:
            data["color"] = nombres[0]
    except Exception as e:
        log(f"[liturcal] falló: {e}")

    if not data["texto"]:
        raise RuntimeError("No se pudo obtener el Evangelio del día")
    return data


# ------------------------------------------------------------------- texto
def _gemini_json(prompt: str) -> dict | None:
    if not GEMINI_API_KEY:
        return None
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.9, "responseMimeType": "application/json"},
    }
    for model in GEMINI_MODELS:
        try:
            r = requests.post(
                GEMINI_URL.format(model=model, key=GEMINI_API_KEY),
                json=body,
                timeout=60,
            )
            if r.status_code != 200:
                log(f"[gemini] {model} -> {r.status_code}")
                continue
            cand = r.json().get("candidates") or []
            if not cand:
                continue
            txt = "".join(p.get("text", "") for p in cand[0].get("content", {}).get("parts", []))
            txt = re.sub(r"^```(?:json)?|```$", "", txt.strip(), flags=re.MULTILINE).strip()
            return json.loads(txt)
        except Exception as e:
            log(f"[gemini] {model} error: {e}")
    return None


def _frase_valida(frase: str) -> bool:
    palabras = [p for p in re.split(r"\s+", frase.strip()) if p]
    return 8 <= len(palabras) <= 10


def _fallback_texto(evangelio: dict, fecha: str) -> dict:
    """Respuesta determinista cuando no hay Gemini. Nunca falla."""
    frases = [
        "Que la luz de la fe ilumine hoy tu camino y tu hogar",
        "Dios abre puertas nuevas y llena de esperanza tu jornada",
        "El amor de Cristo renueva hoy tu corazón y tu casa",
        "Que la paz del Señor acompañe cada paso de tu día",
        "La gracia de hoy te sostiene y te llena de gozo",
        "Confía: la semilla buena da fruto en su propio tiempo",
        "Que la palabra viva de hoy fortalezca tu fe y tu hogar",
        "Dios camina contigo hoy y renueva todas las cosas",
        "La misericordia de hoy se derrama sobre ti y tu familia",
        "Que el Espíritu guíe hoy tus decisiones con sabiduría",
    ]
    idx = int(fecha.replace("-", "")) % len(frases)
    return {
        "saludo": "Buenos y bendecidos días",
        "frase": frases[idx],
        "referencia": evangelio.get("referencia", ""),
        "motivo": "esperanza",
    }


def generar_texto(evangelio: dict, fecha: str) -> dict:
    prompt = (
        "Eres un pastor carismático y cercano. A partir del Evangelio del día, escribe un "
        "saludo matutino breve y alegre para amigos y familiares por WhatsApp.\n\n"
        "Devuelve SOLO un objeto JSON con estas claves exactas:\n"
        '- "saludo": "Buenos y bendecidos días"\n'
        '- "frase": una frase inspiradora de EXACTAMENTE 8 a 10 palabras, sin comillas, '
        'sin emojis y sin caracteres especiales, en español, positiva y familiar.\n'
        '- "referencia": la referencia bíblica abreviada del evangelio (ej. "Mc 1,1-8").\n'
        '- "motivo": una o dos palabras que describan el tema (ej. "luz", "camino", "siembra").\n\n'
        f"Fecha: {fecha}\n"
        f"Temporada litúrgica: {evangelio.get('temporada', 'desconocida')}\n"
        f"Evangelio: {evangelio['texto'][:2000]}\n"
    )
    for intento in range(3):
        datos = _gemini_json(prompt)
        if not datos:
            break
        frase = str(datos.get("frase", "")).strip().strip('"“”')
        if _frase_valida(frase):
            return {
                "saludo": str(datos.get("saludo") or "Buenos y bendecidos días").strip(),
                "frase": frase,
                "referencia": str(datos.get("referencia") or evangelio.get("referencia", "")).strip(),
                "motivo": str(datos.get("motivo") or "esperanza").strip(),
            }
        log(f"[texto] frase inválida ({intento + 1}/3): {frase!r}")
    log("[texto] usando respaldo determinista")
    return _fallback_texto(evangelio, fecha)


# -------------------------------------------------------------------- SVG
def _color_temporada(temporada: str, color: str) -> str:
    t = (temporada or "").lower()
    for clave, hexv in COLOR_TEMPORADA.items():
        if clave in t:
            return hexv
    c = (color or "").lower()
    if "morado" in c or "violeta" in c:
        return "#6d4c9b"
    if "verde" in c:
        return "#2e7d32"
    if "blanco" in c or "dorado" in c:
        return "#b8860b"
    if "rojo" in c:
        return "#c62828"
    return "#2e7d32"


def _svg_gemini(motivo: str, temporada: str, color_hex: str) -> str | None:
    prompt = (
        "Genera un SVG de 1080x1350 px con fondo blanco puro, estilo ilustración plana "
        "minimalista a color, que represente el siguiente tema: "
        f"{motivo}. Temporada litúrgica: {temporada or 'tiempo ordinario'}. "
        f"Usa una paleta inspirada en el color {color_hex} combinado con tonos suaves. "
        "IMPORTANTE: NO incluyas texto, letras, palabras ni números en la imagen. "
        "Solo arte gráfico limpio y elegante, centrado, con mucho espacio en blanco. "
        "Devuelve únicamente el código SVG entre <svg>...</svg>, sin explicaciones."
    )
    datos = None
    if GEMINI_API_KEY:
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.8},
        }
        for model in GEMINI_MODELS:
            try:
                r = requests.post(
                    GEMINI_URL.format(model=model, key=GEMINI_API_KEY), json=body, timeout=90
                )
                if r.status_code != 200:
                    continue
                cand = r.json().get("candidates") or []
                if not cand:
                    continue
                txt = "".join(p.get("text", "") for p in cand[0].get("content", {}).get("parts", []))
                datos = txt
                break
            except Exception as e:
                log(f"[svg] {model} error: {e}")
    if not datos:
        return None
    m = re.search(r"<svg[\s\S]*?</svg>", datos, re.IGNORECASE)
    if not m:
        return None
    svg = m.group(0)
    # Limpieza de seguridad: sin scripts, objetos externos ni referencias externas.
    svg = re.sub(r"<script[\s\S]*?</script>", "", svg, flags=re.IGNORECASE)
    svg = re.sub(r"<foreignObject[\s\S]*?</foreignObject>", "", svg, flags=re.IGNORECASE)
    svg = re.sub(r'(?:href|src)\s*=\s*"https?://[^"]*"', "", svg, flags=re.IGNORECASE)
    return svg


def _svg_respaldario(motivo: str, color_hex: str) -> str:
    """Ilustración simple determinista: nunca falla."""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{ANCHO}" height="{ALTO}" viewBox="0 0 {ANCHO} {ALTO}">
  <rect width="{ANCHO}" height="{ALTO}" fill="#ffffff"/>
  <circle cx="540" cy="470" r="300" fill="{color_hex}" opacity="0.12"/>
  <circle cx="540" cy="470" r="210" fill="{color_hex}" opacity="0.18"/>
  <g transform="translate(540,470)">
    <rect x="-16" y="-150" width="32" height="300" rx="8" fill="{color_hex}" opacity="0.9"/>
    <rect x="-95" y="-70" width="190" height="32" rx="8" fill="{color_hex}" opacity="0.9"/>
  </g>
  <circle cx="540" cy="250" r="90" fill="#ffffff" stroke="{color_hex}" stroke-width="6" opacity="0.7"/>
</svg>"""


def generar_svg(motivo: str, temporada: str, color_hex: str) -> str:
    svg = _svg_gemini(motivo, temporada, color_hex)
    if svg:
        try:
            ET.fromstring(svg)
            return svg
        except Exception as e:
            log(f"[svg] inválido: {e}")
    log("[svg] usando plantilla de respaldo")
    return _svg_respaldario(motivo, color_hex)


def renderizar_svg(svg: str) -> Image.Image:
    png = cairosvg.svg2png(
        bytestring=svg.encode("utf-8"), output_width=ANCHO, background_color="white"
    )
    import io

    return Image.open(io.BytesIO(png)).convert("RGB")


# --------------------------------------------------------------- composición
def _dibujar_centrado(draw, texto, font, y, fill, ancho_max, alto_max=None):
    palabras = texto.split()
    lineas, actual = [], ""
    for p in palabras:
        prueba = (actual + " " + p).strip()
        if draw.textlength(prueba, font=font) <= ancho_max:
            actual = prueba
        else:
            if actual:
                lineas.append(actual)
            actual = p
    if actual:
        lineas.append(actual)
    bbox = draw.textbbox((0, 0), "Ay", font=font)
    alto_linea = (bbox[3] - bbox[1]) + 22
    if alto_max and len(lineas) * alto_linea > alto_max:
        lineas = lineas[: max(1, int(alto_max // alto_linea))]
    for linea in lineas:
        w = draw.textlength(linea, font=font)
        draw.text(((ANCHO - w) / 2, y), linea, font=font, fill=fill)
        y += alto_linea
    return y


def componer_imagen(img: Image.Image, datos: dict) -> Image.Image:
    if img.size != (ANCHO, ALTO):
        img = img.resize((ANCHO, ALTO))
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)

    # Franja blanca inferior para que el texto siempre sea legible.
    draw.rectangle([0, BANDA_Y, ANCHO, ALTO], fill="#ffffff")
    draw.line([(120, BANDA_Y), (ANCHO - 120, BANDA_Y)], fill=(229, 231, 235), width=3)

    margen = 90
    ancho_max = ANCHO - 2 * margen
    y = BANDA_Y + 55

    font_frase = ImageFont.truetype(str(FUENTE_BOLD), 58)
    font_ref = ImageFont.truetype(str(FUENTE), 34)
    font_fecha = ImageFont.truetype(str(FUENTE), 29)
    font_pie = ImageFont.truetype(str(FUENTE_BOLD), 27)

    y = _dibujar_centrado(draw, datos["frase"], font_frase, y, (31, 41, 55), ancho_max, alto_max=170)
    y += 14
    y = _dibujar_centrado(draw, datos["referencia"], font_ref, y, (107, 114, 128), ancho_max)
    y += 10
    y = _dibujar_centrado(draw, datos["fecha_larga"], font_fecha, y, (156, 163, 175), ancho_max)

    pie = "JJ Genial Labs"
    w = draw.textlength(pie, font=font_pie)
    draw.text(((ANCHO - w) / 2, ALTO - 62), pie, font=font_pie, fill=(75, 85, 99))
    return img


# ------------------------------------------------------------------ guardado
def _fecha_larga(fecha: str) -> str:
    d = datetime.strptime(fecha, "%Y-%m-%d")
    meses = [
        "enero", "febrero", "marzo", "abril", "mayo", "junio",
        "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
    ]
    dias = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    return f"{dias[d.weekday()]}, {d.day} de {meses[d.month - 1]} de {d.year}"


def limpiar_retencion() -> None:
    if not HIST.exists():
        return
    hoy = date.today()
    for carpeta in HIST.iterdir():
        if not carpeta.is_dir():
            continue
        try:
            d = datetime.strptime(carpeta.name, "%Y-%m-%d").date()
        except ValueError:
            continue
        edad = (hoy - d).days
        if edad > HISTORIA_DIAS_PNG:
            (carpeta / "saludo.png").unlink(missing_ok=True)
        if edad > HISTORIA_DIAS_JPG:
            (carpeta / "saludo.jpg").unlink(missing_ok=True)


def _actualizar_indices(fecha: str, meta: dict) -> None:
    # indice.json: lista resumida por fecha.
    indice_path = DOCS / "indice.json"
    try:
        indice = json.loads(indice_path.read_text(encoding="utf-8"))
        if not isinstance(indice, list):
            indice = []
    except Exception:
        indice = []
    indice = [x for x in indice if x.get("fecha") != fecha]
    indice.append(
        {
            "fecha": fecha,
            "fecha_larga": meta["fecha_larga"],
            "saludo": meta["saludo"],
            "frase": meta["frase"],
            "referencia": meta["referencia"],
            "temporada": meta["temporada"],
        }
    )
    indice.sort(key=lambda x: x["fecha"], reverse=True)
    indice_path.write_text(json.dumps(indice, ensure_ascii=False, indent=2), encoding="utf-8")

    # ultimo.json: el saludo vigente.
    ultimo = {
        "fecha": fecha,
        "fecha_larga": meta["fecha_larga"],
        "saludo": meta["saludo"],
        "frase": meta["frase"],
        "referencia": meta["referencia"],
        "evangelio": meta["evangelio"],
        "imagen": meta["imagen"],
        "celebracion": meta["celebracion"],
        "temporada": meta["temporada"],
    }
    (DOCS / "ultimo.json").write_text(json.dumps(ultimo, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fecha", default="")
    parser.add_argument("--regenerar", default="false")
    args = parser.parse_args()

    hoy = datetime.now(TZ).date()
    fecha = args.fecha.strip() or hoy.isoformat()
    regenerar = str(args.regenerar).lower() in ("true", "1", "yes", "si", "sí")

    carpeta = HIST / fecha
    meta_path = carpeta / "meta.json"
    if meta_path.exists() and not regenerar:
        log(f"[main] {fecha} ya existe; uso el archivo existente.")
        # Aun así refrescamos el índice y el último para que las páginas sirvan.
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        _actualizar_indices(fecha, meta)
        return 0

    log(f"[main] generando saludo para {fecha}")
    evangelio = obtener_evangelio(fecha)
    texto = generar_texto(evangelio, fecha)
    color_hex = _color_temporada(evangelio.get("temporada", ""), evangelio.get("color", ""))

    svg = generar_svg(texto.get("motivo", "fe"), evangelio.get("temporada", ""), color_hex)
    img = renderizar_svg(svg)

    datos = {
        "frase": texto["frase"],
        "referencia": texto["referencia"],
        "fecha_larga": _fecha_larga(fecha),
    }
    final = componer_imagen(img, datos)

    carpeta.mkdir(parents=True, exist_ok=True)
    final.save(carpeta / "saludo.png", optimize=True)
    final.save(carpeta / "saludo.jpg", quality=82, optimize=True)
    (carpeta / "ilustracion.svg").write_text(svg, encoding="utf-8")

    meta = {
        "fecha": fecha,
        "fecha_larga": datos["fecha_larga"],
        "saludo": texto["saludo"],
        "frase": texto["frase"],
        "referencia": texto["referencia"],
        "motivo": texto.get("motivo", ""),
        "temporada": evangelio.get("temporada", ""),
        "color": evangelio.get("color", ""),
        "celebracion": evangelio.get("celebracion", ""),
        "evangelio": evangelio["texto"],
        "imagen": f"historial/{fecha}/saludo.png",
        "jpg": f"historial/{fecha}/saludo.jpg",
        "svg": f"historial/{fecha}/ilustracion.svg",
        "creado_en": datetime.now(TZ).isoformat(),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    _actualizar_indices(fecha, meta)
    limpiar_retencion()
    log(f"[main] listo: {carpeta}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
