# Saludos diarios · JJ Genial Labs

Genera cada mañana un saludo **católico** para WhatsApp basado en las **lecturas del día**
(primera lectura, salmo y evangelio), con tres mensajes completos y tres imágenes a color
sobre fondo blanco (frase de 8–10 palabras, referencia bíblica, fecha y pie **JJ Genial Labs**).

Todo funciona con servicios gratuitos: GitHub Actions + GitHub Pages + Supabase +
capa gratuita de Gemini. **Costo: $0.**

## Cómo funciona

1. `scripts/generar.py` obtiene las tres lecturas del día y, por cada una, pide a Gemini:
   - un **mensaje completo**: encabezado _"Buenos días familia y amigos"_ → cuerpo de hasta
     4 líneas (frase de la lectura + acciones aplicables en lo individual, en familia y en
     la sociedad) → cierre _"Bendecido día para todos"_;
   - una **ilustración SVG** (sin texto) que se renderiza y compone con la frase clave,
     la referencia, la fecha y el pie.
2. Se guarda en `docs/historial/AAAA-MM-DD/` (`lectura|salmo|evangelio` + `.png/.jpg/.svg`)
   y se actualizan `ultimo.json` e `indice.json`.
3. `scripts/supabase_sync.py` sube las imágenes a **Storage** y hace upsert de los tres
   mensajes en la tabla **`mensajes`** de Supabase.
4. GitHub Pages publica `docs/` como sitio estático.
5. Un cron de Actions lo lanza todos los días a las **06:30 (hora del centro de México)**.
6. Tú abres **`revisar.html`**, eliges/editas el mensaje que más te guste y lo apruebas.
7. El mensaje aprobado llega solo al **canal de Telegram** (automático cada 5 min, o al
   instante con el botón _Enviar ahora_), y tú lo reenvías a WhatsApp.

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

| Nombre           | Valor                                        |
| ---------------- | -------------------------------------------- |
| `GEMINI_API_KEY` | clave de Google AI Studio                    |
| `SUPABASE_URL`   | Project URL de Supabase                      |
| `SUPABASE_KEY`   | **Secret key** (`sb_secret_...`) de Supabase |

### 5. GitHub Pages

En **Settings → Pages** elige _Deploy from a branch_ → rama `main` → carpeta `/docs`.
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

## Fase 2 — Canal de Telegram

### 1. Crear el bot y el canal

1. En Telegram, habla con **@BotFather** → `/newbot` → nombre _JJ Genial Labs Católicos_
   → usuario `JJGeniallabsCatolicosBot` → copia el **token**.
2. Crea un **canal privado** (p. ej. _JJ Genial Labs · Saludos_).
3. En los ajustes del canal → **Administradores** → añade al bot con permiso de
   **publicar mensajes**.
4. Publica un mensaje de prueba en el canal y obtén el **chat id** (reenvía ese mensaje a
   **@getidsbot**; el id tiene forma `-100XXXXXXXXXX`).

### 2. Secretos de GitHub

| Nombre               | Valor                    |
| -------------------- | ------------------------ |
| `TELEGRAM_BOT_TOKEN` | token de @BotFather      |
| `TELEGRAM_CHAT_ID`   | id del canal (`-100...`) |

### 3. Columna de control

```sql
alter table public.mensajes add column if not exists enviado_en timestamptz;
grant update (enviado_en) on public.mensajes to anon;
```

### 4. Envío

- **Automático**: workflow `telegram.yml` corre **cada 5 minutos**, busca mensajes con
  `estado='aprobado'` y `enviado_en is null`, los envía (foto + texto) y los marca.
  También se puede disparar a mano desde **Actions → Enviar a Telegram**.
- **Instantáneo**: Edge Function `supabase/functions/enviar-telegram` (secretos
  `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` en el Dashboard de Supabase) y el botón
  **📤 Enviar ahora** en `revisar.html`; su URL va en `docs/config.json → telegram_func`.

## Fase 3 — Tema unificado, lecturas y oraciones especiales

### 1. Diseño compartido

`docs/estilos.css` usa la misma paleta que **reflexiones-catolicas**
(`https://catolicos.likesyou.org/`): violeta `#4a2c5a`, oro `#c9a227`, crema
`#f7f3ec`, títulos Georgia, tarjetas con radio 16px y cabecera con degradado.
`index.html`, `revisar.html` e `historial.html` comparten hoja de estilos y tienen
enlaces cruzados con Reflexiones.

### 2. Columna con la lectura en `revisar.html`

A la derecha de la imagen aparece un panel con pestañas
**Primera lectura · Salmo · Evangelio** y el texto completo de cada uno (campo
`fuente` de Supabase), con botón **Copiar**. En móvil el panel baja debajo de la
imagen. Al hacer clic en la cabecera de un mensaje se selecciona su lectura.

### 3. Oraciones especiales con IA

En `revisar.html`, panel **🙏 Oración especial**:

1. Elegir tipo (cumpleaños, salud, difunto, onomástico, boda, bautizo,
   comunión, graduación, trabajo, viaje, consuelo u **Otro**).
2. Escribir el motivo (p. ej. _"cumpleaños de María, 15 años"_). Obligatorio en _Otro_.
3. **✨ Generar con IA** → Edge Function `generar-oracion` (Gemini), que guarda
   la oración en `public.oraciones` y la muestra lista para editar.
4. **Guardar cambios / Aprobar y elegir / Copiar / 📤 Enviar ahora / 📱 WhatsApp**.

El envío de oraciones lo atiende la misma Edge Function `enviar-telegram` con
`{"oracion_id": N}`.

SQL de la tabla (ejecutada en Supabase):

```sql
create table if not exists public.oraciones (
  id bigint generated always as identity primary key,
  fecha date not null default current_date,
  categoria text not null, motivo text default '', titulo text default '',
  cuerpo text default '', referencia text default '', frase text default '',
  estado text not null default 'borrador',
  creado_en timestamptz not null default now(),
  editado_en timestamptz, enviado_en timestamptz
);
alter table public.oraciones enable row level security;
create policy "lectura publica" on public.oraciones for select using (true);
create policy "edicion publica" on public.oraciones for update using (true) with check (true);
create policy "insercion publica" on public.oraciones for insert with check (true);
grant select, insert, update, delete on public.oraciones to anon;
grant all on public.oraciones to service_role;
grant usage, select on sequence public.oraciones_id_seq to anon, service_role;
```

> La función `generar-oracion` necesita el secret `GEMINI_API_KEY` en el Dashboard
> de Supabase. Se copió desde los secrets de GitHub con el workflow temporal
> `copiar-secrets.yml` (usa `SUPABASE_ACCESS_TOKEN`, también guardado en GitHub).

## Fase 4 — Audio, recordatorio, borrado y panel

### 1. 🔊 Audio con voz neuronal

`scripts/generar_audio.py` usa **edge-tts** (voces neuronales gratuitas de
Microsoft, `es-MX-DaliaNeural` por defecto — mucho más natural que las voces
clásicas). El workflow `diario.yml` genera automáticamente un MP3 por lectura
en `docs/historial/<fecha>/<tipo>.mp3` y lo sube al bucket `saludos`.

Botones en `index.html` y `revisar.html`: **🔊 Escuchar audio** y
**📱 Compartir audio** (nota de voz para WhatsApp).

### 2. ⏰ Recordatorio 07:00

`scripts/recordatorio.py` + workflow `recordatorio.yml` (cron `0 13 * * *` =
07:00 MX). Si no hay ningún mensaje aprobado sin enviar, el bot avisa al canal.
También avisa de onomásticos/cumpleaños (1 y 7 días) y de las **próximas
celebraciones** (precepto, devociones y penitencia) según `scripts/fiestas.json`.
También se puede disparar a mano en **Actions → Recordatorio 07:00**.

#### Celebraciones (`scripts/fiestas.json`)

Cada línea del aviso lleva su nota: ⛪ **misa obligatoria**, 📿 **no es de
precepto**, 🙏 **devoción** o 🕊️ **penitencia** (ayuno/abstinencia).

Misa obligatoria en México según las «Normas CEM a luz del Nuevo CDC»
(canon 1246 §2), además de los domingos: **1 de enero** (Santa María, Madre
de Dios), **12 de diciembre** (Guadalupe), **25 de diciembre** (Navidad) y
**Corpus Christi** (jueves móvil). La CEM lista como **no** de precepto: 8
dic, 19 mar, 29 jun, 15 ago y 1 nov; Epifanía y Ascensión se trasladan al
domingo.

El archivo incluye además devociones populares (Virgen del Carmen, San Judas,
San Antonio, Fátima…), penitencia (Ceniza, Viernes Santo) y el **1 de cada
mes** (Divina Providencia, que cede si ese día ya hay otra celebración).
Las fechas móviles (Ceniza, Semana Santa, Corpus, Pentecostés, Cristo Rey…)
se calculan con la Pascua; el algoritmo está verificado contra los
calendarios 2026-2027 publicados.

Para cambiar los avisos, edita `avisos_dias` (0 = el día mismo, 1-7 = días
antes; acepta valores de 0 a 7). Para agregar una celebración, añade un
objeto con `mes` y `dia`, `regla` (ver `REGLAS` en `recordatorio.py`) o
`todos_los_meses: true`. El JSON se lee en el Actions al hacer checkout, así
que hay que subirlo al repo.

### 3. 🗑️ Borrar mensaje enviado por error

Al enviar, `enviar-telegram` guarda `telegram_message_id` en `mensajes` /
`oraciones`. El botón **🗑️ Borrar de Telegram** llama a la Edge Function
`borrar-telegram` con `{fecha, tipo}` o `{oracion_id}`; borra el mensaje y
permite volver a enviarlo corregido.

SQL añadido:

```sql
alter table public.mensajes add column if not exists telegram_message_id bigint;
alter table public.oraciones add column if not exists telegram_message_id bigint;
grant update (telegram_message_id, enviado_en) on public.mensajes to anon, service_role;
grant update (telegram_message_id, enviado_en) on public.oraciones to anon, service_role;
```

### 4. 📊 Panel único y estadísticas

`docs/panel.html` reúne Saludo · Revisar · Historial en pestañas con un iframe.
`historial.html` muestra tarjetas con **días con saludo, racha actual,
mensajes aprobados y enviados a Telegram**.

## Fase 5 — Versiones, tono, santo, exportar, PWA y reacciones

### 6. 🕓 Versiones guardadas

Antes de **Guardar cambios** o **Aprobar**, `revisar.html` inserta una copia del
mensaje en `public.versiones`. El botón **🕓 Versiones** de cada tarjeta abre un
modal con las últimas 20 versiones y permite **↩️ Restaurar** (guardando antes
la versión actual). Tabla creada con RLS y grants `anon`/`service_role`.

### 7. 🎛️ Tono configurable

- En oraciones especiales: selector **Cercano / Íntimo / Solemne / Juvenil**;
  el tono se envía a `generar-oracion` y se guarda en `oraciones.tono`.
- En el saludo diario: el workflow `diario.yml` tiene el parámetro **tono** y lo
  pasa a `generar.py` como `TONO` (por defecto `cercano`).

### 8. ⛪ Santo del día

`generar.py` añade una cuarta tarjeta (`tipo='santo'`) con la memoria del día
(campo `celebracion` de la API litúrgica). Si no hay celebración, se omite.
Tiene frase/imagen propia y fallback determinista; el sync y las páginas ya
aceptan el cuarto tipo.

### 9. 📤 Exportar

En `historial.html`: **📄 Exportar JSON** (todos los días en un archivo) y
**🖨️ Exportar PDF / imprimir** (abre todos los detalles y usa la hoja de
impresión de `estilos.css`).

### 10. 🌐 PWA

`manifest.webmanifest`, `icon-192.png`, `icon-512.png` y `sw.js` (network-first:
nunca muestra páginas viejas). Se registran desde `comun.js` en todas las
páginas → **Instalar app** desde el navegador del teléfono.

### 11. 🔁 Reacciones ❤️

`scripts/reacciones.py` (paso previo del workflow diario) consulta
`getUpdates` del bot, guarda ❤️/👍/🙏 en `public.reacciones`, relaciona el
mensaje más reaccionado con su tipo y escribe una pista de estilo en
`public.preferencias`. `generar.py` la lee y la añade al prompt.

### 12. 📱 Más apps de compartir

Botones **✈️ Telegram**, **✉️ Correo** y **📋 Copiar todo** en `index.html`,
`revisar.html` y las oraciones especiales (además de WhatsApp y audio).

## Regenerar un día

En `historial.html` o `revisar.html`, el botón **Regenerar este día** abre el workflow
manual. Escribe la fecha y activa _Regenerar_ (esto sí reemplaza el texto y limpia la
edición). El upsert evita duplicados.

## Calidad de los retos (juez anti-vagos)

`scripts/desafios_ordinario.py` escribe `docs/tiempo-ordinario.json`. Además de validar el
formato (título, cita de 3–12 palabras, explicación de 25–45), cada reto pasa por un **juez de
IA** que lo rechaza si la explicación se queda en disposición interior o metáfora sin decir
cómo hacerlo («deja que el Espíritu Santo guíe», «sé eco de la verdad», «renueva tu bautismo»).
Si el juez no responde, el reto se acepta para no bloquear el workflow.

```bash
export GEMINI_API_KEY="$(cat ~/.config/opencode/secrets/gemini.key)"
python3 scripts/desafios_ordinario.py --juzgar              # lista los retos vagos
python3 scripts/desafios_ordinario.py --juzgar --arreglar   # los borra para regenerarlos
python3 scripts/desafios_ordinario.py --desde 2027-01-24 --hasta 2027-02-07  # genera ese rango
```

Las fechas ya presentes se omiten (no duplica); las de Adviento, Cuaresma y Semana Santa se
guardan como marcador sin gastar IA.

## Retención (no satura almacenamiento)

- `*.png` (resolución completa): se elimina a los **30 días**.
- `*.jpg` (comprimido): se elimina a los **90 días**.
- `meta.json` + `*.svg`: se conservan **para siempre** (pesan pocos KB).
  El PNG siempre se puede regenerar desde el SVG.

## Notas

- Sin clave de Gemini el sistema funciona igual, con textos y una ilustración de respaldo.
- El envío a WhatsApp es manual desde la página (compartir imagen + texto juntos).
- El bot de Telegram `@JJGeniallabsCatolicosBot` publica en el canal privado
  `JJ Genial Labs · Saludos` la versión aprobada en `revisar.html`.
