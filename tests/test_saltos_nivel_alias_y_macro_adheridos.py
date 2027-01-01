import cobertura_niveles as cob
import actualizar_promos_turso as apt


def _row(com, seg, i):
    return {"id": i, "entidad": "Banco Macro", "comercio": com, "segmento": seg,
            "dias_semana": "Todos los días", "activa": 1, "en_revision": 0}


def test_alias_comercio_no_genera_salto():
    rows = [
        _row("Cucina D'Onore", "Selecta · Nivel 1", 1), _row("Cucina D' Onore", "Selecta · Nivel 2", 2),
        _row("Cucina D' Onore", "Selecta · Nivel 3", 3), _row("Cucina D'Onore", "Selecta · Nivel 4", 4),
        _row("Lehonor", "Selecta · Nivel 1", 5), _row("Lehonor Altura Wines Depo", "Selecta · Nivel 2", 6),
        _row("Lehonor", "Selecta · Nivel 3", 7), _row("Lehonor Altura Wines Depo", "Selecta · Nivel 4", 8),
    ]
    assert cob.detectar_saltos_nivel(rows) == []


def test_salto_real_se_mantiene_y_aceptado_vence():
    rows = [_row("Camelia Sensi", f"Selecta · Nivel {n}", n) for n in (1, 2, 4)]
    saltos = cob.detectar_saltos_nivel(rows)
    assert len(saltos) == 1
    acept = [{"entidad": "Banco Macro", "comercio": "Camelia Sensi", "niveles_faltantes": [3], "hasta": "2027-04-01"}]
    reales, ok = cob._separar_saltos_aceptados(saltos, acept, hoy="2027-01-01")
    assert reales == [] and len(ok) == 1
    reales, ok = cob._separar_saltos_aceptados(saltos, acept, hoy="2027-04-02")
    assert len(reales) == 1 and ok == []


def test_card_macroselecta_bancos_adheridos_no_se_omite():
    assert not apt._es_card_bancos_adheridos_playdigital(["Bancos adheridos"], slug="30off-vivanco-3-macroselecta-nov26")
    assert apt._es_card_bancos_adheridos_playdigital(["Bancos adheridos"], slug="changomas-noviembre26")
