#!/usr/bin/env python3
"""Envía el desafío del día de Adviento/Cuaresma a suscriptores.

- Lee los challenges directamente de docs/adviento.html y docs/cuaresma.html
  (misma fuente que las páginas web; no hay duplicación de datos).
- Adviento: busca el challenge cuya fecha [mes, día] coincide con hoy.
- Cuaresma: calcula el Miércoles de Ceniza con computus (Pascua) y toma
  el challenge de índice (hoy - ceniza).
- Suscripciones en `preferencias` con clave `desafio_{chat_id}` y valor
  JSON como {"adviento": true, "cuaresma": true}.
- Envío: SIEMPRE al canal (para revisión) + en privado a cada suscriptor
  activo de ese desafío.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

BASE = Path(__file__).resolve().parent.parent
PAGINA_ADVIENTO = BASE / "docs" / "adviento.html"
PAGINA_CUARESMA = BASE / "docs" / "cuaresma.html"
SITE = "https://genialedu.github.io/saludos-diarios"


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def headers() -> dict:
    return {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}


# ------------------------------------------------------------------ parsers
def _extraer_array(texto: str, marca: str) -> str:
    """Extrae el bloque [...] que sigue a `marca`, respetando strings."""
    i = texto.find(marca)
    if i < 0:
        return ""
    i += len(marca) - 1  # apuntar al '[' inicial para incluirlo
    nivel, en_string, comilla, escapado = 0, False, "", False
    for j in range(i, len(texto)):
        ch = texto[j]
        if en_string:
            if escapado:
                escapado = False
            elif ch == "\\":
                escapado = True
            elif ch == comilla:
                en_string = False
            continue
        if ch in "\"'":
            en_string, comilla = True, ch
        elif ch == "[":
            nivel += 1
        elif ch == "]":
            nivel -= 1
            if nivel == 0:
                return texto[i:j + 1]
    return ""


def _js_a_json(bloque: str) -> list:
    """Convierte el array literal de JS (keys sin comillas) a JSON y lo parsea."""
    strings: list[str] = []

    def proteger(m: re.Match) -> str:
        literal = m.group(0)
        try:
            if literal.startswith('"'):
                strings.append(json.loads(literal))
            else:  # comillas simples: escapados mínimos
                strings.append(literal[1:-1].replace("\\'", "'").replace("\\\\", "\\"))
        except Exception:
            strings.append(literal[1:-1])
        return f'"@@S{len(strings) - 1}@@"'

    texto = re.sub(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', proteger, bloque)
    # keys de objeto sin comillas -> con comillas
    texto = re.sub(r'([{,]\s*)([A-Za-z_][A-Za-z0-9_]*)(\s*:)', r'\1"\2"\3', texto)
    # trailing commas
    texto = re.sub(r',(\s*[}\]])', r'\1', texto)
    datos = json.loads(texto)

    def restaurar(x):
        if isinstance(x, str):
            for idx, s in enumerate(strings):
                x = x.replace(f"@@S{idx}@@", s)
            return x
        if isinstance(x, list):
            return [restaurar(i) for i in x]
        if isinstance(x, dict):
            return {k: restaurar(v) for k, v in x.items()}
        return x

    return restaurar(datos)


def cargar_challenges(ruta: Path) -> list[dict]:
    try:
        bloque = _extraer_array(ruta.read_text(encoding="utf-8"), "const challenges = [")
        if not bloque:
            log(f"[desafios] no se encontró el array en {ruta.name}")
            return []
        return _js_a_json(bloque)
    except Exception as e:
        log(f"[desafios] error parseando {ruta.name}: {e}")
        return []


# ------------------------------------------------------------------ fechas
def pascua(year: int) -> date:
    """Domingo de Pascua (algoritmo Meeus/Jones/Butcher)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, mes, dia)


def miercoles_ceniza(year: int) -> date:
    return pascua(year) - timedelta(days=46)


def desafio_hoy(hoy: date) -> tuple[str, dict, int] | None:
    """Devuelve (tipo, challenge, índice) del día, o None si no hay desafío hoy."""
    # Adviento: fecha fija [mes, día] en el challenge
    for idx, ch in enumerate(cargar_challenges(PAGINA_ADVIENTO)):
        f = ch.get("date")
        if isinstance(f, list) and len(f) == 2 and f[0] == hoy.month and f[1] == hoy.day:
            return "adviento", ch, idx

    # Cuaresma: índice = días desde el Miércoles de Ceniza
    challenges = cargar_challenges(PAGINA_CUARESMA)
    if challenges:
        ceniza = miercoles_ceniza(hoy.year)
        n = (hoy - ceniza).days
        if 0 <= n < len(challenges):
            return "cuaresma", challenges[n], n

    return None


# ------------------------------------------------------------------ envío
def suscriptores_de(tipo: str) -> list[int]:
    """chat_ids con suscripción activa a ese desafío."""
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/preferencias?clave=like.desafio_*&select=clave,valor",
            headers=headers(), timeout=30)
        r.raise_for_status()
    except Exception as e:
        log(f"[desafios] error leyendo suscripciones: {e}")
        return []
    chats = []
    for row in r.json():
        try:
            estado = json.loads(row["valor"] or "{}")
            if estado.get(tipo):
                chats.append(int(row["clave"].split("_", 1)[1]))
        except Exception:
            continue
    return chats


def formatear(tipo: str, ch: dict, idx: int) -> str:
    nombre = "Adviento" if tipo == "adviento" else "Cuaresma"
    emoji = "🕯️" if tipo == "adviento" else "🌿"
    pagina = f"{SITE}/{tipo}.html"
    lineas = [
        f"{emoji} <b>Desafío de {nombre} · día {idx + 1}</b>",
        "",
        f"<b>{ch.get('icon', '')} {ch.get('title', '')}</b>",
        "",
        f"📜 {ch.get('original', '')}",
        "",
        f"🤲 {ch.get('explanation', '')}",
        "",
        f"✅ Marca tu progreso: {pagina}",
        "",
        "— Hecho con fe por ♥ JJ Genial Labs",
    ]
    return "\n".join(lineas)


def enviar_telegram(chat_id: str | int, texto: str) -> bool:
    if not TELEGRAM_TOKEN:
        log("[desafios] falta TELEGRAM_BOT_TOKEN")
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": chat_id, "text": texto, "parse_mode": "HTML"},
            timeout=30)
        return r.ok
    except Exception as e:
        log(f"[desafios] error enviando a {chat_id}: {e}")
        return False


def main() -> int:
    if not all([SUPABASE_URL, SUPABASE_KEY, TELEGRAM_TOKEN]):
        log("[desafios] faltan variables de entorno")
        return 0

    hoy = date.today()
    resultado = desafio_hoy(hoy)
    if not resultado:
        log(f"[desafios] {hoy.isoformat()}: sin desafío hoy")
        return 0
    tipo, ch, idx = resultado
    texto = formatear(tipo, ch, idx)
    log(f"[desafios] {tipo} día {idx + 1}: {ch.get('title')}")

    # 1. Canal (siempre, para revisión)
    if TELEGRAM_CHAT_ID and enviar_telegram(TELEGRAM_CHAT_ID, texto):
        log("[desafios] enviado al canal ✅")
    else:
        log("[desafios] FALLO envío al canal")

    # 2. Suscriptores del desafío (en privado)
    chats = suscriptores_de(tipo)
    ok = 0
    for chat in chats:
        if enviar_telegram(chat, texto):
            ok += 1
        else:
            log(f"[desafios] FALLO suscriptor {chat}")
    log(f"[desafios] suscriptores {tipo}: {ok}/{len(chats)} ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
