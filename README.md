# Saludos diarios · JJ Genial Labs

Genera cada mañana un saludo cristiano para WhatsApp basado en el **Evangelio del día**,
con una imagen a color sobre fondo blanco que lleva una frase de 8–10 palabras, la
referencia bíblica abreviada, la fecha y el pie **JJ Genial Labs**.

Todo funciona con servicios gratuitos: GitHub Actions + GitHub Pages + Supabase +
capa gratuita de Gemini. **Costo: $0.**

## Cómo funciona

1. `scripts/generar.py` obtiene el Evangelio del día, pide a Gemini el texto y una
   ilustración SVG, la renderiza y compone la imagen final.
2. Se guarda en `docs/historial/AAAA-MM-DD/` y se actualizan `ultimo.json` e `indice.json`.
3. `scripts/supabase_sync.py` copia el historial a Supabase (Postgres + Storage).
4. GitHub Pages publica `docs/` como sitio estático.
5. Un cron de Actions lo lanza todos los días a las **06:30 (hora del centro de México)**.

## Estructura

```
.github/workflows/diario.yml   # cron + ejecución manual
scripts/generar.py             # evangelio -> texto -> SVG -> imagen
scripts/supabase_sync.py       # sincronización con Supabase
assets/fuente.ttf              # tipografía Lato (regular y bold)
docs/index.html                # saludo del día
docs/historial.html            # historial por fecha
docs/ultimo.json / indice.json # datos que leen las páginas
docs/historial/AAAA-MM-DD/     # meta.json, ilustracion.svg, saludo.png/.jpg
```

## Puesta en marcha

### 1. Clave de Gemini
Crea una clave gratuita en [Google AI Studio](https://aistudio.google.com/) y guárdala.

### 2. Proyecto Supabase
1. Crea un proyecto gratuito en [supabase.com](https://supabase.com/).
2. En **SQL Editor** ejecuta:

```sql
create table if not exists public.saludos (
  fecha        date primary key,
  saludo       text,
  frase        text,
  referencia   text,
  evangelio    text,
  temporada    text,
  color        text,
  celebracion  text,
  svg          text,
  png_url      text,
  svg_url      text,
  creado_en    timestamptz
);
alter table public.saludos enable row level security;
create policy "lectura publica" on public.saludos for select using (true);
```

3. En **Storage** crea un bucket llamado `saludos` y márcalo como **público**.
4. Copia la **Project URL** y la **service_role key** (Settings → API).

### 3. Repositorio en GitHub
```bash
cd saludos-diarios
git init -b main
git add .
git commit -m "Saludos diarios"
gh auth login
gh repo create saludos-diarios --public --source=. --push
```
Edita `docs/config.json` y pon la URL real del repositorio
(`https://github.com/TU-USUARIO/saludos-diarios`).

### 4. Secretos de GitHub
En **Settings → Secrets and variables → Actions** agrega:

| Nombre | Valor |
|---|---|
| `GEMINI_API_KEY` | clave de Google AI Studio |
| `SUPABASE_URL` | Project URL de Supabase |
| `SUPABASE_KEY` | service_role key |

### 5. GitHub Pages
En **Settings → Pages** elige *Deploy from a branch* → rama `main` → carpeta `/docs`.
El sitio queda en `https://TU-USUARIO.github.io/saludos-diarios/`.

### 6. Activar el workflow
En la pestaña **Actions** habilita el workflow **Saludo diario**. Para probarlo, usa
**Run workflow** (permite indicar fecha y regenerar).

## Regenerar un día
En `docs/historial.html`, cada tarjeta tiene el botón **Regenerar este día**, que abre
el workflow manual. Escribe la fecha y activa *Regenerar*. El upsert evita duplicados.

## Retención (no satura almacenamiento)
- `saludo.png` (resolución completa): se elimina a los **30 días**.
- `saludo.jpg` (comprimido): se elimina a los **90 días**.
- `meta.json` + `ilustracion.svg`: se conservan **para siempre** (pesan ~4–10 KB).
  El PNG siempre se puede regenerar desde el SVG.

## Notas
- Sin clave de Gemini el sistema funciona igual, con textos y una ilustración de respaldo.
- El envío a WhatsApp es manual desde la página (copiar texto + guardar imagen).
- Fase 2 prevista: bot de Telegram `@JJGeniallabsCatolicosBot` en un canal privado.
