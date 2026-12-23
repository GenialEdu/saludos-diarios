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
import hashlib
import html
import io
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import cairosvg
import requests
from PIL import Image, ImageDraw, ImageFont

import contador

TZ = ZoneInfo("America/Mexico_City")
BASE = Path(__file__).resolve().parent.parent
DOCS = BASE / "docs"
HIST = DOCS / "historial"
ASSETS = BASE / "assets"
HISTORIA_DIAS_PNG = 30
HISTORIA_DIAS_JPG = 90

FUENTE = ASSETS / "fuente.ttf"
FUENTE_BOLD = ASSETS / "fuente-bold.ttf"
FUENTE_SEMIBOLD = ASSETS / "fuente-semibold.ttf"
FUENTE_ITALIC = ASSETS / "fuente-semibold-italic.ttf"

ENCABEZADO = "Alégrense en el Señor, familia y amigos"
CIERRE = "La gracia de Dios y del Señor Jesucristo permanezca con su espíritu"
TIPOS = ["lectura", "salmo", "evangelio", "santo"]

# Fuentes católicas oficiales
# 1ª: evangelizacion.org.mx — calendario y Leccionario de México (CEM).
# 2ª: evangeli.net — textos completos en español (respaldo estable).
# 3ª: CatéGPT — último recurso (valida que el salmo no venga en francés).
EVANGELIZACION = "https://www.evangelizacion.org.mx/lecturas/{seccion}/{ddmm}"
EVANGELI = "https://evangeli.net/evangelio/dia/{fecha}"
EVANGELIO_FALLBACK = "https://categpt.chat/api/v1/feast?locale=es&date={fecha}"
LITURCAL = "https://liturcal.org/api/v1/es/days/{fecha}.json"

# Marcadores de texto en francés (CatéGPT mezcla refranes franceses con
# versículos en español; eso es el "salmo en dos idiomas" que se reportó).
_MARCAS_FRANCESAS = (
    "tendresse", "pitié", "bénis", "bénir", "mon âme", "à jamais", "chantons",
    "cantique", "gloire à", "éternel", "Seigneur est ", "Le Seigneur ",
    "louez", "proclame ta", "merveilles", "éternelle", "ô mon", "cantons",
    "la louange", "bénissons", "exaltez", "célébrons",
)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
GEMINI_MODELS = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"

ANCHO = 1080
ALTO = 1350
BANDA_Y = 680  # el arte ocupa arriba; el texto (saludo…pie) abajo
ANCHO_PIN, ALTO_PIN = 1000, 1500   # variante Pinterest (2:3)
BANDA_PIN = 700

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
_UA = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "es-MX,es;q=0.9",
}


def _get(url: str, timeout: int = 30) -> str:
    r = requests.get(url, timeout=timeout, headers=_UA)
    r.raise_for_status()
    return r.text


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


def _en_frances(texto: str) -> bool:
    """Detecta salmos/lecturas en francés (problema reportado: 'dos idiomas')."""
    bajo = f" {(texto or '').lower()} "
    return any(m in bajo for m in _MARCAS_FRANCESAS)


def _vacio(res: dict) -> bool:
    return not any(res[t]["texto"] for t in ("lectura", "salmo", "evangelio"))


# --- fuente 1: evangelizacion.org.mx (Leccionario de México / CEM) ---------
def _fuente_evangelizacion(fecha: str) -> dict:
    ddmm = f"{fecha[8:10]}-{fecha[5:7]}-{fecha[0:4]}"
    secciones = {"lectura": "primera-lectura", "salmo": "salmo", "evangelio": "evangelio"}
    out = {t: {"texto": "", "referencia": ""} for t in secciones}
    for tipo, seccion in secciones.items():
        try:
            t = _get(EVANGELIZACION.format(seccion=seccion, ddmm=ddmm))
        except Exception as e:
            log(f"[lecturas] evangelizacion/{seccion} falló: {e}")
            continue
        m = re.search(r'data-component="lecturas-liturgia-contenido"[^>]*>([\s\S]*?)</div>', t)
        if not m:
            continue
        texto = _limpiar_html(m.group(1))
        if not texto:
            continue
        if tipo == "salmo" and _en_frances(texto):
            log("[lecturas] evangelizacion: salmo en francés, se descarta")
            continue
        m2 = re.search(r"<h2[^>]*>[\s\S]*?</h2>\s*<p[^>]*>([\s\S]*?)</p>", t)
        ref = _limpiar_html(m2.group(1)) if m2 else ""
        out[tipo] = {"texto": texto, "referencia": ref}
    return out


# --- fuente 2: evangeli.net (textos completos, respaldo estable) -----------
def _fuente_evangeli(fecha: str) -> dict:
    out = {t: {"texto": "", "referencia": ""} for t in ("lectura", "salmo", "evangelio")}
    try:
        t = _get(EVANGELI.format(fecha=fecha))
    except Exception as e:
        log(f"[lecturas] evangeli falló: {e}")
        return out

    m = re.search(r'<div class="first_reading">(.*?)</div>', t, re.S)
    if m:
        bruto = m.group(1)
        ref = ""
        mr = re.search(r"<strong>([\s\S]*?):</strong>", bruto)
        if mr:
            ref = _limpiar_html(mr.group(1)).replace("1ª Lectura", "").strip(" ():")
        cuerpo = re.sub(r"^[\s\S]*?</strong>", "", bruto)
        out["lectura"] = {"texto": _limpiar_html(cuerpo), "referencia": ref}

    m = re.search(r'<div class="salm_response">(.*?)</div>', t, re.S)
    m2 = re.search(r'<div class="salm_text">(.*?)</div>', t, re.S)
    m3 = re.search(r'<div class="salm_verscicle">(.*?)</div>', t, re.S)
    if m:
        respuesta = _limpiar_html(m.group(1))
        versiculos = _limpiar_html(m2.group(1)) if m2 else ""
        salmo = f"{respuesta} {versiculos}".strip()
        ref = _limpiar_html(m3.group(1)).replace("Salmo responsorial:", "").strip() if m3 else ""
        if not _en_frances(salmo):
            out["salmo"] = {"texto": salmo, "referencia": ref or "Salmo responsorial"}

    m = re.search(r'<div class="evangeli_text">([\s\S]*?)<span id="gospel_norm">([\s\S]*?)</span>', t, re.S)
    if m:
        ref = _limpiar_html(re.sub(r"^[\s\S]*?</strong>", "", m.group(1)))
        ref = ref.replace("Texto del Evangelio", "").strip(" ():")
        out["evangelio"] = {"texto": _limpiar_html(m.group(2)), "referencia": ref}
    return out


# --- fuente 3: CatéGPT (último recurso, con filtro de francés) ------------
def _fuente_categpt(fecha: str) -> dict:
    out = {t: {"texto": "", "referencia": ""} for t in ("lectura", "salmo", "evangelio")}
    try:
        d = _get_json(EVANGELIO_FALLBACK.format(fecha=fecha))
    except Exception as e:
        log(f"[lecturas] categpt falló: {e}")
        return out
    for tipo, clave in (("lectura", "first_reading"), ("salmo", "psalm"), ("evangelio", "gospel")):
        e = _buscar_por_clave(d, clave)
        if not e:
            continue
        texto = _limpiar_html(e.get("text", ""))
        if tipo == "salmo" and _en_frances(texto):
            log("[lecturas] categpt: salmo en francés, se descarta")
            continue
        out[tipo] = {"texto": texto, "referencia": _limpiar_html(e.get("ref", ""))}
    return out


def obtener_lecturas(fecha: str) -> dict:
    """Devuelve las tres lecturas + metadatos litúrgicos.

    Cadena de fuentes (todas católicas): Leccionario de México primero,
    luego respaldos en español validando que nada venga en francés.
    """
    res = {
        "lectura": {"texto": "", "referencia": ""},
        "salmo": {"texto": "", "referencia": ""},
        "evangelio": {"texto": "", "referencia": ""},
        "temporada": "",
        "color": "",
        "celebracion": "",
    }

    for nombre, fuente in (
        ("mexico", _fuente_evangelizacion),
        ("evangeli", _fuente_evangeli),
        ("categpt", _fuente_categpt),
    ):
        if not _vacio(res) and res["lectura"]["texto"] and res["salmo"]["texto"] and res["evangelio"]["texto"]:
            break
        try:
            datos = fuente(fecha)
        except Exception as e:
            log(f"[lecturas] {nombre} falló: {e}")
            continue
        for tipo in ("lectura", "salmo", "evangelio"):
            if not res[tipo]["texto"] and datos[tipo]["texto"]:
                res[tipo] = datos[tipo]
        log(f"[lecturas] {nombre}: "
            f"{'lectura✓' if res['lectura']['texto'] else 'lectura✗'} "
            f"{'salmo✓' if res['salmo']['texto'] else 'salmo✗'} "
            f"{'evangelio✓' if res['evangelio']['texto'] else 'evangelio✗'}")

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
def _gemini_json(prompt: str, temperatura: float = 0.9) -> dict | None:
    if not GEMINI_API_KEY:
        return None
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperatura, "responseMimeType": "application/json"},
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


def _tarjeta_valida(texto: str) -> bool:
    """Mensaje de la tarjeta: 25-40 palabras (especificación del usuario)."""
    return 25 <= _n_palabras(texto) <= 40


def _frase_del_texto(texto: str) -> str:
    """Primera unidad con sentido (6–14 palabras) del texto bíblico del día.

    Los respaldos deterministas deben citar SIEMPRE el texto real del día
    (p. ej. el salmo responsorial) y nunca una frase fija ajena a la liturgia
    — reportado: «El Señor es mi pastor» aparecía aunque el salmo fuera otro.
    """
    t = re.sub(r"\s+", " ", texto or "").strip()
    if not t:
        return ""
    # respuesta responsorial: entre la primera "R." y la siguiente
    m = re.search(r"\bR\.\s*(.+?)(?:\s+R\.|$)", t)
    base = m.group(1) if m else t
    oraciones = [s.strip(" «»\"") for s in
                 re.split(r"(?<=[.!?…:;])\s+", base) if s.strip()]
    for o in oraciones:
        if o.endswith(":"):  # fórmulas introductorias ("En aquel tiempo, dijo…:")
            continue
        if 6 <= _n_palabras(o) <= 14:
            return o.rstrip(".,;:")
    # ninguna oración cabe: recorta la primera en ≤14 palabras
    if oraciones:
        palabras = oraciones[0].split()
        if len(palabras) > 14:
            return " ".join(palabras[:14]).rstrip(".,;:") + "…"
        return oraciones[0].rstrip(".,;:")
    return ""


def _fallback_texto(tipo: str, lectura: dict, fecha: str) -> dict:
    # La cita se deriva del texto del día siempre que se pueda (salmo y
    # evangelio); si no, se usan frases neutras sin afirmaciones litúrgicas.
    cita = _frase_del_texto(lectura.get("texto", "")) if tipo in ("salmo", "evangelio") else ""
    frases = {
        "lectura": ["La palabra de hoy ilumina el camino que recorremos juntos"],
        "salmo": [cita] if cita else ["La oración de hoy nos acerca a la misericordia de Dios"],
        "evangelio": [cita] if cita else ["La Palabra de Dios nos invita a conversión y amor"],
        "santo": ["Los santos nos enseñan a seguir a Cristo con alegría"],
    }
    cuerpos = {
        "lectura": (
            "Hoy la Escritura nos recuerda que Dios acompaña nuestro paso. "
            "Aplicémoslo hoy: en lo individual, con un acto de fe; en familia, "
            "compartiendo la palabra; en la sociedad, sirviendo con amor al prójimo."
        ),
        "salmo": (
            f"Hoy el salmo nos regala esta promesa: «{frases['salmo'][0]}». Vivámoslo hoy: "
            "en lo individual, confiando en Dios; en familia, orando juntos; en la sociedad, "
            "sembrando paz y justicia con obras concretas."
        ),
        "evangelio": (
            f"Hoy el Evangelio nos dice: «{frases['evangelio'][0]}». Apliquémoslo hoy: "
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
        "tarjeta": (
            "Recibe este pensamiento de fe como una luz para tu día. "
            "Déjate acompañar por la Palabra de hoy y comparte un gesto de amor "
            "con quienes te rodean, porque la fe se vive en obras concretas."
        ),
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
        '- "tarjeta": el mensaje para la tarjeta devocional, de entre 25 y 40 palabras, '
        'inspirado en la lectura y pensado para leerse cómodo en una pantalla de teléfono. '
        'Sin el saludo ni el cierre, sin emojis, con tildes correctas.\n'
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
            if not GEMINI_API_KEY or intento > 0:
                break
            # Gemini suele responder 503 en ráfagas: un respiro y un reintento
            log(f"[texto:{tipo}] Gemini sin respuesta, espero 30 s y reintento")
            time.sleep(30)
            continue
        frase = str(datos.get("frase", "")).strip().strip('"“”')
        cuerpo = str(datos.get("cuerpo", "")).strip()
        tarjeta = str(datos.get("tarjeta", "")).strip().strip('"“”')
        ok = (
            _frase_valida(frase)
            and _cuerpo_valido(cuerpo)
            and _tarjeta_valida(tarjeta)
            and not re.match(r"^\s*¡?\s*buenos d[ií]as", cuerpo, re.I)
            and "bendecido d" not in cuerpo.lower()
        )
        if ok:
            return {
                "frase": frase,
                "tarjeta": tarjeta,
                "cuerpo": cuerpo,
                "referencia": str(datos.get("referencia") or lectura.get("referencia", "")).strip(),
                "motivo": str(datos.get("motivo") or "esperanza").strip(),
            }
        log(f"[texto:{tipo}] inválida ({intento + 1}/3): frase={frase!r} "
            f"cuerpo={_n_palabras(cuerpo)}p tarjeta={_n_palabras(tarjeta)}p")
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
    apertura = (
        "Crea una tarjeta devocional católica en SVG vectorial con diseño PREDESEÑADO tipo "
        f"manuscrito iluminado / vitral (tema: {motivo}, temporada litúrgica: {temporada or 'tiempo ordinario'}). "
        "Estilo y composición: marco decorativo elegante con esquinas ornamentales doradas, viñetas "
        "finas y un medallón o escena central pequeña (luz, estrella, candelabro, pan…) con los "
        "colores litúrgicos de la temporada sobre fondo crema de papel antiguo.\n\n"
        "Tono emocional: SOLEMNE, CÁLIDO, SERENO Y EN PAZ — reverente y esperanzador, como una "
        "página de misal iluminado; luz suave, sin oscuridad dramática ni elementos agresivos.\n\n"
    )
    prompt = (
        apertura
        + "Identidad católica: integra en un rincón discreto pero visible — un símbolo devocional "
        "a escala MEDIANA (aproximadamente un 50% más grande de lo típicamente «miniatura», sin "
        "llegar a dominar la escena): la Virgen María o un rosario, por ejemplo junto a la "
        "ornamentación o reflejado en el medallón — con contornos y colores ligeramente más "
        "contrastantes que el fondo para que se distinga con claridad, sin robar protagonismo "
        "de la escena central.\n\n"
        "Formato: lienzo vertical de 1080 × 1350 px (proporción 4:5). Márgenes interiores de al "
        "menos 70 px; la MITAD INFERIOR queda RESERVADA para texto que se agregará después: NO la "
        "ocupes (extiende el fondo y deja el marco continuar discreto por los bordes). Mantén los "
        "elementos importantes alejados de los bordes y la composición legible en un teléfono.\n\n"
        f"Usa un color de acento inspirado en {color_hex} solo como detalle, sin competir con la "
        "paleta dorada.\n\n"
        "IMPORTANTE: NO incluyas texto, letras, palabras ni números en la imagen (el saludo, el "
        "mensaje, la cita y el pie se agregan aparte). Devuelve únicamente el código SVG entre "
        "<svg>...</svg>, sin explicaciones, sin filtros ni efectos que dificulten su visualización "
        "en teléfonos."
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
  <circle cx="540" cy="360" r="290" fill="{color_hex}" opacity="0.12"/>
  <circle cx="540" cy="360" r="205" fill="{color_hex}" opacity="0.18"/>
  <g transform="translate(540,360)">
    <rect x="-16" y="-150" width="32" height="300" rx="8" fill="{color_hex}" opacity="0.9"/>
    <rect x="-95" y="-70" width="190" height="32" rx="8" fill="{color_hex}" opacity="0.9"/>
  </g>
</svg>"""


def generar_svg(motivo: str, temporada: str, color_hex: str) -> str:
    svg = _svg_gemini(motivo, temporada, color_hex)
    if svg:
        return _sanear_svg(svg)
    log("[svg] usando plantilla de respaldo")
    return _svg_respaldario(color_hex)


# ------------------------------------------------- variante IA (fondo foto)
def _escena_por_temporada(temporada: str) -> str:
    """Escena fotográfica según la temporada litúrgica (prompt en inglés,
    que es lo que mejor entiende el modelo de imágenes)."""
    t = (temporada or "").lower()
    if "adviento" in t:
        return ("a single lit candle glowing warmly in the darkness, "
                "hopeful waiting, evergreen branches")
    if "navidad" in t:
        return ("warm golden light of a nativity stable on a snowy winter "
                "night village, peaceful and reverent")
    if "cuaresma" in t:
        return ("a quiet desert path at dawn with a simple stone cross, "
                "introspective soft light")
    if "pascua" in t:
        return ("radiant sunrise over an empty garden with an open tomb, "
                "joyful dawn light")
    if "semana santa" in t or "semana mayor" in t:
        return ("solemn hilltop with three crosses at dusk, deep blue sky")
    # Tiempo ordinario (por defecto): familia contemplando la creación
    return ("a family seen from behind watching the sunrise over a calm "
            "lake between mountains, a simple wooden cross on the right")


def _prompt_ia(motivo: str, temporada: str) -> str:
    escena = _escena_por_temporada(temporada)
    return (
        f"Photograph, cinematic devotional scene: {escena}, theme of "
        f"{motivo or 'faith'}. Deep blue starry sky in the upper half, warm "
        "golden light at the horizon, reverent and serene mood, natural "
        "photo, shallow depth of field, vertical composition. Absolutely no "
        "typography, no words, no letters, no caption, no poster, no logo, "
        "no watermark."
    )


def generar_arte_ia(motivo: str, temporada: str, semilla: int,
                    intentos: int = 3) -> Image.Image | None:
    """Descarga una escena fotográfica gratis (Pollinations) para la tarjeta.

    Servicio sin clave con límite de ~1 imagen/45 s y errores intermitentes
    (503/402): reintenta con espera. Devuelve None si no hay suerte — el
    llamador se queda con la tarjeta vitral.
    """
    from urllib.parse import quote

    # Pollinations valida seed <= 2^31-1 (si no: HTTP 400 "Too big").
    semilla = int(semilla) % 2147483648
    url = ("https://image.pollinations.ai/prompt/"
           + quote(_prompt_ia(motivo, temporada))
           + f"?width=1080&height=1350&nologo=true&model=flux&seed={semilla}")
    for i in range(intentos):
        try:
            r = requests.get(url, timeout=150)
            tipo = r.headers.get("content-type", "")
            if r.ok and tipo.startswith("image") and len(r.content) > 20000:
                img = Image.open(io.BytesIO(r.content)).convert("RGB")
                log(f"[ia] escena lista ({img.size[0]}×{img.size[1]}, "
                    f"intento {i + 1})")
                return img
            log(f"[ia] intento {i + 1}: HTTP {r.status_code} ({tipo or 'sin tipo'})")
        except Exception as e:
            log(f"[ia] intento {i + 1}: {e}")
        if i < intentos - 1:
            time.sleep(50)   # el servicio pide ~45 s entre imágenes
    log("[ia] sin escena disponible; se usa la tarjeta vitral")
    return None


def _sanear_svg(svg: str) -> str:
    """Repara el defecto frecuente de Gemini: 'fx="50%50"' → 'fx="50%"'.

    cairosvg lanza `ValueError: could not convert string to float: '50%50'`
    y tumbaía el run entero. Un porcentaje jamás va seguido de más dígitos.
    """
    svg = re.sub(r"(\d+(?:\.\d+)?)%+(?:\d+(?:\.\d+)?)+", r"\1%", svg)
    return re.sub(r"%{2,}", "%", svg)


def renderizar_svg(svg: str, respaldo: str | None = None) -> Image.Image:
    """Rasteriza el SVG; si truena, repara los porcentajes malformados típicos
    de Gemini (p. ej. fx="50%50") y, como último recurso, usa `respaldo`."""
    intentos = [svg]
    limpio = _sanear_svg(svg)
    if limpio != svg:
        intentos.append(limpio)
    if respaldo:
        intentos.append(respaldo)
    ultimo = None
    for i, candidato in enumerate(intentos):
        try:
            png = cairosvg.svg2png(bytestring=candidato.encode("utf-8"),
                                   output_width=ANCHO, background_color="white")
            if i:
                log(f"[svg] renderizado tras sanitizar (intento {i + 1})")
            return Image.open(io.BytesIO(png)).convert("RGB")
        except Exception as e:
            ultimo = e
            log(f"[svg] render falló ({e}); intento {i + 1}/{len(intentos)}")
    raise RuntimeError(f"SVG irrenderizable: {ultimo}")


# -------------------------------------------------------------- composición
def _dibujar_centrado(draw, texto, font, y, fill, ancho_max, alto_max=None,
                      interlineado=1.3, ancho=ANCHO):
    """Escribe texto centrado con salto de línea y lo devuelve en `y` final.

    interlineado: factor sobre el tamaño de fuente (1.25–1.4 pide la guía).
    alto_max: recorta si no cabe en el espacio disponible.
    """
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
    alto_linea = max((bbox[3] - bbox[1]) + 6, int(font.size * interlineado))
    if alto_max and len(lineas) * alto_linea > alto_max:
        lineas = lineas[: max(1, int(alto_max // alto_linea))]
    for linea in lineas:
        w = draw.textlength(linea, font=font)
        draw.text(((ancho - w) / 2, y), linea, font=font, fill=fill)
        y += alto_linea
    return y


def _separador(draw, y: float, ancho: int = ANCHO) -> None:
    """Línea fina y discreta con un pequeño acento dorado al centro."""
    largo, cx = 360, ancho / 2
    draw.line([(cx - largo / 2, y), (cx + largo / 2, y)], fill=(228, 231, 235), width=2)
    seg, x = 26, cx - (3 * 26 + 2 * 5) / 2
    for color in ((184, 134, 11), (212, 175, 55), (184, 134, 11)):  # dorados
        draw.line([(x, y), (x + seg, y)], fill=color, width=3)
        x += seg + 5


def _fuente_corazon(tam: int):
    """Fuente con glifo ♥ (Lato no lo incluye). DejaVu viene en los runners."""
    for ruta in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
    ):
        if os.path.exists(ruta):
            try:
                return ImageFont.truetype(ruta, tam)
            except Exception:
                continue
    return None


def componer_imagen(img: Image.Image, datos: dict, ancho: int = ANCHO,
                    alto: int = ALTO, banda: int = BANDA_Y) -> Image.Image:
    """Tarjeta devocional: arte ilustrado arriba + texto con jerarquía definida.

    Jerarquía (lienzo 1080×1350): saludo 54 seminegrita · mensaje 34 regular
    (25–40 palabras, interlineado 1.32) · cita 28 y fecha 26 · pie itálico 22.
    ancho/alto/banda permiten la variante Pinterest (1000×1500) sin distorsión:
    el arte se escala por ancho y se pega arriba, la banda blanca cubre el resto.
    """
    if img.size != (ancho, alto):
        # Escala por ancho conservando proporción y ancla arriba; si sobra alto
        # (lienzo más alto que el arte), el resto lo rellena la banda blanca.
        nuevo_alto = round(img.height * ancho / img.width)
        img = img.resize((ancho, nuevo_alto))
        fondo = Image.new("RGB", (ancho, alto), "#ffffff")
        fondo.paste(img, (0, 0))
        img = fondo
    else:
        img = img.copy()  # no mutar el arte original (se reutiliza para el pin)
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, banda, ancho, alto], fill="#ffffff")

    margen = 70
    ancho_max = ancho - 2 * margen
    y = banda + 46

    font_saludo = ImageFont.truetype(str(FUENTE_SEMIBOLD), 54)
    font_mensaje = ImageFont.truetype(str(FUENTE), 34)
    font_cita = ImageFont.truetype(str(FUENTE), 28)
    font_ref = ImageFont.truetype(str(FUENTE), 25)
    font_fecha = ImageFont.truetype(str(FUENTE), 26)
    font_pie = ImageFont.truetype(str(FUENTE_ITALIC), 22)

    # 1) Título o saludo (52–60 px, seminegrita); 2 líneas si no cabe en una
    saludo = datos.get("saludo") or "Buenos días familia y amigos"
    y = _dibujar_centrado(draw, saludo, font_saludo, y, (31, 41, 55),
                          ancho_max, alto_max=150, interlineado=1.15,
                          ancho=ancho)
    y += 14
    _separador(draw, y, ancho)
    y += 26

    # 2) Mensaje principal (32–38 px, 25–40 palabras, interlineado 1.25–1.4)
    mensaje = (datos.get("mensaje") or datos.get("frase") or "").strip()
    y = _dibujar_centrado(draw, mensaje, font_mensaje, y, (55, 65, 81),
                          ancho_max, alto_max=226, interlineado=1.32, ancho=ancho)
    y += 16
    _separador(draw, y, ancho)
    y += 24

    # 3) Cita bíblica (26–30 px) y referencia
    frase = (datos.get("frase") or "").strip()
    if frase:
        y = _dibujar_centrado(draw, f"«{frase}»", font_cita, y, (75, 85, 99),
                              ancho_max, alto_max=76, interlineado=1.3, ancho=ancho)
    referencia = (datos.get("referencia") or "").strip()
    if referencia:
        y = _dibujar_centrado(draw, referencia, font_ref, y, (107, 114, 128),
                              ancho_max, interlineado=1.25, ancho=ancho)
    y += 8

    # 4) Fecha (26–30 px)
    y = _dibujar_centrado(draw, datos.get("fecha_larga", ""), font_fecha,
                          y, (156, 163, 175), ancho_max, interlineado=1.2, ancho=ancho)

    # 5) Pie en dos líneas: invitación al canal (♥ con fuente que sí lo tiene)
    font_corazon = _fuente_corazon(20)
    relleno = (100, 110, 125)
    y_pie = alto - 122
    partes = ["Únete a mi canal católico ", "♥"]
    w1 = sum(draw.textlength(t, font=(font_corazon if t == "♥" else font_pie))
             for t in partes)
    x = (ancho - w1) / 2
    for t in partes:
        f = font_corazon if t == "♥" else font_pie
        draw.text((x, y_pie + (1 if t == "♥" else 0)), t, font=f, fill=relleno)
        x += draw.textlength(t, font=f)
    linea2 = "Un paso diario con Jesús · WhatsApp y Telegram"
    w2 = draw.textlength(linea2, font=font_pie)
    draw.text(((ancho - w2) / 2, y_pie + 30), linea2, font=font_pie,
              fill=relleno)
    # 6) Contador del proyecto: "Día N" (ver scripts/contador.py)
    dia_n = datos.get("dia_n")
    if dia_n:
        linea3 = f"Día {dia_n} compartiendo la Palabra"
        w3 = draw.textlength(linea3, font=font_pie)
        draw.text(((ancho - w3) / 2, y_pie + 60), linea3, font=font_pie,
                  fill=(76, 86, 100))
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
    hoy = datetime.now(TZ).date()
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
                (carpeta / f"{t}_ia.png").unlink(missing_ok=True)
        if edad > HISTORIA_DIAS_JPG:
            for t in TIPOS:
                (carpeta / f"{t}.jpg").unlink(missing_ok=True)
                (carpeta / f"{t}_ia.jpg").unlink(missing_ok=True)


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
        img = renderizar_svg(svg, respaldo=_svg_respaldario(color_hex))
        datos = {
            "saludo": ENCABEZADO,
            "mensaje": texto.get("tarjeta") or texto["frase"],
            "frase": texto["frase"],
            "referencia": texto["referencia"],
            "fecha_larga": fecha_larga,
            "dia_n": contador.dia_n(date.fromisoformat(fecha)),
        }
        final = componer_imagen(img, datos)

        final.save(carpeta / f"{tipo}.png", optimize=True)
        final.save(carpeta / f"{tipo}.jpg", quality=82, optimize=True)
        (carpeta / f"{tipo}.svg").write_text(svg, encoding="utf-8")

        # Variante IA: fondo fotográfico gratis (Pollinations) que se elige
        # al aprobar en revisar.html. Si el servicio no responde, la tarjeta
        # se queda solo con el vitral (el saludo nunca se queda sin imagen).
        ia_ok = False
        try:
            semilla = int(hashlib.md5(f"{fecha}{tipo}".encode()).hexdigest()[:8], 16)
            arte_ia = generar_arte_ia(texto.get("motivo", "fe"),
                                     lecturas.get("temporada", ""), semilla)
            if arte_ia is not None:
                final_ia = componer_imagen(arte_ia, datos)
                final_ia.save(carpeta / f"{tipo}_ia.png", optimize=True)
                final_ia.save(carpeta / f"{tipo}_ia.jpg", quality=82, optimize=True)
                ia_ok = True
        except Exception as e:
            log(f"[main] {tipo}: variante IA falló ({e}); se omite")

        if tipo == "evangelio":
            # Variante Pinterest (1000×1500): segundo pin del día.
            pin = componer_imagen(img, datos, ancho=ANCHO_PIN,
                                  alto=ALTO_PIN, banda=BANDA_PIN)
            pin.save(carpeta / f"{tipo}-pinterest.png", optimize=True)

        mensajes.append({
            "fecha": fecha,
            "tipo": tipo,
            "encabezado": ENCABEZADO,
            "cuerpo": texto["cuerpo"],
            "cierre": CIERRE,
            "referencia": texto["referencia"],
            "frase": texto["frase"],
            "tarjeta": datos["mensaje"],
            "fuente": lectura["texto"],
            "motivo": texto.get("motivo", ""),
            "celebracion": lecturas.get("celebracion", ""),
            "imagen": f"historial/{fecha}/{tipo}.png",
            "jpg": f"historial/{fecha}/{tipo}.jpg",
            "svg": f"historial/{fecha}/{tipo}.svg",
            "ia": f"historial/{fecha}/{tipo}_ia.jpg" if ia_ok else "",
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
