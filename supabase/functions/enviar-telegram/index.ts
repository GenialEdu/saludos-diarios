// Supabase Edge Function: enviar-telegram
// Envía al canal de Telegram un mensaje aprobado (estado='aprobado') y lo marca
// como enviado (enviado_en). Idempotente: si ya fue enviado, responde ok.
// Acepta {fecha, tipo} para mensajes diarios o {oracion_id} para oraciones
// especiales de la tabla public.oraciones.
//
// Secrets necesarios (Dashboard → Edge Functions → Secrets):
//   TELEGRAM_BOT_TOKEN   (obligatorio)
//   TELEGRAM_CHAT_ID     (obligatorio)
// Los de Supabase (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY) los inyecta la plataforma.

import { createClient } from "npm:@supabase/supabase-js@2";

const PIE = "— Hecho con fe por ♥ JJ Genial Labs";

/** Día N del proyecto (1 = 06-dic-2026); ver scripts/contador.py. */
function diaN(fecha?: string | null): number {
  const f = fecha ? new Date(fecha + "T12:00:00") : new Date();
  const inicio = new Date("2026-12-06T12:00:00");
  return Math.max(
    1,
    Math.round((f.getTime() - inicio.getTime()) / 86400000) + 1,
  );
}
const MAX_CAPTION = 1024;

const CORS: Record<string, string> = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "content-type, apikey, authorization",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...CORS, "Content-Type": "application/json" },
  });
}

function textoMensaje(row: Record<string, string | null>): string {
  const partes = [
    (row.encabezado ?? "").trim(),
    "",
    (row.cuerpo ?? "").trim(),
    "",
    row.referencia ? `📖 ${row.referencia}` : "",
    "",
    (row.cierre ?? "").trim(),
    "",
    `${PIE} · Día ${diaN(row.fecha)}`,
  ];
  let texto = partes.join("\n");
  while (texto.includes("\n\n\n")) texto = texto.replace("\n\n\n", "\n\n");
  return texto.trim().slice(0, MAX_CAPTION);
}

function textoOracion(row: Record<string, string | null>): string {
  const partes = [
    (row.titulo ?? "").trim(),
    "",
    (row.cuerpo ?? "").trim(),
    "",
    row.referencia ? `📖 ${row.referencia}` : "",
    "",
    PIE,
  ];
  let texto = partes.join("\n");
  while (texto.includes("\n\n\n")) texto = texto.replace("\n\n\n", "\n\n");
  return texto.trim().slice(0, MAX_CAPTION);
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });

  try {
    const { fecha, tipo, oracion_id } = await req.json().catch(() => ({}));

    const supabaseUrl = Deno.env.get("SUPABASE_URL")!;
    const serviceKey =
      Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ??
      Deno.env.get("SUPABASE_ANON_KEY")!;
    const token = Deno.env.get("TELEGRAM_BOT_TOKEN");
    const chatId = Deno.env.get("TELEGRAM_CHAT_ID");
    if (!token || !chatId)
      return json({ error: "faltan secrets de Telegram" }, 500);

    const db = createClient(supabaseUrl, serviceKey, {
      auth: { persistSession: false },
    });

    // ---------- Oración especial ----------
    if (oracion_id) {
      const { data, error } = await db
        .from("oraciones")
        .select("id,titulo,cuerpo,referencia,estado,enviado_en")
        .eq("id", oracion_id)
        .maybeSingle();
      if (error) return json({ error: error.message }, 500);
      if (!data) return json({ error: "oración no encontrada" }, 404);
      if (data.estado !== "aprobado") {
        return json(
          { error: "la oración debe estar aprobada antes de enviarla" },
          409,
        );
      }
      if (data.enviado_en) return json({ ok: true, ya_enviado: true });

      const ahora = new Date().toISOString();
      const { data: reclamado } = await db
        .from("oraciones")
        .update({ enviado_en: ahora })
        .eq("id", oracion_id)
        .is("enviado_en", null)
        .select("id");
      if (!reclamado || reclamado.length === 0)
        return json({ ok: true, ya_enviado: true });

      const caption = textoOracion(data);
      const api = `https://api.telegram.org/bot${token}`;
      let enviado = false;
      let msgId = null;
      let ultimoError = "";
      try {
        const r = await fetch(`${api}/sendMessage`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ chat_id: chatId, text: caption }),
        });
        if (r.ok) {
          enviado = true;
          const j = await r.json().catch(() => ({}));
          msgId = j.result?.message_id ?? null;
        } else
          ultimoError = `sendMessage: ${r.status} ${(await r.text()).slice(0, 200)}`;
      } catch (e) {
        ultimoError = `sendMessage: ${e}`;
      }
      if (enviado) {
        if (msgId)
          await db
            .from("oraciones")
            .update({ telegram_message_id: msgId })
            .eq("id", oracion_id);
        return json({ ok: true, message_id: msgId });
      }
      if (!enviado) {
        await db
          .from("oraciones")
          .update({ enviado_en: null })
          .eq("id", oracion_id)
          .eq("enviado_en", ahora);
        return json({ error: `telegram falló: ${ultimoError}` }, 502);
      }
      return json({ ok: true });
    }

    // ---------- Mensaje diario ----------
    if (!fecha || !tipo)
      return json({ error: "falta fecha o tipo (o oracion_id)" }, 400);

    const { data, error } = await db
      .from("mensajes")
      .select(
        "fecha,tipo,encabezado,cuerpo,cierre,referencia,imagen_url,estado,enviado_en",
      )
      .eq("fecha", fecha)
      .eq("tipo", tipo)
      .maybeSingle();

    if (error) return json({ error: error.message }, 500);
    if (!data) return json({ error: "mensaje no encontrado" }, 404);
    if (data.estado !== "aprobado") {
      return json(
        { error: "el mensaje debe estar aprobado antes de enviarlo" },
        409,
      );
    }
    if (data.enviado_en) return json({ ok: true, ya_enviado: true });

    // Reclama la fila: solo si sigue sin enviarse (evita dobles envíos).
    const ahora = new Date().toISOString();
    const { data: reclamado, error: errClaim } = await db
      .from("mensajes")
      .update({ enviado_en: ahora })
      .eq("fecha", fecha)
      .eq("tipo", tipo)
      .is("enviado_en", null)
      .select("fecha");
    if (errClaim) return json({ error: errClaim.message }, 500);
    if (!reclamado || reclamado.length === 0) {
      return json({ ok: true, ya_enviado: true });
    }

    const caption = textoMensaje(data);
    const api = `https://api.telegram.org/bot${token}`;
    let enviado = false;
    let msgId = null;
    let ultimoError = "";

    if (data.imagen_url) {
      try {
        const r = await fetch(`${api}/sendPhoto`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            chat_id: chatId,
            photo: data.imagen_url,
            caption,
          }),
        });
        if (r.ok) {
          enviado = true;
          const j = await r.json().catch(() => ({}));
          msgId = j.result?.message_id ?? null;
        } else
          ultimoError = `sendPhoto: ${r.status} ${(await r.text()).slice(0, 200)}`;
      } catch (e) {
        ultimoError = `sendPhoto: ${e}`;
      }
    }

    if (!enviado) {
      const r = await fetch(`${api}/sendMessage`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: chatId, text: caption }),
      });
      if (r.ok) {
        enviado = true;
        const j = await r.json().catch(() => ({}));
        msgId = j.result?.message_id ?? null;
      } else
        ultimoError = `sendMessage: ${r.status} ${(await r.text()).slice(0, 200)}`;
    }

    if (enviado && msgId) {
      await db
        .from("mensajes")
        .update({ telegram_message_id: msgId })
        .eq("fecha", fecha)
        .eq("tipo", tipo);
    }

    if (!enviado) {
      // Devuelve la fila al estado pendiente para reintentar después.
      await db
        .from("mensajes")
        .update({ enviado_en: null })
        .eq("fecha", fecha)
        .eq("tipo", tipo)
        .eq("enviado_en", ahora);
      return json({ error: `telegram falló: ${ultimoError}` }, 502);
    }

    return json({ ok: true });
  } catch (e) {
    return json({ error: String(e) }, 500);
  }
});
