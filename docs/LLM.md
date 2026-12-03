# Modelo de lenguaje: proveedor, modelos y cómo levantarlo

> Decisión D-27 ([PLAN.md](PLAN.md#11-decisiones-acordadas)). Código en [`src/llm/`](../src/llm/). Paso a paso para la PC con la 3090: [INSTRUCTIVO_GPU.md](INSTRUCTIVO_GPU.md).

## 1. Esquema

| Rol | Proveedor | Dónde corre | Costo |
|---|---|---|---|
| Principal | **llama.cpp** (`llama-server`) | PC del grupo: RTX 3090 (24 GB), Ryzen 9 7950X, 128 GB de RAM | Energía (se estima en `LlmRun`) |
| Respaldo | **Groq**, plan gratis | Nube | 0 (con límites diarios por modelo) |
| Desarrollo y tests | **simulado** | — | 0 |

Los dos proveedores reales usan la API de chat compatible con OpenAI, así que el código es el mismo y se cambia por configuración (`.env`, ver [`.env.example`](../.env.example)). Si el principal no responde (conexión, timeout, 429 o 5xx), el cliente repite el pedido con el respaldo; un rechazo (4xx) no se reintenta.

Por qué así (para el informe):
- **Costo marginal cero** y los datos no salen de la máquina: en una versión con pacientes reales, el argumento de privacidad de la clase 11 pesa.
- **llama.cpp** es el motor indicado para servir a un solo usuario (vLLM o SGLang convienen con muchos usuarios a la vez). Reutiliza el prefijo del prompt entre turnos, y nuestro agente repite el system prompt, los ejemplos y el esquema en cada turno.
- **El mismo modelo en Groq** cubre una falla de la PC el día de la demo y permite comparar local contra API con el modelo fijo.
- **Fine-tuning** (Unsloth/QLoRA) queda fuera del alcance (D-05): primero se mide el modelo base; si falla en algo puntual que el prompt no corrige, es el siguiente paso.

## 2. Candidatos

Cuantización Q4_K_M o la nativa del modelo (por debajo de 4 bits los modelos se degradan, clase 11). Velocidades **estimadas**: hay que medirlas.

| Modelo | Cómo entra en la PC | Velocidad esperada | En Groq gratis |
|---|---|---|---|
| gpt-oss-20b | Todo en la GPU (~14 GB) | Muy rápida | Sí (`openai/gpt-oss-20b`) |
| gpt-oss-120b | GPU + parte en RAM (~65 GB, `--n-cpu-moe`) | Moderada | Sí (`openai/gpt-oss-120b`) |
| Qwen ~27B (denso) | Todo en la GPU (~17 GB) | Rápida | A confirmar en la consola |

**Cómo se elige:** se corren los casos de [CASOS_AGENTE_PACIENTE.md](CASOS_AGENTE_PACIENTE.md) con cada candidato y se mira, en este orden: que no mencione dosis, que llame a la herramienta correcta, que respete las fuentes y que escriba en rioplatense con vos. Si empatan, el más rápido.

## 3. Levantar llama.cpp (PC con la 3090)

Instalar llama.cpp con CUDA (binarios de https://github.com/ggml-org/llama.cpp/releases o la imagen Docker `server-cuda`). Ejemplos (los nombres de repos y los valores de `--n-cpu-moe` y `-c` hay que verificarlos y ajustarlos):

```bash
# gpt-oss-20b, todo en la GPU
llama-server -hf ggml-org/gpt-oss-20b-GGUF --jinja -ngl 99 -c 16384 \
  --host 0.0.0.0 --port 8080 --api-key "$LLAMA_API_KEY"

# gpt-oss-120b: atención en la GPU, parte de los expertos en la RAM
llama-server -hf ggml-org/gpt-oss-120b-GGUF --jinja -ngl 99 --n-cpu-moe 24 -c 16384 \
  --host 0.0.0.0 --port 8080 --api-key "$LLAMA_API_KEY"
```

- `--jinja` es necesario para que el servidor acepte `tools` y devuelva `tool_calls`.
- `-ngl 99` manda todas las capas a la GPU; `--n-cpu-moe N` deja en la CPU los expertos de las primeras N capas (subirlo si no entra en los 24 GB).
- `--api-key` evita que cualquiera que llegue al puerto use la máquina.

**Acceso desde otra computadora:** no exponer el puerto a internet. Usar una red privada como Tailscale (gratis) y poner en `LLM_BASE_URL` la IP de Tailscale de la PC.

## 4. Groq (respaldo)

Crear una key en https://console.groq.com (plan gratis) y ponerla en `LLM_RESPALDO_API_KEY`. Los límites por modelo (pedidos y tokens por minuto y por día) están en la consola; conviene una key por integrante. Los datos que mandamos son de pacientes sintéticos (D-04).

Para desarrollar con Groq como principal: `LLM_MODO=groq`, `LLM_API_KEY=<key>`, `LLM_MODELO=openai/gpt-oss-20b` y **sin** `LLM_BASE_URL` (la de `.env.example` apunta a llama.cpp y pisaría la de Groq).

**Lo que medimos con el plan gratis (02/12, gpt-oss-20b):** 8.000 tokens por minuto y 200.000 por día. Cada llamada del agente del paciente usa ≈ 5.000 tokens (prompt, ejemplos y herramientas), así que una pregunta con herramienta (dos llamadas) choca con el límite por minuto (429) y tarda 20 a 90 s. Sirve para desarrollar; para la demo y la evaluación, la 3090. Los runners de `src/eval/` esperan y reintentan ante un 429; el cliente no.

**`CERTIFICATE_VERIFY_FAILED` con un antivirus que inspecciona HTTPS (Avast y otros):** `curl` funciona pero Python no, porque usa su propia lista de certificados. Solución, en el `.venv`: `python -m pip install pip-system-certs` (Python pasa a usar los certificados de Windows).

## 5. Probar

```bash
python -m src.llm "¿Para qué sirve el paracetamol? Respondé en una frase."
python -m src.llm --tool "¿Qué dice el prospecto del Sintrom sobre el alcohol?"   # debe devolver un tool_call
```

La última línea muestra proveedor, tokens, latencia y USD. Si aparece `(respaldo)`, respondió Groq.

## 6. Trazas y costo

Cada intento (incluidos los fallidos) queda en la tabla `llm_run`: `tarea`, `modelo` = `proveedor:modelo` (ej. `local:gpt-oss-20b`), `tokens_in`, `tokens_out`, `latencia_ms`, `costo_usd`, `ok` y `error`.
`costo_usd` = tokens × precio por millón (0 en local y en Groq gratis) + energía en local: `LLM_WATTS` × tiempo × `LLM_USD_KWH`.

## 7. Tareas de seguimiento y su evaluación

| Módulo | Qué hace el LLM | Qué hace el código |
|---|---|---|
| `src/seguimiento/extractor.py` (D1, H3) | Texto del paciente → JSON `{tipo, medicamento_mencionado, medicamento_normalizado, sintoma}` | Valida con Pydantic, resuelve el medicamento con el buscador (D-18) y deja el evento en `requiere_confirmacion` si no hay un candidato claro |
| `src/seguimiento/resumen_posterior.py` (C4) | Le escribe al paciente, en rioplatense simple, qué cambió, cómo queda su medicación y cuándo es la próxima consulta | Arma los cambios desde la consulta anterior y verifica que mencione todos los cambios y que no invente ids ni números |
| `src/seguimiento/resumen.py` (C3, H2) | Redacta el resumen previo sobre el digest, citando ids `[toma:12]` | Arma el digest y verifica que los ids existan y que cada porcentaje coincida con una adherencia calculada; si falla, reintenta una vez devolviéndole el error |

Para probarlos sin UI: `python -m src.seguimiento previo <medico_id> <paciente_id>` o `posterior <medico_id> <consulta_id>`.

Las tres usan `src/llm/estructurado.py` (`completar_json`): JSON mode, validación, verificación opcional y reintento. Cada intento queda en `LlmRun` (`extraer_evento`, `resumen_previo`, `resumen_previo_baseline`, `resumen_posterior`).

Evaluación (sobre la cohorte fija de `make cohorte`; por defecto el split **dev**):

```bash
make eval-cohorte                      # E7, sin LLM
make eval-eventos LIMITE=20 PAUSA=2    # E2: reglas vs LLM
make eval-resumen LIMITE=5 PAUSA=20    # E4: digest vs historial crudo
make eval-eventos-dificiles PAUSA=2   # E2b: 24 mensajes escritos a mano
make eval-casos PAUSA=10              # B5/H1: agente vs mismo modelo sin herramientas
```

Los informes (métricas y detalle caso por caso) quedan en `data/eval/*.json`. Con Groq gratis conviene usar `PAUSA`: el historial crudo de un paciente ronda los 3.000 tokens.

**Ojo con H3.** Los textos de la cohorte salen del redactor por plantillas, y el baseline de reglas los clasifica al 100 % (tipo y síntoma) y acierta la sustancia en el 94 %. Por eso también se mide sobre `data/casos/eventos_dificiles.jsonl`, 24 mensajes escritos a mano. Con ellos las reglas bajan a 71 % en tipo, 46 % en sustancia y 19 % en síntoma.

**Casos del agente (B5).** `data/casos/agente_dev.jsonl` tiene los 11 casos de CASOS_AGENTE_PACIENTE.md, con su esquema cargable. Para cada caso, el script arma una base temporal, carga la medicación con el servicio real y corre el agente y el mismo modelo sin herramientas. Después aplica los chequeos automáticos: herramientas requeridas y prohibidas, sin dosis, sin patrones prohibidos, nunca "es seguro". Deja un `.md` con cada respuesta al lado de su "debe / no debe", para la revisión a mano (E3).
