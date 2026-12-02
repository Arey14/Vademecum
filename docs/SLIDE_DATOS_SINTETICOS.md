# Slide: evaluación del generador de pacientes sintéticos (E7)

Texto para la slide. Lo pide la consigna ("datos sintéticos: cómo se generan y cómo se evalúan"). Las cifras salen de `make eval-cohorte` (cohorte fija: 60 pacientes, semilla 7, 30 días, al 20/11/2026).

## Título

**Pacientes sintéticos con verdad conocida**

## Cómo se generan (columna izquierda)

- Cada paciente tiene 1 a 3 patologías, y su esquema sale de productos reales del vademécum para esas patologías (de 1 a 8 medicamentos).
- Tres arquetipos de conducta: cumplidor, regular y olvidadizo. Cada toma se decide con una probabilidad: en hora, tarde u omitida, y registrada o no.
- Mensajes del paciente redactados con plantillas: automedicación y síntomas, con typos (19 de 117 mensajes).
- La **verdad** va a una base separada (`gt_*`), que el sistema nunca lee.
- Misma semilla ⇒ misma cohorte. La partición dev/test es fija: 37 / 23 pacientes.

## Cómo se evalúan (columna derecha)

| Qué | Resultado |
|---|---|
| **Validez**: productos que existen, dosis en rango, problemas sembrados presentes en el esquema | 0 errores |
| **Diversidad**: patologías, cantidad de medicamentos, arquetipos | 14 patologías · 1 a 8 medicamentos · 14 / 27 / 19 por arquetipo |
| **Problemas sembrados** | 70 % con alguna interacción documentada · 17 % con duplicidad de principio activo |
| **Adherencia verdadera por arquetipo** | 77 % · 63 % · 39 % (cumplidor · regular · olvidadizo) |
| **Brecha entre verdad y registro** | verdadera 58,7 % vs registrada 53,8 %: el paciente no tilda todo lo que toma |

## Pie

Lo que el generador no puede asegurar, la plausibilidad clínica de los esquemas, lo revisa una persona (M2 del PLAN). **Limitación:** los mensajes de plantillas son fáciles, y un baseline de reglas los clasifica al 100 %. Por eso H3 también se mide con 24 mensajes escritos a mano (E2b).

---

## Notas para quien presenta (≈40 s)

- La brecha de 5 puntos entre la adherencia verdadera y la registrada es el argumento para no confiar ciegamente en el registro: el resumen al médico dice "registrada" y no "real".
- El 70 % de pacientes con interacción es alto a propósito: hace falta tener casos para evaluar el detector. No representa a la población.
- Nadie miró el split test hasta la corrida final (E6).
