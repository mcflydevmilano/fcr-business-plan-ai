"""rp_ui.py - Interfaccia dei Rapportini di cantiere: pensata per il telefono (moduli corti, pulsanti grandi), con salvataggio automatico condiviso."""
import datetime as dt

import pandas as pd
import streamlit as st
import guida

import charts
import firma
import og
import ops_report
import rp
import storage
import theme
from sc import data_da
from ui_util import colonna_cantiere, cantieri_vivi_rubrica, esempi_attivi, senza_esempi, banner_esempio, blocco_tabella, pannello_archivio, scarica_dossier, sola_lettura, sostituisci_tabella

ss = st.session_state
NOME = "Rapportini"                     # salvataggio condiviso: tutti i capicantiere scrivono qui
PARAM = ("giorni_senza_rapporto", "preavviso_gg", "finestra_gg")
NUOVO = "➕ Nuovo cantiere (scrivilo qui sotto)"
TIPI_IA_RAPP = ["jpg", "jpeg", "png", "webp", "mp3", "wav", "m4a", "ogg"]
MIME_IA_RAPP = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp",
                "mp3": "audio/mpeg", "wav": "audio/wav", "m4a": "audio/mp4", "ogg": "audio/ogg"}


@senza_esempi
def _esempio():
    oggi = rp.oggi_italia()
    g = lambda n: (oggi - dt.timedelta(days=n)).isoformat()
    r = [(g(0), "Villa Lago", "Bianchi", "Sereno", 8, 64, "Getto solaio primo piano", "Autopompa", ""), (g(1), "Villa Lago", "Bianchi", "Nuvoloso", 7, 56, "Armatura solaio", "Gru", ""),
         (g(1), "Scuola Elementare", "Verdi", "Pioggia", 5, 30, "Impianto elettrico piano terra", "", "Lavori interrotti 2 ore per pioggia"), (g(6), "Capannone Nord", "Neri", "Sereno", 6, 48, "Posa pannelli di tamponamento", "Piattaforma", "")]
    s = [(g(2), "Villa Lago", "Sicurezza", "Alta", "Parapetto del ponteggio lato nord mancante", "Bianchi", (oggi + dt.timedelta(days=1)).isoformat(), "Aperta"),
         (g(4), "Scuola Elementare", "Materiale / consegna", "Media", "Consegna cavi in ritardo di una settimana", "Verdi", (oggi + dt.timedelta(days=5)).isoformat(), "In corso")]
    rr, ss_ = [dict(zip(rp.COLONNE_RAPP[1:], x)) for x in r], [dict(zip(rp.COLONNE_SEGN[1:], x)) for x in s]
    return (pd.DataFrame(rp.normalizza_rapp(rr)[0], columns=rp.COLONNE_RAPP), pd.DataFrame(rp.normalizza_segn(ss_)[0], columns=rp.COLONNE_SEGN),
            pd.DataFrame(columns=rp.COLONNE_PRES))


def _records(chiave):
    return [] if chiave not in ss else ss[chiave].to_dict("records")


def _params():
    return {k: ss.get("rp_" + k, rp.RP_DEFAULT[k]) for k in PARAM}


def _dati():
    return {"rapp": rp.normalizza_rapp(_records("rp_rapp"))[0], "segn": rp.normalizza_segn(_records("rp_segn"))[0], "pres": rp.normalizza_pres(_records("rp_pres"))[0], "params": _params()}


def _raccogli():
    ss["_rp_firma"] = _firma()                         # chiamata dal pannello al salvataggio: da qui i dati coincidono con il database
    return _dati()


def _firma():
    import hashlib
    import json
    return hashlib.sha1(json.dumps([_records("rp_rapp"), _records("rp_segn"), _records("rp_pres")], default=str, sort_keys=True).encode("utf-8")).hexdigest()


def _applica(p, nome=""):
    sostituisci_tabella("rp_rapp", pd.DataFrame(p.get("rapp") or [], columns=rp.COLONNE_RAPP))
    sostituisci_tabella("rp_segn", pd.DataFrame(p.get("segn") or [], columns=rp.COLONNE_SEGN))
    sostituisci_tabella("rp_pres", pd.DataFrame(p.get("pres") or [], columns=rp.COLONNE_PRES))
    ss["rp_demo"] = False
    ss["_rp_firma"] = _firma()
    ss["_pending"] = {"rp_" + k: v for k, v in (p.get("params") or {}).items() if k in PARAM}


def _carica_condiviso():
    """All'apertura: se esiste il registro condiviso lo carica; altrimenti parte con un esempio."""
    try:
        p = storage.carica_pratica(NOME, modulo="rp")
        meta = storage.meta_pratica(NOME, modulo="rp") if p else None
    except Exception:
        p, meta = None, None
    if p:
        _applica(p, NOME)
        ss["_base_rp"] = {"nome": NOME, "agg": meta["aggiornato"] if meta else ""}
    else:
        ss["rp_rapp"], ss["rp_segn"], ss["rp_pres"] = _esempio()
        ss["rp_demo"] = esempi_attivi()


def _aggiorna_se_cambiato():
    """Se un collega ha salvato nel registro condiviso e qui non ci sono modifiche in sospeso, rilegge i dati."""
    base = ss.get("_base_rp") or {}
    if base.get("nome") != NOME or ss.get("_rp_toccati") or ss.get("rp_demo") or ss.get("_rp_firma") != _firma():
        return
    try:
        meta = storage.meta_pratica(NOME, modulo="rp")
        if meta and meta["aggiornato"] != base.get("agg"):
            p = storage.carica_pratica(NOME, modulo="rp")
            if p:
                _applica(p, NOME)
                ss["_base_rp"] = {"nome": NOME, "agg": meta["aggiornato"]}
    except Exception:
        pass


def _sincronizza(utente, audit):
    """Salva nel registro condiviso fondendo il lavoro degli altri telefoni: non si perde nulla anche se in due compilano insieme."""
    toc = ss.get("_rp_toccati", set())
    rapp, segn, pres = _records("rp_rapp"), _records("rp_segn"), _records("rp_pres")
    for _ in range(4):
        try:
            meta = storage.meta_pratica(NOME, modulo="rp")
            db = storage.carica_pratica(NOME, modulo="rp") if meta else None
            payload = {"rapp": rp.unisci((db or {}).get("rapp"), rapp, toc), "segn": rp.unisci((db or {}).get("segn"), segn, toc),
                       "pres": rp.unisci((db or {}).get("pres"), pres, toc), "params": (db or {}).get("params") or _params()}
            agg = storage.salva_pratica(NOME, payload, autore=utente, modulo="rp", atteso=meta["aggiornato"] if meta else "")
        except storage.ConflittoSalvataggio:
            continue                                   # qualcuno ha salvato nel frattempo: rileggi e riprova
        except Exception as e:
            return False, f"Salvataggio non riuscito: {e}"
        _applica(payload)
        ss["_base_rp"] = {"nome": NOME, "agg": agg}
        ss["_rp_toccati"] = set()
        audit("rp_sync", NOME)
        return True, ""
    return False, "Troppi salvataggi contemporanei: riprova tra un istante."


def _aggiungi(tabella, colonne, riga, utente, audit):
    if ss.get("rp_demo"):                              # il primo dato vero sostituisce l'esempio
        ss["rp_rapp"], ss["rp_segn"], ss["rp_pres"] = pd.DataFrame(columns=rp.COLONNE_RAPP), pd.DataFrame(columns=rp.COLONNE_SEGN), pd.DataFrame(columns=rp.COLONNE_PRES)
        ss["rp_demo"] = False
    norm = {"rp_rapp": rp.normalizza_rapp, "rp_segn": rp.normalizza_segn, "rp_pres": rp.normalizza_pres}[tabella]
    ok, _ = norm([riga])
    if not ok:
        st.error("Mancano dei dati obbligatori.")
        return False
    nuova = ok[0]
    sostituisci_tabella(tabella, pd.concat([ss[tabella], pd.DataFrame([nuova], columns=colonne)], ignore_index=True))
    ss["_rp_toccati"] = set(ss.get("_rp_toccati", set())) | {nuova["Id"]}
    okk, err = _sincronizza(utente, audit)
    if okk:
        st.toast("Salvato e condiviso ✅")
    else:
        st.warning(err + " I dati restano sul tuo schermo: riprova a salvare dal pannello «Salva» qui sotto.")
    return nuova["Id"]


def _allegati():
    """Allegati dal database, riletti solo quando qualcuno li ha cambiati (le foto pesano)."""
    try:
        meta = storage.meta_pratica(firma.NOME_ALLEGATI, modulo="al")
    except Exception:
        return {}
    if not meta:
        return {}
    c = ss.get("_al_cache")
    if not c or c[0] != meta["aggiornato"]:
        c = (meta["aggiornato"], firma.carica())
        ss["_al_cache"] = c
    return c[1]


def _salva_allegati(id_, foto, png_firma, utente, audit):
    """Riduce e salva le foto (e la firma) del rapportino o della segnalazione appena creati."""
    try:
        ridotte = []
        for f in (foto or [])[:firma.MAX_FOTO]:
            try:
                ridotte.append(firma.riduci_foto(f.getvalue()))
            except Exception:
                st.warning(f"La foto «{getattr(f, 'name', '')}» non si legge e non è stata allegata.")
        if png_firma and firma.firma_vuota(png_firma):
            png_firma = None
        if ridotte or png_firma:
            if firma.aggiungi(id_, ridotte, png_firma, utente, utente):
                audit("rp_allegati", f"{id_}: {len(ridotte)} foto" + (", firma" if png_firma else ""))
                st.toast(f"Allegate {len(ridotte)} foto" + (" e la firma" if png_firma else "") + " 📷")
            else:
                st.warning("Foto e firma non salvate (troppi salvataggi insieme): riprova.")
    except Exception as e:
        st.warning(f"Allegati non salvati: {e}")


def _mostra_allegati(id_, al):
    rec = al.get(id_)
    if not rec:
        return
    foto, fi = rec.get("foto") or [], rec.get("firma")
    with st.expander(f"📷 {len(foto)} foto" + (" · ✍️ firmato" if fi else "")):
        if foto:
            cols = st.columns(min(3, len(foto)))
            for i, f in enumerate(foto):
                cols[i % len(cols)].image(firma.da_b64(f["jpg"]), caption=f"{f.get('quando', '')} · {f.get('da', '')}", width="stretch")
        if fi:
            st.image(firma.da_b64(fi["png"]), width=240, caption=f"Firma di {fi.get('nome', '')} · {fi.get('quando', '')}")


def _cantieri_rubrica():
    """Cantieri VIVI della Rubrica (in preparazione o in corso): il rapportino propone solo quelli, scritti giusti."""
    return cantieri_vivi_rubrica()


def _cantieri():
    """Se la Rubrica ha cantieri vivi si sceglie solo tra quelli (un cantiere nuovo si aggiunge prima nella Rubrica); altrimenti vale l'elenco dei rapportini gia' scritti."""
    vivi = _cantieri_rubrica()
    if vivi:
        return sorted(vivi)
    return sorted({r["Cantiere"] for r in _records("rp_rapp") + _records("rp_segn") + _records("rp_pres") if r.get("Cantiere")})


def _solo_da_rubrica():
    return bool(_cantieri_rubrica())


def _scelta_cantiere(sel, nuovo):
    return (nuovo.strip() if sel == NUOVO or nuovo.strip() else sel)


def _ia():
    return ss.get("_ia") or (None, "")


def _leggi_rapportino_con_ia(cant, solo):
    """Foto di un foglio/lavagna scritti a mano, o audio con il racconto a voce del capocantiere: l'IA prova a precompilare il rapportino."""
    fn, chiave = _ia()
    file = st.file_uploader("Carica una foto o un audio del rapportino", type=TIPI_IA_RAPP, key="nr_ia_file",
                            help="Foto di un foglio/lavagna scritti a mano in cantiere, oppure un audio con il racconto a voce della giornata.")
    if not file:
        return
    if fn is None or not chiave:
        st.caption("🤖 La lettura automatica con l'IA si attiva dalla barra laterale (spunta l'informativa privacy).")
        return
    if st.button("🤖 Leggi con l'IA e precompila il rapportino", key="nr_ia_btn", disabled=sola_lettura()):
        try:
            import ai
            dati = file.getvalue()
            ext = (file.name.rsplit(".", 1)[-1] if "." in file.name else "").lower()
            contenuto = [rp.PROMPT_RAPPORTINO, ai.types.Part.from_bytes(data=dati, mime_type=MIME_IA_RAPP.get(ext, "application/octet-stream"))]
            with st.spinner("Leggo il rapportino..."):
                raw, _m = fn(chiave, contenuto, json_mode=True, temperature=0.0)
            import json
            r = rp.normalizza_ai_rapportino(json.loads(raw))
            if r["cantiere"]:
                if r["cantiere"] in cant:
                    ss["nr_cantiere"] = r["cantiere"]
                elif not solo:
                    ss["nr_cantiere"] = NUOVO
                    ss["nr_nuovo"] = r["cantiere"]
            if r["data"]:
                d = data_da(r["data"])
                if d:
                    ss["nr_data"] = d
            if r["meteo"]:
                ss["nr_meteo"] = r["meteo"]
            if r["lavorazioni"]:
                ss["nr_lav"] = r["lavorazioni"]
            if r["mezzi"]:
                ss["nr_mezzi"] = r["mezzi"]
            if r["note"]:
                ss["nr_note"] = r["note"]
            if r["presenze"]:
                ss["_rp_ia_presenze"] = r["presenze"]
            if not any([r["cantiere"], r["lavorazioni"], r["meteo"], r["presenze"]]):
                st.warning("L'IA non ha trovato dati leggibili: compila a mano.")
            else:
                st.success("Rapportino precompilato: controlla i campi qui sotto prima di salvare.")
        except Exception as e:
            try:
                import ai
                st.error(ai.messaggio_errore(e) if ai.errore_temporaneo(e) else f"Lettura non riuscita: {e}")
            except Exception:
                st.error("Lettura non riuscita: compila a mano.")


def _presenze_ia_pendenti(utente, audit):
    """Persone lette dall'IA: l'utente conferma quelle giuste, poi vengono aggiunte come operai presenti del giorno."""
    pend = ss.get("_rp_ia_presenze")
    if not pend:
        return
    st.markdown("**🤖 Persone lette dall'IA**")
    tenute = []
    for i, p in enumerate(pend):
        if st.checkbox(f"{p['persona']} · {p['ore']:.1f}h", value=True, key=f"nr_ia_pres_{i}"):
            tenute.append(p)
    c1, c2 = st.columns(2)
    if c1.button("✅ Conferma le presenze selezionate", key="nr_ia_pres_ok", disabled=sola_lettura(), width="stretch"):
        cantiere = ss.get("nr_nuovo", "").strip() if ss.get("nr_cantiere") == NUOVO else ss.get("nr_cantiere")
        data = ss.get("nr_data") or rp.oggi_italia()
        if not cantiere or cantiere == NUOVO:
            st.error("Scegli prima il cantiere qui sotto, poi conferma le presenze.")
        else:
            aggiunte, da_registrare = 0, []
            for p in tenute:
                if og.censito(p["persona"]):
                    _aggiungi("rp_pres", rp.COLONNE_PRES, {"Data": data, "Cantiere": cantiere, "Persona": p["persona"], "Ore": p["ore"]}, utente, audit)
                    aggiunte += 1
                else:
                    da_registrare.append(p["persona"])
            ss.pop("_rp_ia_presenze", None)
            if aggiunte:
                st.success(f"{aggiunte} presenze aggiunte.")
            if da_registrare:
                st.info("Non ancora in Organico, aggiungili qui sopra in «Operai presenti»: " + ", ".join(da_registrare))
    if c2.button("Ignora", key="nr_ia_pres_no", width="stretch"):
        ss.pop("_rp_ia_presenze", None)


def _tab_operai(utente, audit):
    st.markdown("##### 👷 Operai presenti (facoltativo, nome per nome)")
    st.caption("Aggiungi un operaio alla volta con le sue ore: qui sotto, nel rapportino del giorno, «Persone presenti» e «Ore lavorate» si calcolano da soli da questi nomi. "
               "Un operaio mai visto prima viene aggiunto in automatico all'Organico.")
    cant = _cantieri()
    nuovo_op = ss.get("_rp_op_nuovo")
    if nuovo_op:
        with st.form("form_op_nuovo", clear_on_submit=True):
            st.info(f"«{nuovo_op['persona']}» non risulta ancora in Organico: completa i dati per aggiungerlo.")
            ruolo = st.text_input("Ruolo/qualifica", key="op_nuovo_ruolo")
            costo = st.number_input("Costo orario aziendale (€/h, facoltativo)", 0.0, 200.0, 0.0, step=1.0, key="op_nuovo_costo")
            c1, c2 = st.columns(2)
            ok = c1.form_submit_button("✅ Conferma e aggiungi", type="primary", width="stretch", disabled=sola_lettura())
            ann = c2.form_submit_button("Annulla", width="stretch")
        if ok:
            og.aggiungi_operaio_nuovo(nuovo_op["persona"], ruolo, costo, autore=utente)
            audit("og_operaio_da_rapportino", nuovo_op["persona"])
            _aggiungi("rp_pres", rp.COLONNE_PRES, {"Data": nuovo_op["data"], "Cantiere": nuovo_op["cantiere"], "Persona": nuovo_op["persona"], "Ore": nuovo_op["ore"]}, utente, audit)
            ss.pop("_rp_op_nuovo", None)
            st.rerun()
        if ann:
            ss.pop("_rp_op_nuovo", None)
            st.rerun()
        return
    with st.form("form_op", clear_on_submit=True):
        solo = _solo_da_rubrica()
        sel = st.selectbox("Cantiere", cant if solo else (cant + [NUOVO] if cant else [NUOVO]), key="op_cantiere")
        nuovo = "" if solo else st.text_input("Se è un cantiere nuovo scrivilo qui", key="op_nuovo_cant")
        a, b, c = st.columns(3)
        data = a.date_input("Data", value=rp.oggi_italia(), key="op_data", format="DD/MM/YYYY")
        persona = b.text_input("Nome operaio", key="op_persona")
        ore = c.number_input("Ore", 0.0, 24.0, 8.0, step=0.5, key="op_ore")
        invia = st.form_submit_button("➕ Aggiungi operaio", width="stretch", disabled=sola_lettura())
    if invia:
        cantiere = _scelta_cantiere(sel, nuovo)
        if not cantiere or cantiere == NUOVO:
            st.error("Scegli il cantiere.")
        elif not persona.strip():
            st.error("Scrivi il nome dell'operaio.")
        elif og.censito(persona.strip()):
            _aggiungi("rp_pres", rp.COLONNE_PRES, {"Data": data, "Cantiere": cantiere, "Persona": persona.strip(), "Ore": ore}, utente, audit)
            st.rerun()
        else:
            ss["_rp_op_nuovo"] = {"persona": persona.strip(), "ore": ore, "cantiere": cantiere, "data": data}
            st.rerun()
    oggi_pres = [p for p in _records("rp_pres") if p.get("Data") == rp.oggi_italia().isoformat()]
    if oggi_pres:
        st.caption("Oggi: " + ", ".join(f"{p['Persona']} ({p['Ore']:.1f}h, {p['Cantiere']})" for p in oggi_pres))


def _tab_rapportino(utente, audit):
    st.markdown("##### Rapportino del giorno")
    _tab_operai(utente, audit)
    cant = _cantieri()
    with st.expander("🤖 Compila da foto o audio (facoltativo)"):
        _leggi_rapportino_con_ia(cant, _solo_da_rubrica())
        _presenze_ia_pendenti(utente, audit)
    n_pad = ss.setdefault("rp_firma_n", 0)
    with st.expander("✍️ Firma (facoltativa): disegna con il dito"):
        st.caption("Firma qui sotto e premi «Conferma la firma». Poi compila e salva il rapportino: la firma resta legata a questo rapportino.")
        png_firma = firma.pad(f"pad_rp_{n_pad}")
        if png_firma:
            st.success("Firma acquisita: verrà allegata al rapportino.")
    with st.form("form_rapp", clear_on_submit=True):
        solo = _solo_da_rubrica()
        sel = st.selectbox("Cantiere (solo cantieri vivi)" if solo else "Cantiere", cant if solo else (cant + [NUOVO] if cant else [NUOVO]), key="nr_cantiere",
                           help="L'elenco viene dalla Rubrica e cantieri: compaiono i cantieri «In corso» e «In preparazione». Per un cantiere nuovo aggiungilo prima lì." if solo else None)
        nuovo = "" if solo else st.text_input("Se è un cantiere nuovo, scrivi qui il nome", key="nr_nuovo")
        a, b = st.columns(2)
        data = a.date_input("Data", value=rp.oggi_italia(), key="nr_data", format="DD/MM/YYYY")
        meteo = b.selectbox("Meteo", rp.METEO, key="nr_meteo")
        c, d = st.columns(2)
        pres = c.number_input("Persone presenti", 0, 500, step=1, key="nr_pres")
        ore = d.number_input("Ore lavorate (totale di tutti)", 0.0, 5000.0, step=1.0, key="nr_ore", help="Persone × ore lavorate. Es. 6 persone per 8 ore = 48.")
        st.caption("Se hai aggiunto gli operai uno per uno qui sopra per questo cantiere e questa data, questi due numeri si ricalcolano da soli al salvataggio.")
        lav = st.text_area("Lavorazioni eseguite", key="nr_lav", height=90, placeholder="Es. Getto solaio primo piano, posa tubazioni bagno…")
        mezzi = st.text_input("Mezzi usati (facoltativo)", key="nr_mezzi")
        note = st.text_area("Note (facoltative)", key="nr_note", height=70)
        foto = st.file_uploader("📷 Foto del cantiere (facoltative)", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True, key="nr_foto",
                                help=f"Dal telefono puoi scattare direttamente. Massimo {firma.MAX_FOTO} foto: vengono ridotte per pesare poco.")
        invia = st.form_submit_button("➕ Salva il rapportino", type="primary", width="stretch", disabled=sola_lettura())
    if invia:
        cantiere = _scelta_cantiere(sel, nuovo)
        if not cantiere or cantiere == NUOVO:
            st.error("Scegli il cantiere o scrivine il nome.")
        elif not lav.strip():
            st.error("Scrivi almeno una riga sulle lavorazioni eseguite.")
        else:
            pres_g, ore_g = rp.riepilogo_giorno(_records("rp_pres"), data.isoformat(), cantiere)
            riga = {"Data": data, "Cantiere": cantiere, "Compilato_da": utente, "Meteo": meteo, "Presenti": pres_g or pres, "Ore": ore_g or ore,
                    "Lavorazioni": lav, "Mezzi": mezzi, "Note": note}
            id_new = _aggiungi("rp_rapp", rp.COLONNE_RAPP, riga, utente, audit)
            if id_new:
                _salva_allegati(id_new, foto, png_firma, utente, audit)
                ss["rp_firma_n"] = n_pad + 1                 # azzera il riquadro della firma
                st.rerun()
    r, _ = rp.normalizza_rapp(_records("rp_rapp"))
    if r:
        st.markdown("##### Ultimi inseriti")
        al = _allegati()
        for x in sorted(r, key=lambda q: q["Data"], reverse=True)[:6]:
            st.markdown(f"**{x['Cantiere']}** · {pd.Timestamp(x['Data']).strftime('%d/%m')} · {x['Presenti']:.0f} persone, {x['Ore']:.0f} ore  \n<span style='color:#64748b;font-size:.88rem'>{x['Lavorazioni'][:110]}</span>", unsafe_allow_html=True)
            _mostra_allegati(x["Id"], al)


def _tab_segnalazioni(utente, audit, out):
    st.markdown("##### Nuova segnalazione")
    cant = _cantieri()
    with st.form("form_segn", clear_on_submit=True):
        solo = _solo_da_rubrica()
        sel = st.selectbox("Cantiere (solo cantieri vivi)" if solo else "Cantiere", cant if solo else (cant + [NUOVO] if cant else [NUOVO]), key="ns_cantiere",
                           help="L'elenco viene dalla Rubrica e cantieri: compaiono i cantieri «In corso» e «In preparazione». Per un cantiere nuovo aggiungilo prima lì." if solo else None)
        nuovo = "" if solo else st.text_input("Se è un cantiere nuovo, scrivi qui il nome", key="ns_nuovo")
        a, b = st.columns(2)
        tipo = a.selectbox("Tipo", rp.TIPI_SEGN, key="ns_tipo")
        grav = b.selectbox("Gravità", rp.GRAVITA, index=1, key="ns_grav")
        desc = st.text_area("Cosa non va", key="ns_desc", height=90)
        c, d = st.columns(2)
        resp = c.text_input("Chi deve intervenire", key="ns_resp")
        entro = d.date_input("Da risolvere entro", value=None, key="ns_entro", format="DD/MM/YYYY")
        foto = st.file_uploader("📷 Foto del problema (facoltative)", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True, key="ns_foto",
                                help="Una foto vale più di mille parole: mostra il problema a chi deve intervenire.")
        invia = st.form_submit_button("⚠️ Invia la segnalazione", type="primary", width="stretch", disabled=sola_lettura())
    if invia:
        cantiere = _scelta_cantiere(sel, nuovo)
        if not cantiere or cantiere == NUOVO:
            st.error("Scegli il cantiere o scrivine il nome.")
        elif not desc.strip():
            st.error("Descrivi il problema.")
        else:
            riga = {"Data": rp.oggi_italia(), "Cantiere": cantiere, "Tipo": tipo, "Gravita": grav, "Descrizione": desc, "Responsabile": resp, "Scadenza": entro or "", "Stato": "Aperta"}
            id_new = _aggiungi("rp_segn", rp.COLONNE_SEGN, riga, utente, audit)
            if id_new:
                _salva_allegati(id_new, foto, None, utente, audit)
                st.rerun()
    seg = out["segnalazioni"]
    al_seg = _allegati() if seg else {}
    st.markdown(f"##### Segnalazioni aperte ({len(seg)})")
    if not seg:
        st.success("Nessuna segnalazione aperta.")
    for s in seg[:15]:
        ico = {"bad": "🔴", "warn": "🟠", "ok": "🟢"}[s["Livello"]]
        scad = f" · entro {pd.Timestamp(s['Scadenza']).strftime('%d/%m')}" + (" (scaduta)" if s["Stato scadenza"] == "bad" else "") if s["Scadenza"] else ""
        with st.container(border=True):
            st.markdown(f"{ico} **{s['Cantiere']}** · {s['Tipo']} · gravità {s['Gravita'].lower()}{scad}  \n{s['Descrizione']}  \n<span style='color:#64748b;font-size:.85rem'>{s['Stato']}" + (f" · {s['Responsabile']}" if s["Responsabile"] else "") + "</span>", unsafe_allow_html=True)
            _mostra_allegati(s["Id"], al_seg)
            c1, c2 = st.columns(2)
            if s["Stato"] == "Aperta" and c1.button("In corso", key=f"inc_{s['Id']}", width="stretch", disabled=sola_lettura()):
                _cambia_stato(s["Id"], "In corso", utente, audit)
            if c2.button("✅ Chiusa", key=f"chi_{s['Id']}", width="stretch", disabled=sola_lettura()):
                _cambia_stato(s["Id"], "Chiusa", utente, audit)


def _cambia_stato(id_, stato, utente, audit):
    df = ss["rp_segn"].copy()
    df.loc[df["Id"] == id_, "Stato"] = stato
    sostituisci_tabella("rp_segn", df)
    ss["_rp_toccati"] = set(ss.get("_rp_toccati", set())) | {id_}
    ok, err = _sincronizza(utente, audit)
    if not ok:
        st.warning(err)
    st.rerun()


def _cfg():
    n, t, s = st.column_config.NumberColumn, st.column_config.TextColumn, st.column_config.SelectboxColumn
    a, b, c = rp.ETICHETTE_RAPP, rp.ETICHETTE_SEGN, rp.ETICHETTE_PRES
    return ({"Id": None, "Data": t(a["Data"], help="AAAA-MM-GG o GG/MM/AAAA"), "Cantiere": colonna_cantiere(a["Cantiere"], (("rp_rapp", "Cantiere"),)), "Compilato_da": t(a["Compilato_da"]), "Meteo": s(a["Meteo"], options=list(rp.METEO)),
             "Presenti": n(a["Presenti"], min_value=0.0, step=1.0, format="%.0f"), "Ore": n(a["Ore"], min_value=0.0, step=1.0, format="%.0f"), "Lavorazioni": t(a["Lavorazioni"], width="large"), "Mezzi": t(a["Mezzi"]), "Note": t(a["Note"])},
            {"Id": None, "Data": t(b["Data"]), "Cantiere": colonna_cantiere(b["Cantiere"], (("rp_segn", "Cantiere"),)), "Tipo": s(b["Tipo"], options=list(rp.TIPI_SEGN)), "Gravita": s(b["Gravita"], options=list(rp.GRAVITA)),
             "Descrizione": t(b["Descrizione"], width="large"), "Responsabile": t(b["Responsabile"]), "Scadenza": t(b["Scadenza"], help="AAAA-MM-GG o GG/MM/AAAA"), "Stato": s(b["Stato"], options=list(rp.STATI_SEGN))},
            {"Id": None, "Data": t(c["Data"], help="AAAA-MM-GG o GG/MM/AAAA"), "Cantiere": colonna_cantiere(c["Cantiere"], (("rp_pres", "Cantiere"),)), "Persona": t(c["Persona"], width="medium"),
             "Ore": n(c["Ore"], min_value=0.0, step=0.5, format="%.1f")})


def render(fcr_uri, audit=None, utente=""):
    audit = audit or (lambda *a, **k: None)
    st.markdown(theme.hero(fcr_uri, "Rapportini di cantiere", "Il giornale del cantiere dal telefono: presenze, ore, lavorazioni e segnalazioni, condivise con l'ufficio in tempo reale."), unsafe_allow_html=True)
    guida.mostra("rp")
    if "rp_rapp" not in ss:
        _carica_condiviso()
    else:
        _aggiorna_se_cambiato()
    for k in PARAM:
        ss.setdefault("rp_" + k, rp.RP_DEFAULT[k])
    rapp, a1 = rp.normalizza_rapp(_records("rp_rapp"))
    segn, a2 = rp.normalizza_segn(_records("rp_segn"))
    out = rp.calcola_rp(rapp, segn, {**_params(), "oggi": rp.oggi_italia()})
    k = out["kpi"]
    if ss.get("rp_demo"):
        st.info("Esempio: il primo rapportino o la prima segnalazione che inserisci sostituisce questi dati.")
    t1, t2, t3, t4 = st.tabs(["✍️ 1. Rapportino", "⚠️ 2. Segnalazioni", "📊 3. Cantieri", "📋 4. Registro e dossier"])
    with t1:
        _tab_rapportino(utente, audit)
    with t2:
        _tab_segnalazioni(utente, audit, out)
    with t3:
        if not out["cantieri"]:
            st.info("Nessun rapportino negli ultimi giorni.")
        else:
            if k["cantieri_senza_rapporto"]:
                st.warning(f"**{k['cantieri_senza_rapporto']} cantieri** senza rapportino oltre la soglia.")
            else:
                st.success("Tutti i cantieri attivi hanno rapportini aggiornati.")
            st.markdown(theme.stat_strip([
                {"label": "Cantieri attivi", "value": str(k["cantieri_attivi"]), "sub": f"ultimi {out['params']['finestra_gg']} giorni", "tono": "info"},
                {"label": "Rapportini", "value": str(k["rapportini"]), "sub": f"{k['ore']:,.0f} ore".replace(",", "."), "tono": "info"},
                {"label": "Segnalazioni aperte", "value": str(k["segn_aperte"]), "sub": f"{k['segn_alte']} gravi", "tono": "bad" if k["segn_alte"] else ("warn" if k["segn_aperte"] else "ok")},
                {"label": "Senza rapportino", "value": str(k["cantieri_senza_rapporto"]), "sub": "oltre la soglia", "tono": "warn" if k["cantieri_senza_rapporto"] else "ok"}]), unsafe_allow_html=True)
            st.pyplot(charts.fig_rp_ore(out["cantieri"], "light"), clear_figure=True)
            st.dataframe(pd.DataFrame([{k2: v for k2, v in c.items() if k2 != "Stato"} for c in out["cantieri"]]), hide_index=True, width="stretch")
    with t4:
        pannello_archivio("rp", "i rapportini", _raccogli, _applica, audit, utente, auto_apri=False)
        banner_esempio("rp_demo", [("rp_rapp", rp.COLONNE_RAPP), ("rp_segn", rp.COLONNE_SEGN), ("rp_pres", rp.COLONNE_PRES)], "svuota_rp")
        cr, cs, cp = _cfg()
        blocco_tabella("rp_rapp", "Registro dei rapportini", "Correzioni e import. Per salvare le modifiche usa «Salva» qui sopra (nome «Rapportini» per il registro condiviso).",
                       rp.COLONNE_RAPP, rp.ETICHETTE_RAPP, cr, ss["rp_rapp"], "rp", 1, audit, 260)
        blocco_tabella("rp_segn", "Registro delle segnalazioni", "", rp.COLONNE_SEGN, rp.ETICHETTE_SEGN, cs, ss["rp_segn"], "rp", 2, audit, 220)
        blocco_tabella("rp_pres", "Registro delle presenze (nome per nome)", "Una riga per persona, giorno e cantiere: da qui si ricalcolano «Persone presenti» e «Ore lavorate» del rapportino.",
                       rp.COLONNE_PRES, rp.ETICHETTE_PRES, cp, ss["rp_pres"], "rp", 3, audit, 220)
        for x in (a1 + a2)[:4]:
            st.caption("⚠️ " + x)
        st.subheader("Soglie")
        c1, c2, c3 = st.columns(3)
        c1.number_input("Giorni lavorativi senza rapportino", 1, 30, step=1, key="rp_giorni_senza_rapporto")
        c2.number_input("Preavviso scadenza segnalazioni (giorni)", 0, 60, step=1, key="rp_preavviso_gg")
        c3.number_input("Cantiere attivo se rapporto negli ultimi (giorni)", 7, 120, step=1, key="rp_finestra_gg")
        st.subheader("Dossier")
        if not rapp:
            st.info("Inserisci almeno un rapportino per generare il dossier.")
        else:
            scarica_dossier("rp", lambda n: ops_report.report_rp(out, rapp, segn, n), "Rapportini", audit, "Rapportini di cantiere")
