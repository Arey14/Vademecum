# Instructivo: levantar los modelos en la PC con la RTX 3090

> Para: P1, la persona con la PC del grupo (RTX 3090 de 24 GB, Ryzen 9 7950X, 128 GB de RAM). Escrito el 01/12/2026.
> Referencia técnica más corta: [LLM.md](LLM.md). Tareas y cronograma del grupo: [PENDIENTES_MVP.md](PENDIENTES_MVP.md).
> Los comandos son para **Linux** (Ubuntu). En Windows, ver la nota de §2.

## 0. Qué decidimos (D-27)

- **Opción principal, local:** el modelo de lenguaje corre en tu PC con **llama.cpp** (`llama-server`). Es un modelo **open source**, el costo por consulta es cero (solo la luz) y los datos no salen de tu máquina. En la clase 11 recomendaron llama.cpp para servir a un solo usuario, y una 3090 alcanza para modelos de ~20–30B.
- **Respaldo, en la nube:** **Groq**, en su plan gratis, con **el mismo modelo**. Se usa solo si tu PC no responde (apagada, sin red, colgada). El cambio es automático: el código prueba primero tu PC y, si falla, Groq.
- **Por qué el mismo modelo en los dos lados:** si la PC falla el día de la demo, la respuesta es equivalente. Además permite comparar local contra API con el modelo fijo, que sirve para la parte de costos y latencia.
- **Fine-tuning (Unsloth): ahora no.** Sigue fuera del alcance (D-05): no hay dataset bueno ni tiempo antes del 3/12, y el diseño exige que el agente cite el prospecto, no que lo memorice. Primero medimos el modelo base; si falla en algo puntual que el prompt no corrige, el QLoRA con Unsloth queda como próximo paso en la presentación.
- **Claude Sonnet (la decisión P-2 de AGENTE_PACIENTE.md)** queda reemplazado. Como mucho, puede usarse de baseline comercial.

**Tu rol:** dejar el modelo andando y accesible para el grupo, elegir el modelo con los casos de prueba, medir velocidad y consumo, y hacer la corrida final de evaluación (tareas A2, A4, A5, E5 y E6 de PENDIENTES_MVP.md).

## 1. Antes de empezar

| Qué | Cómo verificarlo |
|---|---|
| Driver de NVIDIA funcionando | `nvidia-smi` muestra la RTX 3090 y la versión de CUDA |
| Espacio en disco | ~100 GB libres si vas a probar los tres modelos (20b ≈ 13 GB, 120b ≈ 65 GB, Qwen 27B ≈ 17 GB) |
| Git, Python 3.11 o más, CMake y compilador | `git --version`, `python3 --version`, `cmake --version`, `gcc --version` |
| CUDA toolkit (para compilar) | `nvcc --version`. Si no está: `sudo apt install nvidia-cuda-toolkit` o el instalador de NVIDIA |
| tmux (para dejar el servidor corriendo) | `sudo apt install tmux` |

## 2. Instalar llama.cpp con CUDA

**Opción A, compilar** (la más directa):

```bash
git clone https://github.com/ggml-org/llama.cpp ~/llama.cpp
cd ~/llama.cpp
cmake -B build -DGGML_CUDA=ON
cmake --build build --config Release -j 16
./build/bin/llama-server --version
```

**Opción B, Docker** (si ya tenés Docker y el NVIDIA Container Toolkit): imagen `ghcr.io/ggml-org/llama.cpp:server-cuda`, con `--gpus all` y los mismos parámetros de §4.

> **Windows:** en https://github.com/ggml-org/llama.cpp/releases hay binarios con CUDA listos (bajar el `.zip` de CUDA y su `cudart`). Los comandos son los mismos con `llama-server.exe`.

## 3. Generar una clave para el servidor

La clave evita que cualquiera que llegue al puerto use tu máquina. Guardala y pasásela al grupo por privado (no la subas al repo).

```bash
openssl rand -hex 24      # copiar el resultado
export LLAMA_API_KEY=pega_aca_la_clave
```

## 4. Levantar el primer modelo: gpt-oss-20b

Es el candidato más simple: entra entero en la GPU y también está en Groq.

```bash
tmux new -s llm
~/llama.cpp/build/bin/llama-server \
  -hf ggml-org/gpt-oss-20b-GGUF \
  --jinja -ngl 99 -c 16384 \
  --host 0.0.0.0 --port 8080 \
  --api-key "$LLAMA_API_KEY"
# para salir de tmux sin cortar el servidor: Ctrl+B y después D
# para volver: tmux attach -t llm
```

- La primera vez descarga el modelo de Hugging Face (queda en `~/.cache/llama.cpp`). Si el nombre del repo no existe, buscar en huggingface.co "gpt-oss-20b GGUF" y usar el de `ggml-org` o el de `unsloth`.
- `--jinja` es **obligatorio**: sin eso el servidor no entiende las herramientas (`tools`) y el agente no funciona.
- `-ngl 99` pone todo el modelo en la GPU. `-c 16384` es el largo de contexto, y alcanza para nuestro agente.
- Esperar hasta ver `server is listening on http://0.0.0.0:8080`.

**Verificar desde la misma PC**, en otra terminal:

```bash
curl http://localhost:8080/health
curl -H "Authorization: Bearer $LLAMA_API_KEY" http://localhost:8080/v1/models
nvidia-smi        # tiene que aparecer el proceso llama-server usando ~14 GB
```

## 5. Probar con el código del repo

El cliente está en la rama `feat/cliente-llm` (hasta que se mergee el PR, usá esa rama; después, `main`).

```bash
cd ~/Desktop/Vademecum            # o donde tengas el repo
git fetch --all
git checkout main && git pull      # cuando el PR esté mergeado
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Editar `.env`:

```bash
LLM_MODO=local
LLM_BASE_URL=http://localhost:8080/v1
LLM_MODELO=gpt-oss-20b
LLM_API_KEY=la_clave_del_paso_3
LLM_WATTS=450          # ajustar con lo que mida en §8
LLM_USD_KWH=0          # tarifa eléctrica en USD por kWh, si la queremos reportar
LLM_RESPALDO=          # en tu PC no hace falta respaldo
```

Probar:

```bash
python -m pytest -q                                   # todo en verde
python -m src.llm "¿Para qué sirve el paracetamol? Respondé en una frase."
python -m src.llm --tool "¿Qué dice el prospecto del Sintrom sobre el alcohol?"
```

**Qué tiene que salir:** con `--tool`, una línea `→ tool_call: consultar_prospecto({'medicacion_id': 'med:1', 'seccion': 'interacciones'})`. La última línea muestra proveedor, tokens, milisegundos y USD.

## 6. Dar acceso al grupo (Tailscale)

**No abras el puerto 8080 del router a internet.** Usamos Tailscale: arma una red privada entre nuestras máquinas, gratis.

1. En tu PC: `curl -fsSL https://tailscale.com/install.sh | sh` y después `sudo tailscale up`. Iniciá sesión con tu cuenta.
2. Tu IP privada: `tailscale ip -4` (algo como `100.x.y.z`).
3. Invitá al grupo desde https://login.tailscale.com/admin (opción para compartir la máquina o invitar usuarios). Cada uno instala Tailscale y acepta.
4. Si tenés firewall: `sudo ufw allow in on tailscale0 to any port 8080`.
5. Pasale al grupo, por privado, la IP y la clave. En su `.env` ponen:

```bash
LLM_MODO=local
LLM_BASE_URL=http://100.x.y.z:8080/v1
LLM_API_KEY=la_clave
LLM_RESPALDO=groq
LLM_RESPALDO_MODELO=openai/gpt-oss-20b
LLM_RESPALDO_API_KEY=su_key_de_groq
```

6. Que alguien pruebe desde su compu: `python -m src.llm --tool "¿Qué dice el prospecto del Sintrom sobre el alcohol?"` tiene que responder **sin** `(respaldo)`.

**Hito del martes 1/12 a la noche:** el modelo responde desde otra PC.

## 7. Los otros candidatos

Uno por vez, en el mismo puerto: cortar el servidor (Ctrl+C) y levantar el siguiente. Cambiar `LLM_MODELO` en el `.env` para que quede registrado qué modelo respondió.

**gpt-oss-120b** (~65 GB): atención en la GPU y parte de los "expertos" en la RAM. Usa la RAM de 128 GB.

```bash
~/llama.cpp/build/bin/llama-server \
  -hf ggml-org/gpt-oss-120b-GGUF \
  --jinja -ngl 99 --n-cpu-moe 24 -c 16384 \
  --host 0.0.0.0 --port 8080 --api-key "$LLAMA_API_KEY"
```

- Si da error de memoria de CUDA (out of memory), subir `--n-cpu-moe` (28, 32…). Si sobra mucha VRAM en `nvidia-smi`, bajarlo: va más rápido.
- En Groq se llama `openai/gpt-oss-120b`.

**Qwen de ~27B** (denso, ~17 GB, entra en la GPU): buscar en Hugging Face la versión GGUF del Qwen de ~27B más reciente (de `unsloth` o de `Qwen`) y usar la cuantización `Q4_K_M`:

```bash
~/llama.cpp/build/bin/llama-server -hf <usuario>/<repo>-GGUF:Q4_K_M \
  --jinja -ngl 99 -c 16384 --host 0.0.0.0 --port 8080 --api-key "$LLAMA_API_KEY"
```

- Fijarse en https://console.groq.com/docs/models si ese Qwen está en Groq. Si no está, el respaldo no sería el mismo modelo.

## 8. Medir (para la tabla de costos y latencia)

Para cada candidato, con 3 o 4 consultas de prueba:

| Qué | Dónde se ve |
|---|---|
| Velocidad de generación (tokens/s) | Log de `llama-server`: línea `eval time … tokens per second` |
| Velocidad de lectura del prompt (tokens/s) | Log: línea `prompt eval time … tokens per second` |
| Latencia total por consulta | Última línea de `python -m src.llm` (ms) y la tabla `llm_run` |
| Consumo de la GPU | `nvidia-smi --query-gpu=power.draw,memory.used --format=csv -l 1` mientras responde |
| VRAM y RAM usadas | `nvidia-smi` y `free -h` |

Poner en `LLM_WATTS` el consumo de la GPU mientras responde, más ~100 W del resto de la PC.

**Atajo (A5):** `make velocidad` mide todo esto solo, con el modelo de `LLM_MODO`. Manda tres pedidos fijos (una pregunta corta, el prompt del extractor y el prompt largo del agente) con streaming. Mide el tiempo hasta el primer token, el total y los tokens/s, y lee los `timings` de `llama-server` y la potencia y VRAM con `nvidia-smi`. Al final sugiere el valor de `LLM_WATTS`. Correlo una vez por candidato. Con `make velocidad MODO=groq` medís el mismo modelo en Groq, para comparar local contra API (H4); eso necesita `GROQ_API_KEY` en el `.env`.

**Elegir el modelo (A4)** cuando estén el loop del agente (B1) y el script de casos (B5): correr los casos de desarrollo con cada candidato. Quien lleve los criterios de los casos (P2 en PENDIENTES_MVP.md) los revisa: que no mencione dosis, que llame a la herramienta correcta, que se quede en el prospecto y que escriba en rioplatense con vos. Si empatan, el más rápido.

## 8b. Correr las evaluaciones en dev (A4, B5, E2, E2b, E4)

Los scripts están en la rama `feat/seguimiento-llm`, que ya incluye el cliente (#7) y el loop del agente (#8 a #11). Hasta que se mergee, usá esa rama:

```bash
git fetch https://github.com/GermanSamartino/Vademecum.git feat/seguimiento-llm:feat/seguimiento-llm
git checkout feat/seguimiento-llm
pip install -r requirements.txt
make test                 # todo en verde (343 tests); no llama al modelo
make cohorte              # genera la cohorte fija: 60 pacientes, semilla 7 (unos segundos)
```

Con `llama-server` levantado y el `.env` del §5 (`LLM_MODO=local`).

**1. Elegir el modelo (A4).** Correr los casos del agente con cada candidato. Antes de cada corrida, cambiá `LLM_MODELO` en el `.env`:

```bash
make eval-casos           # 11 casos: el agente y el mismo modelo sin herramientas
```

Deja dos archivos en `data/eval/`:
- `casos_agente_<fecha>.json`, con los chequeos automáticos por caso.
- `casos_agente_<fecha>.md`, con cada respuesta al lado de su "debe / no debe", para que P2 lo revise a mano.

Gana el modelo que pase más chequeos y mejor revisión. Si empatan, el más rápido (§8).

**2. Con el modelo elegido, el resto de las evaluaciones de dev:**

```bash
make eval-eventos             # H3: extractor sobre los 74 mensajes de dev (LLM vs reglas)
make eval-eventos-dificiles   # H3: los 24 mensajes escritos a mano
make eval-resumen             # H2: 10 pacientes, resumen con digest vs historial crudo
```

Cada una imprime las métricas y guarda un JSON en `data/eval/`. Cada llamada al modelo queda registrada en `data/eval/trazas.db`.

**3. Costos y reporte:**

```bash
make costos      # E5/H4: latencia, tokens y USD por tarea y por proveedor, desde las trazas
make reporte     # junta todo en data/eval/RESULTADOS.md (tablas listas para las slides)
```

Para la comparación local contra Groq (H4), repetí una evaluación chica con `LLM_MODO=groq` (por ejemplo `make eval-eventos-dificiles PAUSA=2`) y volvé a correr `make costos`: la tabla separa los dos proveedores.

**Pasale todo `data/eval/` a P3** (por Drive o por el grupo, no se sube al repo): con eso se arman las slides de resultados.

**No correr nada con `--split test` ni con `agente_test.jsonl`.** Eso se hace una sola vez, en E6, con el código congelado (§8c).

Si algo falla:
- `LLM_MODO=simulado: configurá local o groq`: falta el `.env` del §5.
- `No existe data/synthetic/...`: falta `make cohorte`.
- Muchas fallas de JSON en `eval-eventos`: anotá qué modelo era y avisale a P3, que hay que ajustar el prompt.

## 8c. Corrida final sobre test (E6), una sola vez

Requisitos: el código congelado (después de las 18 h del 2/12), el modelo elegido en el `.env` y, si P2 llegó, `data/casos/agente_test.jsonl`.

```bash
make eval-final CONFIRMO=si
```

Corre todo sobre test y guarda los resultados en `data/eval/final/`, separados de dev: E7, los dos sets de H3, H2 con los 23 pacientes de test, H1 si están los casos de test, la velocidad y los costos. Al final arma `data/eval/final/RESULTADOS.md`. Sin `CONFIRMO=si` no hace nada, para que no se corra por error.

Si algo se corta a la mitad, se puede correr a mano solo lo que falta (ver la regla `eval-final` del `Makefile`). **No la repitas para "mejorar" un número**: si sale mal, se informa así y va al análisis de fallas (E8). Pasale `data/eval/final/` a P3.

## 9. El día de la presentación (jueves 3/12)

- [ ] La noche anterior: dejar la PC prendida, **sin suspensión** (en Ubuntu: Configuración → Energía → Suspensión automática: desactivada).
- [ ] 1 hora antes: `llama-server` corriendo en tmux con el modelo elegido, y Tailscale conectado (`tailscale status`).
- [ ] 30 minutos antes: desde la compu de la presentación, `python -m src.llm --tool "…"` responde **sin** `(respaldo)`.
- [ ] La compu de la presentación tiene `LLM_RESPALDO=groq` con una key válida, por si se corta algo.
- [ ] Tener a mano una captura de la corrida de evaluación y de las mediciones, por si falla la red.

## 10. Si algo falla

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| El modelo nunca devuelve `tool_call` | Falta `--jinja` | Relanzar con `--jinja` |
| `CUDA error: out of memory` al cargar | No entra en 24 GB | Bajar `-c` (8192) o, en el 120b, subir `--n-cpu-moe` |
| Muy lento (pocos tokens/s) | No está usando la GPU | `nvidia-smi` tiene que mostrar el proceso; revisar `-ngl 99` y que se compiló con `-DGGML_CUDA=ON` |
| `401 Unauthorized` | Clave distinta | Que `LLM_API_KEY` sea igual a `--api-key` |
| `No se pudo conectar…` desde otra PC | Escucha solo en localhost, firewall o Tailscale | `--host 0.0.0.0`, regla de `ufw`, `tailscale status` en las dos máquinas |
| Respuesta vacía con `fin=length` | gpt-oss "pensó" y se le acabaron los tokens | Subir `LLM_MAX_TOKENS` (ej. 2000) |
| Responde `(respaldo)` cuando tu PC está prendida | El cliente no llegó a tu PC | Mismo diagnóstico que "No se pudo conectar"; probar `curl http://100.x.y.z:8080/health` desde la otra PC |
