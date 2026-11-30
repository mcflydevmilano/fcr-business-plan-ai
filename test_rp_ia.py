"""Rapportini: lettura del rapportino da foto o audio con l'IA (campi precompilati, presenze proposte)."""
import json

import og
import rp
import storage
from test_hub_bp import _btn, _nuovo


def test_normalizza_ai_rapportino_pulisce_e_scarta_dati_invalidi():
    d = {"cantiere": "Villa Lago", "data": "2026-11-20", "meteo": "Sereno", "lavorazioni": "Getto solaio",
         "mezzi": "Gru, Autopompa", "note": "Ritardo forniture",
         "presenze": [{"persona": "Mario Rossi", "ore": 8}, {"persona": "", "ore": 4}, {"persona": "X", "ore": 0}]}
    r = rp.normalizza_ai_rapportino(d)
    assert r["cantiere"] == "Villa Lago" and r["data"] == "2026-11-20" and r["meteo"] == "Sereno"
    assert r["lavorazioni"] == "Getto solaio" and r["mezzi"] == "Gru, Autopompa" and r["note"] == "Ritardo forniture"
    assert r["presenze"] == [{"persona": "Mario Rossi", "ore": 8.0}]                 # senza nome o senza ore: scartate


def test_normalizza_ai_rapportino_con_dati_assenti_o_malformati():
    vuoto = {"cantiere": "", "data": "", "meteo": "", "lavorazioni": "", "mezzi": "", "note": "", "presenze": []}
    assert rp.normalizza_ai_rapportino("boh") == vuoto
    assert rp.normalizza_ai_rapportino(None) == vuoto
    assert rp.normalizza_ai_rapportino({"meteo": "Uragano", "data": "non una data"})["meteo"] == ""   # non tra i meteo validi
    assert rp.normalizza_ai_rapportino({"data": "non una data"})["data"] == ""


def test_foto_precompila_il_rapportino_e_propone_le_presenze(monkeypatch):
    import ai
    risposta = json.dumps({"cantiere": "Villa Test", "data": "2026-11-20", "meteo": "Pioggia", "lavorazioni": "Getto soletta",
                           "mezzi": "Autopompa", "note": "Lavori interrotti per pioggia", "presenze": [{"persona": "Mario Rossi", "ore": 8}]})
    monkeypatch.setattr(ai, "genera", lambda *a, **k: (risposta, "modello-finto"))
    at = _nuovo(monkeypatch, chiave=True, modulo="rp")
    og.aggiungi_operaio_nuovo("Mario Rossi", "Muratore", 20.0, autore="tester")       # gia' censito in Organico
    up = at.file_uploader(key="nr_ia_file")
    up.set_value([("rapportino.jpg", b"finta-foto", "image/jpeg")])
    at.run()
    _btn(at, "🤖 Leggi con l'IA e precompila il rapportino").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.selectbox(key="nr_cantiere").value == "➕ Nuovo cantiere (scrivilo qui sotto)"
    assert at.text_input(key="nr_nuovo").value == "Villa Test"
    assert at.selectbox(key="nr_meteo").value == "Pioggia"
    assert at.text_area(key="nr_lav").value == "Getto soletta"
    assert at.text_input(key="nr_mezzi").value == "Autopompa"
    assert at.text_area(key="nr_note").value == "Lavori interrotti per pioggia"
    assert at.date_input(key="nr_data").value.isoformat() == "2026-11-20"
    assert any("Mario Rossi" in c.label for c in at.checkbox)
    _btn(at, "Conferma le presenze selezionate").click().run()
    assert not at.exception, [e.value for e in at.exception]
    reg = storage.carica_pratica("Rapportini", modulo="rp")
    assert reg["pres"][0]["Persona"] == "Mario Rossi" and reg["pres"][0]["Cantiere"] == "Villa Test" and reg["pres"][0]["Ore"] == 8.0


def test_persona_non_censita_viene_segnalata_senza_essere_aggiunta(monkeypatch):
    import ai
    risposta = json.dumps({"cantiere": "", "data": "", "meteo": "", "lavorazioni": "", "mezzi": "", "note": "",
                           "presenze": [{"persona": "Sconosciuto Ignoto", "ore": 6}]})
    monkeypatch.setattr(ai, "genera", lambda *a, **k: (risposta, "modello-finto"))
    at = _nuovo(monkeypatch, chiave=True, modulo="rp")
    up = at.file_uploader(key="nr_ia_file")
    up.set_value([("audio.mp3", b"finto-audio", "audio/mpeg")])
    at.run()
    _btn(at, "🤖 Leggi con l'IA e precompila il rapportino").click().run()
    assert not at.exception, [e.value for e in at.exception]
    at.text_input(key="nr_nuovo").set_value("Cantiere Prova").run()
    _btn(at, "Conferma le presenze selezionate").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Sconosciuto Ignoto" in i.value for i in at.info)
    reg = storage.carica_pratica("Rapportini", modulo="rp") or {}
    assert not (reg.get("pres") or [])


def test_senza_chiave_mostra_solo_l_avviso_e_nessun_bottone(monkeypatch):
    at = _nuovo(monkeypatch, modulo="rp")                                            # niente GEMINI_API_KEY ne' privacy_ok
    up = at.file_uploader(key="nr_ia_file")
    up.set_value([("rapportino.jpg", b"finta-foto", "image/jpeg")])
    at.run()
    assert not at.exception
    assert any("si attiva dalla barra laterale" in c.value for c in at.caption)
    assert not [b for b in at.button if b.label and "Leggi con l'IA" in b.label]


def test_risposta_senza_dati_utili_avvisa(monkeypatch):
    import ai
    risposta = json.dumps({"cantiere": "", "data": "", "meteo": "", "lavorazioni": "", "mezzi": "", "note": "", "presenze": []})
    monkeypatch.setattr(ai, "genera", lambda *a, **k: (risposta, "modello-finto"))
    at = _nuovo(monkeypatch, chiave=True, modulo="rp")
    up = at.file_uploader(key="nr_ia_file")
    up.set_value([("rapportino.jpg", b"finta-foto", "image/jpeg")])
    at.run()
    _btn(at, "🤖 Leggi con l'IA e precompila il rapportino").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("non ha trovato dati leggibili" in w.value for w in at.warning)
