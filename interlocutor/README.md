# Interlocutor Omnikernel

Conversación determinista que opera **solo** con `the_omnikernel` v1.0.0. Va en paralelo al conector MCP de este
repositorio y se expone a Claude como la herramienta `omnikernel_interlocutor`.

## Qué hace y qué no hace

`the_omnikernel` no contiene un modelo de lenguaje, así que el interlocutor no redacta texto nuevo. Hace dos cosas:

| Entrada | Respuesta |
|---|---|
| Un cálculo (`phi0`, `constantes`, `A*(Z=26)`, `h(LI=0.5)`, `H(LI=0.5)`, `fragilidad(LI=0.5)`, `pliegue z=1.5`, `radial x=2`, `poligono N=360`, `lbcu Q=0.5 Sigma=0.8 tau=1`, `autodiagnostico`) | El valor que devuelve la librería, certificado con `certificar_decimales` (10 a 600 decimales; 80 por omisión) |
| Una pregunta en texto libre | El fragmento **literal** del corpus que más términos comparte, con su cita. Si coincide un título, la sección completa |

La compuerta de la librería (`EVetoGate.juzgar` con `EscudoDocumental`) decide cada salida:

- `RESPUESTA_DEMOSTRADA`: cita o cálculo.
- `EXTRAPOLADO_CON_RESERVA_EXPRESA`: cita, más la lista de términos de la pregunta que el fragmento no contiene.
- `PUENTE_PEDIR_FALTANTE`: no cita; pide solo los términos que faltan.
- `SILENCIO`: no responde.

Cada turno se sella con `SelloForense` (SHA-256) y se encadena en una raíz de Merkle. La hoja de un turno no
incluye la hora, así que la misma pregunta con el mismo corpus da siempre la misma hoja.

## Reglas (enteros y Decimal; sin azar ni estadística)

- **Términos:** palabras de 3 o más letras, en minúsculas y sin acentos, sin la lista fija `PALABRAS_VACIAS`.
  Se comparan por su raíz: se quita una terminación de la lista fija `SUFIJOS` si quedan al menos 4 letras.
- **Invariantes:** los que extrae `EscudoDocumental.extraer_invariantes` (montos, fechas, expedientes, …).
- **Fragmento elegido:** más términos en común → más invariantes en común → el más corto → el primero del corpus.
- **Sigma** = términos hallados / términos de la pregunta.
- **Q** = invariantes hallados / invariantes de la pregunta (1 si la pregunta no tiene). Si la pregunta trae
  una fecha o un monto que el corpus no tiene, Q = 0 y la compuerta guarda silencio.
- **tau_C** = 1 si hay al menos un término en común; si no, 0.
- **Cálculo de la librería:** Q = Sigma = 1, tau_C = 1.

**Neutralidad:** el interlocutor no añade juicios propios; su texto fijo son etiquetas y la lista de lo que falta.
Lo que cita es lo que dice el corpus, con la fuente a la vista: si el corpus trae un sesgo, la cita lo conserva.

## Corpus

Por omisión: los `.txt` y `.md` de `interlocutor/corpus/` y el `README.md` del repositorio. Agrega tus documentos
en `interlocutor/corpus/` (o pasa `--corpus` en la terminal, o `texto_fuente` en la herramienta MCP para responder
solo con ese texto).

## Uso

```bash
# Terminal (necesita OMNIKERNEL_VAULT_KEY o el paquete instalado en tu máquina)
python3 -m interlocutor                         # conversación
python3 -m interlocutor --pregunta "A*(Z=26)"   # una sola pregunta
python3 -m interlocutor --pregunta "phi0" --decimales 200 --json   # acta sellada completa

# Pruebas
python3 -m unittest interlocutor.pruebas_interlocutor -v
```

Desde Claude: con el conector conectado, pide por ejemplo «usa omnikernel_interlocutor para phi0 a 120 decimales».

## Carga de la librería

`cargar_omnikernel()` llama a `asegurar_the_omnikernel()` del conector: abre `omnikernel_caja_cerrada.vault.json`
en RAM con el Secret `OMNIKERNEL_VAULT_KEY`, o usa un paquete ya instalado. El `.whl` en claro no se sube al
repositorio (`.gitignore` lo excluye).
