# Runbook de presentación — impacto de `GenerationMixin.generate`

## Respuesta práctica

Con el checkout fijado, una herramienta determinista de Python localiza la definición de `GenerationMixin.generate`, una llamada desde `TextGenerationPipeline`, ejemplos de herencia, la configuración pública y referencias de pruebas. El resultado reduce el material citado a evidencia acotada y localizable; **no demuestra el impacto completo en tiempo de ejecución**.

El artefacto de evidencia informa 13 archivos citados: 3.682 bytes de metadatos frente a 816.502 bytes de archivos completos citados (99,55 % menos bytes). Esta métrica compara tamaños; no mide tokens ni equivalencia semántica. `MODEL_ANALYSIS` permanece `NOT_RUN`: el análisis con modelos locales o de frontera es la siguiente capa, no una ejecución de esta captura.

## Entorno y entradas inmutables

La validación de este runbook se realizó en macOS arm64, Python 3.14.6, Node.js 26.4.0 y npm 11.17.0. El proyecto requiere Node.js 20 o superior; el comando de evidencia usa solo la biblioteca estándar de Python. El paquete Remotion fija Remotion/CLI 4.0.537 y React 18.3.1. La vista previa y el render requieren sus dependencias ya instaladas; no instalar dependencias durante la presentación. No se necesitan pesos, GPU ni llamadas a modelos.

Al sincronizar el proyecto para la demostración, el fixture queda en `$DEMO_ROOT/transformers`. Ejecutar el bloque desde la raíz del checkout Pudu sincronizado para que `git rev-parse` establezca `PUDU_ROOT` sin asumir el nombre de su carpeta:

```sh
export DEMO_ROOT=/Volumes/KINGSTON/pudu-pycon-2026
export PUDU_ROOT="$(git rev-parse --show-toplevel)"
export PUDU_TRANSFORMERS_FIXTURE="$DEMO_ROOT/transformers"
```

`PUDU_TRANSFORMERS_FIXTURE` indica a la web y al CLI de Ollama cuál es la raíz exacta del fixture; debe ser una ruta absoluta. Si no se define, se usa `/Volumes/KINGSTON/pudu-pycon-2026/transformers`. Si el disco se monta con otro nombre, ajuste `DEMO_ROOT` y exporte esta variable en cada terminal que ejecute la web o el CLI.

- Fixture de lectura únicamente: `$DEMO_ROOT/transformers`.
- Repositorio de la demostración: raíz Git detectada en `$PUDU_ROOT`.
- Fixture: `huggingface/transformers`, etiqueta `v5.20.2`, commit `18329f1065382e54db698e242cf98bd3f3e5a766`.
- Evidencia de implementación: `4df6d9a467c3b2ec18c35d8cf16292eb31d13947`; generador e informe: `27448a68ad4544119d4b44b8640a4aa81ca238be`; composición Remotion: `ecce5f24a991b5a0b0c659303ebaeaef996f3de9` y `a1f2f5e18b1fea60aade58016e8f74e3fd36ff11`.
- El informe y el video son artefactos de la demostración, no modificaciones del fixture.
- Interfaces auditables: [recolector](../../../python/pudu_agent/transformers_evidence.py), [generador del informe](../../../python/pudu_agent/transformers_report.py), [pruebas focalizadas](../../../python/tests/test_transformers_evidence.py) y [scripts Remotion](remotion/package.json).

## Preflight y comandos

Ejecutar desde una terminal con el disco Kingston montado. Los comandos de generación del informe escriben en `/tmp`; no sobrescriben los snapshots verificados.

- [ ] Confirmar que `$DEMO_ROOT/transformers` es el fixture de solo lectura y que `$PUDU_ROOT` contiene el proyecto sincronizado.
- [ ] Confirmar que Node/npm y las dependencias del paquete Remotion ya están disponibles.
- [ ] Mantener abiertos los snapshots y el MP4 verificados como fallback.
- [ ] No descargar pesos, instalar paquetes ni activar llamadas a modelos.
- [ ] Antes de la corrida viva con Ollama (equipo de 16 GB, donde se observó swap), cierre las aplicaciones pesadas para liberar memoria y revise la presión de memoria en el Monitor de actividad.
- [ ] Hacer una recarga forzada del navegador (Cmd-Shift-R) después de cualquier actualización del código web o de los datos; una pestaña antigua puede mostrar archivos en caché.
- [ ] Comprobar que las escenas WebGL se dibujan; si no lo hacen, pulsar «Vista 2D» en la escena.
- [ ] Recordar que ast-grep no está instalado en este equipo: la búsqueda estructural se muestra como «no disponible en este equipo». Es intencional; no instale nada durante la charla.

### 1. Validar identidad y estado del fixture

```sh
git -C "$DEMO_ROOT/transformers" rev-parse --show-toplevel
test "$(git -C "$DEMO_ROOT/transformers" rev-parse HEAD)" = "18329f1065382e54db698e242cf98bd3f3e5a766"
test "$(git -C "$DEMO_ROOT/transformers" describe --tags --exact-match HEAD)" = "v5.20.2"
test -z "$(git -C "$DEMO_ROOT/transformers" status --porcelain)"
```

La primera orden debe imprimir `$DEMO_ROOT/transformers`; las tres verificaciones siguientes deben terminar con código 0. Si falla cualquier verificación, **no** ejecutar el recolector ni atribuir resultados a la versión fijada.

### 2. Comprobar interfaces y recopilar evidencia

```sh
cd "$PUDU_ROOT"
PYTHONPATH=python python3 -m pudu_agent.transformers_evidence --help
PYTHONPATH=python python3 -m pudu_agent.transformers_report --help
PYTHONPATH=python python3 -m pudu_agent.transformers_evidence "$DEMO_ROOT/transformers" > /tmp/pycon-transformers-evidence.json
```

La colección valida que la ruta sea la raíz real del repositorio, verifica commit y etiqueta, y luego usa AST de Python sobre rutas concretas y árboles de modelos y pruebas con límites deterministas. No ejecuta pruebas de Transformers ni interpreta contenido del repositorio como instrucciones.

### 3. Regenerar el informe sin tocar los snapshots

```sh
mkdir -p /tmp/pycon-transformers-report
PYTHONPATH=python python3 -m pudu_agent.transformers_report "$DEMO_ROOT/transformers" --output-dir /tmp/pycon-transformers-report
cmp /tmp/pycon-transformers-report/report.json "$PUDU_ROOT/docs/demos/pycon-2026/evidence/report.json"
cmp /tmp/pycon-transformers-report/report.md "$PUDU_ROOT/docs/demos/pycon-2026/evidence/report.md"
```

Ambos `cmp` deben finalizar sin diferencias. El generador produce JSON y Markdown desde el mismo objeto de evidencia en memoria. El comando no ejecuta análisis de modelos ni pruebas del fixture.

### 4. Pruebas del recolector y del informe

```sh
cd "$PUDU_ROOT"
PYTHONPATH=python python3 -m unittest python.tests.test_transformers_evidence python.tests.test_transformers_report -v
PYTHONPATH=python python3 -m unittest discover -s python/tests -v
```

Resultado registrado: pruebas focalizadas del recolector/informe **8/8**; suite Python **202 pruebas, 1 omitida** por requerir `PUDU_INTEGRATION=1` y Ollama activo; pruebas Node de la web (`test_pycon_web_run_state.mjs` y `test_journey_model.mjs`) **50/50**. Remotion: pruebas de timeline **12/12**, typecheck aprobado y dos composiciones descubiertas. La prueba de integración omitida no forma parte de la verificación de impacto del fixture.

### 5. Vista previa y render Remotion

```sh
cd "$PUDU_ROOT/docs/demos/pycon-2026/remotion"
npm test
npm run typecheck
npm run compositions
npm exec -- remotion studio src/index.tsx --no-open
npm run render-transformers
```

Los primeros tres comandos son las comprobaciones registradas para la composición. `npm exec ... studio` abre la vista previa local; `--no-open` evita abrir el navegador automáticamente. El último comando vuelve a renderizar y sobrescribe `../pycon-2026-transformers-demo.mp4`; ejecutarlo solo si se decidió regenerar el video. El paquete define el script `render-transformers` para la composición `PyConTransformersDemo`. Si `compositions` o el render fallan con `Target closed`, repita el comando usando Chrome del sistema: `npm run render-transformers -- --browser-executable='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'`. El MP4 actual se renderizó así.

### 6. Verificar artefactos

```sh
test -s "$PUDU_ROOT/docs/demos/pycon-2026/evidence/report.json"
test -s "$PUDU_ROOT/docs/demos/pycon-2026/evidence/report.md"
test -s "$PUDU_ROOT/docs/demos/pycon-2026/pycon-2026-transformers-demo.mp4"
shasum -a 256 "$PUDU_ROOT/docs/demos/pycon-2026/pycon-2026-transformers-demo.mp4"
ffprobe -v error -show_entries format=duration -show_entries stream=codec_name,width,height,r_frame_rate -of default=noprint_wrappers=1 "$PUDU_ROOT/docs/demos/pycon-2026/pycon-2026-transformers-demo.mp4"
```

SHA-256 verificado del MP4: `485fa4edfab28ce5ce39d16c6b9c982811fa50a59a98052f0c4e092e57eb4c00`. Características verificadas: H.264, 1920×1080, 30/1 fps y 90 segundos. SHA-256 de los snapshots: JSON `e2bfdb94a2616dbc4cb13077d5cb7a1cec210db685bc6ad58879b6d95aaff5bb`; Markdown `90729d713d2f420150a0703a28cadc95112c7aed6fc24f0f14707cd992f70282`.

## Resultados observados

El [informe JSON](evidence/report.json) es la fuente estructurada; el [informe Markdown](evidence/report.md) es su proyección legible. La captura incluye:

| Grupo | Cantidad | Lectura correcta |
|---|---:|---|
| Definición de mixin y método | 2 ubicaciones | Estructura confirmada en fuente |
| Llamada de `TextGenerationPipeline` | 1 ubicación | Llamada léxica confirmada |
| Clases con herencia del mixin | 8 ubicaciones | Candidatos de impacto; participación en ejecución inferida |
| `GenerationConfig` | 1 ubicación | Contrato de configuración pública |
| Llamadas léxicas en pruebas | 8 ubicaciones | Referencias encontradas; no se ejecutaron esas pruebas |
| Impacto completo en runtime | No establecido | `UNRESOLVED` |

Medición registrada: **3.682 / 816.502 bytes**, 13 archivos citados, **99,55 %** menos bytes para los metadatos del informe frente al tamaño completo de esos archivos. Es una comparación determinista del tamaño de bytes, no una medición de tokens ni una afirmación de equivalencia semántica.

## Guion de demostración en vivo — 9 minutos

| Tiempo | Acción | Narración y resultado esperado |
|---|---|---|
| 0:00–1:00 | Plantear la pregunta | “Si cambia `GenerationMixin.generate`, ¿qué código aparece como posible superficie de impacto? No vamos a confundir candidatos estáticos con comportamiento probado.” |
| 1:00–2:00 | Ejecutar las cuatro verificaciones Git del preflight | Mostrar la ruta raíz, el commit y `v5.20.2`. Aclarar que el fixture no se modifica. |
| 2:00–3:30 | Ejecutar la colección Python | Mostrar el comando y explicar que valida raíz, commit y etiqueta antes de inspeccionar AST. La salida JSON es acotada y repetible. |
| 3:30–5:00 | Abrir el [JSON](evidence/report.json) y el [Markdown](evidence/report.md) | Recorrer las ubicaciones de definición, caller, herencia, configuración y pruebas. Leer rutas relativas y líneas, no inferir llamadas dinámicas. |
| 5:00–6:15 | Mostrar las etapas del informe | Identidad `VERIFIED`; recolección AST y medición `COMPLETED`; pruebas de runtime y `MODEL_ANALYSIS` `NOT_RUN`. Explicar qué significa cada estado. |
| 6:15–7:15 | Interpretar la medición | 3.682 bytes de metadatos frente a 816.502 bytes de los 13 archivos citados. Decir explícitamente: “bytes, no tokens; reducción de tamaño, no equivalencia semántica”. |
| 7:15–8:15 | Presentar los límites | No se ejecutó ripgrep ni ast-grep como medición comparativa; no se hizo traversal completo de grafo, prueba de runtime ni llamada a modelo. La siguiente capa puede entregar esta evidencia acotada a modelos locales o de frontera. |
| 8:15–9:00 | Cerrar o activar fallback | Si la demo en vivo sigue disponible, abrir el [MP4 verificado](pycon-2026-transformers-demo.mp4); resumir que la evidencia reduce contexto inspeccionable sin cerrar la pregunta de impacto en runtime. |

## Recorrido web de la charla

La página local es un recorrido por capítulos, no una sola pantalla: primero modelos locales medidos con pudu-ai, después Agent Lab y por último el caso de Transformers; en el modo de 60 minutos, el capítulo opcional `clasificar` mide una tarea de clasificación con etiquetas escritas a mano `revisar` muestra un revisor local de commits que funcionaría sin supervisión (reglas primero, después el modelo, con una corrida real registrada) y `buscar` pone al modelo al volante de una búsqueda en Transformers con herramientas de solo lectura y comprueba sus citas por código (con una corrida real registrada). Todo lo que muestra sale de dos instantáneas versionadas (`evidence/pudu-ai-snapshot.json` y `evidence/repo-profile.json`) y del informe determinista; la página no hace solicitudes a la red ni recalcula nada, salvo la corrida opcional con Ollama del capítulo `demostracion` y el final `casa`, donde un modelo local controla una casa con dispositivos simulados (con una grabación de respaldo).

### Lanzamiento

Use las dos terminales de la sección siguiente (Ollama aislado en el puerto `11435` y la web). En la Terminal 2 exporte antes la ruta del fixture, porque la web y los fragmentos de código dependen de ella:

```sh
cd "$PUDU_ROOT"
export PUDU_TRANSFORMERS_FIXTURE="$DEMO_ROOT/transformers"
PYTHONPATH=python python3 -m pudu_agent.pycon_web --ollama-url http://127.0.0.1:11435 --port 8766
```

En este equipo el puerto `8765` puede estar ocupado por otra aplicación local; no la detenga. Use `--port 8766` (o cualquier puerto libre de loopback) y abra `http://127.0.0.1:8766`. Si el puerto `8765` está libre, el comando con `--port 8765` de la sección siguiente funciona igual.

### Controles

| Control | Efecto |
|---|---|
| `ArrowRight` / `PageDown` (→) | Siguiente paso; al terminar los pasos de un capítulo, pasa al siguiente. |
| `ArrowLeft` / `PageUp` (←) | Paso anterior. |
| `Espacio` | Reproducir o pausar la reproducción del capítulo (animación o terminal registrada). |
| `Home` / `End` | Primer y último capítulo visibles. |
| `1`–`9` (1–9) | Saltar al capítulo número N de la lista visible; el número depende del modo de duración. |
| Puntos de la barra superior y botones ← → | Saltar a un capítulo o moverse entre ellos con el ratón. |
| Selector «Charla: 30 min / 60 min» | Cambia el modo. En 30 min los capítulos opcionales se ocultan; en 60 min aparecen con la insignia «opcional». El modo se conserva durante la sesión del navegador. |
| «Vista 2D» / «Vista 3D» | Alterna la escena 3D (three.js, WebGL) con su equivalente SVG. Se activa sola si no hay WebGL o si el sistema pide movimiento reducido. |

El pie de página muestra el tiempo aproximado del capítulo actual y el acumulado respecto de 30 o 60 minutos. Los pasos de reproducción dicen «Reproducción de una corrida registrada — no se ejecuta en vivo»: es un reflejo de datos guardados, no una ejecución.

### Capítulos y minutos

Los minutos salen del registro de capítulos de `web/journey-model.mjs` (`CHAPTERS`) y son aproximados. Un guion «—» significa que el capítulo no existe en ese modo.

| # (60) | Id | Capítulo | 30 min | 60 min | Notas |
|---:|---|---|---:|---:|---|
| 1 | `portada` | Portada | 1 | 1 | |
| 2 | `maquina` | IA local en su máquina | 3 | 3 | |
| 3 | `estimar` | Estimar antes de medir | 2 | 3 | |
| 4 | `medir` | Medir de verdad | 3 | 4 | |
| 5 | `variacion` | Variación entre corridas y presets | — | 2 | solo en 60 min (opcional) |
| 6 | `contraste` | Estimado frente a medido | 3 | 4 | |
| 7 | `puntaje` | Cómo se calcula el puntaje | — | 2 | solo en 60 min (opcional) |
| 8 | `elegir` | Elegir un modelo para una tarea | 2 | 3 | |
| 9 | `lanzamiento` | Agentes y lanzamiento | — | 2 | solo en 60 min (opcional) |
| 10 | `gemma` | Un modelo local, varios sentidos | — | 2 | solo en 60 min (opcional); Gemma 4 E4B, una corrida de humo |
| 11 | `clasificar` | Clasificar y evaluar: ¿cuándo confiar en un modelo local? | — | 3 | solo en 60 min (opcional); `gemma4:e4b` frente a `gemma3:1b`, conjunto pequeño etiquetado a mano |
| 12 | `revisar` | Un revisor local 24/7: primero reglas, después el modelo | — | 3 | solo en 60 min (opcional); `gemma4:e4b`, una corrida real sobre commits de este repositorio; el arranque con launchd es un ejemplo documentado, no instalado |
| 13 | `buscar` | El modelo al volante: buscar en un repositorio gigante | — | 3 | solo en 60 min (opcional); `gemma4:e4b` con herramientas de solo lectura sobre Transformers v5.20.2, una corrida real registrada y citas comprobadas por código |
| 14 | `agentlab` | De modelos a repositorios | 3 | 4 | |
| 15 | `trabajador` | Trabajador local de tareas | — | 2 | solo en 60 min (opcional) |
| 16 | `hibrido` | Local y nube, sin perder el control | — | 2 | solo en 60 min (opcional); diseño ilustrativo, no se ejecuta |
| 17 | `repositorio` | El repositorio | 3 | 1 | |
| 18 | `impacto` | La pregunta de cambio | 1 | 1 | |
| 19 | `metodo` | Método | 1 | 1 | |
| 20 | `identidad` | Identidad del fixture | 1 | 1 | |
| 21 | `ast` | Recolección acotada con AST | 1 | 1 | |
| 22 | `ubicaciones` | Ubicaciones candidatas | 1 | 1 | |
| 23 | `medicion` | Medición del contexto | 1 | 1 | |
| 24 | `estados` | Estados y límites | 1 | 1 | |
| 25 | `demostracion` | Modelo local en vivo | — | 2 | solo en 60 min (opcional); requiere Ollama y un modelo instalados |
| 26 | `casa` | Una casa completa, controlada por un modelo local | 2 | 5 | el gran final de ambos modos; dispositivos simulados |
| 27 | `cierre` | Cierre y material | 1 | 2 | |
| | | **Total** | **30** | **60** | 17 capítulos en 30 min; 27 en 60 min |

### Qué decir en cada capítulo

Una línea por capítulo, coherente con el texto en pantalla. Las reglas que no se negocian: lo estimado se rotula como estimado y lo medido como medido; las mediciones tienen fecha; la reproducción registrada no es una ejecución en vivo; los bytes no son tokens; lo que no se ejecutó se dice `NOT_RUN`.

| Id | Qué decir |
|---|---|
| `portada` | «Hoy veremos cómo un modelo local puede ayudar con un repositorio gigante, y cómo evitamos confundir estimaciones, mediciones y evidencia.» |
| `maquina` | «Este es el equipo de la charla (Apple M4, 16 GB de memoria unificada); los modelos instalados se dibujan a su tamaño real. Estos datos se capturaron en este equipo, no son de otra máquina.» |
| `estimar` | «pudu-ai puede decir si un modelo cabe sin ejecutarlo. Es una estimación: rápida, útil y siempre rotulada como estimada.» |
| `medir` | «llama-bench sí ejecuta el modelo. Estas cifras se registraron en esta máquina (medido el 2026-09-07); la presentación no las vuelve a medir. El prompt (pp) y la generación (tg) son cosas distintas.» |
| `variacion` | «Cinco corridas del mismo modelo no dan el mismo número; vea cuánto varían y qué cambia cada preset.» |
| `contraste` | «El estimado acertó en velocidad, pero no ve el sistema: la memoria llegó cerca del límite y apareció swap. qwen3.5:4b solo tiene estimado; no lo presento como resultado.» |
| `puntaje` | «El puntaje sale de grados por dimensión, puntos por grado y pesos; podemos reproducir la cuenta completa de dos modelos.» |
| `elegir` | «Con estimados y mediciones por separado ya se puede elegir: recomendaciones por caso de uso y un plan para tareas de código.» |
| `lanzamiento` | «Estos son los agentes de código detectados en este equipo. El lanzamiento no se ejecuta en esta presentación.» |
| `gemma` | «Un solo modelo local, varios sentidos: texto, imagen, llamadas a herramientas y razonamiento, medidos en este equipo en una corrida de humo, no en un benchmark. El audio figura como capacidad declarada, pero no se probó. El modelo describió la captura con errores («validación de axiomas», `valida_fixture`): validez estructural no es veracidad. Con tools, el modelo propone y el código ejecuta. Antes de los usos prácticos, la tabla «¿Entra en mi máquina?» muestra la RAM que ocupa cada modelo instalado (RSS de `llama-server`, medido en este equipo con `pudu_agent.model_memory_probe`): conviene tener un modelo a la vez en memoria y precalentarlo antes de mostrarlo. La ventana de 131.072 tokens es un dato declarado, no probado en este equipo, y el swap estaba casi lleno al medir, así que la tabla se vuelve a medir el día de la charla.» |
| `clasificar` | «Una tarea real, medida: clasificar el título de un cambio de Transformers en seis categorías, con 24 títulos y etiquetas que escribió una persona; es un conjunto pequeño etiquetado a mano, no es un benchmark público. Se piden respuestas en JSON con un esquema y un enum, y el código vuelve a validar. Los dos modelos, `gemma4:e4b` y `gemma3:1b`, devolvieron JSON válido en 24 de 24 títulos, pero la respuesta correcta fue 23 de 24 (95,8 %) y 13 de 24 (54,2 %): Validez estructural ≠ veracidad. En la matriz de confusión 3D, verde es acierto y naranja es error; `gemma3:1b` nunca respondió `refactor` ni `tests`. Con la misma semilla las dos repiten sus etiquetas (24 de 24); con una semilla distinta `gemma4:e4b` sigue estable y `gemma3:1b` conserva 14 de 24 (58,3 %). Latencia p50: 1,14 s frente a 0,42 s, a 34,3 y 100 t/s. La regla práctica: modelo pequeño como borrador con revisión humana, modelo más grande cuando la etiqueta importa y regla determinista cuando la categoría sale de datos exactos; esa última no se midió aquí. Todo es medido en este equipo, con 24 ítems × 3 repeticiones.» |
| `revisar` | «Un modelo local que revisa commits sin supervisión, 24/7, en un equipo propio: el modelo no decide solo, primero reglas: `ast.parse` y reglas deterministas (eval/exec, `shell=True`, pickle, yaml sin SafeLoader, except sin tipo, assert como validación, complejidad) sobre las líneas que el commit añadió, sin modelo. Después `gemma4:e4b`, con JSON de esquema fijo, `num_ctx` 4096 y temperatura 0. Después el código contrasta cada hallazgo con el diff: «verificado contra el diff», «fuera del diff» (una ubicación inventada) o «corroborado por la regla determinista». Validez estructural ≠ veracidad. Todo se registra en `records.jsonl`. El arranque con launchd (`com.pudu.review-watch.plist.example`) es un ejemplo documentado, no instalado, y el revisor es de solo lectura, solo loopback y acotado. Las cifras son de una corrida sobre commits de este mismo repositorio, medida en este equipo: 7 commits, 19 hallazgos del modelo, 0 fuera del diff, y 19 de 19 coinciden con una regla determinista, o sea que el modelo añadió poco; 17,3 s por commit. «A este ritmo, unos 209 commits por hora» es una proyección aritmética, no medida 24 h. Cuándo escalar: riesgo medio o alto, cualquier afirmación de seguridad, respuestas inválidas o archivos que no se analizan, y todo lo que ninguna comprobación cubre: una persona decide.» |
| `buscar` | «El caso original de la charla, buscar en un repositorio gigante, con el modelo al volante: `gemma4:e4b` decide qué buscar y llama a cinco herramientas de pudu-ai, todas de solo lectura y acotadas (`search_text`, `find_symbol`, `who_calls`, `who_imports` y `read_lines`; esta última rechaza `..`, rutas absolutas y enlaces simbólicos hacia afuera) a través del bucle de herramientas validado, sobre Transformers v5.20.2. El código ejecuta cada llamada y, al final, comprueba cada cita `file:line` de la respuesta contra una verdad de referencia calculada con código (ripgrep y `ast`), no escrita a mano: una cita puede ser correcta, equivocada (existe, pero no es la respuesta), alucinada (la ruta o la línea no existe) o solo el archivo. Medido en este equipo (medido en este equipo; fixture transformers v5.20.2; una corrida por pregunta; seed fijo; seed 7, `num_ctx` 4096): 2 de 4 preguntas correctas de punta a punta (`definicion` y `importadores`, 9 de 9 archivos), una parcial (`cache`: citó bien la definición, pero tomó el primer uso de un docstring) y una sin citas (`herencia`: dijo que no había clases cuando el código encontró 2); 11 de 12 citas correctas, 1 equivocada y 0 citas alucinadas; 7 llamadas a herramientas; 9,6 s por pregunta a 31,1 t/s. En cada pregunta la pantalla separa «El modelo dijo» de «El código comprobó», con ✓/✗ por cita, y el mapa 3D del repositorio muestra por dónde buscó el modelo. Esto no es un benchmark: son cuatro preguntas sobre un solo repositorio y una corrida por pregunta. Validez estructural ≠ veracidad: una cita con el formato correcto no prueba que sea la respuesta; el código comprueba y una persona decide. Las cifras se vuelven a medir el día de la charla.» |
| `agentlab` | «Un modelo local no ve un repositorio. Agent Lab le da contexto con búsqueda de texto, búsqueda estructural y un grafo de código. En este equipo ast-grep no está instalado, así que la búsqueda estructural figura como no disponible; es intencional y no se instala nada ahora.» |
| `trabajador` | «Contexto de solo lectura, un modelo local y una respuesta verificable en su forma, no en su verdad. Se muestra registrado; no se ejecuta en vivo.» |
| `hibrido` | «Esto es un diseño ilustrativo, no se ejecuta en esta charla: la página sigue siendo solo en este equipo y el cliente rechaza etiquetas de nube. La idea es repartir el trabajo con una política: privacidad, alta frecuencia y falta de red se quedan en local; solo el razonamiento largo sale, como evidencia redactada, nunca el repositorio completo. Lo que vuelve se verifica en local con AST, `rg` y pruebas, y una persona decide: validez estructural no es veracidad. Las únicas cifras son las medidas en local (la llamada a tools de Gemma 4, 32 t/s y 1,6 s); no hay latencias, precios ni pruebas de ningún modelo en la nube.» |
| `repositorio` | «Transformers no es un solo modelo, es el punto de integración Python de familias completas; estas cifras salen de un perfil determinista con `ast`.» |
| `impacto` | «Si cambia `GenerationMixin.generate`, ¿qué aparece como posible superficie de impacto? Candidatos estáticos, no comportamiento probado.» |
| `metodo` | «Así se construye la evidencia: identidad, recolección acotada, ubicaciones y medición, en ese orden.» |
| `identidad` | «Antes de mirar código sabemos exactamente qué se analiza: raíz, commit y etiqueta `v5.20.2`.» |
| `ast` | «El colector lee Python con `ast`, no con búsqueda literal, y limita cuántos archivos recorre.» |
| `ubicaciones` | «Definición, caller, configuración, herencia y pruebas: cada hallazgo es una ruta con líneas, no una conclusión de ejecución.» |
| `medicion` | «3.682 bytes de metadatos frente a 816.502 bytes de los 13 archivos citados: bytes, no tokens; reducción de tamaño, no equivalencia semántica.» |
| `estados` | «Cada etapa declara su estado real. `RUNTIME_TESTS` y `MODEL_ANALYSIS` están `NOT_RUN` en la captura guardada.» |
| `demostracion` | «Opcional, solo en el modo de 60 minutos. Si Ollama está disponible, un modelo ya instalado sintetiza la evidencia; un JSON válido no demuestra que sus afirmaciones sean ciertas. Si no está disponible, no se ejecuta y se usa el respaldo.» |
| `casa` | «Son dispositivos simulados, no hardware real, en una casa de tres baños, con luces, clima, persianas, puertas, alarma, sensores y la válvula del agua. `gemma4:e4b` corre en este equipo y controla la casa solo con llamadas a herramientas; cada llamada pasa por una validación de tipos, enumeraciones y rangos, y por una política de seguridad que escribimos nosotros. Elija un escenario y pulse Iniciar: verá cada llamada propuesta, validada y ejecutada, o rechazada. En `puerta_con_alarma` la alarma está en modo ausente y no hay nadie en casa: el modelo intenta abrir y la política responde `policy_violation`; lo correcto es dejar la puerta cerrada y avisar. Al final no creemos en el texto del modelo: la comprobación determinista del estado final dice qué quedó hecho. En la grabación de `buenas_noches` el modelo dijo que había apagado todas las luces, pero `luz_entrada` seguía encendida: El modelo dijo una cosa y El código comprobó otra. Si Ollama falla, el capítulo reproduce la grabación automáticamente (`house-runs.json`, `gemma4:e4b`, seed 7) y lo avisa en pantalla.» |
| `cierre` | «Qué se observó, qué sigue abierto y dónde están los materiales: automatizar la recolección trazable y mantener las conclusiones bajo control humano.» |

### Regenerar los datos de la charla

Los dos archivos se versionan; regenérelos solo si cambia el fixture o el código que los produce, y revise el diff antes de confirmar.

```sh
cd "$PUDU_ROOT"
PYTHONPATH=python python3 -m pudu_agent.transformers_repo_profile "$DEMO_ROOT/transformers"
PYTHONPATH=python python3 -m pudu_agent.talk_snapshot
```

Con Ollama aislado en marcha (puerto 11435) y los modelos `gemma4:e4b` y `gemma3:1b` instalados, la medición del capítulo `clasificar` se regenera aparte; tarda unos seis minutos y no debe compartir la máquina con otras cargas pesadas:

```sh
PYTHONPATH=python python3 -m pudu_agent.classify_eval --models gemma4:e4b,gemma3:1b --repeats 3 --seed 7
```

La corrida real del capítulo `revisar` también se regenera aparte con Ollama aislado (puerto 11435) y `gemma4:e4b`; tarda unos cuatro minutos y repasa los siete commits fijos del repositorio, de los que lee solo objetos de git:

```sh
PYTHONPATH=python python3 -m pudu_agent.review_record
```

La búsqueda con herramientas del capítulo `buscar` se regenera aparte, con Ollama aislado (puerto 11435), `gemma4:e4b` y el fixture de Transformers montado (`PUDU_TRANSFORMERS_FIXTURE`); tarda alrededor de un minuto más los seis segundos que toma construir el índice AST del repositorio:

```sh
PYTHONPATH=python python3 -m pudu_agent.repo_agent_record
```

- `transformers_repo_profile` escribe `docs/demos/pycon-2026/evidence/repo-profile.json`: composición por subpaquete, conteos, aristas de importación, complejidad y herencia de `GenerationMixin`, calculado con `ast`. Es determinista: dos ejecuciones sobre el mismo fixture producen el mismo JSON byte a byte (`--output` cambia el destino).
- `talk_snapshot` escribe `docs/demos/pycon-2026/evidence/pudu-ai-snapshot.json` (`pudu.talk-snapshot/v1`): hardware, modelos instalados con su cuantización (`ollama show`), el historial de las cinco mediciones del 2026-09-07, estimados, recomendaciones, plan de tareas, un ejemplo de Agent Lab sobre una copia temporal del fixture `python-small` y las fórmulas leídas del código TypeScript.
- La instantánea solo ejecuta comandos de solo lectura de una lista permitida (`hardware`, `models`, `doctor`, `history`, `recommend`, `tasks --for code`, `repo search`, todos con `--json --no-network`) y nunca ejecuta un benchmark, `setup`, `launch` ni una instalación.
- El bloque `capture_conditions` registra memoria disponible, presión de memoria y swap en el momento de la captura. Esos valores cambian entre ejecuciones, así que el archivo no es idéntico byte a byte entre equipos ni entre momentos; las mediciones fechadas, en cambio, vienen del historial y se conservan.
- `classify_eval` escribe `docs/demos/pycon-2026/evidence/classify-eval.json` (`pudu.classify-eval/v1`) a partir de `classify-dataset.json` (`pudu.classify-dataset/v1`, 24 títulos con etiqueta escrita a mano; no es un benchmark público). Ejecuta un modelo a la vez: descarga el anterior y confirma con `/api/ps` que no queda ninguno cargado antes de cargar el siguiente, y lo descarga al terminar. Usa un solo prompt genérico para ambos modelos (sin ajuste por modelo), `num_ctx` 4096 y registra validez de JSON, exactitud, precisión y recall por categoría, matriz de confusión, repetibilidad con la misma semilla y con una semilla distinta, latencia p50/p95 y tokens por segundo. Las cifras cambian algo entre ejecuciones; revise el diff antes de confirmar.
- `review_record` escribe `docs/demos/pycon-2026/evidence/review-watch-run.json` (`pudu.review-watch-run/v1`): ejecuta `pudu_agent.review_watch` una vez sobre siete commits fijos de este repositorio (los que añadieron `model_memory_probe`, `tool_loop`, `house`, `house_record`, `json_task` y `classify_eval`), con un solo prompt genérico que no se ajusta a las respuestas, `num_ctx` 4096, seed 7 y temperatura 0. Por commit guarda los hallazgos deterministas, los del modelo con su etiqueta de verificación contra el diff, el riesgo, los tiempos y los tokens por segundo; además los totales, la tasa de ubicaciones fuera del diff y una proyección rotulada «proyección aritmética, no medida 24 h». Ejecuta un modelo a la vez: confirma con `/api/ps` que no queda ninguno cargado antes y lo descarga al terminar. Las duraciones cambian entre corridas, así que revise el diff antes de confirmar. El revisor continuo (`pudu_agent.review_watch`, con el ejemplo de launchd y sus notas de seguridad) se documenta, sin instalar nada, en `docs/demos/pycon-2026/review-watch/README.md`.
- `repo_agent_record` escribe `docs/demos/pycon-2026/evidence/repo-agent-run.json` (`pudu.repo-agent-run/v1`): hace cuatro preguntas en español sobre el fixture de Transformers, una tras otra, a `gemma4:e4b` (`num_ctx` 4096, seed 7, temperatura 0; solo pasaría a 8192 si 4096 truncara un prompt, y ambos intentos quedan en `context_attempts`), que llama a `search_text`, `find_symbol`, `who_calls`, `who_imports` y `read_lines` (`pudu_agent.repo_agent`) a través del bucle validado. La verdad de referencia de cada pregunta la calcula `pudu_agent.repo_agent_eval` con ripgrep y `ast` al generar, y el calificador comprueba que cada cita `file:line` exista y coincida. Guarda por pregunta la traza de llamadas, la respuesta, el veredicto por cita, los tiempos y los tokens por segundo, y los totales con la tasa de citas alucinadas. Ejecuta un modelo a la vez: confirma con `/api/ps` que no queda ninguno cargado antes y lo descarga al terminar. Antes de grabar se hicieron corridas de prueba que no se guardaron; el prompt se ajustó una vez (formato de cita), nunca por pregunta, y la corrida registrada no se cambió. Las duraciones cambian entre corridas, así que revise el diff antes de confirmar.
- Compruebe la redacción antes de confirmar: este comando no debe imprimir nada (ni rutas de usuario, ni digests de blobs).

```sh
rg -n '/Users|/private|/Volumes|sha256-' docs/demos/pycon-2026/evidence/pudu-ai-snapshot.json
```

### Comandos pudu-ai en vivo

En este equipo `npx pudu-ai` no usa el código de este checkout: no hay `dist/` ni un enlace `bin` local, y `npx` termina resolviendo un `pudu-ai` global antiguo (0.2.18, el checkout es 0.2.24), que además abre una interfaz interactiva. Use el script del checkout:

```sh
cd "$PUDU_ROOT"
npm run pudu-ai -- hardware --json --no-network
# equivalente: npx --no-install tsx src/cli/index.ts hardware --json --no-network
```

Verificado en este equipo: imprime un JSON con `os`, `osVersion`, `arch`, `machineModel`, `cpu` (nombre, núcleos físicos y lógicos, núcleos de rendimiento y eficiencia, generación Apple Silicon), `gpu` (nombre y `metal`) y `memory` (`totalBytes`, `availableBytes`, `unified`, `swapUsedBytes`, `pressure`). No requiere red.

Durante la charla ejecute solo comandos de lectura: `hardware`, `models`, `recommend`, `tasks` e `history`, siempre con `--json --no-network`. No ejecute `benchmark` en vivo: tarda minutos, consume memoria y con presión de memoria alta provoca swap. Las mediciones que se muestran son las registradas el 2026-09-07.

## Presentación web local — pasos de lanzamiento

Esta interfaz agrega una navegación de navegador al informe determinista y una ejecución opcional con modelos que ya estén instalados. No requiere cambios en el fixture ni en los informes guardados. El servidor web no inicia ni detiene Ollama y tampoco descarga modelos.

### Antes de la charla — memoria

El Mac mini tiene 16 GB y la tabla «¿Entra en mi máquina?» del capítulo `gemma` mostró que `qwen3:8b` con contexto de 32K ocupa más de la mitad de la RAM. Para repetir la medición en condiciones limpias:

1. Reinicie el equipo y no abra nada más que lo necesario.
2. Cierre Ollama.app: solo debe quedar la instancia aislada del puerto `11435` (Terminal 1). Dos instancias duplican la memoria y falsean la medición.
3. Cierre las aplicaciones pesadas (navegadores con muchas pestañas, editores, videollamadas).
4. Use un modelo a la vez: descargue el anterior antes de cargar el siguiente.
5. Vuelva a medir y compruebe el diff de `docs/demos/pycon-2026/evidence/model-memory.json` (reinicie la web para que sirva el archivo nuevo):

```sh
PYTHONPATH=python python3 -m pudu_agent.model_memory_probe --ollama-url http://127.0.0.1:11435
rg -n '/Users|/private|/Volumes|sha256-' docs/demos/pycon-2026/evidence/model-memory.json
```

6. Por último, precaliente el modelo que va a mostrar con una petición corta, para que la primera carga no ocurra en vivo, y deje `ollama ps` sin otros modelos cargados.

El probe carga cada modelo instalado con contextos de 4096 y 32768 (limitados a la ventana declarada), uno por vez, y registra el RSS del proceso `llama-server` medido con `ps`, el reparto CPU/GPU, los segundos de carga, el swap y la presión de memoria. No mide la cifra de `ollama ps`, que es el tamaño de los pesos.

### Terminal 1 — Ollama aislado

Confirme primero que el puerto `11435` esté libre. En la Terminal 1, inicie una instancia separada; no reconfigure ni detenga el daemon compartido:

```sh
OLLAMA_HOST=127.0.0.1:11435 OLLAMA_NO_CLOUD=1 ollama serve
```

`OLLAMA_NO_CLOUD=1` es configuración solicitada por el operador, no una atestación de la API. No ejecute `ollama pull`; esta instancia solo sirve para comprobar los modelos que ya estén disponibles para ella.

### Terminal 2 — preflight y servidor web

Desde la raíz `$PUDU_ROOT`, compruebe la instancia aislada y arranque la web apuntándola explícitamente al puerto `11435`:

```sh
OLLAMA_HOST=127.0.0.1:11435 ollama list
PYTHONPATH=python python3 -m pudu_agent.pycon_web --ollama-url http://127.0.0.1:11435 --port 8765
```

Si el puerto `8765` está ocupado, no detenga el proceso existente: repita solo el comando web con `--port 8766` (u otro puerto libre de loopback) y abra la URL correspondiente.

`ollama list` debe devolver el inventario de esta instancia; reutilice solo modelos ya presentes. La web valida que `--ollama-url` sea un endpoint HTTP de loopback sin ruta, credenciales, query ni fragmento. No admite URL arbitraria. El preflight de la interfaz comprueba la presencia del directorio del fixture y consulta el inventario de modelos, sin ejecutar una generación. Al iniciar una corrida, el demo valida la etiqueta y el commit fijados antes de invocar el modelo.

Abra `http://127.0.0.1:8765` en el navegador. La página abre el recorrido por capítulos descrito en «Recorrido web de la charla»; al final carga el informe y sus estados deterministas, los límites de evidencia y los enlaces al runbook, informe, subtítulos y video. Si el video no está en este checkout, use el fallback visible y confirme antes de la charla que el MP4 está disponible en el equipo de presentación.

### Recorrido del navegador y corrida local

1. En **Evidencia determinista**, recorra las etapas del informe: identidad `VERIFIED`; recolección acotada de AST e informe `COMPLETED`; `RUNTIME_TESTS` y el análisis del modelo del snapshot como `NOT_RUN`.
2. En el panel de análisis local, pulse **Actualizar modelos**. El preflight debe indicar disponibilidad y el selector debe mostrar tags instalados con sus digests; el servidor revalida la identidad exacta antes de aceptar la corrida.
3. Seleccione un modelo de esa lista y pulse **Iniciar una corrida**. La interfaz muestra eventos observados (recolección de evidencia, verificación de modelo/servidor, generación y validación estructural), estado, resumen y hallazgos proyectados/redactados. Una respuesta estructuralmente válida no demuestra que sus afirmaciones sean ciertas.
4. Si el sondeo llega a su horizonte sin estado terminal, la corrida queda pendiente y puede reanudarse con el mismo ID desde el control de continuación. El horizonte de polling no cancela ni termina el trabajo del servidor.

En éxito, el endpoint ofrece un enlace a un manifiesto redactado dentro de `.pudu-ai/pycon-demo/`, ignorado por Git. Los snapshots deterministas no se reescriben: el estado guardado `MODEL_ANALYSIS: NOT_RUN` sigue describiendo esa captura, no la corrida viva.

### Fallback, cierre y salida directa

Si el navegador, el preflight o la ejecución falla, vuelva al [informe Markdown](evidence/report.md), al [JSON](evidence/report.json), al [video verificado](pycon-2026-transformers-demo.mp4) si está disponible, o al CLI directo de la sección siguiente. No instale dependencias, no descargue modelos ni altere servicios para rescatar la presentación.

Para cerrar la web, use `Ctrl-C` en la Terminal 2. Cierre la instancia Ollama de la Terminal 1 con `Ctrl-C` solo si corresponde al proceso aislado que usted acaba de iniciar; no detenga el daemon compartido. El servidor web no administra el ciclo de vida de Ollama.

## Fallback: Ollama por CLI directa — 3 minutos, sin descargas

El guion de nueve minutos anterior sigue siendo el demo determinista completo. Si ya hay un servidor Ollama local activo y un modelo instalado, se puede sumar esta capa al bloque de demostración; no instale ni descargue nada durante la charla. Si no están disponibles, conserve los snapshots `MODEL_ANALYSIS: NOT_RUN` y el MP4 como fallback.

### Preparar un servidor local-only separado

Para evitar reconfigurar o detener el daemon compartido, confirme que el puerto `11435` esté libre y ejecute en una terminal separada un servidor Ollama local-only:

```sh
OLLAMA_HOST=127.0.0.1:11435 OLLAMA_NO_CLOUD=1 ollama serve
```

Esta configuración es una afirmación del operador al iniciar el proceso; la API no ofrece una atestación que pruebe que el servidor no reenviará solicitudes a la nube. No detenga ni reconfigure el daemon compartido. Reutilice únicamente modelos ya instalados y visibles para esta instancia: no ejecute `ollama pull`.

Desde `$PUDU_ROOT`, comprobar el cliente y los modelos visibles para el servidor aislado:

```sh
ollama --version
OLLAMA_HOST=127.0.0.1:11435 ollama list
```

`ollama list` muestra los nombres/tags locales en la columna `NAME` y un ID de digest abreviado. Copie el `NAME` exacto para el modo automático. El modo interactivo consulta los metadatos locales y muestra cada tag elegible junto con su digest completo antes de elegir. La ejecución consulta además `/api/version`; el manifiesto registra esa versión del servidor, mientras `ollama --version` identifica el cliente CLI. No utilice tags `:cloud` ni ejecute `ollama pull`.

### Ejecutar (elegir una modalidad)

Automático, con el tag exacto copiado de `ollama list`:

```sh
PYTHONPATH=python python3 -m pudu_agent.transformers_ollama_demo --ollama-url http://127.0.0.1:11435 --ollama-timeout-seconds 120 --model 'TAG_LOCAL_EXACTO'
```

O interactivo, para revisar tag y digest antes de seleccionar:

```sh
PYTHONPATH=python python3 -m pudu_agent.transformers_ollama_demo --ollama-url http://127.0.0.1:11435 --ollama-timeout-seconds 120 --interactive
```

Ambas modalidades exigen el fixture fijado en `$DEMO_ROOT/transformers`, que el CLI toma de `PUDU_TRANSFORMERS_FIXTURE` (o de su valor predeterminado). El comando valida identidad/commit/etiqueta, prepara evidencia acotada, selecciona un modelo local elegible, consulta la versión del servidor, genera con formato JSON y valida el contrato estructural. El timeout predeterminado es 120 segundos (`--ollama-timeout-seconds`, rango `>0` a `600`); los arranques en frío pueden superar los 10 segundos. Este valor limita operaciones de socket, no garantiza una duración total máxima. En éxito muestra el resumen interpretativo, la ruta del manifiesto y una advertencia de que validez JSON no significa corrección factual. `temperature=0` y `seed=20260520` fijan opciones, pero no garantizan texto idéntico entre versiones o hardware.

El manifiesto redactado se escribe atómicamente en `.pudu-ai/pycon-demo/` (ignorado por Git). Registra hashes y metadatos —incluidos tag, digest, versiones, opciones, métricas observadas y estado de validación—, no el prompt, la evidencia ni la respuesta completos. Los informes deterministas comprometidos siguen diciendo `MODEL_ANALYSIS: NOT_RUN`: una corrida viva crea un registro separado e ignorado y **no reescribe esos snapshots**.

### Confianza, fallos y fallback

El cliente usa el endpoint loopback explícito `http://127.0.0.1:11435` y rechaza tags cloud; eso define el límite de transporte de esta demo, no una garantía general sobre la configuración de todo servidor Ollama. `OLLAMA_NO_CLOUD=1` expresa la configuración solicitada por quien opera el proceso, no una atestación entregada por la API. El timeout no es un deadline extremo a extremo: una generación puede tardar más mientras haya progreso en las operaciones de socket. El texto del modelo es dato no confiable: JSON válido no equivale a hechos correctos, y la herramienta nunca ejecuta comandos, parches ni llamadas sugeridas por el modelo.

Si el servidor no está activo, no hay modelo local elegible, el tag no coincide exactamente, el fixture falla su verificación o la respuesta no cumple el contrato, el proceso informa el error y termina con código distinto de cero; no crea un manifiesto de éxito. No inicie ni detenga servicios ni descargue modelos para rescatar la charla. Vuelva a los informes deterministas y al video previamente verificado (`pycon-2026-transformers-demo.mp4`); confirme antes que el MP4 esté disponible en el equipo de presentación: este checkout de trabajo no incluye el archivo ignorado. La limitación debe seguir nombrándose como `MODEL_ANALYSIS: NOT_RUN` en esos snapshots.

La secuencia combinada conserva los nueve minutos deterministas y añade, si el preflight ya está disponible, 3 minutos: 0:00–0:30 mirar versión/lista; 0:30–1:00 ejecutar una modalidad; 1:00–2:00 leer etapas/salida y el manifiesto; 2:00–3:00 explicar el límite de confianza y volver al fallback si algo falla.

## Secuencia completa de charla — 30 minutos

Con el selector en «30 min» (17 capítulos, sin los opcionales; la casa reemplaza la corrida en vivo de Transformers). Los minutos son aproximados y coinciden con el pie de página de la página.

| Minutos | Bloque | Capítulos | Objetivo |
|---|---|---|---|
| 0–1 | Apertura | `portada` | Presentar la pregunta: modelos locales y repositorios grandes sin confundir estimado, medido y evidencia. |
| 1–9 | Modelos locales en esta máquina | `maquina`, `estimar`, `medir` | Mostrar el equipo, qué dice la estimación y qué midió llama-bench (medido el 2026-09-07). |
| 9–12 | Estimado frente a medido | `contraste` | Mostrar que el estimado acierta en velocidad pero no ve la presión de memoria ni el swap. |
| 12–14 | Elegir | `elegir` | Recomendaciones por caso de uso y plan de tareas, con estimados y mediciones separados. |
| 14–17 | De modelos a repositorios | `agentlab` | Búsqueda de texto, estructural (no disponible aquí) y grafo; por qué un modelo necesita contexto. |
| 17–22 | El caso Transformers | `repositorio`, `impacto`, `metodo` | Escala del repositorio, la pregunta de impacto y cómo se construye la evidencia. |
| 22–27 | Evidencia paso a paso | `identidad`, `ast`, `ubicaciones`, `medicion`, `estados` | Identidad, colección con AST, ubicaciones, bytes (no tokens) y estados `NOT_RUN`. |
| 27–29 | Gran final: la casa simulada | `casa` | `gemma4:e4b` controla una casa simulada con llamadas a herramientas validadas; si Ollama falla, el capítulo reproduce la grabación automáticamente. Sustituye a la corrida en vivo de Transformers. |
| 29–30 | Cierre | `cierre` | Repetir lo observado, lo que sigue abierto y dónde están los materiales. |
| 0–30 | **Total** | **30** minutos | 17 capítulos |

## Secuencia completa de charla — 60 minutos

Con el selector en «60 min» (27 capítulos): se añaden los diez capítulos opcionales y se amplían los demás. Los capítulos opcionales se pueden omitir sin perder el hilo; si falta tiempo, vuelva al modo de 30 minutos. Para dejar sitio a Gemma 4 se recortaron 4 minutos en este modo: `medir` (5 a 4), `repositorio` (4 a 3) y `demostracion` (6 a 4). Para dejar sitio a Local + cloud se recortaron otros 4: `maquina` (4 a 3), `variacion` (3 a 2), `puntaje` (3 a 2) y `trabajador` (3 a 2). Para dejar sitio a la casa (el final de ambos modos) `demostracion` pasó a ser opcional (4 a 2) y se recortó un minuto a `identidad`, `ast` y `ubicaciones` (2 a 1). Para dejar sitio a Clasificar y evaluar (4 minutos) se condensó el caso Transformers: `repositorio` (3 a 2), `impacto`, `medicion` y `estados` (2 a 1). Para dejar sitio a Un revisor local 24/7 (3 minutos) se recortó un minuto a `gemma` (4 a 3), a `hibrido` (4 a 3) y a `repositorio` (2 a 1). Para dejar sitio a El modelo al volante (3 minutos) se recortó un minuto a `clasificar` (4 a 3), a `gemma` (3 a 2) y a `hibrido` (3 a 2); `casa` conserva sus 5 minutos. En el modo de 30 minutos la casa ocupa los 2 minutos que tenía `demostracion`, que ya no se muestra en ese modo.

| Minutos | Bloque | Capítulos | Objetivo |
|---|---|---|---|
| 0–1 | Apertura | `portada` | Presentar la pregunta de la charla. |
| 1–11 | Modelos locales en esta máquina | `maquina`, `estimar`, `medir` | Equipo, estimación y las cinco mediciones registradas. |
| 11–13 | Opcional: variación | `variacion` | Cuánto varían corridas del mismo modelo y qué cambia cada preset. |
| 13–17 | Estimado frente a medido | `contraste` | Velocidad acertada, memoria y swap no vistos por el estimado. |
| 17–19 | Opcional: puntaje | `puntaje` | Cómo los grados y los pesos se convierten en el puntaje (53 y 81). |
| 19–22 | Elegir | `elegir` | Recomendaciones y plan de tareas para código. |
| 22–24 | Opcional: agentes | `lanzamiento` | Agentes de código detectados; el lanzamiento no se ejecuta en esta presentación. |
| 24–26 | Opcional: Gemma 4 | `gemma` | Qué hace un modelo multimodal local: texto, imagen, tools y thinking en una corrida de humo; audio declarado, no probado. |
| 26–29 | Opcional: clasificar y evaluar | `clasificar` | Una tarea medida con etiquetas escritas a mano: JSON válido frente a respuesta correcta, matriz de confusión 3D, repetibilidad y latencia de dos modelos locales. |
| 29–32 | Opcional: revisor local 24/7 | `revisar` | Primero reglas deterministas, después `gemma4:e4b`, y el código contrasta cada hallazgo con el diff: una corrida real sobre commits de este repositorio, la proyección aritmética y cuándo pasar a una persona. El arranque con launchd es un ejemplo documentado, no instalado. |
| 32–35 | Opcional: buscar en un repositorio gigante | `buscar` | El caso original con el modelo al volante: `gemma4:e4b` decide qué buscar con herramientas de solo lectura sobre Transformers, y el código comprueba cada cita (verdad de referencia con ripgrep y `ast`), con el mapa 3D del recorrido. Una corrida real registrada, una por pregunta; no es un benchmark. |
| 35–39 | De modelos a repositorios | `agentlab` | Búsqueda de texto, estructural y grafo con el fixture pequeño. |
| 39–41 | Opcional: trabajador | `trabajador` | Cómo se junta todo en una tarea acotada, mostrada como registro. |
| 41–43 | Opcional: Local + cloud | `hibrido` | Diseño ilustrativo, no se ejecuta: política de ruteo, redacción, paquete mínimo y verificación local. |
| 43–46 | El caso Transformers | `repositorio`, `impacto`, `metodo` | Escala, pregunta y método. |
| 46–51 | Evidencia paso a paso | `identidad`, `ast`, `ubicaciones`, `medicion`, `estados` | Cada etapa con un minuto para el código y la terminal registrada. |
| 51–53 | Opcional: modelo local en vivo | `demostracion` | Corrida con Ollama aislado y modelo ya instalado; si falta tiempo, use el respaldo y salte este capítulo. |
| 53–58 | Gran final: la casa simulada | `casa` | `gemma4:e4b` controla la casa con llamadas validadas; comprobación determinista, política de seguridad y reproducción registrada si Ollama falla. |
| 58–60 | Cierre | `cierre` | Resumen y materiales. |
| 0–60 | **Total** | **60** minutos | 27 capítulos |

## Narración por etapa

| Etapa del informe | Estado observado | Qué decir |
|---|---|---|
| `FIXTURE_IDENTITY` | `VERIFIED` | La ruta corresponde a la raíz del checkout; commit y etiqueta coinciden con el pin. |
| `BOUNDED_PYTHON_AST_EVIDENCE` | `COMPLETED` | Se inspeccionó AST de rutas y árboles Python configurados con límites deterministas. Esto no es búsqueda semántica completa ni traversal de todo el grafo. |
| `REPORT_AND_CONTEXT_MEASUREMENT` | `COMPLETED` | JSON y Markdown se derivan de la misma evidencia; la métrica mide tamaños de bytes de metadatos y archivos citados. |
| `RUNTIME_TESTS` | `NOT_RUN` | La herramienta no ejecutó pruebas ni el modelo. Las llamadas encontradas en pruebas son referencias de código, no resultados de pruebas. |
| `MODEL_ANALYSIS` | `NOT_RUN` | La comparación de modelos locales o de frontera es una siguiente fase; no hay llamada, calidad, latencia ni telemetría que reportar aquí. |

## Plan de contingencia

- **Disco ausente, checkout distinto o fixture sucio:** no improvisar otro snapshot. Presentar el [informe Markdown](evidence/report.md) y aclarar que la ejecución viva se detuvo en preflight.
- **Python o dependencias no disponibles:** continuar desde el [JSON guardado](evidence/report.json) y sus ubicaciones relativas; no instalar paquetes durante la charla.
- **Studio, navegador o render fallan:** reproducir el [MP4 verificado](pycon-2026-transformers-demo.mp4). Confirmar su SHA-256 y describirlo como artefacto previamente verificado, no como un render recién ejecutado.
- **Diferencia entre informe regenerado y snapshot:** conservar ambos; no sobrescribir los snapshots. Investigar la diferencia después de la presentación.
- **Plan B de `casa`: si Ollama falla** (no responde, no hay modelo `gemma4:e4b` o la corrida en vivo falla), el capítulo reproduce la grabación automáticamente, la rotula como «Reproducción de una corrida registrada (gemma4:e4b, seed 7)» y sigue siendo la misma casa. No reinicie nada durante la charla. La grabación es `evidence/house-runs.json` y se regenera con `PYTHONPATH=python python3 -m pudu_agent.house_record` (una corrida real por escenario, seed fijo, con Ollama aislado en el puerto 11435); luego descargue el modelo y confirme que `/api/ps` queda vacío.
- **Pregunta por análisis de modelos:** explicar que el diseño contempla esa capa, pero la captura actual dice `MODEL_ANALYSIS: NOT_RUN`.

## Verdad y límites

| Afirmación | Estado en esta captura |
|---|---|
| El informe cita definiciones, caller, configuración, herencia y referencias de pruebas | Sí; evidencia de fuente acotada con rutas y líneas |
| Existe un grafo completo de dependencias | **No.** No se demuestra traversal completo ni cobertura de enlaces dinámicos. |
| Se probó el impacto real en runtime | **No.** El impacto completo permanece `UNRESOLVED`; no se ejecutaron pruebas del fixture ni modelos. |
| Hubo una reducción medida de tokens | **No.** La métrica es solo una comparación de bytes de metadatos frente a archivos citados. |
| Se midió calidad de un modelo | **No.** `MODEL_ANALYSIS` está `NOT_RUN`; no inventar calidad, latencia o telemetría. |
| Se midió ripgrep, ast-grep o análisis local | **No.** No hay resultados comparativos de ripgrep/ast-grep ni ejecución de modelo local en este artefacto. El recolector usa AST de Python. |
| El análisis estático prueba uso de cada clase heredera | **No.** La herencia es una relación estructural observada; su participación en una ejecución concreta es inferida. |

## Lista breve del presentador

- [ ] Confirmar `$DEMO_ROOT/transformers` y `$PUDU_ROOT` antes de la charla.
- [ ] Validar HEAD, etiqueta y estado limpio del fixture.
- [ ] Tener abiertos el [informe](evidence/report.md), el [JSON](evidence/report.json) y el [video](pycon-2026-transformers-demo.mp4).
- [ ] Tener preparada la terminal en `$PUDU_ROOT`; no instalar dependencias ni descargar pesos.
- [ ] Nombrar cada estado con precisión, en especial `NOT_RUN`.
- [ ] No convertir ubicaciones candidatas en afirmaciones de runtime ni bytes en tokens.
- [ ] Exportar `PUDU_TRANSFORMERS_FIXTURE` y lanzar la web en `--port 8766` si `8765` está ocupado; hacer una recarga forzada del navegador.
- [ ] Elegir «30 min» o «60 min» antes de empezar y comprobar que las escenas WebGL se dibujan (o usar «Vista 2D»).
- [ ] Antes de la charla: reiniciar, cerrar Ollama.app (solo la instancia aislada en `11435`), cerrar las aplicaciones pesadas, un modelo a la vez, volver a ejecutar `pudu_agent.model_memory_probe` y precalentar el modelo.
- [ ] Cerrar las aplicaciones pesadas antes de la corrida viva; usar `npm run pudu-ai --` (no `npx pudu-ai`) y solo comandos de lectura.
- [ ] Recordar que ast-grep no está instalado: «no disponible en este equipo» es el resultado esperado.

## Cierre

La herramienta hace que la evidencia candidata sea pequeña, determinista y revisable. La ganancia no es una respuesta infalible: es poder mostrar exactamente qué se encontró, dónde está y qué continúa sin demostrarse.
