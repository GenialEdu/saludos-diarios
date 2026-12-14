#!/usr/bin/env python3
"""Genera las «Dudas de fe» (apologética) y las programa cada 2 días.

- Banco de preguntas reales de apologética en español (PREGUNTAS), cada una
  con sus palabras clave para buscar material de lectura.
- La respuesta la redacta Gemini con referencia OBLIGATORIA (Catecismo, libro
  bíblico, concilio o documento pontificio) y se valida antes de guardarse.
- «Leer más»: se busca un artículo real en la API pública de
  apologeticacatolica.org (WordPress REST, sin clave, 2586 artículos) y se
  enlaza con atribución. Si no hay nada en español, la duda queda sin fuente.
- Programación: UNA duda cada CADENCIA días, sobre la rejilla que arranca en
  `inicio` (se fija en la primera corrida). El envío lo hace dudas_diario.py.
- Salida: docs/dudas.json, que commitea el workflow dudas.yml.

Uso:
  python scripts/dudas.py [--hasta YYYY-MM-DD] [--cuantas N]

Para añadir preguntas propias sin tocar código, edita scripts/preguntas.txt
(una por línea; instrucciones en scripts/COMO-AGREGAR-PREGUNTAS.txt).
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import requests

# En local la clave vive en ~/.config/opencode/secrets/gemini.key (600);
# en CI llega como variable GEMINI_API_KEY. Debe cargarse ANTES de importar
# generar, porque ese módulo lee la variable al importar.
if not os.environ.get("GEMINI_API_KEY"):
    try:
        _clave = (Path.home() / ".config" / "opencode" / "secrets"
                  / "gemini.key").read_text(encoding="utf-8").strip()
        if _clave:
            os.environ["GEMINI_API_KEY"] = _clave
    except OSError:
        pass

from generar import _gemini_json, _n_palabras, log

BASE = Path(__file__).resolve().parent.parent
SALIDA = BASE / "docs" / "dudas.json"
# Preguntas añadidas a mano (una por línea). Formato y ejemplos:
# scripts/COMO-AGREGAR-PREGUNTAS.txt y la plantilla scripts/preguntas.txt.
PREGUNTAS_TXT = BASE / "scripts" / "preguntas.txt"

CADENCIA = 2    # días entre duda y duda
ADELANTO = 28   # días por delante que se mantienen siempre generados
PAUSA_IA = 5    # segundos entre llamadas a la IA (plan gratuito)
PAUSA_API = 1   # segundos entre búsquedas en la API de lecturas

# API pública de Apologética Católica (WordPress REST, sin autenticación).
API = "https://apologeticacatolica.org/wp-json/wp/v2/posts"

# Prefijos de URL que NO están en español (el sitio es multilingüe).
NO_ESPANOL = {"fr", "pt", "en", "it", "de", "nl", "ru", "pl", "ca", "gl"}

# Marcas que una referencia válida DEBE contener (además de un número).
MARCAS_REF = (
    "CCC", "Catecismo", "Mt", "Mc", "Jn", "Lc", "Hech", "Rom", "Cor", "Gál",
    "Fil", "Col", "Tim", "Heb", "Sant", "Pe", "Ap", "Éx", "Ex", "Sal", "Is",
    "Jer", "Ez", "Dan", "Sir", "Ecl", "Sab", "Concilio", "Vaticano", "Trento",
    "papa", "Papa", "Juan Pablo", "Benedicto", "Francisco", "Pío", "León",
    "Evangelio", "Dei", "Verbum", "Lumen", "Gaudium", "Redemptoris",
    "Código", "Dignitas", "Humanae", "Familiaris",
)

PROMPT = (
    "Eres un sacerdote católico carismático y cercano, experto en apologética "
    "y en explicar la fe con palabras sencillas.\n\n"
    "Responde a esta duda de fe en español de México, con claridad, calma y "
    "sin prisas. Si es una objeción típica de alguien fuera de la Iglesia, "
    "empieza por validar la pregunta y luego explica.\n\n"
    "Devuelve SOLO un objeto JSON con estas claves exactas:\n"
    '- "respuesta": entre 90 y 160 palabras, en 2 o 3 oraciones por párrafo, '
    'con un salto de línea doble (\\n\\n) entre párrafos. Sin emojis, sin '
    'negritas, sin markdown, sin citas textuales largas.\n'
    '- "referencia": la fuente OBLIGATORIA y verificable, con números. Ejemplos: '
    '"CCC 2129-2132; Éx 20, 4-5", "Jn 6, 51-58; Concilio de Trento, Sesión XIII", '
    '"GS 22; Juan Pablo II, Evangelio de la vida".\n'
    '- "tema": una o dos palabras en minúscula (ej. "santos", "eucaristía").\n\n'
    "Duda: {pregunta}\n"
    "Tema sugerido: {tema}\n"
)

# ---------------------------------------------------------------- banco
# Preguntas reales de apologética, en orden mezclado para que el tema no se
# repita seguido. `claves` son los términos de búsqueda en la API de lecturas.
PREGUNTAS: list[dict] = [
    {"tema": "imágenes", "pregunta": "¿Por qué los católicos tienen imágenes si el mandamiento prohíbe las imágenes?",
     "claves": ["imágenes sagradas idolatría", "las sagradas imágenes"]},
    {"tema": "santos", "pregunta": "¿Por qué se rezan a los santos si solo Dios puede ayudarnos?",
     "claves": ["intercesión de los santos", "comunión de los santos"]},
    {"tema": "maría", "pregunta": "¿No es exagerado llamar a María Reina si el único Rey es Cristo?",
     "claves": ["la Virgen María reina", "marianismo"]},
    {"tema": "primado", "pregunta": "¿De dónde sale la autoridad del Papa si Jesús no fundó un cargo así?",
     "claves": ["el primado de Pedro", "pedro papa"]},
    {"tema": "escritura", "pregunta": "¿Cómo sabemos qué libros forman la Biblia y cuáles no?",
     "claves": ["el canon de las escrituras"]},
    {"tema": "eucaristía", "pregunta": "¿La Eucaristía es solo un símbolo de la presencia de Jesús?",
     "claves": ["eucaristía presencia real", "transubstanciación"]},
    {"tema": "penitencia", "pregunta": "¿Por qué confesarse con un sacerdote si solo Dios perdona los pecados?",
     "claves": ["sacramento de la penitencia", "confesión perdón"]},
    {"tema": "salvación", "pregunta": "¿Es la Iglesia católica una religión de obras y no de fe?",
     "claves": ["justificación y salvación", "fe y obras"]},
    {"tema": "purgatorio", "pregunta": "¿Qué es el purgatorio o es algo que la Iglesia inventó después?",
     "claves": ["purgatorio", "escatología muerte"]},
    {"tema": "ciencia", "pregunta": "¿Puede un católico creer en la evolución sin contradecir la fe?",
     "claves": ["fe y ciencia evolución", "creación evolución"]},
    {"tema": "vida", "pregunta": "¿Por qué la Iglesia se opone al aborto en cualquier caso?",
     "claves": ["defensa de la vida aborto"]},
    {"tema": "matrimonio", "pregunta": "¿Se puede divorciar una persona y volverse a casar por la Iglesia?",
     "claves": ["matrimonio anulidad divorcio", "divorcio católico"]},
    {"tema": "ministerio", "pregunta": "¿Por qué no hay mujeres sacerdotes en la Iglesia católica?",
     "claves": ["ministerio ordenado mujeres", "sacerdocio mujeres"]},
    {"tema": "ecumenismo", "pregunta": "¿Los protestantes pueden salvarse si no están en la Iglesia católica?",
     "claves": ["ecumenismo salvación", "salvación fuera de la iglesia"]},
    {"tema": "vaticano ii", "pregunta": "¿Qué fue el Concilio Vaticano II y cambió la doctrina de la Iglesia?",
     "claves": ["concilio vaticano ii"]},
    {"tema": "misericordia", "pregunta": "¿Son las indulgencias una forma de vender el perdón?",
     "claves": ["indulgencias", "jubileo indulgencias"]},
    {"tema": "pecado", "pregunta": "¿Qué diferencia hay entre el pecado mortal y el venial?",
     "claves": ["pecado mortal venial"]},
    {"tema": "preceptos", "pregunta": "¿Es pecado grave faltar a la misa los domingos?",
     "claves": ["preceptos de la iglesia domingo"]},
    {"tema": "celibato", "pregunta": "¿Por qué los sacerdotes católicos no se pueden casar?",
     "claves": ["celibato sacerdotal"]},
    {"tema": "leyendas negras", "pregunta": "¿Es verdad que la Iglesia condenó a Galileo por enseñar que la Tierra gira?",
     "claves": ["galileo iglesia ciencia", "leyendas negras"]},
    {"tema": "leyendas negras", "pregunta": "¿Qué fue la Inquisición y qué tan cruel fue de verdad?",
     "claves": ["inquisición", "leyendas negras"]},
    {"tema": "rosario", "pregunta": "¿No es el rosario rezar la misma cosa una y otra vez sin pensar?",
     "claves": ["el rosario oración"]},
    {"tema": "guadalupe", "pregunta": "¿La Virgen de Guadalupe es un relato o tiene respaldo histórico?",
     "claves": ["virgen de guadalupe", "tepeyac"]},
    {"tema": "comunión de santos", "pregunta": "¿Los muertos nos pueden ver o hablar con ellos es superstición?",
     "claves": ["comunión de los santos difuntos"]},
    {"tema": "teodicea", "pregunta": "¿Cómo se explica el mal y el sufrimiento si Dios es bueno y todopoderoso?",
     "claves": ["problema del mal sufrimiento"]},
    {"tema": "fe y razón", "pregunta": "¿No es la fe ciega, incompatible con la razón y la ciencia?",
     "claves": ["fe y razón"]},
    {"tema": "salvación", "pregunta": "¿Puede salvarse un ateo honesto que nunca conoció a Jesús?",
     "claves": ["ateos salvación"]},
    {"tema": "magisterio", "pregunta": "¿Qué pasa si no estoy de acuerdo con algo que enseña la Iglesia?",
     "claves": ["magisterio infalibilidad"]},
    {"tema": "matrimonio", "pregunta": "¿Por qué la Iglesia se opone a los métodos anticonceptivos artificiales?",
     "claves": ["humanae vitae anticoncepción", "planificación familiar"]},
    {"tema": "sociedad", "pregunta": "¿Debe la Iglesia opinar en política o quedarse en lo espiritual?",
     "claves": ["doctrina social iglesia política"]},
    {"tema": "sacramentos", "pregunta": "¿Qué es la Confirmación y para qué sirve si ya fui bautizado?",
     "claves": ["sacramento de la confirmación"]},
    {"tema": "sacramentos", "pregunta": "¿La unción de los enfermos es solo prepararse para morir?",
     "claves": ["unción de los enfermos"]},
    {"tema": "matrimonio", "pregunta": "¿El matrimonio es un sacramento o solo un contrato civil?",
     "claves": ["matrimonio sacramento"]},
    {"tema": "escatología", "pregunta": "¿La Biblia habla realmente del infierno como lugar de castigo eterno?",
     "claves": ["infierno escritura"]},
    {"tema": "fe", "pregunta": "¿Por qué la Iglesia insiste en que Jesús resucitó corporalmente y no solo en el corazón?",
     "claves": ["resurrección cuerpo"]},
    {"tema": "liturgia", "pregunta": "¿Por qué hay tanto ritual en la misa y no solo orar de corazón?",
     "claves": ["liturgia misa rito"]},
    {"tema": "misas", "pregunta": "¿La misa es un sacrificio? ¿No murió Jesús una sola vez por todos?",
     "claves": ["la misa sacrificio"]},
    {"tema": "pobreza", "pregunta": "¿Cómo justifica la Iglesia tener tanta riqueza y arte?",
     "claves": ["pobreza iglesia riqueza"]},
    {"tema": "crisis", "pregunta": "¿Qué dice la Iglesia ante los casos de abuso sacerdotal?",
     "claves": ["abuso crisis iglesia"]},
    {"tema": "magisterio", "pregunta": "¿Puede la Iglesia equivocarse o cambiar de opinión en algo enseñado antes?",
     "claves": ["infalibilidad magisterio"]},
    {"tema": "bautismo", "pregunta": "¿Qué pasa con los bebés que mueren sin haber sido bautizados?",
     "claves": ["bautismo niños limbo"]},
    {"tema": "ecumenismo", "pregunta": "¿Es válido el bautismo que recibí en otra iglesia cristiana?",
     "claves": ["bautismo ecumenismo validez"]},
    {"tema": "tradición", "pregunta": "¿Por qué la Iglesia sigue la Tradición si Jesús puso todo en la Escritura?",
     "claves": ["escritura y tradición"]},
    {"tema": "domingo", "pregunta": "¿Es verdad que la Iglesia cambió el sábado por el domingo por su propia autoridad?",
     "claves": ["domingo sábado precepto"]},
    {"tema": "escritura", "pregunta": "¿Prohibió la Iglesia católica leer la Biblia durante siglos?",
     "claves": ["biblia lectura iglesia prohibida"]},
    {"tema": "nueva era", "pregunta": "¿Puede un católico leer el horóscopo o consultar a una vidente?",
     "claves": ["la nueva era horóscopo"]},
    {"tema": "vida", "pregunta": "¿Qué enseña la Iglesia sobre la atracción homosexual y el pecado?",
     "claves": ["homosexualidad iglesia"]},
    {"tema": "maría", "pregunta": "¿Los católicos adoramos a María en lugar de adorar solo a Dios?",
     "claves": ["maría advocación hiperdulía"]},
    {"tema": "maría", "pregunta": "¿Puede María interceder por nosotros si también necesita de Jesús?",
     "claves": ["maría intercesión mediadora"]},
    {"tema": "adviento", "pregunta": "¿Qué es el Adviento y por qué se vive como un tiempo de espera?",
     "claves": ["adviento tiempo adviento"]},
    {"tema": "cuaresma", "pregunta": "¿Para qué sirve la Cuaresma si la salvación ya viene de la cruz?",
     "claves": ["cuaresma penitencia"]},
    {"tema": "semana santa", "pregunta": "¿Por qué la Iglesia revive la Pasión de Jesús año tras año?",
     "claves": ["semana santa pasión"]},
    {"tema": "santos", "pregunta": "¿No es superstición creer que los santos hacen milagros?",
     "claves": ["milagros santos devoción"]},
    {"tema": "señal", "pregunta": "¿Por qué los católicos se persignan y qué significa esa señal?",
     "claves": ["señal de la cruz signo"]},
    {"tema": "difuntos", "pregunta": "¿Es católico el Día de Muertos o es solo costumbre popular?",
     "claves": ["difuntos noviembre ánimas"]},
    {"tema": "moral", "pregunta": "¿Cómo cuadra «no juzguéis» con las enseñanzas morales de la Iglesia?",
     "claves": ["no juzguéis moral relativismo"]},
    {"tema": "antiguo testamento", "pregunta": "¿Cómo se explica el Dios del Antiguo Testamento tan severo con el del Evangelio?",
     "claves": ["antiguo testamento misericordia"]},
    {"tema": "jubileo", "pregunta": "¿Qué es un año jubilar y qué se gana con él?",
     "claves": ["año jubilar"]},
    {"tema": "comunión", "pregunta": "¿Por qué recibo la comunión en la boca y no en la mano como otros?",
     "claves": ["comunión manos boca"]},
    {"tema": "confesión", "pregunta": "¿Tengo que decir todos mis pecados en voz alta para que me perdonen?",
     "claves": ["confesión examen de conciencia"]},
    {"tema": "crisis", "pregunta": "¿Por qué la Iglesia tuvo papas malos y eso no demuestra que se equivocó?",
     "claves": ["papas malos historia iglesia"]},
]


# ------------------------------------------------- preguntas desde .txt
def cargar_preguntas_txt(ruta: Path | None = None) -> list[dict]:
    """Lee preguntas añadidas a mano desde un archivo de texto.

    Una pregunta por línea, en alguno de estos formatos:
      ¿Pregunta completa?
      ¿Pregunta completa? | tema
      ¿Pregunta completa? | tema | palabra clave 1, palabra clave 2
    Las líneas vacías y las que empiezan con # se ignoran. Sin claves se
    derivan del tema y de las palabras largas de la pregunta. El tema y
    las claves sirven para buscar la lectura recomendada en la API de
    apologeticacatolica.org.
    """
    ruta = ruta or PREGUNTAS_TXT
    try:
        lineas = ruta.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[dict] = []
    for cruda in lineas:
        linea = cruda.strip()
        if not linea or linea.startswith("#"):
            continue
        partes = [p.strip() for p in linea.split("|")]
        pregunta = partes[0]
        if _n_palabras(pregunta) < 4:
            continue
        tema = partes[1].lower() if len(partes) > 1 and partes[1] else "duda"
        if len(partes) > 2 and partes[2]:
            claves = [c.strip() for c in partes[2].split(",") if c.strip()]
        else:
            claves = [] if tema == "duda" else [tema]
            largas = [w.strip("¿?¡!.,;:")
                      for w in pregunta.split() if len(w) > 5]
            for w in largas[:2]:
                if w.lower() not in [c.lower() for c in claves]:
                    claves.append(w.lower())
        out.append({"tema": tema, "pregunta": pregunta, "claves": claves})
    return out


def banco_completo() -> list[dict]:
    """Banco de preguntas: primero las del .txt (prioridad manual),
    luego las incorporadas en PREGUNTAS, sin duplicados."""
    extra = cargar_preguntas_txt()
    vistas = {p["pregunta"] for p in extra}
    return extra + [p for p in PREGUNTAS if p["pregunta"] not in vistas]


# ------------------------------------------------------------ validación
def _valido(d: dict) -> bool:
    respuesta = str(d.get("respuesta", "")).strip()
    ref = str(d.get("referencia", "")).strip()
    tema = str(d.get("tema", "")).strip()
    return bool(
        80 <= _n_palabras(respuesta) <= 175
        and ref and len(ref) <= 200
        and _referencia_valida(ref)
        and 0 < len(tema) <= 40
    )


def _referencia_valida(ref: str) -> bool:
    """Debe nombrar una fuente reconocible Y traer al menos un número."""
    if not re.search(r"\d", ref):
        return False
    bajo = ref
    return any(m in bajo for m in MARCAS_REF)


# ------------------------------------------------------- API de lecturas
def _es_espanol(url: str) -> bool:
    partes = [p for p in urlparse(url).path.split("/") if p]
    return not partes or partes[0].lower() not in NO_ESPANOL


def _norm(s: str) -> str:
    """Minúsculas sin acentos, para comparar títulos con las claves."""
    s = s.lower()
    s = "".join(c for c in unicodedata.normalize("NFD", s)
                if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9ñ ]", " ", s)


STOPWORDS = {"de", "del", "la", "el", "los", "las", "un", "una", "y", "o",
             "en", "a", "con", "sin", "por", "para", "tu", "tus"}


def _palabras_clave(claves: list[str]) -> set[str]:
    out: set[str] = set()
    for clave in claves:
        out.update(w for w in _norm(clave).split()
                   if len(w) > 2 and w not in STOPWORDS)
    return out


# Categoría (id) de apologeticacatolica.org por tema: respaldo cuando la
# búsqueda por palabras no devuelve nada pertinente.
CATEGORIA_TEMA = {
    "imágenes": 58, "santos": 57, "comunión de santos": 57, "maría": 56,
    "primado": 48, "escritura": 59, "tradición": 387, "eucaristía": 52,
    "comunión": 52, "misas": 52, "penitencia": 50, "confesión": 50,
    "salvación": 55, "purgatorio": 60, "escatología": 60, "moral": 55,
    "vida": 66, "vaticano ii": 72, "leyendas negras": 63,
    "ateísmo": 64, "teodicea": 64, "fe y razón": 64, "fe": 64,
    "nueva era": 67, "sociedad": 47, "crisis": 47, "magisterio": 47,
    "ecumenismo": 47, "bautismo": 51, "sacramentos": 49,
    "matrimonio": 49, "ministerio": 49, "celibato": 49,
    "adviento": 61, "cuaresma": 61, "semana santa": 61,
    "rosario": 57, "difuntos": 57, "guadalupe": 56, "señal": 61,
    "jubileo": 60, "liturgia": 61, "preceptos": 49, "domingo": 49,
    "pecado": 50, "misericordia": 55,
}


def _puntuar(titulo: str, url: str, excerpt: str,
             palabras: set[str], frases: list[str]) -> int:
    t, u, e = _norm(titulo), _norm(urlparse(url).path), _norm(excerpt)
    puntos = 0
    for w in palabras:
        if w in t:
            puntos += 3
        if w in u:
            puntos += 2
        if w in e:
            puntos += 1
    for frase in frases:
        if _norm(frase) and _norm(frase) in t:
            puntos += 5
    return puntos


HEADERS_LECTURAS = {
    "User-Agent": ("Mozilla/5.0 (compatible; JJGenialLabs-DudasBot/1.0; "
                   "+https://genialedu.github.io/saludos-diarios/dudas/)"),
    "Accept": "application/json",
}


def _get_posts(params: dict, origen: str) -> list | None:
    """GET a la API de lecturas con reintento; None si no llega JSON."""
    for intento in range(2):
        try:
            r = requests.get(API, params=params, headers=HEADERS_LECTURAS,
                             timeout=30)
            if r.ok:
                try:
                    datos = r.json()
                    if isinstance(datos, list):
                        return datos
                except ValueError:
                    log(f"[dudas] API lecturas sin JSON ({origen}): "
                        f"HTTP {r.status_code} "
                        f"{r.headers.get('Content-Type', '?')}")
            else:
                log(f"[dudas] API lecturas HTTP {r.status_code} ({origen})")
        except Exception as e:
            log(f"[dudas] API lecturas falló ({origen}): {e}")
        if intento == 0:
            time.sleep(3)
    return None


def buscar_articulo(claves: list[str], evitar: set[str] | None = None,
                    categoria: int | None = None) -> dict | None:
    """Busca un artículo en español y a tema en apologeticacatolica.org.

    La búsqueda de WordPress devuelve por relevancia de contenido, no de
    título, así que se puntúan los candidatos y se elige el mejor; si nada
    alcanza un mínimo, no se enlaza nada (mejor sin fuente que irrelevante).
    """
    evitar = evitar or set()
    palabras = _palabras_clave(claves)
    mejor: tuple[int, dict] | None = None

    def considerar(posts: list, origen: str) -> None:
        nonlocal mejor
        for p in posts:
            url = str(p.get("link") or "")
            titulo = html.unescape(
                str((p.get("title") or {}).get("rendered", ""))).strip()
            if not url or not titulo or _n_palabras(titulo) < 3:
                continue
            if not _es_espanol(url) or url in evitar:
                continue
            excerpt = re.sub(r"<[^>]+>", " ", str(
                (p.get("excerpt") or {}).get("rendered", "")))
            pts = _puntuar(titulo, url, excerpt, palabras, claves)
            if pts > 0 and (mejor is None or pts > mejor[0]):
                mejor = (pts, {"titulo": titulo, "url": url,
                               "busqueda": origen})

    for clave in claves[:2]:
        posts = _get_posts({"search": clave, "per_page": 20,
                            "_fields": "link,title,excerpt"}, clave)
        if posts:
            considerar(posts, clave)
        time.sleep(PAUSA_API)

    if mejor is None and categoria:
        posts = _get_posts({"categories": categoria, "per_page": 20,
                            "_fields": "link,title,excerpt",
                            "orderby": "date", "order": "desc"},
                           f"categoría {categoria}")
        if posts:
            considerar(posts, f"categoría {categoria}")

    if mejor is None or mejor[0] < 6:
        log("[dudas] sin artículo de lectura pertinente para esta pregunta")
        return None
    log(f"[dudas] lectura «{mejor[1]['titulo'][:55]}…» (pts {mejor[0]})")
    return mejor[1]


# ------------------------------------------------------------ generación
def generar_duda(pregunta: str, tema: str) -> tuple[dict | None, bool]:
    """Respuesta con referencia obligatoria.

    Devuelve (duda, hubo_ia): `hubo_ia` es False cuando Gemini no respondió
    nada (sin clave, cuota agotada o error de red); en ese caso la corrida
    debe detenerse en vez de seguir probando preguntas a ciegas.
    """
    prompt = PROMPT.format(pregunta=pregunta, tema=tema)
    for intento in range(3):
        datos = _gemini_json(prompt)
        if not datos:
            log(f"[dudas] la IA no respondió para «{pregunta[:60]}…» "
                "(revisa GEMINI_API_KEY, cuota o red)")
            return None, False
        if _valido(datos):
            return {
                "respuesta": str(datos.get("respuesta", "")).strip(),
                "referencia": str(datos.get("referencia", "")).strip(),
                "tema": str(datos.get("tema", "")).strip().lower(),
            }, True
        log(f"[dudas] respuesta inválida ({intento + 1}/3) "
            f"palabras={_n_palabras(str(datos.get('respuesta', '')))} "
            f"ref={str(datos.get('referencia', ''))!r}")
        time.sleep(PAUSA_IA)
    return None, True


# ------------------------------------------------------------- archivo
def cargar() -> dict:
    try:
        datos = json.loads(SALIDA.read_text(encoding="utf-8"))
        if not isinstance(datos.get("dudas"), list):
            datos["dudas"] = []
        return datos
    except FileNotFoundError:
        return {"inicio": "", "cadencia": CADENCIA, "actualizado": "", "dudas": []}
    except Exception as e:
        log(f"[dudas] no se pudo leer {SALIDA.name}: {e}")
        return {"inicio": "", "cadencia": CADENCIA, "actualizado": "", "dudas": []}


def guardar(datos: dict) -> None:
    datos["dudas"].sort(key=lambda d: d.get("fecha", ""))
    datos["cadencia"] = CADENCIA
    datos["actualizado"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    SALIDA.write_text(json.dumps(datos, ensure_ascii=False, indent=1) + "\n",
                      encoding="utf-8")


# ---------------------------------------------------------------- main
def hoy_mx() -> date:
    """Hoy en hora del centro de México (los runners de CI van en UTC)."""
    return datetime.now(ZoneInfo("America/Mexico_City")).date()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hasta", default="", help="YYYY-MM-DD (por defecto hoy+28)")
    parser.add_argument("--cuantas", type=int, default=0,
                        help="máximo de dudas nuevas en esta corrida")
    args = parser.parse_args()

    datos = cargar()
    dudas = datos["dudas"]

    if not datos.get("inicio"):
        datos["inicio"] = hoy_mx().isoformat()
        log(f"[dudas] primera corrida: la rejilla arranca hoy "
            f"({datos['inicio']}, una cada {CADENCIA} días)")

    inicio = date.fromisoformat(datos["inicio"])
    hasta = date.fromisoformat(args.hasta) if args.hasta \
        else hoy_mx() + timedelta(days=ADELANTO)

    hechas = {d.get("fecha") for d in dudas}
    usadas = {d.get("pregunta") for d in dudas}
    pendientes = [p for p in banco_completo() if p["pregunta"] not in usadas]
    if not pendientes:
        log("[dudas] se agotó el banco de preguntas")
        return 0

    if not os.environ.get("GEMINI_API_KEY"):
        log("[dudas] falta GEMINI_API_KEY: en local expórtala "
            "(`export GEMINI_API_KEY=$(cat ~/.config/opencode/secrets/gemini.key)`) "
            "o deja la clave en ese archivo")
        guardar(datos)
        return 1

    nuevas = 0
    intentadas: set[str] = set()
    # --cuantas también limita los INTENTOS (x3 por si alguna no valida),
    # para que una corrida de prueba no recorra las 15 fechas a ciegas.
    limite_intentos = args.cuantas * 3 if args.cuantas else len(pendientes) + 10
    intentos = 0
    abortar = False
    f = inicio
    while f <= hasta and not abortar:
        clave = f.isoformat()
        if clave in hechas:
            f += timedelta(days=CADENCIA)
            continue
        if args.cuantas and nuevas >= args.cuantas:
            break

        # Una pregunta por hueco de fecha. Si su respuesta no valida, se
        # prueba la SIGUIENTE pregunta en el mismo hueco (no se salta la
        # fecha, que quedaría vacía en la rejilla).
        while intentos < limite_intentos and not abortar:
            restantes = [p for p in pendientes
                         if p["pregunta"] not in intentadas]
            if not restantes:
                break
            banco = restantes[0]
            intentadas.add(banco["pregunta"])
            intentos += 1
            pregunta, tema = banco["pregunta"], banco["tema"]
            log(f"[dudas] {clave}: «{pregunta[:60]}…»")
            rta, hubo_ia = generar_duda(pregunta, tema)
            if not hubo_ia:
                log("[dudas] IA no disponible; se detiene la corrida "
                    "(lo ya generado quedó guardado)")
                abortar = True
                break
            if not rta:
                log(f"[dudas] pregunta descartada tras 3 intentos: "
                    f"«{pregunta[:60]}…»")
                continue
            fuente = buscar_articulo(
                banco["claves"],
                evitar={(d.get("fuente") or {}).get("url")
                        for d in dudas if d.get("fuente")},
                categoria=CATEGORIA_TEMA.get(tema))
            dudas.append({
                "fecha": clave,
                "pregunta": pregunta,
                "respuesta": rta["respuesta"],
                "referencia": rta["referencia"],
                "tema": rta["tema"] or tema,
                "fuente": fuente,
            })
            hechas.add(clave)
            nuevas += 1
            guardar(datos)
            time.sleep(PAUSA_IA)
            break
        f += timedelta(days=CADENCIA)

    guardar(datos)
    log(f"[dudas] listo: {nuevas} nuevas, {len(dudas)} en total, "
        f"rejilla desde {datos['inicio']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
