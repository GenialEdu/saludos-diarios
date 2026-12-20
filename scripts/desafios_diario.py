#!/usr/bin/env python3
"""Envía el desafío del día de Adviento/Cuaresma/Semana Santa a suscriptores.

- Lee los challenges directamente de docs/adviento.html, docs/cuaresma.html y
  docs/semanasanta.html (misma fuente que las páginas web; sin duplicación).
- Adviento: busca el challenge cuya fecha [mes, día] coincide con hoy.
- Cuaresma: calcula el Miércoles de Ceniza con computus (Pascua) y toma
  el challenge de índice (hoy - ceniza).
- Semana Santa: challenge con `offset` = (hoy - Domingo de Pascua), de -7 a 0.
  El Domingo de Ramos es a la vez el día 40 de Cuaresma y el día 1 de
  Semana Santa: ese día salen LOS DOS desafíos (cada uno a sus suscriptores).
- Tiempo Ordinario: reto del día leído de docs/tiempo-ordinario.json (lo
  genera scripts/desafios_ordinario.py cada mañana con el Evangelio del día).
  En Adviento/Cuaresma/Semana Santa ese archivo solo trae un marcador con
  enlace a la página de la temporada, así que no se duplica el mensaje.
- Suscripciones en `preferencias` con clave `desafio_{chat_id}` y valor
  JSON como {"adviento": true, "cuaresma": true, "semanasanta": true,
  "ordinario": true}. Dos formas más de estar suscrito:
  - "liturgico": secuencia continua (comando /liturgico) — el desafío de
    cualquier temporada, sin cambiar nada cuando una termina y empieza otra;
  - "fin_temporada": "YYYY-MM-DD" tope pedido con /fin_temporada; pasado
    ese día las suscripciones se dan de bajas solas (_limpiar_vencidos).
- Envío: SIEMPRE al canal (para revisión) + en privado a cada suscriptor
  activo de ese desafío.
- Guardia anti-reenvío: `preferencias.clave = desafio_ultimo` guarda qué se
  envió hoy, para que un segundo disparo (cron externo + cron de GitHub)
  no repita mensajes.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from desafios_imagen import (ANCHO_PIN, ALTO_PIN, generar_imagen,
                             limpiar_imagenes)

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

BASE = Path(__file__).resolve().parent.parent
PAGINA_ADVIENTO = BASE / "docs" / "adviento.html"
PAGINA_CUARESMA = BASE / "docs" / "cuaresma.html"
PAGINA_SEMANASANTA = BASE / "docs" / "semanasanta.html"
JSON_ORDINARIO = BASE / "docs" / "tiempo-ordinario.json"
CARPETA_IMAGENES = BASE / "docs" / "desafios"
SITE = "https://genialedu.github.io/saludos-diarios"

CLAVE_ULTIMO = "desafio_ultimo"  # estado de envíos de hoy (guardia anti-duplicados)

# flags de suscripción que viven en preferencias.desafio_{chat_id}
CLAVES_DESAFIO = ("adviento", "cuaresma", "semanasanta", "ordinario")
CLAVE_LITURGICO = "liturgico"      # secuencia continua: todo el año
CLAVE_FIN = "fin_temporada"        # fecha tope pedida con /fin_temporada

# tipo -> (nombre para mostrar, emoji, página)
TIPOS_DESAFIO = {
    "adviento": ("Adviento", "🕯️", f"{SITE}/adviento.html"),
    "cuaresma": ("Cuaresma", "🌿", f"{SITE}/cuaresma.html"),
    "semanasanta": ("Semana Santa", "✝️", f"{SITE}/semanasanta.html"),
    "ordinario": ("Tiempo Ordinario", "📅", f"{SITE}/tiempo-ordinario.html"),
}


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


def temporada_de(f: date) -> tuple[str, str | None]:
    """(etiqueta, página) de una fecha.

    `pagina` es None cuando el día NO tiene checklist propia (esas temporadas
    se cubren con un reto generado en scripts/desafios_ordinario.py).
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


def fin_temporada(f: date) -> date:
    """Último día en que se envía el desafío de la temporada en curso.

    Se usa para la suscripción `/fin_temporada`: el alta sigue viva hasta
    esa fecha y a partir del día siguiente se da de baja sola.

    Caso especial: el Domingo de Ramos es a la vez día 40 de Cuaresma y día 1
    de Semana Santa, así que durante Cuaresma se incluye hasta Ramos.
    """
    etiqueta, _ = temporada_de(f)
    d = f
    for _ in range(400):
        d += timedelta(days=1)
        et, _ = temporada_de(d)
        if et == etiqueta:
            continue
        if etiqueta == "cuaresma" and et == "semanasanta" \
                and (d - miercoles_ceniza(f.year)).days < 40:
            continue  # Domingo de Ramos: último día de la checklist de Cuaresma
        return d - timedelta(days=1)
    return d


def desafios_hoy(hoy: date) -> list[tuple[str, dict, int]]:
    """Retos del día: puede haber DOS (Ramos: último de Cuaresma + 1º de Semana Santa)."""
    encontrados: list[tuple[str, dict, int]] = []

    # Adviento: fecha fija [mes, día] en el challenge
    for idx, ch in enumerate(cargar_challenges(PAGINA_ADVIENTO)):
        f = ch.get("date")
        if isinstance(f, list) and len(f) == 2 and f[0] == hoy.month and f[1] == hoy.day:
            encontrados.append(("adviento", ch, idx))
            break

    # Cuaresma: índice = días desde el Miércoles de Ceniza
    challenges = cargar_challenges(PAGINA_CUARESMA)
    if challenges:
        ceniza = miercoles_ceniza(hoy.year)
        n = (hoy - ceniza).days
        if 0 <= n < len(challenges):
            encontrados.append(("cuaresma", challenges[n], n))

    # Semana Santa: offset respecto al Domingo de Pascua (-7 … 0)
    sem = cargar_challenges(PAGINA_SEMANASANTA)
    if sem:
        n = (hoy - pascua(hoy.year)).days
        for idx, ch in enumerate(sem):
            if ch.get("offset") == n:
                encontrados.append(("semanasanta", ch, idx))
                break

    # Tiempo Ordinario (y fiestas sin página propia): reto del JSON
    ord_ = reto_ordinario(hoy)
    if ord_:
        encontrados.append(ord_)

    return encontrados


def reto_ordinario(hoy: date) -> tuple[str, dict, int] | None:
    """Reto de tiempo ordinario del día, leído de tiempo-ordinario.json.

    Devuelve None si el día no tiene reto propio (Adviento, Cuaresma y
    Semana Santa guardan ahí un marcador con enlace a su checklist).
    """
    try:
        datos = json.loads(JSON_ORDINARIO.read_text(encoding="utf-8"))
        reto = (datos.get("retos") or {}).get(hoy.isoformat())
    except Exception as e:
        log(f"[desafios] no se pudo leer {JSON_ORDINARIO.name}: {e}")
        return None
    if not isinstance(reto, dict) or reto.get("tipo") != "reto":
        return None
    ch = dict(reto)
    ch["fecha"] = hoy.isoformat()
    return ("ordinario", ch, 0)


def desafio_hoy(hoy: date) -> tuple[str, dict, int] | None:
    """Compatibilidad: primer desafío del día, si lo hay."""
    res = desafios_hoy(hoy)
    return res[0] if res else None


# ------------------------------------------------------------------ envío
def suscripcion_activa(estado: dict, tipo: str, fecha: str) -> bool:
    """¿Este suscriptor debe recibir el desafío `tipo` en `fecha`?

    - `fin_temporada` (pedido con /fin_temporada): pasado ese día, nada llega.
    - `liturgico`: secuencia continua — el desafío de CUALQUIER temporada.
    - si no, el flag propio del tipo (adviento/cuaresma/semanasanta/ordinario).
    """
    fin = str(estado.get(CLAVE_FIN) or "")
    if fin and fecha and fecha > fin:
        return False
    if estado.get(CLAVE_LITURGICO):
        return True
    return bool(estado.get(tipo))


def _guardar_suscripcion(clave: str, estado: dict) -> None:
    if not (SUPABASE_URL and SUPABASE_KEY):
        return
    try:
        requests.post(
            f"{SUPABASE_URL}/rest/v1/preferencias",
            headers={**headers(),
                     "Prefer": "return=minimal, resolution=merge-duplicates"},
            params={"on_conflict": "clave"},
            json={"clave": clave, "valor": json.dumps(estado)},
            timeout=30)
    except Exception as e:
        log(f"[desafios] no se pudo actualizar {clave}: {e}")


def _limpiar_vencidos(filas: list[dict], fecha: str) -> None:
    """Da de baja solo a quien pidió `/fin_temporada` y ya pasó esa fecha."""
    if not fecha:
        return
    for row in filas:
        try:
            estado = json.loads(row.get("valor") or "{}")
        except Exception:
            continue
        fin = str(estado.get(CLAVE_FIN) or "")
        if not fin or fecha <= fin:
            continue
        if not (estado.get(CLAVE_LITURGICO)
                or any(estado.get(k) for k in CLAVES_DESAFIO)):
            continue  # ya estaba inactiva: nada que limpiar
        nuevo = dict(estado)
        nuevo.pop(CLAVE_FIN, None)
        for k in CLAVES_DESAFIO + (CLAVE_LITURGICO,):
            if k in nuevo:
                nuevo[k] = False
        log(f"[desafios] fin de temporada cumplido ({fin}); "
            f"baja automática de {row.get('clave')}")
        _guardar_suscripcion(str(row.get("clave", "")), nuevo)


def suscriptores_de(tipo: str, fecha: str = "") -> list[int]:
    """chat_ids con suscripción activa a ese desafío en `fecha`."""
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/preferencias?clave=like.desafio_*&select=clave,valor",
            headers=headers(), timeout=30)
        r.raise_for_status()
    except Exception as e:
        log(f"[desafios] error leyendo suscripciones: {e}")
        return []
    filas = r.json()
    _limpiar_vencidos(filas, fecha)
    chats = []
    for row in filas:
        try:
            estado = json.loads(row["valor"] or "{}")
            if suscripcion_activa(estado, tipo, fecha):
                chats.append(int(row["clave"].split("_", 1)[1]))
        except Exception:
            continue
    return chats


def _fecha_larga(iso: str) -> str:
    try:
        d = datetime.strptime(iso, "%Y-%m-%d")
    except ValueError:
        return iso
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio",
             "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
    dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    return f"{dias[d.weekday()]}, {d.day} de {meses[d.month - 1]}"


def formatear(tipo: str, ch: dict, idx: int) -> str:
    nombre, emoji, pagina = TIPOS_DESAFIO.get(tipo, (tipo, "🔔", SITE))
    if tipo == "ordinario":
        cabecera = (f"{emoji} <b>Desafío de {nombre} · "
                    f"{_fecha_larga(str(ch.get('fecha', '')))}</b>")
    elif tipo == "semanasanta":
        # El título ya trae el día ("Domingo de Ramos", "Viernes Santo"…)
        cabecera = f"{emoji} <b>Desafío de Semana Santa · {ch.get('title', '')}</b>"
    else:
        cabecera = f"{emoji} <b>Desafío de {nombre} · día {idx + 1}</b>"
    lineas = [
        cabecera,
        "",
        f"<b>{ch.get('icon', '')} {ch.get('title', '')}</b>",
        "",
        f"📜 {ch.get('original', '')}",
        "",
        f"🤲 {ch.get('explanation', '')}",
        "",
    ]
    if ch.get("referencia"):
        lineas += [f"📖 Evangelio del día: {ch['referencia']}", ""]
    lineas += [
        f"✅ Marca tu progreso: {pagina}",
        "",
        "— Hecho con fe por ♥ JJ Genial Labs",
    ]
    return "\n".join(lineas)


def enviar_telegram(chat_id: str | int, texto: str,
                    imagen: Path | None = None) -> bool:
    if not TELEGRAM_TOKEN:
        log("[desafios] falta TELEGRAM_BOT_TOKEN")
        return False

    # 1) Tarjeta del desafío con el mensaje completo como pie de foto.
    if imagen and imagen.exists():
        try:
            caption = texto if len(texto) <= 1024 else texto[:1018] + "…"
            with imagen.open("rb") as foto:
                r = requests.post(
                    f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto",
                    data={"chat_id": chat_id, "caption": caption,
                          "parse_mode": "HTML"},
                    files={"photo": (imagen.name, foto, "image/png")},
                    timeout=90)
            if r.ok:
                return True
            log(f"[desafios] sendPhoto a {chat_id} falló: {r.status_code} "
                f"{r.text[:160]}")
        except Exception as e:
            log(f"[desafios] error enviando imagen a {chat_id}: {e}")

    # 2) Respaldo: el mensaje de siempre, sin imagen.
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": chat_id, "text": texto, "parse_mode": "HTML"},
            timeout=30)
        return r.ok
    except Exception as e:
        log(f"[desafios] error enviando a {chat_id}: {e}")
        return False


# ------------------------------------------------------- guardia anti-reenvío
def _envios_de_hoy(fecha: str) -> dict | None:
    """{'canal': [...], 'suscriptores': [...]} enviados hoy.

    Devuelve None si no se pudo CONSULTAR el estado: en ese caso el llamador
    no envía nada (mejor un desafío de más tarde que un duplicado en el canal).
    """
    if not (SUPABASE_URL and SUPABASE_KEY):
        return None
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/preferencias?clave=eq.{CLAVE_ULTIMO}&select=valor",
            headers=headers(), timeout=30)
        if not r.ok:
            log(f"[desafios] estado de envíos ilegible (HTTP {r.status_code})")
            return None
        filas = r.json()
    except Exception as e:
        log(f"[desafios] estado de envíos ilegible: {e}")
        return None
    if not filas:
        return {"canal": [], "suscriptores": []}
    try:
        d = json.loads(filas[0].get("valor") or "{}")
    except Exception:
        return {"canal": [], "suscriptores": []}
    if d.get("fecha") != fecha:
        return {"canal": [], "suscriptores": []}
    return {"canal": list(d.get("canal") or []),
            "suscriptores": list(d.get("suscriptores") or [])}


def _guardar_envio(fecha: str, canal: list[str], suscriptores: list[str]) -> None:
    if not (SUPABASE_URL and SUPABASE_KEY):
        return
    try:
        r = requests.post(
            f"{SUPABASE_URL}/rest/v1/preferencias",
            # resolution=merge-duplicates es lo que hace efectivo on_conflict;
            # return=minimal evita el 409 si el RETURNING no es visible por RLS.
            headers={**headers(),
                     "Prefer": "return=minimal, resolution=merge-duplicates"},
            params={"on_conflict": "clave"},
            json={"clave": CLAVE_ULTIMO,
                  "valor": json.dumps({"fecha": fecha, "canal": canal,
                                       "suscriptores": suscriptores})},
            timeout=30)
        if not r.ok:
            log(f"[desafios] no se pudo guardar el estado de envíos: {r.status_code} "
                f"{r.text[:200]}")
    except Exception as e:
        log(f"[desafios] error guardando estado de envíos: {e}")


def hoy_mx() -> date:
    """Hoy en hora del centro de México (los runners de CI van en UTC:
    de noche ya es «mañana» en UTC y se enviaba el desafío equivocado)."""
    return datetime.now(ZoneInfo("America/Mexico_City")).date()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fecha", default="",
                        help="fecha YYYY-MM-DD (por defecto, hoy en México)")
    parser.add_argument("--solo-imagen", action="store_true",
                        help="generar las tarjetas sin enviar nada (pruebas locales)")
    args = parser.parse_args()

    hoy = date.fromisoformat(args.fecha) if args.fecha else hoy_mx()
    pendientes = desafios_hoy(hoy)
    if not pendientes:
        log(f"[desafios] {hoy.isoformat()}: sin desafío hoy")
        return 0

    fecha = hoy.isoformat()
    imagenes: dict[str, Path] = {}
    for tipo, ch, _idx in pendientes:
        ruta = CARPETA_IMAGENES / fecha / f"{tipo}.png"
        ruta_pin = CARPETA_IMAGENES / fecha / f"{tipo}-pinterest.png"
        try:
            imagenes[tipo] = generar_imagen(fecha, ch, ruta, tipo)
            log(f"[desafios] tarjeta {tipo}: {ruta}")
        except Exception as e:
            log(f"[desafios] no se pudo generar la imagen de {tipo}: {e}; "
                "se enviará solo texto")
        # Variante Pinterest (1000 × 1500): solo se sube al sitio para
        # publicarla a mano/API; el envío a Telegram usa la de 4:5.
        try:
            generar_imagen(fecha, ch, ruta_pin, tipo,
                           ancho=ANCHO_PIN, alto=ALTO_PIN)
            log(f"[desafios] tarjeta pinterest {tipo}: {ruta_pin}")
        except Exception as e:
            log(f"[desafios] no se pudo generar la variante pinterest de "
                f"{tipo}: {e}")
    limpiar_imagenes()

    if args.solo_imagen:
        for tipo, ruta in imagenes.items():
            print(f"{tipo}: {ruta}")
        return 0

    if not all([SUPABASE_URL, SUPABASE_KEY, TELEGRAM_TOKEN]):
        log("[desafios] faltan variables de entorno")
        return 0

    estado = _envios_de_hoy(fecha)
    if estado is None:
        log("[desafios] sin estado verificable; NO se envía nada hoy para evitar duplicados")
        return 0
    enviados_canal = list(estado["canal"])
    enviados_priv = list(estado["suscriptores"])

    for tipo, ch, idx in pendientes:
        texto = formatear(tipo, ch, idx)
        imagen = imagenes.get(tipo)
        log(f"[desafios] {tipo} [{idx}]: {ch.get('title')}")

        # 1. Canal (siempre, para revisión) — salvo que ya se haya enviado hoy
        if tipo in enviados_canal:
            log(f"[desafios] {tipo}: ya enviado hoy al canal, se omite")
        elif TELEGRAM_CHAT_ID and enviar_telegram(TELEGRAM_CHAT_ID, texto, imagen):
            log("[desafios] enviado al canal ✅")
            enviados_canal.append(tipo)
            _guardar_envio(fecha, enviados_canal, enviados_priv)
        else:
            log("[desafios] FALLO envío al canal")

        # 2. Suscriptores del desafío (en privado)
        if tipo in enviados_priv:
            log(f"[desafios] {tipo}: ya enviado hoy a suscriptores, se omite")
            continue
        chats = suscriptores_de(tipo, fecha)
        ok = 0
        for chat in chats:
            if enviar_telegram(chat, texto, imagen):
                ok += 1
            else:
                log(f"[desafios] FALLO suscriptor {chat}")
        enviados_priv.append(tipo)
        _guardar_envio(fecha, enviados_canal, enviados_priv)
        log(f"[desafios] suscriptores {tipo}: {ok}/{len(chats)} ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
