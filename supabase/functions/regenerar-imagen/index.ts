// Supabase Edge Function: regenerar-imagen
// Dispara el workflow de GitHub "Regenerar imagen" (imagen.yml) para volver a
// crear SOLO la imagen de un mensaje (estilo vitral o comics) sin tocar el
// texto. revisar.html la llama con {fecha, tipo, estilo} y después observa
// editado_en de la fila para refrescar la vista.
//
// Secrets necesarios (Dashboard → Edge Functions → Secrets):
//   GITHUB_PAT   (PAT fine-grained con "Actions: write" sobre el repo)
// Los de Supabase (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY) los inyecta la plataforma.
// GITHUB_REPO es opcional (por defecto GenialEdu/saludos-diarios).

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

const TIPOS = ["lectura", "salmo", "evangelio", "santo"];
const ESTILOS = ["vitral", "comics"];

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });

  try {
    const { fecha, tipo, estilo } = await req.json().catch(() => ({}));

    if (typeof fecha !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(fecha)) {
      return json({ error: "fecha inválida (YYYY-MM-DD)" }, 400);
    }
    if (!TIPOS.includes(tipo)) return json({ error: "tipo inválido" }, 400);
    if (!ESTILOS.includes(estilo))
      return json({ error: "estilo inválido" }, 400);

    const pat = Deno.env.get("GITHUB_PAT");
    if (!pat) return json({ error: "falta el secret GITHUB_PAT" }, 500);
    const repo = Deno.env.get("GITHUB_REPO") ?? "GenialEdu/saludos-diarios";

    const r = await fetch(
      `https://api.github.com/repos/${repo}/actions/workflows/imagen.yml/dispatches`,
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${pat}`,
          Accept: "application/vnd.github+json",
          "Content-Type": "application/json",
          "X-GitHub-Api-Version": "2022-11-28",
        },
        body: JSON.stringify({ ref: "main", inputs: { fecha, tipo, estilo } }),
      },
    );
    if (!r.ok && r.status !== 204) {
      const detalle = (await r.text()).slice(0, 300);
      return json({ error: `GitHub respondió ${r.status}: ${detalle}` }, 502);
    }

    return json({ ok: true, mensaje: "imagen en generación (~1-2 min)" });
  } catch (e) {
    return json({ error: String(e) }, 500);
  }
});
