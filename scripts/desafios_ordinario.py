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
  python scripts/desafios_ordinario.py --juzgar              # lista los retos vagos
  python scripts/desafios_ordinario.py --juzgar --arreglar   # los borra para regenerarlos

El juez (--juzgar) detecta explicaciones que quedan en disposición interior o metáfora sin
decir cómo hacerlo ("deja que el Espíritu guíe", "sé eco de la verdad", "renueva tu bautismo").
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from desafios_diario import temporada_de
from generar import (GEMINI_API_KEY, _fecha_larga, _gemini_json, _n_palabras,
                     log, obtener_lecturas)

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
    '- "original": una frase corta y poderosa TOMADA del Evangelio, de 3 a 10 palabras '
    '(si la cita es más larga, recórtala con "…"), sin comillas ni emojis, '
    'con mayúscula inicial y tildes correctas.\n'
    '- "explanation": la acción concreta, en 2 o 3 frases y entre 25 y 45 palabras, que se '
    'pueda vivir HOY en lo individual, en familia y en la sociedad. Sin emojis.\n'
    '  Cada acción debe poder ejecutarse TAL COMO está escrita: di qué hace el lector, con '
    'quién o cómo. Prohibido delegar la acción en Dios ("deja que el Espíritu guíe tus pasos", '
    '"permite que renueve tu bautismo") y prohibido quedarse en metáfora sin su versión '
    'práctica ("sé eco de la verdad", "sé luz", "lleva luz a quienes te rodean"). Si usas una '
    'metáfora, tradúcela de inmediato: "sé luz: pasa hoy una tarde con tu abuelo".\n'
    '- "referencia": la referencia abreviada del Evangelio (ej. "Mt 11, 16-19").\n\n'
    "Fecha: {fecha}\n"
    "Temporada litúrgica: {etiqueta}\n"
    "Evangelio: {evangelio}\n"
)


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
        and 3 <= _n_palabras(original) <= 12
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
            candidato = {
                "fecha": f.isoformat(),
                "tipo": "reto",
                "temporada": etiqueta,
                "icon": str(datos.get("icon", "")).strip(),
                "title": str(datos.get("title", "")).strip(),
                "original": str(datos.get("original", "")).strip().strip('"“”'),
                "explanation": str(datos.get("explanation", "")).strip(),
                "referencia": str(datos.get("referencia", "")).strip(),
            }
            if es_vago(candidato):
                log(f"[ordinario] {f}: reto vago ({intento + 1}/3) "
                    f"«{candidato['title']}»: sin paso práctico verificable")
            else:
                return candidato
        else:
            log(f"[ordinario] {f}: reto inválido ({intento + 1}/3) "
            f"title={datos.get('title')!r} "
            f"original={_n_palabras(str(datos.get('original', '')))}p "
            f"explanation={_n_palabras(str(datos.get('explanation', '')))}p")
        time.sleep(PAUSA_IA)
    return None


# ---------------------------------------------------------------- juez
# El modelo a veces escribe frases bonitas pero sin un paso práctico:
# "deja que el Espíritu Santo guíe", "sé eco de la verdad", "renueva tu bautismo".
# Este juez pide al modelo que marque los retos que no dicen CÓMO hacerlo.
JUZGAR_PROMPT = """\
Eres un editor católico exigente. Revisa esta explicación de un reto diario y decide si es VAGA.
Marca {{"vaga": true}} si ocurre ALGUNO de estos casos:
(a) delega la acción en Dios sin traducirla en algo que TÚ hagas hoy: "deja que el Espíritu
    Santo guíe tus pasos", "deja que el Espíritu renueve tu bautismo", "permite que Dios hable
    a través de ti" — si después no aparece el equivalente práctico de esa misma acción;
(b) usa una metáfora sin decir cómo se hace: "sé eco de la verdad", "sé luz",
    "lleva luz a quienes te rodean", "sé un instrumento de paz", "seremos camilla";
(c) toda la explicación es disposición interior, sin ninguna acción nombrada.
Marca {{"vaga": false}} si TODAS las acciones son ejecutables tal como están escritas, por breves
que sean: "comparte una palabra de aliento", "ayuda a cargar los problemas de un familiar",
"ofrece una sonrisa", "orar en familia", "acudir al templo", "pide perdón", "escribe a alguien",
"escucha con paciencia", "agradece en tu hogar". Que una frase metafórica vaya SEGUIDA de su
versión práctica la salva: "seremos camilla… ayuda a cargar los problemas de un familiar".
Que el reto abra con una disposición no la condena si después nombra acciones concretas.

Devuelve SOLO un objeto JSON: {{"vaga": true}} o {{"vaga": false}}. Nada más.

Fecha: {fecha}
Explicación: {explanation}
"""


def es_vago(reto: dict) -> bool:
    """Pregunta a la IA si la explicación carece de un paso práctico verificable."""
    if not GEMINI_API_KEY:
        return False  # sin clave no juzgamos; el resto de la validación sigue igual
    res = _gemini_json(JUZGAR_PROMPT.format(
        fecha=reto.get("fecha", ""), explanation=reto.get("explanation", "")),
        temperatura=0.0)  # veredicto estable, sin azar
    if not res:
        # sin veredicto no bloqueamos: el resto de la validación ya pasó
        log(f"[ordinario] {reto.get('fecha', '?')}: el juez no respondió (se acepta el reto)")
        return False
    return bool(res.get("vaga"))


def juzgar(accion: str = "reportar") -> int:
    """Revisa todos los retos ya guardados y reporta los vagos.
    Con --arreglar los borra para que la siguiente corrida los regenere."""
    datos = cargar()
    retos = datos["retos"]
    fechas = sorted(k for k, v in retos.items() if v.get("tipo") == "reto")

    vivos = []
    for s in fechas:
        reto = dict(retos[s])
        reto["fecha"] = s
        if es_vago(reto):
            vivos.append(s)
            print(f"VAGO  {s}  «{reto['title']}»")
            print(f"      {reto['explanation']}")

    print(f"\n[ordinario] juzgar: {len(vivos)} de {len(fechas)} retos son vagos.")
    if vivos and accion == "arreglar":
        for s in vivos:
            del retos[s]
        guardar(datos)
        print(f"[ordinario] borrados {len(vivos)} retos vagos; "
              "la siguiente corrida los regenera")
    elif vivos:
        print("[ordinario] usa --arreglar para borrarlos y regenerarlos")
    return len(vivos)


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


def hoy_mx() -> date:
    """Hoy en hora del centro de México (los runners de CI van en UTC)."""
    return datetime.now(ZoneInfo("America/Mexico_City")).date()


# ---------------------------------------------------------------- main
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--desde", default="")
    parser.add_argument("--hasta", default="")
    parser.add_argument("--juzgar", action="store_true",
                        help="revisa los retos ya guardados y lista los vagos")
    parser.add_argument("--arreglar", action="store_true",
                        help="con --juzgar: borra los vagos para regenerarlos")
    args = parser.parse_args()

    if args.juzgar:
        juzgar("arreglar" if args.arreglar else "reportar")
        return 0

    hoy = hoy_mx()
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
