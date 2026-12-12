#!/usr/bin/env python3
"""Genera los retos diarios de tiempo ordinario (y fiestas sin página propia).

- Ventana: desde (hoy - 7) hasta max(hoy + 7, último reto generado + 1),
  es decir, siempre al menos 7 días por delante y 7 días de historial.
- Las fechas de Adviento, Cuaresma y Semana Santa se guardan como MARCADOR
  (enlace a su página) sin gastar IA: esas temporadas ya tienen su checklist.
- El resto (tiempo ordinario, Navidad, tiempo pascual) se genera con Gemini a
  partir del Evangelio del día.
- Salida: docs/tiempo-ordinario.json, que commitea el workflow diario.

Uso:
  python scripts/desafios_ordinario.py [--desde YYYY-MM-DD] [--hasta YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from desafios_diario import miercoles_ceniza, pascua
from generar import _fecha_larga, _gemini_json, _n_palabras, log, obtener_lecturas

BASE = Path(__file__).resolve().parent.parent
SALIDA = BASE / "docs" / "tiempo-ordinario.json"

RETROCESO = 7  # días hacia atrás que se cubren (historial de la página)
ADELANTO = 7   # días por delante que se mantienen siempre generados
PAUSA_IA = 5   # segundos entre llamadas a la IA (plan gratuito)

NOMBRES = {
    "ordinario": "Tiempo ordinario",
    "navidad": "Tiempo de Navidad",
    "pascua": "Tiempo de Pascua",
    "adviento": "Adviento",
    "cuaresma": "Cuaresma",
    "semanasanta": "Semana Santa",
}

PROMPT = (
    "Eres un sacerdote católico carismático y cercano. A partir del Evangelio del día, "
    "redacta el reto diario de un desafío para la comunidad católica.\n\n"
    "Devuelve SOLO un objeto JSON con estas claves exactas:\n"
    '- "icon": UN solo emoji que represente la acción, sin texto.\n'
    '- "title": un imperativo corto de 1 o 2 palabras (ej. "Perdona", "Sirve", "Confía").\n'
    '- "original": una frase corta y poderosa TOMADA del Evangelio, de 6 a 10 palabras '
    'como máximo (si la cita es más larga, recórtala con "…"), sin comillas ni emojis, '
    'con mayúscula inicial y tildes correctas.\n'
    '- "explanation": la acción concreta, en 2 o 3 frases y entre 25 y 45 palabras, que se '
    'pueda vivir HOY en lo individual, en familia y en la sociedad. Sin emojis.\n'
    '- "referencia": la referencia abreviada del Evangelio (ej. "Mt 11, 16-19").\n\n'
    "Fecha: {fecha}\n"
    "Temporada litúrgica: {etiqueta}\n"
    "Evangelio: {evangelio}\n"
)


# ------------------------------------------------------------- temporada
def temporada_de(f: date) -> tuple[str, str | None]:
    """(etiqueta, página) de una fecha.

    `pagina` es None cuando el día NO tiene checklist propia (esas temporadas
    se cubren con un reto generado aquí).
    """
    if (f.month == 11 and f.day >= 30) or (f.month == 12 and f.day <= 24):
        # Mismas fechas que recorre docs/adviento.html (30 nov – 24 dic).
        return "adviento", "adviento.html"
    if (f.month == 12 and f.day >= 25) or (f.month == 1 and f.day <= 12):
        return "navidad", None
    ceniza, pascua_dia = miercoles_ceniza(f.year), pascua(f.year)
    if ceniza <= f <= pascua_dia - timedelta(days=8):
        return "cuaresma", "cuaresma.html"
    if pascua_dia - timedelta(days=7) <= f <= pascua_dia:
        return "semanasanta", "semanasanta.html"
    if pascua_dia < f <= pascua_dia + timedelta(days=49):
        return "pascua", None
    return "ordinario", None


# ------------------------------------------------------------ generación
def _valido(d: dict) -> bool:
    icon = str(d.get("icon", "")).strip()
    titulo = str(d.get("title", "")).strip()
    original = str(d.get("original", "")).strip().strip('"“”')
    accion = str(d.get("explanation", "")).strip()
    ref = str(d.get("referencia", "")).strip()
    return bool(
        0 < len(icon) <= 8
        and 1 <= len(titulo.split()) <= 3 and len(titulo) <= 32
        and 6 <= _n_palabras(original) <= 12
        and 25 <= _n_palabras(accion) <= 45
        and ref
    )


def generar_reto(f: date, etiqueta: str) -> dict | None:
    """Reto concreto basado en el Evangelio del día (IA). None si falla."""
    lecturas = obtener_lecturas(f.isoformat())
    evangelio = (lecturas.get("evangelio") or {}).get("texto", "")
    if not evangelio:
        log(f"[ordinario] {f}: sin evangelio, se omite")
        return None
    ref = (lecturas.get("evangelio") or {}).get("referencia", "")
    prompt = PROMPT.format(
        fecha=_fecha_larga(f.isoformat()), etiqueta=NOMBRES[etiqueta],
        evangelio=f"({ref}) {evangelio[:2000]}" if ref else evangelio[:2000])
    for intento in range(3):
        datos = _gemini_json(prompt)
        if not datos:
            break
        if _valido(datos):
            return {
                "tipo": "reto",
                "temporada": etiqueta,
                "icon": str(datos.get("icon", "")).strip(),
                "title": str(datos.get("title", "")).strip(),
                "original": str(datos.get("original", "")).strip().strip('"“”'),
                "explanation": str(datos.get("explanation", "")).strip(),
                "referencia": str(datos.get("referencia", "")).strip(),
            }
        log(f"[ordinario] {f}: reto inválido ({intento + 1}/3) "
            f"title={datos.get('title')!r} "
            f"original={_n_palabras(str(datos.get('original', '')))}p "
            f"explanation={_n_palabras(str(datos.get('explanation', '')))}p")
        time.sleep(PAUSA_IA)
    return None


# ------------------------------------------------------------- archivo
def cargar() -> dict:
    try:
        datos = json.loads(SALIDA.read_text(encoding="utf-8"))
        if not isinstance(datos.get("retos"), dict):
            datos["retos"] = {}
        return datos
    except FileNotFoundError:
        return {"inicio": "", "actualizado": "", "retos": {}}
    except Exception as e:
        log(f"[ordinario] no se pudo leer {SALIDA.name}: {e}")
        return {"inicio": "", "actualizado": "", "retos": {}}


def guardar(datos: dict) -> None:
    claves = sorted(datos["retos"])
    datos["inicio"] = claves[0] if claves else ""
    datos["actualizado"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    SALIDA.write_text(json.dumps(datos, ensure_ascii=False, indent=1) + "\n",
                      encoding="utf-8")


# ---------------------------------------------------------------- main
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--desde", default="")
    parser.add_argument("--hasta", default="")
    args = parser.parse_args()

    hoy = date.today()
    datos = cargar()
    retos = datos["retos"]

    desde = date.fromisoformat(args.desde) if args.desde else hoy - timedelta(days=RETROCESO)
    hasta = hoy + timedelta(days=ADELANTO)
    ultimo = max((date.fromisoformat(k) for k in retos), default=None)
    if ultimo and ultimo + timedelta(days=1) > hasta:
        hasta = ultimo + timedelta(days=1)  # no se saltan huecos
    if args.hasta:
        hasta = date.fromisoformat(args.hasta)

    hechos = fallidos = 0
    f = desde
    while f <= hasta:
        clave = f.isoformat()
        if clave in retos:
            f += timedelta(days=1)
            continue
        etiqueta, pagina = temporada_de(f)
        if pagina:
            retos[clave] = {"tipo": "temporada", "temporada": etiqueta,
                            "pagina": pagina, "titulo": NOMBRES[etiqueta]}
            hechos += 1
            log(f"[ordinario] {clave}: marcador -> {NOMBRES[etiqueta]}")
        else:
            reto = generar_reto(f, etiqueta)
            if reto:
                retos[clave] = reto
                hechos += 1
                log(f"[ordinario] {clave}: reto «{reto['title']}» ({etiqueta})")
                time.sleep(PAUSA_IA)
            else:
                fallidos += 1
                log(f"[ordinario] {clave}: NO se generó (se reintentará)")
        f += timedelta(days=1)

    guardar(datos)
    log(f"[ordinario] listo: {hechos} añadidos, {fallidos} pendientes, "
        f"{len(retos)} en total, inicio {datos['inicio']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
