#!/usr/bin/env python3
"""Prueba end-to-end del flujo /cumpleaños con datos inventados.

Crea un suscriptor de prueba (chat_id 9999990001), recorre los 4 pasos del
flujo, verifica casos borde y el guardado en Supabase, y BORRA todo al final
(incluye limpieza en finally por si algo falla a medias).

No envía nada a Telegram: llama directamente a las funciones del bot.
"""
from __future__ import annotations

import os
import sys
from datetime import date

os.environ.setdefault("SUPABASE_URL", "https://ncknkvctkeidemrfrnkp.supabase.co")
os.environ.setdefault(
    "SUPABASE_KEY", "sb_publishable_aDsnNnFjt-_878Z1RH4TkQ_FpE2WOni")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import comandos_telegram as ct  # noqa: E402

CHAT_PRUEBA = 9999990001
NOMBRE_PRUEBA = "ZZ Prueba Cumple Test"
ok_total = 0
fallos = 0


def check(cond: bool, texto: str) -> None:
    global ok_total, fallos
    if cond:
        ok_total += 1
        print(f"  ✅ {texto}")
    else:
        fallos += 1
        print(f"  ❌ {texto}")


def limpiar() -> None:
    """Borra TODO rastro de la prueba."""
    sus = ct.db_select("suscriptores", f"chat_id=eq.{CHAT_PRUEBA}&select=id")
    for s in sus:
        ct.db_select("cumpleanos",
                     f"suscriptor_id=eq.{s['id']}&select=id")  # solo listar
        import requests
        requests.delete(
            f"{ct.SUPABASE_URL}/rest/v1/cumpleanos?suscriptor_id=eq.{s['id']}",
            headers=ct.headers(), timeout=30)
        requests.delete(
            f"{ct.SUPABASE_URL}/rest/v1/suscriptores?id=eq.{s['id']}",
            headers=ct.headers(), timeout=30)
    import requests
    requests.delete(
        f"{ct.SUPABASE_URL}/rest/v1/preferencias?clave=eq.cumple_estado_{CHAT_PRUEBA}",
        headers=ct.headers(), timeout=30)
    # Residuo por si acaso
    requests.delete(
        f"{ct.SUPABASE_URL}/rest/v1/cumpleanos?nombre=eq.{NOMBRE_PRUEBA}",
        headers=ct.headers(), timeout=30)


def main() -> int:
    print("=== Limpieza previa ===")
    limpiar()
    check(ct.db_select("suscriptores",
                       f"chat_id=eq.{CHAT_PRUEBA}&select=id") == [],
          "sin suscriptor de prueba residual")

    try:
        # --- suscriptor de prueba -----------------------------------------
        print("\n=== 1. Suscriptor de prueba ===")
        s = ct.db_upsert("suscriptores",
                         {"chat_id": CHAT_PRUEBA, "username": "zz_prueba_cumple",
                          "first_name": "ZZPrueba"}, "chat_id")
        ct.db_patch("suscriptores", f"chat_id=eq.{CHAT_PRUEBA}", {"activo": True})
        sid = s.get("id")
        check(bool(sid), f"suscriptor creado id={sid}")

        # --- /cumpleaños paso 1 --------------------------------------------
        print("\n=== 2. /cumpleaños → paso 1/4 ===")
        r = ct.cumpleanos_inicio(CHAT_PRUEBA, "ZZPrueba")
        check("Paso 1/4" in r and "nombre" in r, f"prompt nombre correcto: {r[:46]!r}")
        est = ct.db_select("preferencias",
                           f"clave=eq.cumple_estado_{CHAT_PRUEBA}&select=valor")
        check(len(est) == 1, "estado persistido en Supabase")

        # sin suscribir -> rechaza
        print("\n=== 2b. chat no suscrito es rechazado ===")
        otro = ct.cumpleanos_inicio(888777666, "Nadie")
        limpiar_est = ct.db_select(
            "preferencias", "clave=eq.cumple_estado_888777666&select=clave")
        check("suscr" in otro.lower() and not limpiar_est,
              f"rechaza no suscrito: {otro!r}")

        # --- paso 2: fecha (casos borde primero) ---------------------------
        print("\n=== 3. paso 1→2: nombre y casos borde de fecha ===")
        r = ct.procesar_estado_cumple(CHAT_PRUEBA, NOMBRE_PRUEBA)
        check("Paso 2/4" in r, f"nombre aceptado: {r[:40]!r}")
        r = ct.procesar_estado_cumple(CHAT_PRUEBA, "hola")
        check("Formato inválido" in r, "rechaza texto sin DD/MM")
        r = ct.procesar_estado_cumple(CHAT_PRUEBA, "99/99")
        check("Fecha inválida" in r, "rechaza 99/99")
        r = ct.procesar_estado_cumple(CHAT_PRUEBA, "15/05")
        check("Paso 3/4" in r, f"acepta 15/05: {r[:30]!r}")

        # --- paso 3: tipo ---------------------------------------------------
        print("\n=== 4. paso 3/4: tipo ===")
        r = ct.procesar_estado_cumple(CHAT_PRUEBA, "fiesta")
        check("Tipo no válido" in r, "rechaza tipo desconocido")
        r = ct.procesar_estado_cumple(CHAT_PRUEBA, "cumpleaños")
        check("Paso 4/4" in r, "acepta «cumpleaños»")

        # --- paso 3 extra: fecha imposible detectada al guardar -------------
        # (31/02 pasa el regex pero falla en date(); lo probamos en un flujo
        #  aparte al final para no romper este)

        # --- paso 4: descripción y guardado --------------------------------
        print("\n=== 5. paso 4/4: guardado ===")
        r = ct.procesar_estado_cumple(CHAT_PRUEBA, "50 años (prueba)")
        check(NOMBRE_PRUEBA in r,
              f"confirmación con nombre: {r[:60]!r}")
        guardados = ct.db_select(
            "cumpleanos",
            f"suscriptor_id=eq.{sid}&nombre=eq.{NOMBRE_PRUEBA}&select=id,nombre,fecha,tipo,descripcion,activo")
        check(len(guardados) == 1, f"1 registro en cumpleanos: {guardados}")
        if guardados:
            g = guardados[0]
            check(g["fecha"] == f"{date.today().year}-05-15",
                  f"fecha normalizada al año actual ({g['fecha']})")
            check(g["tipo"] == "cumpleaños", f"tipo correcto ({g['tipo']})")
            check(g.get("activo") is True, "activo=True")
        est = ct.db_select("preferencias",
                           f"clave=eq.cumple_estado_{CHAT_PRUEBA}&select=clave")
        check(not est, "estado limpiado tras guardar")

        # --- /mis_cumpleaños ------------------------------------------------
        print("\n=== 6. /mis_cumpleaños ===")
        r = ct.mis_cumpleanos(CHAT_PRUEBA)
        check(NOMBRE_PRUEBA in r, f"lista el registro: {r[:80]!r}")

        # --- borrar_cumple --------------------------------------------------
        print("\n=== 7. /borrar_cumple ===")
        if guardados:
            r = ct.borrar_cumple(CHAT_PRUEBA, str(guardados[0]["id"]))
            check("✅" in r or "borrad" in r.lower() or "eliminad" in r.lower(),
                  f"respuesta: {r[:70]!r}")
            queda = ct.db_select(
                "cumpleanos", f"id=eq.{guardados[0]['id']}&select=id")
            check(not queda, "registro eliminado de Supabase")

        # --- 31/02: fecha imposible -----------------------------------------
        print("\n=== 8. flujo extra: 31/02 (imposible) ===")
        ct.cumpleanos_inicio(CHAT_PRUEBA, "ZZPrueba")
        ct.procesar_estado_cumple(CHAT_PRUEBA, "Fantasma")
        ct.procesar_estado_cumple(CHAT_PRUEBA, "31/02")
        ct.procesar_estado_cumple(CHAT_PRUEBA, "otro")
        r = ct.procesar_estado_cumple(CHAT_PRUEBA, "-")
        check("inválida" in r and "30/02" in r, f"rechaza 31/02: {r[:70]!r}")
        no_guardado = ct.db_select(
            "cumpleanos", f"nombre=eq.Fantasma&select=id")
        check(not no_guardado, "no creó registro con fecha imposible")

    finally:
        print("\n=== LIMPIEZA FINAL ===")
        limpiar()
        residuo1 = ct.db_select("suscriptores",
                                f"chat_id=eq.{CHAT_PRUEBA}&select=id")
        residuo2 = ct.db_select(
            "cumpleanos", f"nombre=eq.{NOMBRE_PRUEBA}&select=id")
        residuo3 = ct.db_select("cumpleanos", "nombre=eq.Fantasma&select=id")
        residuo4 = ct.db_select(
            "preferencias", f"clave=eq.cumple_estado_{CHAT_PRUEBA}&select=clave")
        print(f"  suscriptores residuales: {len(residuo1)}")
        print(f"  cumpleaños residuales:   {len(residuo2) + len(residuo3)}")
        print(f"  estados residuales:      {len(residuo4)}")

    print(f"\n=== RESULTADO: {ok_total} OK, {fallos} FALLOS ===")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
