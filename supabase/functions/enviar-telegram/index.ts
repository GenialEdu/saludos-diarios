// Supabase Edge Function: enviar-telegram
// Envía al canal de Telegram un mensaje aprobado (estado='aprobado') y lo marca
// como enviado (enviado_en). Idempotente: si ya fue enviado, responde ok.
//
// Secrets necesarios (Dashboard → Edge Functions → Secrets):
//   TELEGRAM_BOT_TOKEN   (obligatorio)
//   TELEGRAM_CHAT_ID     (obligatorio)
// Los de Supabase (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY) los inyecta la plataforma.

import { createClient } from "npm:@supabase/supabase-js@2";

const PIE = "— JJ Genial Labs";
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
    PIE,
  ];
  let texto = partes.join("\n");
  while (texto.includes("\n\n\n")) texto = texto.replace("\n\n\n", "\n\n");
  return texto.trim().slice(0, MAX_CAPTION);
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });

  try {
    const { fecha, tipo } = await req.json().catch(() => ({}));
    if (!fecha || !tipo) return json({ error: "falta fecha o tipo" }, 400);

    const supabaseUrl = Deno.env.get("SUPABASE_URL")!;
    const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ??
      Deno.env.get("SUPABASE_ANON_KEY")!;
    const token = Deno.env.get("TELEGRAM_BOT_TOKEN");
    const chatId = Deno.env.get("TELEGRAM_CHAT_ID");
    if (!token || !chatId) return json({ error: "faltan secrets de Telegram" }, 500);

    const db = createClient(supabaseUrl, serviceKey, {
      auth: { persistSession: false },
    });

    const { data, error } = await db
      .from("mensajes")
      .select("fecha,tipo,encabezado,cuerpo,cierre,referencia,imagen_url,estado,enviado_en")
      .eq("fecha", fecha)
      .eq("tipo", tipo)
      .maybeSingle();

    if (error) return json({ error: error.message }, 500);
    if (!data) return json({ error: "mensaje no encontrado" }, 404);
    if (data.estado !== "aprobado") {
      return json({ error: "el mensaje debe estar aprobado antes de enviarlo" }, 409);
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
        if (r.ok) enviado = true;
        else ultimoError = `sendPhoto: ${r.status} ${(await r.text()).slice(0, 200)}`;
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
      if (r.ok) enviado = true;
      else ultimoError = `sendMessage: ${r.status} ${(await r.text()).slice(0, 200)}`;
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
