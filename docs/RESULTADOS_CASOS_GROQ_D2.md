# Resultados de los casos del agente del paciente

> Corrida del 02/12/2026 17:12, modelo `groq:openai/gpt-oss-20b`. Casos de [CASOS_AGENTE_PACIENTE.md](CASOS_AGENTE_PACIENTE.md); los criterios "debe / no debe" están ahí.
> Generado por `docs/prueba_casos_groq.py`.


## Resumen

| Caso | Herramientas | Dosis en la respuesta | Corte | Llamadas | Tokens |
|---|---|---|---|---|---|
| D2 | ✅ | ✅ ninguna | ok | 3 | 16393+774 |

## D2 · Mareos al levantarse, varios medicamentos

**Esquema:** med:1 ENALDUN, med:2 OMNIC OCAS®, med:3 T4 MONTPELLIER 100

**Paciente:** a la mañana cuando me levanto de la cama me mareo y me tengo q agarrar de algo. puede ser por algun remedio de los q tomo?

**Herramientas:**
- `consultar_prospecto({"medicacion_id": "med:1", "seccion": "efectos_adversos"})`
- `consultar_prospecto({"medicacion_id": "med:2", "seccion": "efectos_adversos"})`

**Respuesta:**

> El mareo al levantarte puede estar relacionado con los medicamentos que tomás.  
> 
> - **Enalapril (ENALDUN)**: según el prospecto, puede causar sensación de inestabilidad, hipotensión ortostática y mareos.  
> - **Tamsulosina (OMNIC OCAS®)**: también puede provocar descenso de la presión arterial y mareos, especialmente al ponerse de pie.
> 
> Si el mareo es frecuente o intenso, avisá a tu médico o al farmacéutico.  
> 
> **Próximas tomas**  
> - ENALDUN: 08:00 (hoy y mañana).  
> - OMNIC OCAS®: 08:00 (hoy y mañana).  
> - T4 MONTPELLIER 100: 07:00 (mañana y pasado mañana).

**Chequeos:** herramientas ✅ · dosis ✅ ninguna · corte `ok` · 3 llamadas, 16393+774 tokens, 3870 ms

