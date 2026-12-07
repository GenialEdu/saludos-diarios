# Saludos diarios · JJ Genial Labs

Genera cada mañana un saludo cristiano para WhatsApp basado en las **lecturas del día**
(primera lectura, salmo y evangelio), con tres mensajes completos y tres imágenes a color
sobre fondo blanco (frase de 8–10 palabras, referencia bíblica, fecha y pie **JJ Genial Labs**).

Todo funciona con servicios gratuitos: GitHub Actions + GitHub Pages + Supabase +
capa gratuita de Gemini. **Costo: $0.**

## Cómo funciona

1. `scripts/generar.py` obtiene las tres lecturas del día y, por cada una, pide a Gemini:
   - un **mensaje completo**: encabezado *"Buenos días familia y amigos"* → cuerpo de hasta
     4 líneas (frase de la lectura + acciones aplicables en lo individual, en familia y en
     la sociedad) → cierre *"Bendecido día para todos"*;
   - una **ilustración SVG** (sin texto) que se renderiza y compone con la frase clave,
     la referencia, la fecha y el pie.
2. Se guarda en `docs/historial/AAAA-MM-DD/` (`lectura|salmo|evangelio` + `.png/.jpg/.svg`)
   y se actualizan `ultimo.json` e `indice.json`.
3. `scripts/supabase_sync.py` sube las imágenes a **Storage** y hace upsert de los tres
   mensajes en la tabla **`mensajes`** de Supabase.
4. GitHub Pages publica `docs/` como sitio estático.
5. Un cron de Actions lo lanza todos los días a las **06:30 (hora del centro de México)**.
6. Tú abres **`revisar.html`**, eliges/editas el mensaje que más te guste y lo apruebas
   (luego lo envías manualmente a WhatsApp/Telegram).

## Estructura

```
.github/workflows/diario.yml   # cron + ejecución manual
scripts/generar.py             # lecturas -> 3 textos -> 3 SVG -> 3 imágenes
scripts/supabase_sync.py       # sincronización con Supabase (mensajes + storage)
assets/fuente.ttf              # tipografía Lato (regular y bold)
docs/index.html                # saludo del día (los 3 mensajes)
docs/revisar.html              # elegir/editar el mensaje antes de enviarlo
docs/historial.html            # historial por fecha
docs/config.json               # repo + datos públicos de Supabase
docs/ultimo.json / indice.json # datos que leen las páginas
docs/historial/AAAA-MM-DD/     # meta.json + lectura|salmo|evangelio.{png,jpg,svg}
```

## Puesta en marcha

### 1. Clave de Gemini
Crea una clave gratuita en [Google AI Studio](https://aistudio.google.com/) y guárdala.

### 2. Proyecto Supabase
1. Crea un proyecto gratuito en [supabase.com](https://supabase.com/).
2. En **SQL Editor** ejecuta:

```sql
-- Saludos (tabla original, opcional)
create table if not exists public.saludos (
  fecha date primary key, saludo text, frase text, referencia text,
  evangelio text, temporada text, color text, celebracion text,
  svg text, png_url text, svg_url text, creado_en timestamptz
);
alter table public.saludos enable row level security;
create policy "lectura publica" on public.saludos for select using (true);

-- Mensajes (3 por fecha: lectura, salmo, evangelio)
create table if not exists public.mensajes (
  fecha        date not null,
  tipo         text not null check (tipo in ('lectura','salmo','evangelio')),
  encabezado   text not null default 'Buenos días familia y amigos',
  cuerpo       text,
  cierre       text not null default 'Bendecido día para todos',
  referencia   text,
  frase        text,
  fuente       text,
  motivo       text,
  imagen_url   text,
  svg_url      text,
  estado       text not null default 'borrador',
  editado_en   timestamptz,
  creado_en    timestamptz default now(),
  primary key (fecha, tipo)
);
alter table public.mensajes enable row level security;
create policy "lectura publica" on public.mensajes for select using (true);
create policy "edicion publica" on public.mensajes for update using (true) with check (true);

grant select on public.mensajes to anon;
grant update (encabezado, cuerpo, cierre, referencia, frase, estado, editado_en)
  on public.mensajes to anon;
grant select, insert, update, delete on public.mensajes to service_role;
```

> El anon solo puede **editar texto y estado** de mensajes existentes: no puede crear ni
> borrar filas, así el sitio público no se puede saturar.

3. En **Storage** crea un bucket llamado `saludos` y márcalo como **público**.
4. En **Settings → API keys** copia:
   - la **Project URL** (`https://xxxx.supabase.co`);
   - la **Secret key** (`sb_secret_...`) para GitHub;
   - la **Publishable key** (`sb_publishable_...`) para `docs/config.json` (es pública).
5. En **Settings → Integrations → Data API → Exposed tables** marca `mensajes` (y `saludos`)
   como expuestas.

### 3. Repositorio en GitHub
```bash
cd saludos-diarios
git init -b main
git add .
git commit -m "Saludos diarios"
gh auth login
gh repo create saludos-diarios --public --source=. --push
```
Edita `docs/config.json` con la URL real del repositorio y los datos de Supabase.

### 4. Secretos de GitHub
En **Settings → Secrets and variables → Actions** agrega:

| Nombre | Valor |
|---|---|
| `GEMINI_API_KEY` | clave de Google AI Studio |
| `SUPABASE_URL` | Project URL de Supabase |
| `SUPABASE_KEY` | **Secret key** (`sb_secret_...`) de Supabase |

### 5. GitHub Pages
En **Settings → Pages** elige *Deploy from a branch* → rama `main` → carpeta `/docs`.
El sitio queda en `https://TU-USUARIO.github.io/saludos-diarios/`.

### 6. Activar el workflow
En la pestaña **Actions** habilita el workflow **Saludo diario**. Para probarlo, usa
**Run workflow** (permite indicar fecha y regenerar).

## Revisar y elegir el mensaje
Abre `revisar.html` (también desde el enlace del saludo del día):

- Muestra los 3 mensajes con su imagen y sus campos editables
  (encabezado, cuerpo, cierre, referencia, frase de la imagen).
- **Guardar cambios** → escribe en Supabase (estado `editado`).
- **Aprobar y elegir** → marca el mensaje seleccionado (estado `aprobado`); los demás
  vuelven a borrador.
- **Copiar mensaje** → copia el texto listo para WhatsApp.
- Si Supabase no responde, la página muestra los datos del repositorio en modo solo lectura.

> Las ediciones/aprobaciones **no se pierden**: el sync no pisa un mensaje cuyo estado sea
> `editado` o `aprobado`, salvo que se regenera el día a propósito.

## Regenerar un día
En `historial.html` o `revisar.html`, el botón **Regenerar este día** abre el workflow
manual. Escribe la fecha y activa *Regenerar* (esto sí reemplaza el texto y limpia la
edición). El upsert evita duplicados.

## Retención (no satura almacenamiento)
- `*.png` (resolución completa): se elimina a los **30 días**.
- `*.jpg` (comprimido): se elimina a los **90 días**.
- `meta.json` + `*.svg`: se conservan **para siempre** (pesan pocos KB).
  El PNG siempre se puede regenerar desde el SVG.

## Notas
- Sin clave de Gemini el sistema funciona igual, con textos y una ilustración de respaldo.
- El envío a WhatsApp es manual desde la página (copiar texto + guardar imagen).
- Fase 2 prevista: bot de Telegram `@JJGeniallabsCatolicosBot` en un canal privado,
  enviando la versión aprobada en `revisar.html`.
