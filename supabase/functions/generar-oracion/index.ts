// Supabase Edge Function: generar-oracion
// Recibe {fecha, categoria, motivo} y devuelve una oración redactada con Gemini,
// guardada en la tabla public.oraciones (id, titulo, cuerpo, referencia, frase).
//
// Secrets necesarios (Dashboard → Edge Functions → Secrets):
//   GEMINI_API_KEY   (la misma de Google AI Studio)
// Los de Supabase (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY) los inyecta la plataforma.

import { createClient } from "npm:@supabase/supabase-js@2";

const CORS: Record<string, string> = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "content-type, apikey, authorization",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

const MODELOS = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"];

const NOMBRES: Record<string, string> = {
  cumpleanos: "cumpleaños",
  salud: "mejorar la salud",
  difunto: "por un difunto (consuelo)",
  onomastico: "onomástico / santo del día",
  boda: "boda o aniversario",
  bautizo: "bautizo",
  comunion: "primera comunión",
  graduacion: "graduación",
  trabajo: "trabajo o empleo",
  viaje: "viaje",
  consuelo: "consuelo y ánimo",
  otro: "motivo particular",
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...CORS, "Content-Type": "application/json" },
  });
}

const NOMBRES_TONO: Record<string, string> = {
  cercano: "cercano y cálido, con lenguaje sencillo",
  intimo: "íntimo y personal, hablando desde el corazón",
  solemne: "solemne y reverente, propio de la liturgia",
  juvenil: "juvenil y directo, con expresiones cercanas a los jóvenes",
};

function prompt(categoria: string, motivo: string, fecha: string, tono: string): string {
  const tipo = NOMBRES[categoria] || categoria;
  const estilo = NOMBRES_TONO[tono] || NOMBRES_TONO.cercano;
  return `Eres un sacerdote católico carismático y cercano, con lenguaje sencillo y cálido en español.
Redacta una oración para pedir a Dios por algo concreto, con un tono ${estilo}.

Devuelve SOLO un objeto JSON con estas claves exactas:
- "titulo": título corto de la oración, máximo 60 caracteres, con mayúscula inicial (ej. "Oración por el cumpleaños de María").
- "cuerpo": la oración completa, entre 60 y 115 palabras, dirigida a Dios (Padre, Señor...), que mencione el motivo, pida su bendición y termine con "Por Jesucristo, nuestro Señor. Amén.". Sin emojis, sin comillas, sin repetir el saludo.
- "referencia": una referencia bíblica abreviada relacionada con el motivo (ej. "Sal 128,1-2", "Jr 29,11", "Fil 4,6-7").
- "frase": una frase bíblica corta de EXACTAMENTE 8 a 10 palabras, con mayúscula inicial y tildes, para usar como destacada.

Tipo de oración: ${tipo}
Motivo: ${motivo || "(no indicado)"}
Fecha: ${fecha}
`;
}

async function llamarGemini(key: string, textoPrompt: string): Promise<Record<string, string> | null> {
  for (const modelo of MODELOS) {
    try {
      const r = await fetch(
        `https://generativelanguage.googleapis.com/v1beta/models/${modelo}:generateContent?key=${key}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            contents: [{ parts: [{ text: textoPrompt }] }],
            generationConfig: {
              temperature: 0.85,
              responseMimeType: "application/json",
            },
          }),
        },
      );
      if (!r.ok) continue;
      const j = await r.json();
      const txt = (j.candidates?.[0]?.content?.parts ?? [])
        .map((p: { text?: string }) => p.text || "")
        .join("")
        .replace(/^```(?:json)?|```$/gm, "")
        .trim();
      if (!txt) continue;
      const datos = JSON.parse(txt);
      if (datos && datos.cuerpo) return datos;
    } catch (_) {
      // siguiente modelo
    }
  }
  return null;
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });

  try {
    const { fecha, categoria, motivo, tono } = await req.json().catch(() => ({}));
    if (!categoria) return json({ error: "falta la categoría" }, 400);

    const geminiKey = Deno.env.get("GEMINI_API_KEY");
    if (!geminiKey) return json({ error: "falta el secret GEMINI_API_KEY" }, 500);

    const datos = await llamarGemini(geminiKey, prompt(categoria, motivo || "", fecha || "", tono || "cercano"));
    if (!datos) return json({ error: "la IA no respondió; inténtalo otra vez" }, 502);

    const url = Deno.env.get("SUPABASE_URL")!;
    const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ??
      Deno.env.get("SUPABASE_ANON_KEY")!;
    const db = createClient(url, serviceKey, { auth: { persistSession: false } });

    const fila = {
      fecha: fecha || new Date().toISOString().slice(0, 10),
      categoria,
      tono: tono || "cercano",
      motivo: motivo || "",
      titulo: String(datos.titulo || "Oración").slice(0, 120),
      cuerpo: String(datos.cuerpo || "").trim(),
      referencia: String(datos.referencia || "").trim(),
      frase: String(datos.frase || "").trim(),
      estado: "borrador",
    };

    const { data, error } = await db.from("oraciones").insert(fila).select().single();
    if (error) return json({ error: error.message }, 500);

    return json(data);
  } catch (e) {
    return json({ error: String(e) }, 500);
  }
});
