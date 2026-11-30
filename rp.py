"""
rp.py - Rapportini di cantiere e segnalazioni: il giornale quotidiano compilato dai capicantiere (presenze, ore, lavorazioni, meteo)
e le segnalazioni (sicurezza, qualita', materiali, ritardi) con gravita', responsabile e scadenza.

Deterministico e senza Streamlit. Cosa calcola:
  - per cantiere: ultimo rapportino, giorni lavorativi senza rapportino, ore e presenze recenti;
  - segnalazioni aperte per gravita', scadute o in scadenza;
  - `unisci`: fusione di due versioni dello stesso registro (per chi compila da piu' telefoni contemporaneamente).
"""
import datetime as dt
import hashlib
import re

from core import to_float
from sc import data_da
from scad import oggi_da, stato_scadenza

RP_DEFAULT = {"oggi": None, "giorni_senza_rapporto": 2, "preavviso_gg": 3, "finestra_gg": 30}
LIMITI_RP = {"giorni_senza_rapporto": (1, 30), "preavviso_gg": (0, 60), "finestra_gg": (7, 120)}
METEO = ("Sereno", "Nuvoloso", "Pioggia", "Vento forte", "Neve / gelo", "Caldo estremo")
TIPI_SEGN = ("Sicurezza", "Qualità", "Materiale / consegna", "Ritardo", "Mezzi", "Altro")
GRAVITA = ("Bassa", "Media", "Alta")
STATI_SEGN = ("Aperta", "In corso", "Chiusa")

COLONNE_RAPP = ["Id", "Data", "Cantiere", "Compilato_da", "Meteo", "Presenti", "Ore", "Lavorazioni", "Mezzi", "Note"]
ETICHETTE_RAPP = {"Id": "Id", "Data": "Data", "Cantiere": "Cantiere", "Compilato_da": "Compilato da", "Meteo": "Meteo", "Presenti": "Persone presenti",
                  "Ore": "Ore lavorate (totali)", "Lavorazioni": "Lavorazioni eseguite", "Mezzi": "Mezzi usati", "Note": "Note"}
COLONNE_SEGN = ["Id", "Data", "Cantiere", "Tipo", "Gravita", "Descrizione", "Responsabile", "Scadenza", "Stato"]
ETICHETTE_SEGN = {"Id": "Id", "Data": "Data", "Cantiere": "Cantiere", "Tipo": "Tipo", "Gravita": "Gravità", "Descrizione": "Descrizione",
                  "Responsabile": "Responsabile", "Scadenza": "Scadenza", "Stato": "Stato"}
COLONNE_PRES = ["Id", "Data", "Cantiere", "Persona", "Ore"]
ETICHETTE_PRES = {"Id": "Id", "Data": "Data", "Cantiere": "Cantiere", "Persona": "Persona", "Ore": "Ore lavorate"}


def _s(v):
    """Testo pulito: None e NaN diventano stringa vuota."""
    return "" if v is None or (isinstance(v, float) and v != v) else str(v).strip()


def nuovo_id(*parti):
    """Identificativo breve e stabile: serve a riconoscere la stessa riga su telefoni diversi."""
    return hashlib.sha1("|".join(str(p) for p in parti).encode("utf-8")).hexdigest()[:10]


def giorni_lavorativi(da, a):
    """Giorni da lun a ven compresi tra `da` (escluso) e `a` (incluso)."""
    if da is None or a is None or a <= da:
        return 0
    return sum(1 for i in range(1, (a - da).days + 1) if (da + dt.timedelta(days=i)).weekday() < 5)


def normalizza_rapp(righe):
    out, avvisi, visti = [], [], set()
    for i, r in enumerate(righe or [], start=1):
        if not any(_s(r.get(c)) for c in COLONNE_RAPP if c != "Id"):
            continue
        d, cant = data_da(r.get("Data")), _s(r.get("Cantiere"))
        if d is None or not cant:
            avvisi.append(f"Rapportino {i}: servono data e cantiere, riga ignorata.")
            continue
        riga = {"Data": d.isoformat(), "Cantiere": cant, "Compilato_da": _s(r.get("Compilato_da")), "Meteo": _s(r.get("Meteo")),
                "Presenti": max(0.0, to_float(r.get("Presenti"), 0.0)), "Ore": max(0.0, to_float(r.get("Ore"), 0.0)),
                "Lavorazioni": _s(r.get("Lavorazioni")), "Mezzi": _s(r.get("Mezzi")), "Note": _s(r.get("Note"))}
        riga["Id"] = _s(r.get("Id")) or nuovo_id("R", d, cant, riga["Compilato_da"], riga["Lavorazioni"], riga["Ore"])
        if riga["Id"] in visti:
            continue
        visti.add(riga["Id"])
        out.append(riga)
    return out, avvisi


def normalizza_segn(righe):
    out, avvisi, visti = [], [], set()
    for i, r in enumerate(righe or [], start=1):
        if not any(_s(r.get(c)) for c in COLONNE_SEGN if c != "Id"):
            continue
        d, cant, desc = data_da(r.get("Data")), _s(r.get("Cantiere")), _s(r.get("Descrizione"))
        if d is None or not cant or not desc:
            avvisi.append(f"Segnalazione {i}: servono data, cantiere e descrizione, riga ignorata.")
            continue
        g, stato = (_s(r.get("Gravita")) or "Media"), (_s(r.get("Stato")) or "Aperta")
        sc_ = data_da(r.get("Scadenza"))
        riga = {"Data": d.isoformat(), "Cantiere": cant, "Tipo": (_s(r.get("Tipo")) or "Altro"), "Gravita": g if g in GRAVITA else "Media", "Descrizione": desc,
                "Responsabile": _s(r.get("Responsabile")), "Scadenza": sc_.isoformat() if sc_ else "", "Stato": stato if stato in STATI_SEGN else "Aperta"}
        riga["Id"] = _s(r.get("Id")) or nuovo_id("S", d, cant, desc)
        if riga["Id"] in visti:
            continue
        visti.add(riga["Id"])
        out.append(riga)
    return out, avvisi


def normalizza_pres(righe):
    """Operai presenti, nome per nome, con le ore del giorno. L'Id non dipende dalle ore: aggiungendo una riga con le ore corrette
    per la stessa persona, lo stesso giorno e lo stesso cantiere si aggiorna quella riga (vince l'ultima), non se ne crea un'altra."""
    tappe, ordine, avvisi = {}, [], []
    for i, r in enumerate(righe or [], start=1):
        if not any(_s(r.get(c)) for c in COLONNE_PRES if c != "Id"):
            continue
        d, cant, persona = data_da(r.get("Data")), _s(r.get("Cantiere")), _s(r.get("Persona"))
        if d is None or not cant or not persona:
            avvisi.append(f"Operaio presente {i}: servono data, cantiere e nome, riga ignorata.")
            continue
        riga = {"Data": d.isoformat(), "Cantiere": cant, "Persona": persona, "Ore": max(0.0, to_float(r.get("Ore"), 0.0))}
        riga["Id"] = _s(r.get("Id")) or nuovo_id("P", d, cant, persona)
        if riga["Id"] not in tappe:
            ordine.append(riga["Id"])
        tappe[riga["Id"]] = riga
    return [tappe[k] for k in ordine], avvisi


def riepilogo_giorno(pres, data_iso, cantiere):
    """(persone, ore totali) per un cantiere in un giorno, dalle presenze registrate nome per nome."""
    righe = [p for p in (pres or []) if p.get("Data") == data_iso and p.get("Cantiere") == cantiere]
    return len({p["Persona"] for p in righe}), round(sum(to_float(p.get("Ore"), 0.0) for p in righe), 1)


def unisci(db, locale, toccati=(), colonna_id="Id"):
    """Fonde il registro salvato (`db`) con quello del telefono (`locale`), righe = liste di dict.
    - le righe del database restano tutte (anche quelle aggiunte da altri nel frattempo);
    - le righe toccate da questo telefono (id in `toccati`: nuove o modificate) prevalgono sulla versione del database;
    - le righe del telefono ma non nel database e non toccate sono state eliminate da qualcun altro: non tornano."""
    toccati = set(toccati)
    mio = {str(r.get(colonna_id)): r for r in (locale or []) if str(r.get(colonna_id) or "")}
    out, visti = [], set()
    for r in db or []:
        k = str(r.get(colonna_id))
        out.append(mio[k] if k in toccati and k in mio else r)
        visti.add(k)
    for k, r in mio.items():
        if k not in visti and k in toccati:
            out.append(r)
    return out


def calcola_rp(rapp, segn, p=None):
    p = {**RP_DEFAULT, **(p or {})}
    oggi = oggi_da(p)
    soglia, prev, fin = int(p["giorni_senza_rapporto"]), int(p["preavviso_gg"]), int(p["finestra_gg"])
    da = oggi - dt.timedelta(days=fin)
    cant = {}
    for r in rapp:
        d = data_da(r["Data"])
        c = cant.setdefault(r["Cantiere"], {"Cantiere": r["Cantiere"], "ultimo": None, "rapporti": 0, "ore": 0.0, "presenze": 0.0})
        if c["ultimo"] is None or d > c["ultimo"]:
            c["ultimo"] = d
        if da <= d <= oggi:
            c["rapporti"] += 1
            c["ore"] += r["Ore"]
            c["presenze"] += r["Presenti"]
    aperte_per = {}
    for s in segn:
        if s["Stato"] != "Chiusa":
            aperte_per[s["Cantiere"]] = aperte_per.get(s["Cantiere"], 0) + 1
    cantieri = []
    for c in cant.values():
        if c["ultimo"] < da:                       # fermo da oltre la finestra: cantiere non piu' attivo
            continue
        gl = giorni_lavorativi(c["ultimo"], oggi)
        stato = "bad" if gl > 2 * soglia else ("warn" if gl > soglia else "ok")
        cantieri.append({"Cantiere": c["Cantiere"], "Ultimo rapportino": c["ultimo"].isoformat(), "Giorni lavorativi senza rapportino": gl, "Rapportini": c["rapporti"],
                         "Ore": round(c["ore"], 1), "Presenze medie": round(c["presenze"] / c["rapporti"], 1) if c["rapporti"] else 0.0,
                         "Segnalazioni aperte": aperte_per.get(c["Cantiere"], 0), "Stato": stato})
    cantieri.sort(key=lambda x: (-{"bad": 2, "warn": 1, "ok": 0}[x["Stato"]], -x["Giorni lavorativi senza rapportino"], x["Cantiere"]))
    seg = []
    for s in segn:
        if s["Stato"] == "Chiusa":
            continue
        st_sc, g = stato_scadenza(s["Scadenza"], oggi, prev)
        stato = "bad" if (st_sc == "bad" or s["Gravita"] == "Alta") else ("warn" if st_sc == "warn" or s["Gravita"] == "Media" else "ok")
        seg.append({**s, "Stato scadenza": st_sc, "Giorni": g, "Livello": stato})
    seg.sort(key=lambda x: (-{"bad": 2, "warn": 1, "ok": 0}[x["Livello"]], -GRAVITA.index(x["Gravita"]), x["Scadenza"] or "9999", x["Data"]))
    kpi = {"cantieri_attivi": len(cantieri), "cantieri_senza_rapporto": sum(1 for c in cantieri if c["Stato"] != "ok"),
           "rapportini": sum(c["Rapportini"] for c in cantieri), "ore": round(sum(c["Ore"] for c in cantieri), 1),
           "segn_aperte": len(seg), "segn_alte": sum(1 for s in seg if s["Gravita"] == "Alta"), "segn_scadute": sum(1 for s in seg if s["Stato scadenza"] == "bad"),
           "segn_in_scadenza": sum(1 for s in seg if s["Stato scadenza"] == "warn")}
    avvisi = [f"{c['Cantiere']}: nessun rapportino da {c['Giorni lavorativi senza rapportino']} giorni lavorativi." for c in cantieri if c["Stato"] != "ok"]
    avvisi += [f"Segnalazione {s['Gravita'].lower()} aperta a {s['Cantiere']}: {s['Descrizione'][:60]}" + (" (scaduta)" if s["Stato scadenza"] == "bad" else "") for s in seg if s["Livello"] == "bad"]
    return {"params": {**p, "oggi": oggi}, "cantieri": cantieri, "segnalazioni": seg, "kpi": kpi, "avvisi": avvisi}


# ----------------------------------------------------------------------------
# Rapportino da foto o audio con l'IA
# ----------------------------------------------------------------------------
PROMPT_RAPPORTINO = (
    "Sei un assistente di un'impresa edile italiana. Ti viene dato il rapportino di un cantiere, come foto di un foglio o di una lavagna scritti a mano, "
    "oppure come audio con un capocantiere che racconta a voce la giornata. Estrai i dati e rispondi SOLO con un JSON di questo tipo, senza testo aggiuntivo:\n"
    '{"cantiere": "nome del cantiere se e\' scritto o detto, altrimenti stringa vuota", "data": "AAAA-MM-GG se e\' indicata, altrimenti stringa vuota", '
    '"meteo": "una tra Sereno, Nuvoloso, Pioggia, Vento forte, Neve / gelo, Caldo estremo, oppure stringa vuota se non si capisce", '
    '"lavorazioni": "descrizione sintetica delle lavorazioni eseguite", "mezzi": "mezzi usati, separati da virgola, o stringa vuota", '
    '"note": "altre note utili (ritardi, problemi, materiali mancanti...) o stringa vuota", '
    '"presenze": [{"persona": "nome e cognome della persona presente", "ore": numero di ore lavorate da quella persona}]}\n'
    "Regole: usa stringa vuota o lista vuota se un dato non c'e'; non inventare nulla; le ore sono numeri con il punto decimale; la data va in formato AAAA-MM-GG."
)


def normalizza_ai_rapportino(d):
    """Ripulisce la risposta dell'IA (che puo' sbagliare formato) per il rapportino da foto/audio:
    restituisce {'cantiere','data','meteo','lavorazioni','mezzi','note','presenze':[{'persona','ore'}]}."""
    if not isinstance(d, dict):
        return {"cantiere": "", "data": "", "meteo": "", "lavorazioni": "", "mezzi": "", "note": "", "presenze": []}
    data = ""
    m = re.match(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})", str(d.get("data") or ""))
    if m:
        try:
            data = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            data = ""
    meteo = _s(d.get("meteo"))
    if meteo not in METEO:
        meteo = ""
    presenze = []
    for p in (d.get("presenze") or [])[:200]:
        if not isinstance(p, dict):
            continue
        nome, ore = _s(p.get("persona") or p.get("nome")), to_float(p.get("ore"), 0.0)
        if nome and ore > 0:
            presenze.append({"persona": nome, "ore": ore})
    return {"cantiere": _s(d.get("cantiere")), "data": data, "meteo": meteo, "lavorazioni": _s(d.get("lavorazioni")),
            "mezzi": _s(d.get("mezzi")), "note": _s(d.get("note")), "presenze": presenze}


def oggi_italia():
    """Data di oggi in Italia (il server puo' essere in UTC: dopo le 22 sarebbe ancora 'ieri')."""
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("Europe/Rome")).date()
    except Exception:
        return dt.date.today()
