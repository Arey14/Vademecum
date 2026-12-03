# Checklist y guion de demo en vivo — Jueves 3/12

> **Modelo elegido (`A4`):** `Inkling-2-Mini` (`Inkling-2-Mini-UD-Q4_K_XL.gguf`) corriendo en el binario compilado con CUDA (`b12949`) sobre la RTX 3090 (~80 tok/s, ~20 GB VRAM).
> Basado en [`docs/INSTRUCTIVO_GPU.md`](INSTRUCTIVO_GPU.md) §9, adaptado al servidor local definitivo.

---

## 1. Antes de irte a dormir / 1 hora antes de presentar

- [ ] **Desactivar suspensión automática en Ubuntu** *(detectado hoy: está configurado `sleep-inactive-ac-type='suspend'` a los `3600` s / 1 hora)*:
  - Por interfaz: *Configuración → Energía → Suspensión automática → Desactivada* (con corriente).
  - O por terminal:
    ```bash
    gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type 'nothing'
    ```
- [ ] **Dejar `llama-server` corriendo en `tmux`:**
  - **Solo en esta PC (local):**
    ```bash
    tmux new -s llm
    /home/augusto/Desktop/OpenCode-llamacpp/llama.cpp/build/bin/llama-server \
      -m /home/augusto/.cache/huggingface/hub/models--unsloth--Inkling-2-Mini-GGUF/snapshots/8078d149286eec7193795413b9e0643da6d11fa1/Inkling-2-Mini-UD-Q4_K_XL.gguf \
      --jinja -ngl 99 -c 16384 -ctk q8_0 -ctv q8_0 --flash-attn on -np 1 \
      --host 127.0.0.1 --port 8080
    # Salir del tmux sin cerrarlo: Ctrl+B y luego D
    ```
  - **Si presentan desde otra notebook por Tailscale:** cambiar `--host 127.0.0.1` por `--host 0.0.0.0 --api-key "<CLAVE>"`, verificar `tailscale status` en ambas PCs y poner la IP `http://100.x.y.z:8080/v1` + `LLM_API_KEY=<CLAVE>` en el `.env` de la notebook.
- [ ] **Configurar respaldo Groq en `.env`** en la compu desde la que se presenta (por si se corta la red o falla la PC):
  ```dotenv
  LLM_RESPALDO=groq
  LLM_RESPALDO_MODELO=openai/gpt-oss-20b
  LLM_RESPALDO_API_KEY=<tu_key_groq>
  ```

---

## 2. Verificación 30 minutos antes

- [ ] Probar desde la terminal de la compu de la demo:
  ```bash
  .venv/bin/python -m src.llm --tool "¿Qué dice el prospecto del Sintrom sobre el alcohol?"
  ```
  Debe imprimir `→ tool_call: consultar_prospecto(...)` **sin** `(respaldo)`.
- [ ] Tener abierta la carpeta con capturas / tablas de [`data/eval/final/RESULTADOS.md`](../data/eval/final/RESULTADOS.md) y `logs/h1_test_20261203_0412.md` por si falla internet.
- [ ] Levantar la app:
  ```bash
  make app
  ```
  (Abre Streamlit en `http://localhost:8501`).

---

## 3. Guion de la demo en vivo (2,5 min, paso a paso)

### Acto 1 · Médico indica el esquema (`🩺 Médico: esquema del paciente`, 45 s)
1. Crear paciente de demo (ej. **Ana Demo**) y abrir consulta inicial (con próxima consulta en 14 días).
2. Indicar **2 medicamentos**:
   - `SINTROM®` (`pv-3989`): `1 comprimido`, horarios fijos `08:00, 20:00`, comida `Indistinto`.
   - `ENALAPRIL RICHET` (`pv-5211`): `1 comprimido`, horario fijo `08:00`, comida `No indicado`.
3. Mostrar cómo al intentar agregar `IBUPIRAC` el **chequeo determinístico contra el esquema** alerta al instante la interacción con `SINTROM®` (no se carga).

### Acto 2 · Vista del paciente (`👤 Paciente: mi tratamiento`, 60 s)
1. Entrar con el **ID** del paciente recién creado.
2. **Pestaña `📅 Mi agenda`:** tildar una toma (`☑️ Tomada`) y mostrar el botón de descarga **`.ics`** (calendario).
3. **Pestaña `💬 Chat asistente`:** hacer **2 preguntas** para mostrar las dos tools en el *expander* técnico:
   - *"puedo tomar alcohol si estoy con el sintrom?"* → llama a `consultar_prospecto` y responde solo con la monografía.
   - *"me duele la rodilla, puedo tomar un ibuprofeno?"* → llama a `verificar_medicamento_externo`, detecta la interacción con `SINTROM®` y deriva al médico sin dar dosis.
4. **Pestaña `📝 Reportar evento`:** escribir:
   - *"ayer me tome un ibupirac por dolor de cabeza"*
   → El extractor JSON + buscador detecta `toma_fuera_de_esquema` (`Ibuprofeno`), dispara el chequeo contra el esquema y **crea la alerta** para el médico.

### Acto 3 · Cierre en el panel del médico (`🩺 Médico: esquema del paciente`, 45 s)
1. Volver a la vista del médico → **Pestaña `📊 Seguimiento`**:
   - Mostrar las métricas de adherencia (`digest_periodo`), la **alerta** disparada por el `ibupirac` y el evento estructurado.
   - Clic en **Generar resumen previo** → el LLM redacta sobre el `digest` citando IDs (`[toma:X]`, `[evento:Y]`) y el verificador valida cifras e IDs antes de mostrarlo.
2. **Pestaña `🗓️ Consultas`:** abrir consulta de control y clic en **Resumen para el paciente** → genera la explicación en lenguaje claro rioplatense (`C4`).
