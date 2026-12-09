#!/usr/bin/env python3
"""Saludo diario: 3 lecturas -> 3 mensajes + 3 imágenes.

Para cada fecha genera tres mensajes completos (primera lectura, salmo y
evangelio), cada uno con:
    encabezado  "Buenos días familia y amigos"
    cuerpo      hasta 4 líneas (frase de la lectura + acciones aplicables)
    cierre      "Bendecido día para todos"
    imagen      frase clave + referencia + fecha + pie "Hecho con fe por ♥ JJ Genial Labs"

Uso:
    python scripts/generar.py [--fecha YYYY-MM-DD] [--regenerar]
"""
from __future__ import annotations

import argparse
import html
import io
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date, datetime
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
HISTORIA_DIAS_PNG = 30
HISTORIA_DIAS_JPG = 90

FUENTE = ASSETS / "fuente.ttf"
FUENTE_BOLD = ASSETS / "fuente-bold.ttf"

ENCABEZADO = "Buenos días familia y amigos"
CIERRE = "Bendecido día para todos"
TIPOS = ["lectura", "salmo", "evangelio", "santo"]

# Fuentes católicas oficiales
EVANGELIO_PRIMARY = "https://evangelium.manuelsanchez.dev/api/es/days/{fecha}"
EVANGELIO_FALLBACK = "https://categpt.chat/api/v1/feast?locale=es&date={fecha}"
LITURCAL = "https://liturcal.org/api/v1/es/days/{fecha}.json"

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
GEMINI_MODELS = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"

ANCHO = 1080
ALTO = 1350
BANDA_Y = 940

COLOR_TEMPORADA = {
    "adviento": "#6d4c9b",
    "cuaresma": "#6d4c9b",
    "navidad": "#b8860b",
    "pascua": "#2e7d32",
    "tiempo ordinario": "#2e7d32",
}


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# ------------------------------------------------------------------ lecturas
def _get_json(url: str, timeout: int = 30) -> dict:
    r = requests.get(url, timeout=timeout, headers={"User-Agent": "saludos-diarios/1.0"})
    r.raise_for_status()
    return r.json()


def _buscar_por_clave(obj, clave: str):
    if isinstance(obj, dict):
        if obj.get("key") == clave and obj.get("text"):
            return obj
        for v in obj.values():
            res = _buscar_por_clave(v, clave)
            if res:
                return res
    elif isinstance(obj, list):
        for v in obj:
            res = _buscar_por_clave(v, clave)
            if res:
                return res
    return None


def _limpiar_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    return html.unescape(re.sub(r"\s+", " ", s)).strip()


def obtener_lecturas(fecha: str) -> dict:
    """Devuelve las tres lecturas + metadatos litúrgicos."""
    res = {
        "lectura": {"texto": "", "referencia": ""},
        "salmo": {"texto": "", "referencia": ""},
        "evangelio": {"texto": "", "referencia": ""},
        "temporada": "",
        "color": "",
        "celebracion": "",
    }
    claves = {"lectura": "first_reading", "salmo": "psalm", "evangelio": "gospel"}

    # Fuente principal: textos completos.
    try:
        d = _get_json(EVANGELIO_PRIMARY.format(fecha=fecha))
        for tipo, clave in claves.items():
            g = d.get(clave) or {}
            if g.get("text"):
                res[tipo]["texto"] = g["text"].strip()
                res[tipo]["referencia"] = (g.get("reference_displayed") or "").strip()
    except Exception as e:
        log(f"[lecturas] principal falló: {e}")

    # Respaldo: CatéGPT.
    if not res["evangelio"]["texto"]:
        try:
            d = _get_json(EVANGELIO_FALLBACK.format(fecha=fecha))
            for tipo, clave in claves.items():
                e = _buscar_por_clave(d, clave)
                if e:
                    res[tipo]["texto"] = _limpiar_html(e.get("text", ""))
                    res[tipo]["referencia"] = _limpiar_html(e.get("ref", ""))
        except Exception as e:
            log(f"[lecturas] respaldo falló: {e}")

    # Metadatos litúrgicos.
    try:
        d = _get_json(LITURCAL.format(fecha=fecha))
        res["temporada"] = d.get("seasonLabel") or ""
        res["celebracion"] = d.get("name") or ""
        nombres = d.get("colorNames") or []
        if nombres:
            res["color"] = nombres[0]
    except Exception as e:
        log(f"[liturcal] falló: {e}")

    if not res["evangelio"]["texto"]:
        raise RuntimeError("No se pudieron obtener las lecturas del día")
    return res


# -------------------------------------------------------------------- texto
def _gemini_json(prompt: str) -> dict | None:
    if not GEMINI_API_KEY:
        return None
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.9, "responseMimeType": "application/json"},
    }
    for model in GEMINI_MODELS:
        try:
            r = requests.post(GEMINI_URL.format(model=model, key=GEMINI_API_KEY), json=body, timeout=60)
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


def _n_palabras(s: str) -> int:
    return len([p for p in re.split(r"\s+", s.strip()) if p])


def _frase_valida(frase: str) -> bool:
    return 8 <= _n_palabras(frase) <= 10


def _cuerpo_valido(cuerpo: str) -> bool:
    return 25 <= _n_palabras(cuerpo) <= 70


def _fallback_texto(tipo: str, lectura: dict, fecha: str) -> dict:
    frases = {
        "lectura": ["La palabra de hoy ilumina el camino que recorremos juntos"],
        "salmo": ["El Señor es mi pastor y nada me falta hoy"],
        "evangelio": ["Preparen hoy el camino del Señor con gran alegría"],
        "santo": ["Los santos nos enseñan a seguir a Cristo con alegría"],
    }
    cuerpos = {
        "lectura": (
            "Hoy la Escritura nos recuerda que Dios acompaña nuestro paso. "
            "Aplicémoslo hoy: en lo individual, con un acto de fe; en familia, "
            "compartiendo la palabra; en la sociedad, sirviendo con amor al prójimo."
        ),
        "salmo": (
            "El salmo de hoy nos confía en la ternura de Dios. Vivámoslo hoy: "
            "en lo individual, confiando; en familia, orando juntos; en la sociedad, "
            "sembrando paz y justicia con obras concretas."
        ),
        "evangelio": (
            "El Evangelio nos invita a preparar el camino del Señor. Apliquémoslo hoy: "
            "en lo individual, con conversión; en familia, con perdón; en la sociedad, "
            "con obras de misericordia que renueven el mundo."
        ),
        "santo": (
            "La memoria del santo de hoy nos recuerda que la fe se vive en obras. "
            "Apliquémoslo hoy: en lo individual, imitando su ejemplo; en familia, "
            "orando por los necesitados; en la sociedad, sirviendo con amor y alegría."
        ),
    }
    idx = int(fecha.replace("-", "")) % 5
    return {
        "frase": frases[tipo][0],
        "cuerpo": cuerpos[tipo],
        "referencia": lectura.get("referencia", ""),
        "motivo": "esperanza",
    }


def generar_texto(tipo: str, lectura: dict, fecha: str, temporada: str,
                  tono: str = "cercano", estilo_preferido: str = "") -> dict:
    tonos = {
        "intimo": "íntimo y personal, hablando desde el corazón",
        "solemne": "solemne y reverente, propio de la liturgia",
        "juvenil": "juvenil y directo, con expresiones cercanas a los jóvenes",
        "cercano": "cercano y cálido",
    }
    estilo = tonos.get((tono or "").lower(), tonos["cercano"])
    prompt = (
        "Eres un sacerdote católico carismático y cercano. A partir de la siguiente lectura, redacta el "
        "pensamiento de un saludo matutino para familia y amigos por WhatsApp, "
        f"con un tono {estilo}.\n\n"
        "Devuelve SOLO un objeto JSON con estas claves exactas:\n"
        '- "frase": una frase corta y poderosa TOMADA de la lectura, de EXACTAMENTE 8 a 10 '
        'palabras, para usar en una imagen. Sin comillas ni emojis, con mayúscula inicial y '
        'tildes correctas.\n'
        '- "cuerpo": un pensamiento de máximo 5 líneas (entre 55 y 70 palabras) que mencione '
        'una frase de la lectura y la relacione con acciones concretas que podamos aplicar en '
        'lo individual, en familia y en la sociedad. NO repitas el saludo ("Buenos días...") '
        'ni el cierre ("Bendecido día..."): empieza directamente con el pensamiento, sin emojis.\n'
        '- "referencia": la referencia bíblica abreviada (ej. "Is 40,1-5").\n'
        '- "motivo": una o dos palabras para ilustrar la imagen (ej. "luz", "camino", "esperanza").\n\n'
        f"Fecha: {fecha}\n"
        f"Temporada litúrgica: {temporada or 'desconocida'}\n"
        f"Tipo de lectura: {tipo}\n"
        f"Lectura: {lectura['texto'][:2500]}\n"
        + (f"Preferencia de estilo de la comunidad: {estilo_preferido}.\n" if estilo_preferido else "")
    )
    for intento in range(3):
        datos = _gemini_json(prompt)
        if not datos:
            break
        frase = str(datos.get("frase", "")).strip().strip('"“”')
        cuerpo = str(datos.get("cuerpo", "")).strip()
        ok = (
            _frase_valida(frase)
            and _cuerpo_valido(cuerpo)
            and not re.match(r"^\s*¡?\s*buenos d[ií]as", cuerpo, re.I)
            and "bendecido d" not in cuerpo.lower()
        )
        if ok:
            return {
                "frase": frase,
                "cuerpo": cuerpo,
                "referencia": str(datos.get("referencia") or lectura.get("referencia", "")).strip(),
                "motivo": str(datos.get("motivo") or "esperanza").strip(),
            }
        log(f"[texto:{tipo}] inválida ({intento + 1}/3): frase={frase!r} cuerpo={_n_palabras(cuerpo)}p")
    log(f"[texto:{tipo}] usando respaldo determinista")
    return _fallback_texto(tipo, lectura, fecha)


# --------------------------------------------------------------------- SVG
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
        f"minimalista con líneas a color, que represente el siguiente tema: {motivo}. "
        f"Temporada litúrgica: {temporada or 'tiempo ordinario'}. "
        f"Usa una paleta inspirada en el color {color_hex} combinado con tonos neón contrastantes con el fondo. "
        "IMPORTANTE: NO incluyas texto, letras, palabras ni números en la imagen. "
        "Solo arte gráfico limpio y elegante, centrado. Imagen debe estar relacionada con el saludo. "
        "Devuelve únicamente el código SVG entre <svg>...</svg>, sin explicaciones."
    )
    if not GEMINI_API_KEY:
        return None
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.8}}
    for model in GEMINI_MODELS:
        try:
            r = requests.post(GEMINI_URL.format(model=model, key=GEMINI_API_KEY), json=body, timeout=90)
            if r.status_code != 200:
                continue
            cand = r.json().get("candidates") or []
            if not cand:
                continue
            txt = "".join(p.get("text", "") for p in cand[0].get("content", {}).get("parts", []))
            m = re.search(r"<svg[\s\S]*?</svg>", txt, re.IGNORECASE)
            if not m:
                continue
            svg = m.group(0)
            svg = re.sub(r"<script[\s\S]*?</script>", "", svg, flags=re.IGNORECASE)
            svg = re.sub(r"<foreignObject[\s\S]*?</foreignObject>", "", svg, flags=re.IGNORECASE)
            svg = re.sub(r'(?:href|src)\s*=\s*"https?://[^"]*"', "", svg, flags=re.IGNORECASE)
            ET.fromstring(svg)
            return svg
        except Exception as e:
            log(f"[svg] {model} error: {e}")
    return None


def _svg_respaldario(color_hex: str) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{ANCHO}" height="{ALTO}" viewBox="0 0 {ANCHO} {ALTO}">
  <rect width="{ANCHO}" height="{ALTO}" fill="#ffffff"/>
  <circle cx="540" cy="470" r="300" fill="{color_hex}" opacity="0.12"/>
  <circle cx="540" cy="470" r="210" fill="{color_hex}" opacity="0.18"/>
  <g transform="translate(540,470)">
    <rect x="-16" y="-150" width="32" height="300" rx="8" fill="{color_hex}" opacity="0.9"/>
    <rect x="-95" y="-70" width="190" height="32" rx="8" fill="{color_hex}" opacity="0.9"/>
  </g>
</svg>"""


def generar_svg(motivo: str, temporada: str, color_hex: str) -> str:
    svg = _svg_gemini(motivo, temporada, color_hex)
    if svg:
        return svg
    log("[svg] usando plantilla de respaldo")
    return _svg_respaldario(color_hex)


def renderizar_svg(svg: str) -> Image.Image:
    png = cairosvg.svg2png(bytestring=svg.encode("utf-8"), output_width=ANCHO, background_color="white")
    return Image.open(io.BytesIO(png)).convert("RGB")


# -------------------------------------------------------------- composición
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
    draw.rectangle([0, BANDA_Y, ANCHO, ALTO], fill="#ffffff")
    draw.line([(120, BANDA_Y), (ANCHO - 120, BANDA_Y)], fill=(229, 231, 235), width=3)

    margen = 70
    ancho_max = ANCHO - 2 * margen
    y = BANDA_Y + 55
    font_frase = ImageFont.truetype(str(FUENTE_BOLD), 52)
    font_ref = ImageFont.truetype(str(FUENTE), 34)
    font_fecha = ImageFont.truetype(str(FUENTE), 29)
    font_pie = ImageFont.truetype(str(FUENTE_BOLD), 27)

    y = _dibujar_centrado(draw, datos["frase"], font_frase, y, (31, 41, 55), ancho_max, alto_max=170)
    y += 14
    y = _dibujar_centrado(draw, datos["referencia"], font_ref, y, (107, 114, 128), ancho_max)
    y += 10
    y = _dibujar_centrado(draw, datos["fecha_larga"], font_fecha, y, (156, 163, 175), ancho_max)

    pie = "Hecho con fe por ♥ JJ Genial Labs"
    w = draw.textlength(pie, font=font_pie)
    draw.text(((ANCHO - w) / 2, ALTO - 62), pie, font=font_pie, fill=(75, 85, 99))
    return img


# ------------------------------------------------------------------ guardado
def _fecha_larga(fecha: str) -> str:
    d = datetime.strptime(fecha, "%Y-%m-%d")
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio",
             "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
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
            for t in TIPOS:
                (carpeta / f"{t}.png").unlink(missing_ok=True)
        if edad > HISTORIA_DIAS_JPG:
            for t in TIPOS:
                (carpeta / f"{t}.jpg").unlink(missing_ok=True)


def _actualizar_indices(fecha: str, fecha_larga: str, mensajes: list) -> None:
    indice_path = DOCS / "indice.json"
    try:
        indice = json.loads(indice_path.read_text(encoding="utf-8"))
        if not isinstance(indice, list):
            indice = []
    except Exception:
        indice = []
    indice = [x for x in indice if x.get("fecha") != fecha]
    ev = next((m for m in mensajes if m["tipo"] == "evangelio"), mensajes[0])
    indice.append({
        "fecha": fecha,
        "fecha_larga": fecha_larga,
        "celebracion": ev.get("celebracion", ""),
        "evangelio_frase": ev.get("frase", ""),
        "referencia": ev.get("referencia", ""),
    })
    indice.sort(key=lambda x: x["fecha"], reverse=True)
    indice_path.write_text(json.dumps(indice, ensure_ascii=False, indent=2), encoding="utf-8")

    ultimo = {"fecha": fecha, "fecha_larga": fecha_larga, "mensajes": mensajes}
    (DOCS / "ultimo.json").write_text(json.dumps(ultimo, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fecha", default="")
    parser.add_argument("--regenerar", default="false")
    args = parser.parse_args()

    hoy = datetime.now(TZ).date()
    fecha = args.fecha.strip() or hoy.isoformat()
    regenerar = str(args.regenerar).lower() in ("true", "1", "yes", "si", "sí")
    tono = os.environ.get("TONO", "cercano").strip().lower()
    estilo_preferido = ""
    if SUPABASE_URL and SUPABASE_KEY:
        try:
            r = requests.get(
                f"{SUPABASE_URL}/rest/v1/preferencias?clave=eq.estilo&select=valor",
                headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"},
                timeout=15)
            if r.ok and r.json():
                estilo_preferido = (r.json()[0].get("valor") or "").strip()
        except Exception:
            pass
    fecha_larga = _fecha_larga(fecha)

    carpeta = HIST / fecha
    meta_path = carpeta / "meta.json"
    if meta_path.exists() and not regenerar:
        log(f"[main] {fecha} ya existe; refresco índices.")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        _actualizar_indices(fecha, meta.get("fecha_larga", fecha_larga), meta.get("mensajes", []))
        return 0

    log(f"[main] generando mensajes para {fecha}")
    lecturas = obtener_lecturas(fecha)
    color_hex = _color_temporada(lecturas.get("temporada", ""), lecturas.get("color", ""))
    carpeta.mkdir(parents=True, exist_ok=True)

    mensajes = []
    for tipo in TIPOS:
        if tipo == "santo":
            celebracion = (lecturas.get("celebracion") or "").strip()
            if not celebracion:
                log("[main] sin celebración del día; se omite la tarjeta del santo.")
                continue
            lectura = {
                "texto": (
                    f"Memoria del día: {celebracion}. "
                    "El católico es llamado a seguir el ejemplo de los santos, "
                    "a vivir la fe con obras y a interceder por la Iglesia y por el mundo."
                ),
                "referencia": "",
            }
        else:
            lectura = lecturas[tipo]
        texto = generar_texto(tipo, lectura, fecha, lecturas.get("temporada", ""), tono, estilo_preferido)
        svg = generar_svg(texto.get("motivo", "fe"), lecturas.get("temporada", ""), color_hex)
        img = renderizar_svg(svg)
        datos = {"frase": texto["frase"], "referencia": texto["referencia"], "fecha_larga": fecha_larga}
        final = componer_imagen(img, datos)

        final.save(carpeta / f"{tipo}.png", optimize=True)
        final.save(carpeta / f"{tipo}.jpg", quality=82, optimize=True)
        (carpeta / f"{tipo}.svg").write_text(svg, encoding="utf-8")

        mensajes.append({
            "fecha": fecha,
            "tipo": tipo,
            "encabezado": ENCABEZADO,
            "cuerpo": texto["cuerpo"],
            "cierre": CIERRE,
            "referencia": texto["referencia"],
            "frase": texto["frase"],
            "fuente": lectura["texto"],
            "motivo": texto.get("motivo", ""),
            "celebracion": lecturas.get("celebracion", ""),
            "imagen": f"historial/{fecha}/{tipo}.png",
            "jpg": f"historial/{fecha}/{tipo}.jpg",
            "svg": f"historial/{fecha}/{tipo}.svg",
            "estado": "borrador",
        })
        log(f"[main] {tipo} listo ({_n_palabras(texto['cuerpo'])} palabras de cuerpo)")

    meta = {"fecha": fecha, "fecha_larga": fecha_larga, "mensajes": mensajes,
            "temporada": lecturas.get("temporada", ""), "color": lecturas.get("color", "")}
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    _actualizar_indices(fecha, fecha_larga, mensajes)
    limpiar_retencion()
    log(f"[main] listo: {carpeta}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
