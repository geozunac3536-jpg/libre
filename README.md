# The Omnikernel — Conector Remoto MCP para Claude (Caja Cerrada v2.1)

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

Secret opcional: `OMNIKERNEL_MEMORIA_KEY` (llave de la memoria; si no existe, se usa `OMNIKERNEL_VAULT_KEY`).

## Cómo conectar Claude a este conector

1. Enciende la ventanilla (sección anterior) y copia la URL `https://....trycloudflare.com/mcp` de la corrida.
2. En Claude (web), abre **Plugins** (`claude.ai/plugins`; en algunas cuentas **Customize › Connectors**) → **Add** → **Add custom connector**.
3. Pega la URL que termina en `/mcp` y pulsa **Connect**. Se abre la pantalla de autorización del conector: escribe tu `OMNIKERNEL_MCP_TOKEN`.
4. En el chat, activa el conector en el menú **+** (Plugins o Connectors). La conexión pasa también a la app móvil.

La URL `trycloudflare.com` cambia en cada corrida y deja de existir cuando termina el workflow: cada vez que la
enciendas, actualiza la URL del conector en Claude. Para una URL fija, despliega con `render.yaml` o el `Dockerfile`.
Prefiere el flujo de autorización (paso 3) a la URL con la llave dentro (`/mcp/<TOKEN>`), que deja el token guardado en la URL.
