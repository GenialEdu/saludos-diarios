// Supabase Edge Function: borrar-telegram
// Borra del canal un mensaje enviado antes por error.
// Recibe {fecha, tipo} o {oracion_id}. Usa el telegram_message_id guardado
// al enviar; si no existe, devuelve error. Después limpia la marca de enviado
// para poder volver a enviar el mensaje corregido.
//
// Secrets necesarios: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

import { createClient } from "npm:@supabase/supabase-js@2";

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

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });

  try {
    const { fecha, tipo, oracion_id } = await req.json().catch(() => ({}));
    const token = Deno.env.get("TELEGRAM_BOT_TOKEN");
    const chatId = Deno.env.get("TELEGRAM_CHAT_ID");
    if (!token || !chatId) return json({ error: "faltan secrets de Telegram" }, 500);

    const db = createClient(
      Deno.env.get("SUPABASE_URL")!,
      Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? Deno.env.get("SUPABASE_ANON_KEY")!,
      { auth: { persistSession: false } },
    );

    let tabla = "mensajes";
    let filtro;
    if (oracion_id) {
      tabla = "oraciones";
      filtro = db.from(tabla).select("telegram_message_id,enviado_en").eq("id", oracion_id);
    } else if (fecha && tipo) {
      filtro = db.from(tabla).select("telegram_message_id,enviado_en")
        .eq("fecha", fecha).eq("tipo", tipo);
    } else {
      return json({ error: "falta fecha y tipo, o oracion_id" }, 400);
    }

    const { data, error } = await filtro.maybeSingle();
    if (error) return json({ error: error.message }, 500);
    if (!data) return json({ error: "mensaje no encontrado" }, 404);
    if (!data.telegram_message_id) {
      return json({ error: "este mensaje no tiene id de Telegram (enviado antes de esta mejora)" }, 409);
    }

    const api = `https://api.telegram.org/bot${token}`;
    const r = await fetch(`${api}/deleteMessage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: chatId, message_id: data.telegram_message_id }),
    });
    if (!r.ok) {
      return json({ error: `deleteMessage: ${r.status} ${(await r.text()).slice(0, 200)}` }, 502);
    }

    let update = db.from(tabla)
      .update({ enviado_en: null, telegram_message_id: null });
    update = oracion_id ? update.eq("id", oracion_id) : update.eq("fecha", fecha).eq("tipo", tipo);
    await update;

    return json({ ok: true, borrado: data.telegram_message_id });
  } catch (e) {
    return json({ error: String(e) }, 500);
  }
});
