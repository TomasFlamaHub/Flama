# 10. Actualización automática (sin intervención)

```
Uber (reportes programados) ──► correo reportes@  ──┐
Justo (API)  ─────────────────────────────────────┼──► GitHub Actions (07:20 y 12:20) ──► Supabase ──► Panel
Rappi (envío programado por su ejecutivo, o manual) ┘        lee correo, carga, alertas        (Postgres)   (Streamlit)
```

Nada pasa por el chat ni por el repositorio: las claves viven en los *Secrets* de GitHub y Streamlit,
los datos en Supabase.

## Paso 1 · Base de datos en la nube (Supabase, gratis)
1. https://supabase.com → *Start your project* → entrar con GitHub.
2. *New project*: nombre `centro-control`, región **South America (São Paulo)**, inventar una
   contraseña de base de datos y guardarla.
3. Cuando esté listo: botón **Connect** (arriba) → pestaña **Connection string** → tipo **URI**,
   modo **Session pooler**. Copiar el texto (empieza con `postgresql://postgres.xxxx:...`) y
   reemplazar `[YOUR-PASSWORD]` por la contraseña del punto 2. Ese texto es el `DATABASE_URL`.

## Paso 2 · Correo de reportes
1. Crear una casilla exclusiva, p. ej. `reportes@flamahub.com` (Google Workspace).
2. Activar la verificación en 2 pasos de esa cuenta y crear una **contraseña de aplicación**
   (https://myaccount.google.com/apppasswords). Son 16 letras.

## Paso 3 · Secrets en GitHub
github.com/TomasFlamaHub/Flama → **Settings → Secrets and variables → Actions → New repository secret**:

| Nombre | Valor |
|---|---|
| `DATABASE_URL` | el texto del paso 1 |
| `IMAP_HOST` | `imap.gmail.com` |
| `IMAP_USER` | `reportes@flamahub.com` |
| `IMAP_PASSWORD` | la contraseña de aplicación del paso 2 |
| `ANTHROPIC_API_KEY` | (opcional) para el informe diario con IA |

## Paso 4 · Copiar la historia a Supabase (una vez)
GitHub → pestaña **Actions** → *Migrar base inicial a la nube (una sola vez)* → **Run workflow**.
Tarda ~1 minuto. Se puede repetir sin duplicar.

## Paso 5 · Conectar el panel a Supabase
share.streamlit.io → tu app → **⋮ → Settings → Secrets**, dejar así (agregar la línea DATABASE_URL):
```
APP_PASSWORD = "tu-clave"
DATABASE_URL = "postgresql://postgres.xxxx:...@...pooler.supabase.com:5432/postgres"
```
Guardar. El panel se reinicia y lee desde Supabase.

## Paso 6 · Programar los reportes de Uber al correo
Con Claude en Chrome (instrucciones en el chat): en Uber Eats Manager › Informes, crear reportes
**recurrentes diarios** para todas las tiendas de todas las marcas, enviados a `reportes@flamahub.com`:
Historial de pedidos · Detalles de las ganancias (nivel de artículo) · Tiempo de inactividad, y el
embudo de conversión diario por tienda si el portal permite programarlo.

## Paso 7 · Rappi y Justo
- **Rappi** no permite programar reportes desde el portal: pedirle al ejecutivo de cuenta el envío
  diario de la Relación de ventas y el Nivel de servicio a `reportes@flamahub.com`. Mientras tanto,
  se pueden subir a mano en la pantalla *Cargar reportes* del panel (van directo a Supabase).
- **Justo**: crear una clave de API (Configuraciones › API › Keys) y cargarla como secrets
  `JUSTO_API_TOKEN` y `JUSTO_API_BASE` (falta confirmar el endpoint de pedidos con su documentación).

## Cómo saber si funcionó
GitHub → **Actions** → *Corrida diaria*: cada ejecución muestra cuántos archivos leyó del correo y qué
cargó. También se puede lanzar a mano con **Run workflow**. En el panel, la barra lateral muestra la
fecha de la última actualización.
