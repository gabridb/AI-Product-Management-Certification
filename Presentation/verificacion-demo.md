# Verificación pre-grabación — Anonymizer

Comprobado contra el estado real de la app el 31 jul 2026, 13:16. Los ocho casos están clasificados en modo `live` con `anthropic/claude-haiku-4.5`.

Sigue los pasos en orden. **El 07 va el último a propósito**: corregir escribe en `learning.json` y contamina su propia precondición.

Cada paso tiene un semáforo. 🟢 = sigue. 🔴 = para y avisa.

---

## Paso 0 · Antes de abrir el navegador

Has tocado `review.py`. Pasa la suite primero:

```bash
.venv/Scripts/python.exe -m pytest -q
```

- 🟢 Verde → sigue.
- 🔴 Falla algo en `test_review_service.py` o `test_app.py` → el cambio del título ha roto algo. Para.

Comprueba el estado de partida:

```bash
cat learning.json          # tiene que ser exactamente []
ls dev/review_state/       # 8 ficheros .json, ningún .undo.json
```

- 🔴 Si `learning.json` tiene algo dentro, el Beat C no es una prueba limpia. Resetea con `echo '[]' > learning.json` y borra `dev/review_state/*.json`.

Arranca en live:

```bash
ANONYMIZER_MODE=live .venv/Scripts/python.exe app.py
```

---

## Paso 1 · Queue — `http://127.0.0.1:5000/`

**Recarga con Ctrl+Shift+R** la primera vez, para no arrastrar la página cacheada.

Ocho filas, en este orden:

| Ruling | Type | Entities | Case |
|---|---|---|---|
| STATE v. MICHAEL ANTHONY REYES | Happy path | 6 | 24-CV-01187 |
| STATE v. PETER PAUL GUALTIERI | Feature | 1 | 24-CR-00931 |
| STATE v. defendant DANIEL ROSS ASHWORTH | Boundary | 1 | 24-CR-04187 |
| **ELLIS CARTWRIGHT v. DELACROIX FARMS LLC** | Boundary | 3 | 24-CV-02218 |
| **IN RE: WELFARE OF A CHILD** | Edge — escalation | 2 | 24-JV-00176 |
| HELEN BRENNAN v. OAKRIDGE PROPERTY MANAGEMENT | Edge — correction | 3 | 24-CV-04471 |
| **PELLETIER BAKERY LLC v. NORTHGATE HOLDINGS LLC** | Edge — learning | 3 | 24-CV-05529 |
| **NADIA WEXFORD v. BLUE RIDGE MUTUAL INSURANCE CO.** | Edge — learning | 3 | 24-CV-06104 |

Píldoras de arriba: `All · 8` · `To do · 8` · `In progress · 0` · `Done · 0`.

- 🟢 Ocho filas con nombres reales.
- 🟡 La tercera fila dice `defendant DANIEL ROSS ASHWORTH`. **Es un defecto conocido y cosmético**: el mapa de sustitución de ese caso no es inyectivo y `restore_original` resuelve el empate por la forma más larga. No sale en el vídeo. Ignóralo.
- 🔴 Si ves nombres sustituidos (Richard Thomas Sullivan) → es caché, recarga en duro.
- 🔴 Si ves 7 filas o alguna en "Done" → hay estado viejo en disco.

**Si esta carga tarda minutos, es normal la primera vez tras un reset**: la Queue clasifica los 8 casos en live de una sola pasada. Déjala hecha antes de grabar; después cada "Start review" abre instantáneo.

---

## Paso 2 · Beat A — razonamiento

**Clic en `Start review` de la fila `ELLIS CARTWRIGHT v. DELACROIX FARMS LLC`.**

Hay dos filas *Boundary*. La tuya es la de 3 entidades, no la de 1.

Cabecera: píldora `Boundary`, `Case No. 24-CV-02218`, `IN THE SUPERIOR COURT`, estado `To do`.

Barra lateral, exactamente:

| Sección | Contenido |
|---|---|
| **Anonymized** `1` | ELLIS CARTWRIGHT → `Richard Sullivan` · badge **High** · `2 uses · plaintiff` |
| **Kept visible** `2` | DELACROIX FARMS LLC · `1 use · legal_entity`<br>MALCOLM HARTLEY · `2 uses · judge` |
| **Escalations** | La sección **no aparece** |

Clic en **Jump to →** de la tarjeta de MALCOLM HARTLEY. El documento tiene que desplazarse a su nombre resaltado.

**No toques el desplegable de rol de ninguna tarjeta.** Cualquier cambio aquí escribe un patrón en `learning.json`.

- 🟢 HARTLEY en *Kept visible* como `judge` y CARTWRIGHT sustituido.
- 🔴 Si HARTLEY aparece en *Anonymized* → el agente ha perdido el bloque de firma y el Beat A no tiene historia.

**Lo que el guion promete y no vas a ver:** el trace. `justification`, `tool_calls` y `turns` existen, pero solo dentro de `dev/review_state/case_04_boundary_signature.json`. Ninguna plantilla los pinta. Si quieres el plano del razonamiento, tiene que salir del JSON abierto en el editor.

---

## Paso 3 · Beat B — responsabilidad

**Vuelve a Queue → `Start review` en `IN RE: WELFARE OF A CHILD`.** Es la única fila *Edge — escalation*.

Barra lateral:

| Sección | Contenido |
|---|---|
| **Anonymized** `0` | vacío |
| **Kept visible** `0` | vacío |
| **Escalations** | KATIA · chip `low confidence` · `20 uses · minor` ← 20 menciones, sin variantes<br>ADAEZE OKONKWO · chip `low confidence` · `4 uses · lawyer, guardian` |

Las dos tarjetas van en rojo. El caso entero son dos escalaciones y nada más.

**Orden obligatorio:**

1. En la tarjeta de **ADAEZE OKONKWO**: desplegable → **`guardian`** → botón **Resolve**
   - Elige `guardian`, **no `lawyer`**. `guardian` ya es el rol dominante detectado, así que no escribe patrón. `lawyer` sí lo escribiría y te rompería el Beat C.
   - La tarjeta sale de *Escalations* y aparece en *Anonymized* con sustituto. Le sale un botón **Undo**.
2. En la tarjeta de **KATIA**: desplegable → **`minor`** → botón **Resolve**
   - `minor` ya es su rol detectado, así que tampoco escribe patrón. Verificado: `dominant_role(['minor'])` devuelve `minor`, y el ciclo de aprendizaje sale antes de escribir cuando el rol nuevo coincide con el viejo.
   - **Este es el mejor plano de toda la demo.** KATIA tiene **20 menciones** en el documento, y `minor` está por encima de la frontera, así que al resolverla las veinte se sustituyen **a la vez, en sitio, sin recargar**. Encuadra el panel del documento, no la barra lateral, y deja correr 3 segundos.
3. **Después**, botón **Approve and send to Registry**.
   - Cambia a `Approved`, con `Sign-off logged as clerk clerk.demo` y el enlace **Download audit log**.

- 🟢 Las **dos** escalaciones resueltas *antes* de aprobar.
- 🔴 **Nunca al revés.** `approve()` no tiene puerta: publicaría el caso con la escalación viva y el nombre de la menor dentro. Y resolver solo a OKONKWO y aprobar es justo esa trampa — deja a KATIA escalada.

**Esto reordena el guion, y para mejor.** El §4 pone el momento de "todas las menciones cambian a la vez" en el Beat C, sobre ROSALIND OYELARAN — que tiene **2** menciones. Aquí tienes 20. El plano de masa va en el Beat B; el Beat C se queda con lo que de verdad le toca, que es el aprendizaje, no el mecanismo.

Nota para la narración: la tarjeta roja muestra un texto genérico (*"Agent 2 reported low confidence…"*). El "por qué" bueno —counsel frente a guardian ad litem— está en `justification`, que no se renderiza.

La otra tensión: la nota del §4 dice que no menciones la segunda tarjeta para no diluir el argumento de OKONKWO. Si ahora resuelves a KATIA en cámara, ya no puedes ignorarla. Se arregla con una frase que además refuerza el punto — algo como *"y a la menor la había marcado por precaución; el letrado confirma, y sus veinte menciones caen de golpe"*.

---

## Paso 4 · Beat C ① — la equivocación

**Queue → `Start review` en `PELLETIER BAKERY LLC v. NORTHGATE HOLDINGS LLC`.** Es la fila *Edge — learning* con dos empresas en la carátula.

Barra lateral:

| Sección | Contenido |
|---|---|
| **Anonymized** `1` | ROSALIND OYELARAN → `Margaret Sullivan Bradford` · badge **High** · `2 uses · witness` |
| **Kept visible** `2` | PELLETIER BAKERY LLC · NORTHGATE HOLDINGS LLC |

- 🟢 **OYELARAN sale como `witness` y sustituida.** Eso es el fallo que necesitas, y viene con confianza **High** — el agente está seguro y se equivoca, que es mejor historia todavía.
- 🔴 Si sale como `judge` en *Kept visible*, no tienes Beat C. Vete al fallback (final de este documento).

Ahora corrígela: desplegable de su tarjeta → **`judge`** → **Correct role**.

Qué tiene que pasar, sin recargar la página:
- Su nombre se des-sustituye en el panel del documento, en sitio
- La tarjeta se mueve a *Kept visible*
- Le aparece un botón **Undo**

Y en la terminal:

```bash
cat learning.json
```

- 🟢 **Un** patrón, y ningún nombre real dentro (ni OYELARAN, ni Margaret Sullivan Bradford).
- 🔴 Cero patrones → el ciclo de aprendizaje no se disparó, no hay Beat C.
- 🔴 Un nombre real dentro → el guardia anti-fuga falló. Para y avisa.

---

## Paso 5 · Beat C ② — el pago · **este es el paso que decide el vídeo**

**Queue → `Start review` en `NADIA WEXFORD v. BLUE RIDGE MUTUAL INSURANCE CO.`** La otra fila *Edge — learning*, la que lleva un nombre de persona delante.

Este caso ya está clasificado en disco **de antes de tu corrección**, con DEVON MALACHI STRAND como `witness`. Al abrirlo, el servicio tiene que detectar que la versión del prompt cambió (ahora hay un patrón aprendido), tirar ese estado y volver a correr el caso. Puede tardar unos segundos: eso es buena señal.

Barra lateral esperada:

| Sección | Contenido |
|---|---|
| **Anonymized** `1` | NADIA WEXFORD → `Margaret Sullivan` · `2 uses · plaintiff` |
| **Kept visible** `2` | BLUE RIDGE MUTUAL INSURANCE CO.<br>**DEVON MALACHI STRAND · `2 uses · judge`** |

- 🟢 **STRAND en *Kept visible* como `judge`, sin sustituto.** Tienes Beat C. Se puede grabar.
- 🔴 **STRAND en *Anonymized* como `witness` → sustituido por `Richard Thomas Bradford`.** El re-run por versión de prompt no se disparó. El beat no existe tal como está escrito. Para y avisa.

---

## Paso 6 · Payoff

**Enlace `Metrics` en la barra superior.** Una sola fila de datos. Es lo esperado — el guion narra el marcador, no las curvas, precisamente por esto.

Y en terminal, el marcador:

```bash
.venv/Scripts/python.exe dev/evaluate.py --cases all --mode replay --no-write
```

- 🟢 6/7 PASS, 0 leaks, 2 escalaciones, 91% de resolución autónoma.
- 🔴 Cualquier otra cosa → los números del guion (§4, 3:25–3:50) ya no son ciertos y hay que rehacer la narración.

---

## Paso 7 · Capturas de rúbrica

Ya que estás dentro, saca las tres que tienes pendientes:

1. **Caso decidido** → `STATE v. MICHAEL ANTHONY REYES` (6 entidades, el más completo). Lleva a MARCUS KOWALSKI como `witness` sustituido, que es justo el leak de plegado de títulos que arreglaste en a1.1.
2. **El rechazo** → las dos tarjetas rojas del Paso 3, antes de resolver.
3. **El marcador** → la terminal del Paso 6.

Y los cuatro respaldos del §2.5 del guion, por si se pierde un clip.

---

## Paso 8 · Reset antes de grabar

```bash
rm -f dev/review_state/*.json
echo '[]' > learning.json
```

Luego abre la Queue **una vez** y espera a que clasifique los 8. A partir de ahí graba: cada caso abre instantáneo y no hay esperas en cámara.

---

## Fallback si el Paso 4 o el 5 fallan

`HELEN BRENNAN v. OAKRIDGE PROPERTY MANAGEMENT` (*Edge — correction*, 24-CV-04471).

DOROTHY MAE PRESTON sale como `witness` → `Eleanor Susan Bradford`, con `5 uses` en cuatro formas de superficie distintas. Demuestras la corrección y la des-sustitución igual de bien —y con más menciones moviéndose a la vez, que se ve mejor— pero pierdes la mitad de "lo aprendió": no hay segundo documento donde cobrar el patrón.

---

## Resumen de lo que puede tumbar la grabación

| # | Riesgo | Dónde se detecta |
|---|---|---|
| 1 | STRAND no pasa a `judge` | Paso 5 |
| 2 | OYELARAN deja de fallar | Paso 4 |
| 3 | El trace no está en la UI | Paso 2 — ya confirmado, hay que decidir qué hacer |
| 4 | Aprobar antes de resolver | Paso 3 — disciplina, no bug |
