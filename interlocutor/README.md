# Interlocutor Omnikernel

Asistente determinista que opera **solo** con `the_omnikernel` v1.0.0 y responde desde **tu memoria**: los
archivos `.xlsx`, textos y fuentes que tú le des. Va en paralelo al conector MCP de este repositorio. En Claude
aparece como dos herramientas: `omnikernel_interlocutor` y `omnikernel_memoria`.

## Cómo trabaja

`the_omnikernel` no contiene un modelo de lenguaje, así que el interlocutor no redacta texto nuevo: cita o calcula.

| Pides | Responde |
|---|---|
| Una celda: `03!F11`, `'03_Invariantes_y_Kappa_80d'!E11` | El valor tal como está guardado en el `.xlsx` de la memoria (todas sus cifras) y su fórmula |
| Una pregunta en texto libre | La fila o el fragmento **literal** de la memoria que más términos comparte, con su cita (archivo · hoja · fila) |
| Un cálculo (una operación por pregunta): `phi0`, `constantes`, `A*(Z=26)`, `h(LI=0.5)`, `H(LI=0.5)`, `fragilidad(LI=0.5)`, `pliegue z=1.5`, `radial x=2`, `poligono N=360`, `lbcu Q=0.5 Sigma=0.8 tau=1` (con `kappa`, `kappa_dinamica` y `verificar`), `forma x=0.5`, `derivada x=0.5`, `nivel x=0.5`, `velocidad maxima`, `tanh x=2`, `pow base=2 exp=0.5`, `malla (0.5, 0.5, 0.25); (1, 1, 0.5)`, `autodiagnostico` | El valor que da la librería, con `certificar_decimales` (10 a 600 decimales; 80 por omisión) |
| Una pregunta con `url` | El fragmento literal de esa página o `.xlsx` público, marcado **FUENTE EXTERNA**, con URL y SHA-256 |

| `¿cómo se deduce φ?` · `cadena de 03!E11` | La cadena de deducción **escrita en tus .xlsx**: la celda, su fórmula, y hacia atrás cada celda de la que depende, con su valor (guardado, o evaluado en Base-10 si la celda no guarda valor) y su rótulo. No se agrega ningún paso. Si sigue, dice desde qué celda pedir la continuación, y lista otras filas candidatas |
| Seguimiento: `¿y E12?` · `¿y en la hoja 16?` · `¿y su fórmula?` · `¿y con z=2?` · `¿y dónde termina?` | Usa la pregunta anterior con una regla explícita (misma hoja, misma celda, mismo cálculo con el parámetro nuevo, o términos anteriores más los nuevos) y lo dice en `contexto` |
| `… como python` · `… en csv` · `… en json` · `… en texto` | El entregable descargable. `como python` da un script que reproduce el cálculo con the_omnikernel (auditado con `CanonAST`) |

Elección de la fila en una deducción libre: más términos de la pregunta → mayor «pureza» de alguna celda de texto
(fracción de sus términos que son de la pregunta) → tiene fórmula → define el valor en su propia hoja → primera en aparecer.
Sinónimos: una lista fija de palabras de uso general (apagar/detener, valor/cifra, celda/casilla, …); ningún término del
marco se renombra. Las letras griegas y su nombre latino son el mismo término (φ = phi, Σ = Sigma).

La compuerta de la librería (`EVetoGate.juzgar` con `EscudoDocumental`) decide cada salida:

- `RESPUESTA_DEMOSTRADA`: cita o cálculo.
- `EXTRAPOLADO_CON_RESERVA_EXPRESA`: cita, más la lista de términos de la pregunta que la fuente no tiene.
- `PUENTE_PEDIR_FALTANTE`: no responde; pide **solo** lo que falta (un parámetro del cálculo, una hoja que no
  existe, o un dato o fuente sobre los términos que no aparecen en la memoria).
- `SILENCIO`: no responde (por ejemplo, si la pregunta trae una fecha o un monto que la fuente contradice).

Cada turno se sella con `SelloForense` (SHA-256) y se encadena en una raíz de Merkle. La hoja de un turno no lleva
la hora: la misma pregunta con la misma memoria da siempre la misma hoja.

## Fuentes, en orden

1. **Memoria (primaria):** lo que agregas tú. Se guarda íntegro, con su SHA-256, cifrado en `interlocutor/memoria.vault.json`.
2. **Texto del turno:** `texto_fuente` de una pregunta; vale solo para esa pregunta.
3. **Fuente externa:** `url` de una pregunta; se cita aparte y no entra a la memoria salvo que la agregues.

**Carpeta del repositorio `interlocutor/corpus/`:** ahí puedes poner `.xlsx`, `.txt` y `.md` con un commit. Se leen al
arrancar el servidor, después de la memoria, y se citan como `PRIMARIA_REPOSITORIO` (con consulta de celdas en los
`.xlsx`). El repositorio es público: pon ahí solo lo que ya sea público. Lo privado va en la memoria cifrada.
Trae el Compendio v8.2 determinista publicado en Zenodo (10.5281/zenodo.25174828), SHA-256
`407ab85ce39ba193a9073a9cf24567340768a1408684a0d15bc346927f85e663`, y el libro del Protocolo Fractal de tokens
`Protocolo_Fractal_Tokens_Coherencia_TCDS.xlsx` (SHA-256
`2981981f549792f829ac7cfd1d7a0dc6e1e178773d265b352c855de7fc901604`). Ninguno tiene fórmulas estadísticas.

**Valores de las celdas:** el valor guardado (`<v>`) se cita intacto (`origen_valor: valor_guardado`). Si una celda
tiene fórmula y ningún valor guardado, `lector_xlsx` la evalúa al leerla en Base-10 (`Decimal`, `ROUND_HALF_EVEN`,
160 cifras, con caché y detección de ciclos) y la cita como `evaluado_base10_desde_formula`. Admite `+ − * / ^ &`,
comparadores, referencias de la misma hoja o de otra (`Hoja!E11`, `'Hoja'!$E$11`), rangos `A1:B5` y SQRT, LN, EXP,
ABS, MIN, MAX, SUM, COUNT, COUNTA, INT, FLOOR, ROUND, IF, AND, OR, y además MOD, LOG10, COUNTIF, COUNTIFS, INDEX,
MATCH (coincidencia exacta), LEN, TEXT ("0" y "0.000…") y NOT, que usan los dos libros del corpus. Una fórmula con AVERAGE, MEDIAN, STDEV, VAR, RAND o PI no se evalúa: queda
`veto_formula_no_determinista`.

## Reglas (enteros y Decimal; sin azar ni estadística)

- **Términos:** palabras de 3 o más letras, en minúsculas y sin acentos, sin la lista fija `PALABRAS_VACIAS`. Se
  comparan por raíz: se quita una terminación de la lista fija `SUFIJOS` si quedan al menos 4 letras. Además cuentan
  los identificadores exactos (`B`, `E11`, `Z1`, `R4`, `55`).
- **Invariantes:** los que extrae `EscudoDocumental.extraer_invariantes` (montos, fechas, expedientes, …).
- **Fragmento elegido:** más términos en común → más invariantes en común → el más corto → el primero. Si es un
  título, la sección completa, mientras no pase de 1500 caracteres (si pasa, solo el fragmento; nunca se corta un texto).
- **Sigma** = términos hallados / términos de la pregunta. **Q** = invariantes hallados / invariantes de la pregunta
  (1 si no trae). **tau_C** = 1 con al menos un término en común.
- **Sin respaldo** (ningún término en ninguna fuente) o **cálculo sin parámetros**: tau_C = −1 → la compuerta retiene
  y pide lo que falta.
- **Cálculo de la librería:** Q = Sigma = 1, tau_C = 1. **Celda de un .xlsx:** valor guardado; si no lo hay, el evaluado en Base-10 desde su fórmula (`origen_valor`).

**Neutralidad:** el interlocutor no añade juicios propios; su texto fijo son etiquetas y la lista de lo que falta.
Lo que cita es lo que dice tu memoria, con la fuente a la vista.

## Memoria

```bash
export OMNIKERNEL_MEMORIA_KEY='tu llave'          # o usa la misma OMNIKERNEL_VAULT_KEY
python3 -m interlocutor --agregar Compendio.xlsx   # .xlsx, .txt o .md; se guarda cifrada
python3 -m interlocutor --agregar-url https://…    # guarda el contenido de una URL
python3 -m interlocutor --memoria                  # lista entradas, raíz de Merkle y estado
python3 -m interlocutor --quitar ID
git add interlocutor/memoria.vault.json && git commit -m "Memoria" && git push
```

Desde Claude: `omnikernel_memoria` con `accion` = `agregar_xlsx_base64`, `agregar_texto`, `agregar_url`, `listar`,
`quitar` o `guardar`. Cada cambio hecho desde Claude o desde la página se guarda solo.

Con `OMNIKERNEL_GITHUB_TOKEN`, cada cambio se sube también a la rama `memoria` del repositorio y se descarga
al arrancar (`persistencia_github.py`).

Cifrado: HKDF-SHA256 + CTR-HMAC-SHA256 + HMAC-SHA256, el mismo esquema de la bóveda del conector. Es determinista:
la misma memoria con la misma llave da el mismo archivo. El archivo no guarda en claro nombres, huellas ni número de
entradas. Si la bóveda existe pero la llave no la abre, el interlocutor arranca con la memoria vacía y **no la
sobrescribe**. Sin llave, la memoria vive solo en RAM.

## Coherencia interactiva

`coherencia_interactiva.py` (`MotorCoherenciaInteractiva`) aplica el Protocolo Fractal de tokens a un texto candidato:
1 token = u1, N ≥ 8; clases T_INV (cajón 1), T_POD (2), T_REL (3) y T_INE (4); bisección W1/W2 en N//2; entropía de
Shannon sobre los 4 cajones; R_H = H(W1) − H(W2) frente a u1/s5 = 0.20; tau_c ∈ {1, 0, −1}; x = n_gob/n_lib;
I = Sigma_r y B = Q_r de y² − x·y − x = 0; h(B)/h(I); Coherencia_Objetivo y uno de 9 regímenes; veredicto de EVetoGate
y sello SHA-256 del acta. Con `the_omnikernel` v2.0.0 delega en `kernel.coherencia`; con v1.0.0 hace lo mismo con
`kernel.semilla`, `kernel.perfil`, `kernel.lbcu`, `kernel.eveto` y `SelloForense` (la misma acta, el mismo SHA-256).
Además entrega `prescripcion_determinista`: los T_INE de W2 a extirpar, las anclas o podas que faltan para x = 1, los
enlaces T_REL que faltan si hay sobrepoda y los bits de R_H que faltan para el umbral.

Comandos del interlocutor (en cualquier canal):

| Comando | Qué hace |
|---|---|
| `coherencia: <texto de 8 o más tokens>` (o `modo="coherencia"`) | Protocolo completo, sellado en la raíz de Merkle; `texto_fuente` es el texto de origen |
| `equilibrio x=<numero o a/b> [tau=<-1\|0\|1>]` | Solo el equilibrio Intuición‑Sesgo |
| `trayectoria coherencia` | `MotorVentanaEdge` sobre la historia de Coherencia_Objetivo y R_H de esta conversación |
| `… como python` | Script que reproduce `coherencia:` o `equilibrio`, auditado con CanonAST (0 riesgos) |

En Claude: `omnikernel_coherencia_interactiva` (texto_candidato, texto_origen, x, tau_C). En la sesión web: el
selector Consulta / Coherencia y `POST /api/coherencia`.

## Página de sesión

`/sesion` en el servidor: acceso con `OMNIKERNEL_MCP_TOKEN`, caja de ingesta `.xlsx` y chat con adjuntos `.pdf`,
`.txt`, `.md`, `.csv`, `.html`, `.py` y `.json` (`adjuntos.py` los convierte a texto citable sin alterar cifras; los
`.py` pasan por `CanonAST`). Muestra en vivo los turnos de otros canales, como Claude por MCP. Ver el README raíz.

## Uso

```bash
python3 -m interlocutor                                     # conversación
python3 -m interlocutor --pregunta "03!F11"
python3 -m interlocutor --pregunta "phi0" --decimales 200 --json
python3 -m interlocutor --pregunta "…" --url https://…
python3 -m interlocutor --modo coherencia --pregunta "Desde u1=1 k=0 sin muletas …"
python3 -m unittest interlocutor.pruebas_interlocutor -v    # pruebas
```

## Carga de la librería

`cargar_omnikernel()` llama a `asegurar_the_omnikernel()` del conector: abre `omnikernel_caja_cerrada.vault.json` en
RAM con `OMNIKERNEL_VAULT_KEY`, o usa un paquete ya instalado. El `.whl` en claro no se sube (`.gitignore`).
El `.xlsx` se lee con la biblioteca estándar (`zipfile` + `xml`); el cifrado usa `hashlib`/`hmac`, porque la
librería no trae esas funciones. Todo lo demás (Decimal, compuerta, auditoría de invariantes, sellos y Merkle)
lo hace `the_omnikernel`.
