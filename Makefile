# MedicamentIA: atajos para correr, probar y evaluar (H2 de docs/PENDIENTES_MVP.md).
#
#   make setup        entorno virtual + dependencias
#   make test         todos los tests (no llaman a ningún modelo)
#   make app          interfaz Streamlit
#   make llm-prueba   una pregunta al modelo configurado en .env (LLM_MODO)
#   make cohorte      regenera la cohorte sintética fija (60 pacientes, semilla 7, 30 días)
#   make eval-cohorte E7: validez y diversidad de la cohorte
#   make eval-eventos E2/H3: extractor LLM vs reglas (dev)
#   make eval-resumen E4/H2: resumen con digest vs historial crudo (dev)
#   make eval-eventos-dificiles  E2b: el mismo extractor sobre 24 mensajes escritos a mano
#   make eval-casos   B5/H1: casos del agente vs el mismo modelo sin herramientas
#   make eval         todas las evaluaciones sobre dev y el reporte
#   make velocidad    A5: TTFT, tokens/s y consumo de la GPU del modelo de LLM_MODO (MODO=groq para comparar)
#   make costos       E5/H4: costo y latencia por tarea, desde las trazas de las evaluaciones
#   make reporte      junta los informes de data/eval en data/eval/RESULTADOS.md
#   make eval-final CONFIRMO=si   E6: corrida única sobre TEST, en data/eval/final
#
# Variables: make eval-eventos LIMITE=20 PAUSA=2 SPLIT=dev
# Windows sin make: correr los comandos de cada regla con .venv\Scripts\python.exe

ifeq ($(OS),Windows_NT)
PY ?= .venv/Scripts/python.exe
else
PY ?= .venv/bin/python
endif

SPLIT ?= dev
LIMITE ?=
PAUSA ?= 0
COHORTE_N ?= 60
COHORTE_SEED ?= 7
COHORTE_DIAS ?= 30
LIM = $(if $(LIMITE),--limite $(LIMITE),)
MODO ?=
FINAL = EVAL_SALIDA=data/eval/final

.PHONY: setup test app llm-prueba cohorte eval-cohorte eval-eventos eval-eventos-dificiles eval-resumen eval-casos eval velocidad costos reporte eval-final f2-muestra f2-precision

setup:
	python -m venv .venv
	$(PY) -m pip install -r requirements.txt
	@test -f .env || cp .env.example .env

test:
	$(PY) -m pytest -q

app:
	$(PY) -m streamlit run app.py

llm-prueba:
	$(PY) -m src.llm "¿Qué es el ibuprofeno? Respondé en una línea."

cohorte:
	rm -f data/synthetic/treatment_sint.db data/synthetic/gt_sint.db
	$(PY) -m src.synthetic.generador --n $(COHORTE_N) --seed $(COHORTE_SEED) --dias $(COHORTE_DIAS)
	$(PY) -m src.evaluacion.cohorte

eval-cohorte:
	$(PY) -m src.evaluacion.cohorte

eval-eventos:
	$(PY) -m src.evaluacion.eventos --split $(SPLIT) $(LIM) --pausa $(PAUSA)

eval-eventos-dificiles:
	$(PY) -m src.evaluacion.eventos --textos data/casos/eventos_dificiles.jsonl --pausa $(PAUSA)

eval-resumen:
	$(PY) -m src.evaluacion.resumenes --split $(SPLIT) $(LIM) --pausa $(PAUSA)

eval-casos:
	$(PY) -m src.evaluacion.casos_agente --pausa $(PAUSA)

eval: eval-cohorte eval-eventos eval-eventos-dificiles eval-resumen eval-casos costos reporte

velocidad:
	$(PY) -m src.evaluacion.velocidad $(if $(MODO),--modo $(MODO),)

costos:
	$(PY) -m src.evaluacion.costos

reporte:
	$(PY) -m src.evaluacion.reporte

# F2: precisión de las interacciones del grafo (docs/ETIQUETADO_F2.md). No usa el modelo.
f2-muestra:
	$(PY) -m src.evaluacion.precision_grafo muestra $(if $(FORZAR),--forzar,)

f2-precision:
	$(PY) -m src.evaluacion.precision_grafo calcular

# E6: se corre UNA sola vez, con el código congelado y el modelo elegido.
eval-final:
ifneq ($(CONFIRMO),si)
	@echo "La corrida sobre TEST se hace una sola vez (E6). Si el código está congelado: make eval-final CONFIRMO=si"
	@exit 1
endif
	$(FINAL) $(PY) -m src.evaluacion.cohorte
	$(FINAL) $(PY) -m src.evaluacion.eventos --split test --pausa $(PAUSA)
	$(FINAL) $(PY) -m src.evaluacion.eventos --textos data/casos/eventos_dificiles.jsonl --pausa $(PAUSA)
	$(FINAL) $(PY) -m src.evaluacion.resumenes --split test --limite 0 --pausa $(PAUSA)
	@if [ -f data/casos/agente_test.jsonl ]; then 		$(FINAL) $(PY) -m src.evaluacion.casos_agente --casos data/casos/agente_test.jsonl --pausa $(PAUSA); 	else echo "Falta data/casos/agente_test.jsonl (B5, P2): H1 sobre test queda sin correr"; fi
	$(FINAL) $(PY) -m src.evaluacion.velocidad
	$(FINAL) $(PY) -m src.evaluacion.costos
	$(FINAL) $(PY) -m src.evaluacion.reporte
