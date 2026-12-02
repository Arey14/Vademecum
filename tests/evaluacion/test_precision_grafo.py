import sqlite3

from src.evaluacion import precision_grafo as pg
from src.evaluacion.reporte import seccion_grafo


def _grafo(ruta):
    con = sqlite3.connect(ruta)
    con.execute("CREATE TABLE sustancias (nombre TEXT, interacciones TEXT, contraindicaciones TEXT, "
                "accion_therapeutica TEXT)")
    con.execute("CREATE TABLE sustancia_interaccion (sustancia_origen TEXT, sustancia_destino TEXT, detalle TEXT)")
    con.executemany("INSERT INTO sustancias VALUES (?,?,?,?)", [
        ("Digoxina", "La indicación conjunta con quinidina aumenta la digoxina. Otra cosa.", "", "Cardiotónico."),
        ("Quinidina", "Digoxina: aumento de la concentración.", "", "Antiarrítmico."),
        ("Metilprednisolona", "El uso con analgésicos no esteroides (AINE) puede aumentar el riesgo de úlcera.", "",
         "Antiinflamatorio; inmunosupresor."),
        ("Piroxicam", "", "", "Antiinflamatorio, antirreumático."),
    ])
    aristas = [("Digoxina", "Quinidina", "La indicación conjunta con quinidina...")]
    aristas += [("Metilprednisolona", f"Destino{i}", "[Interacción de Clase: AINEs (Antiinflamatorios No Esteroideos)] x")
                for i in range(6)]
    aristas += [("Metilprednisolona", "Piroxicam", "[Interacción de Clase: AINEs (Antiinflamatorios No Esteroideos)] x"),
                ("Piroxicam", "Digoxina", "[Contraindicación Clínica / Precaución] Hipersensibilidad.")]
    con.executemany("INSERT INTO sustancia_interaccion VALUES (?,?,?)", aristas)
    con.commit()
    con.close()


def test_tipo_y_clase():
    assert pg.tipo_de("[Interacción de Clase: AINEs] x") == "clase"
    assert pg.tipo_de("[Contraindicación Clínica / Precaución] x") == "contraindicacion"
    assert pg.tipo_de("Con quinidina...") == "directa"
    assert pg.clase_declarada("[Interacción de Clase: AINEs (Antiinflamatorios No Esteroideos)] x") \
        == "AINEs (Antiinflamatorios No Esteroideos)"
    assert "aine" in pg.claves_de_clase("AINEs (Antiinflamatorios No Esteroideos)")


def test_muestra_estratificada_reproducible_y_con_evidencia(tmp_path):
    db = tmp_path / "g.db"
    _grafo(db)
    cuotas = {"clase": 3, "directa": 5, "contraindicacion": 1}
    filas, tamanos = pg.armar_muestra(db, cuotas=cuotas, semilla=1)
    assert tamanos == {"directa": 1, "clase": 7, "contraindicacion": 1}
    assert [f["tipo"] for f in filas].count("clase") == 3 and len(filas) == 5  # la cuota no supera el estrato
    assert filas == pg.armar_muestra(db, cuotas=cuotas, semilla=1)[0]
    dig = next(f for f in filas if f["origen"] == "Digoxina")
    assert "quinidina" in dig["evidencia_en_origen"] and "Digoxina" in dig["evidencia_en_destino"]
    clase = [f for f in filas if f["tipo"] == "clase"]
    assert all("sobre la clase" in f["evidencia_en_origen"] and "AINE" in f["evidencia_en_origen"] for f in clase)

    ruta = tmp_path / "p.csv"
    pg.escribir_planilla(filas, ruta)
    leidas = pg.leer_planilla(ruta)
    assert [r["origen"] for r in leidas] == [f["origen"] for f in filas] and leidas[0]["etiqueta"] == ""


def test_precision_wilson_y_ponderada():
    assert pg.wilson(0, 0) is None
    lo, hi = pg.wilson(8, 10)
    assert lo < 0.8 < hi and 0.4 < lo < 0.5
    filas = ([{"n": i, "tipo": "clase", "etiqueta": e} for i, e in enumerate(["si"] * 2 + ["no"] * 2 + ["duda"])]
             + [{"n": 10 + i, "tipo": "directa", "etiqueta": e} for i, e in enumerate(["Sí", "si", "si", "si"])]
             + [{"n": 20, "tipo": "directa", "etiqueta": ""}])
    inf = pg.calcular(filas, {"clase": 300, "directa": 100})
    assert inf["por_tipo"]["clase"]["precision"] == 0.5 and inf["por_tipo"]["clase"]["duda"] == 1
    assert inf["por_tipo"]["directa"]["precision"] == 1.0  # "Sí" con tilde cuenta como si
    assert inf["precision_ponderada"] == round((0.5 * 300 + 1.0 * 100) / 400, 3)
    assert inf["aristas_correctas_estimadas"] == 250 and inf["sin_etiqueta"] == [20]
    md = seccion_grafo(inf)
    assert "| clase | 5 | 2 | 2 | 1 | 50 % |" in md and "62 %" in md and "1 filas sin etiquetar" in md
    assert "Sin etiquetar" in seccion_grafo(None)
