# The Omnikernel — Conector Remoto MCP para Claude (Caja Cerrada v2.4)

Pasarela remota compatible con **Anthropic Model Context Protocol (MCP · Streamable HTTP)** diseñada para operar desde la nube sin depender del navegador móvil en segundo plano y sin exponer el código fuente interno de `the_omnikernel-1.0.0-py3-none-any.whl`.

## Estructura y Custodia de Propiedad Intelectual

- **`servidor_mcp_caja_cerrada.py`**: Adaptador externo JSON-RPC 2.0 (`/mcp`), control de acceso `Bearer`, escudo anti-extracción y notario de recibos en árbol de Merkle SHA-256 (0 dependencias externas; cubierto por `LICENSE`).
- **`omnikernel_caja_cerrada.vault.json`**: Bóveda cifrada autenticada (`HKDF-SHA256 + CTR-HMAC-SHA256 + EtM-HMAC-SHA256`) que resguarda los `19,182` bytes exactos de `the_omnikernel-1.0.0-py3-none-any.whl` (`SHA-256: 4ea4ec511f15cac11e2f24a84ba29aa3b06b989a3f474b4552a9906923ccac49`). Este binario cifrado es propiedad exclusiva de su autor para evaluación en Caja Cerrada (*As-Is*) y únicamente puede abrirse en memoria RAM mediante el Secret privado `OMNIKERNEL_VAULT_KEY`.
- **`.github/workflows/caja_cerrada_claude.yml`**: Ejecutor en la nube de GitHub Actions. Mantiene viva la dirección `https://.../mcp` en un servidor Ubuntu de GitHub aunque cierres Chrome o bloquees tu teléfono, y sella automáticamente `acta_cierre_mcp_claude.json` al terminar o cancelar.
- **`Dockerfile` y `render.yaml`**: Configuración lista para despliegue 24/7 con URL fija permanente en contenedores (Render, Koyeb o Railway).

## Configuración Única de Secrets en GitHub

En tu repositorio entra a **Settings → Secrets and variables → Actions → New repository secret** y registra:

1. `OMNIKERNEL_VAULT_KEY`: Llave privada de 256 bits que abre la bóveda en RAM.
2. `OMNIKERNEL_MCP_TOKEN`: Tu llave personal `Bearer` para autenticar Claude.

## Cómo encender la ventanilla para Claude App

1. Ve a la pestaña **Actions → Caja Cerrada MCP para Claude (Nube Independiente) → Run workflow** e indica los minutos deseados (por defecto `45`).
2. Abre el paso **4. Abrir Conector Remoto HTTPS /mcp para Claude** y copia la línea `URL PÚBLICA PARA CLAUDE APP / WEB : https://....trycloudflare.com/mcp` (también aparece en el resumen de la corrida).
3. Registra o actualiza esa URL en Claude con tu `OMNIKERNEL_MCP_TOKEN`. Ya puedes cerrar Chrome y conversar desde la app móvil de Claude.
4. Para apagar la ventanilla al instante (*Kill-Switch*), pulsa **Cancel workflow** en GitHub Actions y descarga el artefacto `acta-forense-merkle-claude-...`.

## Interlocutor Omnikernel (en paralelo al conector)

La carpeta [`interlocutor/`](interlocutor/README.md) agrega un asistente determinista que opera solo con
`the_omnikernel` y responde desde **tu memoria** (archivos `.xlsx`, textos y fuentes que tú le des, guardados cifrados).
Cita literal con su fuente (archivo · hoja · fila o celda) o calcula con la librería; si le falta algo, pide solo eso,
y puede usar una URL pública como fuente externa marcada aparte. `EVetoGate` decide cada salida y cada turno queda
sellado con SHA-256 y raíz de Merkle. En Claude aparece como `omnikernel_interlocutor` y `omnikernel_memoria`.

**Coherencia interactiva (v2.4):** la octava herramienta MCP, `omnikernel_coherencia_interactiva`, evalúa un texto
candidato con el Protocolo Fractal de tokens (R_H = H(W1) − H(W2) frente a u1/s5, equilibrio Intuición‑Sesgo,
h(B)/h(I), Coherencia_Objetivo, régimen y prescripción determinista). Con `x` evalúa solo el equilibrio. Las
instrucciones del conector piden a Claude pasar por ella cada síntesis o comparación que redacte sobre datos del marco
antes de responder. Funciona hoy con `the_omnikernel` v1.0.0 y delega en `the_omnikernel.coherencia` cuando la bóveda
trae v2.x. El conector y `herramientas/rehacer_llaves_colab.py` admiten v1.0.0, v2.0.0
(`a8efd7135558148168eddb68766724151977cc4dbc9c38cb2212486cf6736ea1`) y v2.0.1
(`2a409f558c795269c657624f8abdf2f22cf5a9725c697ee64efe159a59a3499d`). Para la bóveda conviene v2.0.1: en v2.0.0 los
patrones de `EscudoDocumental` no reconocen fechas ni montos.

Secret opcional: `OMNIKERNEL_MEMORIA_KEY` (llave de la memoria; si no existe, se usa `OMNIKERNEL_VAULT_KEY`).

## Si no conoces tus Secrets: rehacer las llaves desde Colab

GitHub no deja leer el valor de un Secret, pero sí reemplazarlo. `herramientas/rehacer_llaves_colab.py`:

- genera llaves nuevas;
- vuelve a cifrar tu `.whl` en la bóveda y comprueba que el conector la abre;
- guarda las llaves en tu Drive;
- sube la bóveda y reemplaza los Secrets con tu token de GitHub.

Celda de Colab:

```
!git clone -q https://github.com/geozunac3536-jpg/libre /content/libre
%run /content/libre/herramientas/rehacer_llaves_colab.py
```

Permisos del token *fine-grained*, solo para `libre`:

- **Contents: Read and write** (obligatorio).
- **Secrets: Read and write** (para reemplazarlos por ti).
- **Actions: Read and write** (para encender el workflow por ti).

Sin los opcionales, el script te dice qué pegar y dónde.

## Servidor permanente (sin correr el workflow)

El workflow sirve para encender la ventanilla un rato. Para tenerla siempre disponible, despliega el `Dockerfile`
en un servicio que lo mantenga en línea. La URL queda fija y no cambia.

| Servicio (plan gratuito) | Qué pasa sin tráfico | Despertar |
|---|---|---|
| **Koyeb** (recomendado) | Duerme tras 1 hora | Segundos |
| **Render** (`render.yaml`) | Duerme tras 15 minutos | Cerca de 1 minuto |

Lo que sobrevive a cada reinicio:

- **Conexión de Claude:** los tokens OAuth van firmados con tu `OMNIKERNEL_MCP_TOKEN`, no guardados en RAM.
  Siguen valiendo al despertar. Cambiar esa llave los invalida todos.
- **Memoria:** con `OMNIKERNEL_GITHUB_TOKEN`, cada cambio se sube cifrado a la rama `memoria` del repositorio y se
  descarga al arrancar. No va a `main`, para no provocar un redespliegue en cada guardado.

### Koyeb, paso a paso

1. Crea tu cuenta en koyeb.com e inicia **Create Web Service** → **GitHub** → repositorio `libre`, rama `main`.
2. Constructor: **Dockerfile**. Puerto expuesto: **8000** (HTTP). Health check: ruta `/salud`.
3. En **Environment variables**, como *secret*:
   - `PORT` = `8000`
   - `OMNIKERNEL_VAULT_KEY`
   - `OMNIKERNEL_MCP_TOKEN` (obligatorio en un servidor permanente)
   - `OMNIKERNEL_MEMORIA_KEY` (opcional; si falta, se usa la de la bóveda)
   - `OMNIKERNEL_GITHUB_TOKEN`: token *fine-grained* de GitHub, solo para el repositorio `libre`, con permiso
     **Contents: Read and write**. Se crea en GitHub → Settings → Developer settings → Fine-grained tokens.
4. Despliega. Tu dirección queda como `https://<servicio>-<cuenta>.koyeb.app`.

Con Render: **New** → **Blueprint** → este repositorio (`render.yaml` ya trae las variables; solo pon sus valores).

## Página de sesión en vivo

En la dirección del servidor, `/sesion` abre la sesión. Pide tu `OMNIKERNEL_MCP_TOKEN` y deja una cookie
`HttpOnly` de 12 horas. Tiene:

- **Caja de ingesta .xlsx:** lo que sueltas ahí se guarda en la memoria (fuente primaria), cifrado y con su SHA-256.
- **Chat:** pregunta, celda (`03!F11`) o cálculo. Admite adjuntos `.pdf`, `.txt`, `.md`, `.csv`, `.html`, `.py` y
  `.json` como fuente de esa pregunta. Los `.py` además se auditan con `CanonAST`. El texto del `.pdf` se extrae en
  tu navegador con pdf.js.
- **En vivo:** cada 3 segundos muestra los turnos que llegan por otros canales, por ejemplo Claude por MCP.
- **Modo Consulta / Coherencia:** junto al botón Enviar. En Coherencia el texto va a `POST /api/coherencia` (misma
  sesión) y la banda de estado muestra Intuición I, Sesgo B, R_H (bits), h(B)/h(I), Coherencia, Régimen y la
  prescripción. `equilibrio x=1/3 tau=1` en ese modo evalúa solo el equilibrio.

Para la página del repositorio en GitHub Pages: **Settings → Pages → Branch `main`, carpeta `/docs`**. Ahí,
`docs/index.html` muestra si el servidor está en línea y abre la sesión. No guarda ninguna llave.

## Cómo conectar Claude a este conector

1. En Claude (web), abre **Plugins** (`claude.ai/plugins`; en algunas cuentas **Customize › Connectors**) →
   **Add** → **Add custom connector**.
2. Pega `https://<tu servidor>/mcp` y pulsa **Connect**. En la pantalla de autorización escribe tu `OMNIKERNEL_MCP_TOKEN`.
3. En el chat, activa el conector en el menú **+**. La conexión pasa también a la app móvil.

Con el servidor permanente, esto se hace una sola vez. Con el workflow, la URL `trycloudflare.com` cambia en cada
corrida y hay que actualizarla.
