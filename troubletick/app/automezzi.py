import csv
import io
import datetime
import math
import typing
import urllib.parse
from typing import Optional
from fastapi import APIRouter, Request, Form, UploadFile, File, Query, BackgroundTasks
from fastapi.responses import HTMLResponse, RedirectResponse, Response, JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from core import CFG, templates, engine, DB_PK, DB_DRIVER, get_last_inserted_id
from fleet_notifications import notifica_fleet_managers_prenotazione

router = APIRouter()

# Database Initialization for Automezzi
with engine.begin() as conn:
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS marche_automezzi (
            marca_id {DB_PK},
            nome TEXT UNIQUE NOT NULL
        )
    """))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS automezzi (
            automezzo_id {DB_PK},
            targa TEXT UNIQUE NOT NULL,
            marca_id INTEGER NOT NULL,
            modello TEXT NOT NULL,
            tipo TEXT NOT NULL,                -- 'auto' o 'furgone'
            note TEXT,
            alimentazione TEXT,
            data_immatricolazione TEXT,
            proprieta TEXT,                   -- 'Noleggio' o 'Proprietà'
            canone_noleggio REAL DEFAULT 0,
            km_attuali INTEGER DEFAULT 0,
            stato TEXT DEFAULT 'Disponibile',   -- 'Disponibile', 'In Uso', 'In Manutenzione'
            sede_assegnata_id INTEGER,
            sede_attuale_id INTEGER,
            reparto_assegnato_id INTEGER,
            fornitore TEXT,
            classe_euro TEXT,
            escluso_prenotazione INTEGER DEFAULT 0,
            data_inizio_noleggio TEXT,
            durata_noleggio_anni INTEGER DEFAULT 0,
            data_scadenza_noleggio TEXT,
            FOREIGN KEY(marca_id) REFERENCES marche_automezzi(marca_id)
        )
    """))
    
    try:
        conn.execute(text("ALTER TABLE automezzi ADD COLUMN note TEXT"))
    except Exception:
        pass

    try:
        conn.execute(text("UPDATE automezzi SET note = colore WHERE (note IS NULL OR note = '') AND colore IS NOT NULL AND colore != ''"))
    except Exception:
        pass

    try:
        conn.execute(text("ALTER TABLE automezzi ADD COLUMN escluso_prenotazione INTEGER DEFAULT 0"))
    except Exception:
        pass
        
    try:
        # Per retrocompatibilità database locali pre-aggiornamento
        conn.execute(text("ALTER TABLE automezzi ADD COLUMN marca_id INTEGER DEFAULT 1"))
    except Exception:
        pass

    try:
        conn.execute(text("ALTER TABLE automezzi ADD COLUMN posizione_parcheggio TEXT"))
    except Exception:
        pass

    try:
        conn.execute(text("ALTER TABLE automezzi ADD COLUMN data_inizio_noleggio TEXT"))
    except Exception:
        pass

    try:
        conn.execute(text("ALTER TABLE automezzi ADD COLUMN durata_noleggio_anni INTEGER DEFAULT 0"))
    except Exception:
        pass

    try:
        conn.execute(text("ALTER TABLE automezzi ADD COLUMN data_scadenza_noleggio TEXT"))
    except Exception:
        pass
    
    try:
        conn.execute(text("ALTER TABLE reparti ADD COLUMN messaggio_carpooling TEXT"))
    except Exception:
        pass
    
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS manutenzioni_automezzi (
            manutenzione_id {DB_PK},
            automezzo_id INTEGER NOT NULL,
            tipo_servizio TEXT NOT NULL,
            data_inizio TEXT NOT NULL,
            ora_inizio TEXT NOT NULL,
            data_fine TEXT,
            ora_fine TEXT,
            km_registrati INTEGER NOT NULL,
            km_fine INTEGER,
            luogo TEXT NOT NULL,
            bloccante INTEGER DEFAULT 0,
            costo DECIMAL(10,2),
            note TEXT,
            FOREIGN KEY(automezzo_id) REFERENCES automezzi(automezzo_id) ON DELETE CASCADE
        )
    """))
    
    try:
        conn.execute(text("ALTER TABLE manutenzioni_automezzi ADD COLUMN costo DECIMAL(10,2)"))
    except Exception:
        pass
    
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS viaggi_automezzi (
            viaggio_id {DB_PK},
            automezzo_id INTEGER NOT NULL,
            data_viaggio TEXT NOT NULL,
            ora_partenza TEXT NOT NULL,
            ora_riconsegna_prevista TEXT,
            ora_arrivo TEXT,
            km_iniziali INTEGER NOT NULL,
            km_finali INTEGER,
            sede_partenza_id INTEGER NOT NULL,
            sede_arrivo_id INTEGER,
            destinazione TEXT,
            user_id INTEGER,
            prenotato_da_id INTEGER,
            note TEXT,
            numero_passeggeri INTEGER DEFAULT 1,
            FOREIGN KEY(automezzo_id) REFERENCES automezzi(automezzo_id) ON DELETE CASCADE,
            FOREIGN KEY(sede_partenza_id) REFERENCES sedi(sede_id),
            FOREIGN KEY(sede_arrivo_id) REFERENCES sedi(sede_id),
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        )
    """))

    try:
        conn.execute(text("ALTER TABLE viaggi_automezzi MODIFY user_id INT NULL"))
    except Exception:
        try:
            conn.execute(text("ALTER TABLE viaggi_automezzi MODIFY COLUMN user_id INT NULL"))
        except Exception:
            pass
    
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS registro_km_automezzi (
            registro_km_id {DB_PK},
            automezzo_id INTEGER NOT NULL,
            data_registrazione TEXT NOT NULL,
            km INTEGER NOT NULL,
            sorgente TEXT NOT NULL,
            user_id INTEGER,
            note TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(automezzo_id) REFERENCES automezzi(automezzo_id) ON DELETE CASCADE
        )
    """))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS rifornimenti (
            rifornimento_id {DB_PK},
            pan_carta TEXT,
            data TEXT,
            ora TEXT,
            prodotto TEXT,
            targa TEXT,
            km INTEGER,
            cod_terminale TEXT,
            cod_impianto TEXT,
            indirizzo TEXT,
            citta TEXT,
            imp_intero REAL,
            imp_intero_no_iva REAL,
            volume REAL,
            prezzo_eur_l REAL,
            sconto_eur_l REAL,
            prezzo_scontato REAL,
            imp_scontato REAL,
            iva REAL,
            imp_scontato_no_iva REAL,
            tipo_servizio TEXT,
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """))

    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS carte_carburante (
            pan_carta VARCHAR(100) PRIMARY KEY,
            escludi_km INTEGER DEFAULT 0,
            note TEXT,
            aggiornato_il TEXT,
            aggiornato_da INTEGER
        )
    """))

    try:
        conn.execute(text("ALTER TABLE viaggi_automezzi ADD COLUMN ora_riconsegna_prevista TEXT"))
    except Exception:
        pass

    # Reset vehicles stuck in 'In Uso' from old booking logic (bookings no longer change vehicle stato)
    try:
        conn.execute(text("UPDATE automezzi SET stato = 'Disponibile' WHERE stato = 'In Uso'"))
    except Exception:
        pass
    
    try:
        conn.execute(text("ALTER TABLE viaggi_automezzi ADD COLUMN email_conducente TEXT"))
    except Exception:
        pass
    
    try:
        conn.execute(text("ALTER TABLE viaggi_automezzi ADD COLUMN ora_partenza_effettiva TEXT"))
    except Exception:
        pass
        
    try:
        conn.execute(text("ALTER TABLE viaggi_automezzi ADD COLUMN in_pausa INTEGER DEFAULT 0"))
    except Exception:
        pass
    
    try:
        conn.execute(text("ALTER TABLE viaggi_automezzi ADD COLUMN minuti_fermo INTEGER DEFAULT 0"))
    except Exception:
        pass
        
    try:
        conn.execute(text("ALTER TABLE viaggi_automezzi ADD COLUMN inizio_pausa TEXT"))
    except Exception:
        pass

    try:
        conn.execute(text("ALTER TABLE viaggi_automezzi ADD COLUMN posizione_parcheggio TEXT"))
    except Exception:
        pass
        
    try:
        conn.execute(text("ALTER TABLE viaggi_automezzi ADD COLUMN destinazione TEXT"))
    except Exception:
        pass
        
    try:
        conn.execute(text("ALTER TABLE viaggi_automezzi ADD COLUMN prenotato_da_id INTEGER"))
    except Exception:
        pass
        
    try:
        conn.execute(text("ALTER TABLE viaggi_automezzi ADD COLUMN numero_passeggeri INTEGER DEFAULT 1"))
    except Exception:
        pass
        
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS tipi_manutenzione (
            tipo_manutenzione_id {DB_PK},
            nome TEXT NOT NULL,
            categoria TEXT NOT NULL,
            scadenza_anni INTEGER,
            scadenza_mesi INTEGER,
            scadenza_km INTEGER
        )
    """))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS automezzi_tipi_manutenzione (
            automezzo_id INTEGER NOT NULL,
            tipo_manutenzione_id INTEGER NOT NULL,
            data_inizio_calcolo TEXT,
            km_partenza_calcolo INTEGER,
            PRIMARY KEY(automezzo_id, tipo_manutenzione_id),
            FOREIGN KEY(automezzo_id) REFERENCES automezzi(automezzo_id) ON DELETE CASCADE,
            FOREIGN KEY(tipo_manutenzione_id) REFERENCES tipi_manutenzione(tipo_manutenzione_id) ON DELETE CASCADE
        )
    """))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS tag_automezzi (
            tag_id {DB_PK},
            nome TEXT UNIQUE NOT NULL,
            colore TEXT DEFAULT '#0d6efd',
            descrizione TEXT
        )
    """))

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS automezzi_tag (
            automezzo_id INTEGER NOT NULL,
            tag_id INTEGER NOT NULL,
            PRIMARY KEY(automezzo_id, tag_id),
            FOREIGN KEY(automezzo_id) REFERENCES automezzi(automezzo_id) ON DELETE CASCADE,
            FOREIGN KEY(tag_id) REFERENCES tag_automezzi(tag_id) ON DELETE CASCADE
        )
    """))

    count_tag = conn.execute(text("SELECT COUNT(*) FROM tag_automezzi")).scalar() or 0
    if count_tag == 0:
        default_tags = [
            ("Pool", "#0d6efd", "Veicolo a disposizione del personale per trasferte ed uso comune"),
            ("Sostitutiva", "#ffc107", "Veicolo di cortesia o sostitutivo"),
            ("Uso Esclusivo", "#198754", "Veicolo assegnato in via esclusiva ad una figura specifica"),
            ("Dirigenziale", "#6f42c1", "Veicolo ad uso direzionale/management"),
            ("Elettrico", "#20c997", "Veicolo con alimentazione 100% elettrica")
        ]
        for t_nome, t_col, t_desc in default_tags:
            conn.execute(text("""
                INSERT INTO tag_automezzi (nome, colore, descrizione)
                VALUES (:nome, :colore, :desc)
            """), {"nome": t_nome, "colore": t_col, "desc": t_desc})
    
    # Check if empty to seed initial data for marche
    count_marche = conn.execute(text("SELECT COUNT(*) FROM marche_automezzi")).scalar() or 0
    if count_marche == 0:
        marche_default = ["Fiat", "Tesla", "Audi", "Jeep", "Ford", "Toyota", "Renault", "Volkswagen", "BMW", "Mercedes-Benz", "Peugeot", "Opel"]
        for m in marche_default:
            exists = conn.execute(text("SELECT COUNT(*) FROM marche_automezzi WHERE nome = :nome"), {"nome": m}).scalar()
            if not exists:
                conn.execute(text("INSERT INTO marche_automezzi(nome) VALUES (:nome)"), {"nome": m})
            
    # Check if empty to seed initial data for automezzi
    count = conn.execute(text("SELECT COUNT(*) FROM automezzi")).scalar() or 0
    if count == 0:
        # Get some valid IDs for sedi, reparti and marche
        sede_ids = [r[0] for r in conn.execute(text("SELECT sede_id FROM sedi LIMIT 3")).all()]
        reparto_ids = [r[0] for r in conn.execute(text("SELECT reparto_id FROM reparti LIMIT 3")).all()]
        
        # Get matching brand ids for seed data
        fiat_id = conn.execute(text("SELECT marca_id FROM marche_automezzi WHERE nome = 'Fiat'")).scalar()
        tesla_id = conn.execute(text("SELECT marca_id FROM marche_automezzi WHERE nome = 'Tesla'")).scalar()
        audi_id = conn.execute(text("SELECT marca_id FROM marche_automezzi WHERE nome = 'Audi'")).scalar()
        jeep_id = conn.execute(text("SELECT marca_id FROM marche_automezzi WHERE nome = 'Jeep'")).scalar()
        
        fiat_id = fiat_id or 1
        tesla_id = tesla_id or 2
        audi_id = audi_id or 3
        jeep_id = jeep_id or 4
        
        s1 = sede_ids[0] if len(sede_ids) > 0 else None
        s2 = sede_ids[1] if len(sede_ids) > 1 else s1
        s3 = sede_ids[2] if len(sede_ids) > 2 else s1
        
        rep1 = reparto_ids[0] if len(reparto_ids) > 0 else None
        rep2 = reparto_ids[1] if len(reparto_ids) > 1 else rep1
        rep3 = reparto_ids[2] if len(reparto_ids) > 2 else rep1
        
        conn.execute(text("""
            INSERT INTO automezzi (targa, marca_id, modello, tipo, note, alimentazione, data_immatricolazione, proprieta, canone_noleggio, km_attuali, stato, sede_assegnata_id, sede_attuale_id, reparto_assegnato_id, fornitore, classe_euro)
            VALUES 
            ('GF345KK', :tesla, 'Model 3', 'auto', 'Aziendale Dirigenza', 'E', '2023-05-15', 'Noleggio', 450.00, 12500, 'Disponibile', :s1, :s1, :rep1, 'LeasePlan', 'Elettrico'),
            ('FN123XX', :audi, 'A4 Avant', 'auto', 'Assegnata commerciale', 'G', '2022-10-10', 'Noleggio', 580.00, 48000, 'In Uso', :s2, :s2, :rep2, 'Arval', 'Euro 6'),
            ('GE987YY', :fiat, '500 Hybrid', 'auto', 'Uso navetta sede', 'B', '2021-03-20', 'Proprietà', 0.00, 32000, 'Disponibile', :s3, :s3, :rep3, 'Concessionaria Fiat Torino', 'Euro 6'),
            ('GJ567ZZ', :jeep, 'Compass 4xe', 'auto', 'In dotazione reperibilità', 'G', '2022-06-01', 'Proprietà', 0.00, 19500, 'In Manutenzione', :s1, :s1, :rep1, 'Leasys', 'Euro 6')
        """), {
            "tesla": tesla_id, "audi": audi_id, "fiat": fiat_id, "jeep": jeep_id,
            "s1": s1, "s2": s2, "s3": s3, "rep1": rep1, "rep2": rep2, "rep3": rep3
        })


def registra_storico_km(conn, automezzo_id: int, km: int, sorgente: str, data_reg: str = None, user_id: int = None, note: str = None):
    if not data_reg:
        import datetime
        data_reg = datetime.date.today().isoformat()
    try:
        conn.execute(text("""
            INSERT INTO registro_km_automezzi (automezzo_id, data_registrazione, km, sorgente, user_id, note)
            VALUES (:aid, :dreg, :km, :sorg, :uid, :note)
        """), {
            "aid": automezzo_id,
            "dreg": data_reg,
            "km": km,
            "sorg": sorgente,
            "uid": user_id,
            "note": note
        })
        conn.execute(text("""
            UPDATE automezzi
            SET km_attuali = CASE WHEN :km > km_attuali THEN :km ELSE km_attuali END
            WHERE automezzo_id = :aid
        """), {"aid": automezzo_id, "km": km})
    except Exception as e:
        print(f"Error in registra_storico_km: {e}")


def _ensure_tag_tables(conn):
    try:
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS tag_automezzi (
                tag_id {DB_PK},
                nome TEXT UNIQUE NOT NULL,
                colore TEXT DEFAULT '#0d6efd',
                descrizione TEXT
            )
        """))
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS automezzi_tag (
                automezzo_id INTEGER NOT NULL,
                tag_id INTEGER NOT NULL,
                PRIMARY KEY(automezzo_id, tag_id),
                FOREIGN KEY(automezzo_id) REFERENCES automezzi(automezzo_id) ON DELETE CASCADE,
                FOREIGN KEY(tag_id) REFERENCES tag_automezzi(tag_id) ON DELETE CASCADE
            )
        """))
        count_tag = conn.execute(text("SELECT COUNT(*) FROM tag_automezzi")).scalar() or 0
        if count_tag == 0:
            default_tags = [
                ("Pool", "#0d6efd", "Veicolo a disposizione del personale per trasferte ed uso comune"),
                ("Sostitutiva", "#ffc107", "Veicolo di cortesia o sostitutivo"),
                ("Uso Esclusivo", "#198754", "Veicolo assegnato in via esclusiva ad una figura specifica"),
                ("Dirigenziale", "#6f42c1", "Veicolo ad uso direzionale/management"),
                ("Elettrico", "#20c997", "Veicolo con alimentazione 100% elettrica")
            ]
            for t_nome, t_col, t_desc in default_tags:
                conn.execute(text("""
                    INSERT INTO tag_automezzi (nome, colore, descrizione)
                    VALUES (:nome, :colore, :desc)
                """), {"nome": t_nome, "colore": t_col, "desc": t_desc})
    except Exception as e:
        print(f"Error in _ensure_tag_tables: {e}")


def _get_tags_map_for_automezzi(conn):
    try:
        _ensure_tag_tables(conn)
        rows = conn.execute(text("""
            SELECT at.automezzo_id, t.tag_id, t.nome, t.colore, t.descrizione
            FROM automezzi_tag at
            JOIN tag_automezzi t ON at.tag_id = t.tag_id
            ORDER BY t.nome
        """)).mappings().all()
        tags_map = {}
        for r in rows:
            aid = r["automezzo_id"]
            if aid not in tags_map:
                tags_map[aid] = []
            tags_map[aid].append(dict(r))
        return tags_map
    except Exception as e:
        print(f"Error in _get_tags_map_for_automezzi: {e}")
        return {}


def calcola_scadenza_noleggio(data_inizio_str: Optional[str], durata_anni: Optional[int]) -> Optional[str]:
    if not data_inizio_str or not durata_anni:
        return None
    try:
        durata = int(durata_anni)
        if durata <= 0:
            return None
        d = datetime.datetime.strptime(data_inizio_str.strip(), "%Y-%m-%d").date()
        try:
            scadenza = d.replace(year=d.year + durata)
        except ValueError:
            # Gestione del 29 febbraio in anno non bisestile
            scadenza = d.replace(year=d.year + durata, day=28)
        return scadenza.strftime("%Y-%m-%d")
    except Exception:
        return None


@router.get("/admin/automezzi/dislocazioni", response_class=HTMLResponse)
def page_dislocazioni(r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/")

    user_reparto_id = None
    with engine.connect() as conn:
        if user.get("ruolo") == "fleet_manager":
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()

        today_str = datetime.date.today().strftime("%Y-%m-%d")
        if user.get("ruolo") == "fleet_manager" and user_reparto_id is not None:
            automezzi = conn.execute(text("""
                SELECT a.*, 
                       m.nome as marca_nome,
                       s_ass.nome as sede_assegnata_nome, 
                       s_att.nome as sede_attuale_nome, 
                       r.nome as reparto_assegnato_nome,
                       (SELECT v.viaggio_id FROM viaggi_automezzi v 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_id,
                       (SELECT v.ora_partenza_effettiva FROM viaggi_automezzi v 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_partenza_effettiva
                FROM automezzi a
                JOIN marche_automezzi m ON a.marca_id = m.marca_id
                LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
                LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
                LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
                WHERE a.reparto_assegnato_id = :rep
                ORDER BY s_ass.nome, r.nome, a.targa
            """), {"rep": user_reparto_id, "today": today_str}).mappings().all()
        else:
            automezzi = conn.execute(text("""
                SELECT a.*, 
                       m.nome as marca_nome,
                       s_ass.nome as sede_assegnata_nome, 
                       s_att.nome as sede_attuale_nome, 
                       r.nome as reparto_assegnato_nome,
                       (SELECT v.viaggio_id FROM viaggi_automezzi v 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_id,
                       (SELECT v.ora_partenza_effettiva FROM viaggi_automezzi v 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_partenza_effettiva
                FROM automezzi a
                JOIN marche_automezzi m ON a.marca_id = m.marca_id
                LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
                LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
                LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
                ORDER BY s_ass.nome, r.nome, a.targa
            """), {"today": today_str}).mappings().all()

        marche = conn.execute(text("SELECT * FROM marche_automezzi ORDER BY nome")).mappings().all()
        sedi = conn.execute(text("SELECT * FROM sedi ORDER BY nome")).mappings().all()
        reparti = conn.execute(text("SELECT * FROM reparti ORDER BY nome")).mappings().all()
        tipi_manutenzione = conn.execute(text("SELECT * FROM tipi_manutenzione ORDER BY nome")).mappings().all()
        all_tags = [dict(t) for t in conn.execute(text("SELECT * FROM tag_automezzi ORDER BY nome")).mappings().all()]
        tags_map = _get_tags_map_for_automezzi(conn)

    sedi_map = {}
    servizi_map = {}

    totale_veicoli = len(automezzi)
    totale_disponibili = 0
    totale_in_uso = 0
    totale_in_manutenzione = 0

    for a_raw in automezzi:
        a = dict(a_raw)
        a["tags"] = tags_map.get(a["automezzo_id"], [])
        a["tag_ids"] = [t["tag_id"] for t in a["tags"]]

        stato = (a.get("stato") or "").strip().lower()
        has_active_trip = bool(a.get("active_viaggio_id"))
        is_trip_started = bool(a.get("active_viaggio_partenza_effettiva"))

        if stato == "in manutenzione":
            totale_in_manutenzione += 1
            stato_effettivo = "in manutenzione"
        elif stato == "in uso" or is_trip_started or has_active_trip:
            totale_in_uso += 1
            stato_effettivo = "in uso"
        elif stato == "eliminazione":
            stato_effettivo = "eliminazione"
        else:
            totale_disponibili += 1
            stato_effettivo = "disponibile"

        sede_nome = a.get("sede_assegnata_nome") or "Sede Non Assegnata"
        if sede_nome not in sedi_map:
            sedi_map[sede_nome] = {
                "nome": sede_nome,
                "veicoli": [],
                "totale_auto": 0,
                "disponibili": 0,
                "in_uso": 0,
                "in_manutenzione": 0
            }
        sedi_map[sede_nome]["veicoli"].append(a)
        sedi_map[sede_nome]["totale_auto"] += 1
        if stato_effettivo == "disponibile":
            sedi_map[sede_nome]["disponibili"] += 1
        elif stato_effettivo == "in uso":
            sedi_map[sede_nome]["in_uso"] += 1
        elif stato_effettivo == "in manutenzione":
            sedi_map[sede_nome]["in_manutenzione"] += 1

        servizio_nome = a.get("reparto_assegnato_nome") or "Servizio Non Assegnato"
        if servizio_nome not in servizi_map:
            servizi_map[servizio_nome] = {
                "nome": servizio_nome,
                "veicoli": [],
                "totale_auto": 0,
                "disponibili": 0,
                "in_uso": 0,
                "in_manutenzione": 0
            }
        servizi_map[servizio_nome]["veicoli"].append(a)
        servizi_map[servizio_nome]["totale_auto"] += 1
        if stato_effettivo == "disponibile":
            servizi_map[servizio_nome]["disponibili"] += 1
        elif stato_effettivo == "in uso":
            servizi_map[servizio_nome]["in_uso"] += 1
        elif stato_effettivo == "in manutenzione":
            servizi_map[servizio_nome]["in_manutenzione"] += 1

    elenco_sedi = sorted(list(sedi_map.values()), key=lambda x: x["nome"])
    elenco_servizi = sorted(list(servizi_map.values()), key=lambda x: x["nome"])

    # Elenco completo per la terza vista non raggruppata
    automezzi_completi = []
    oggi = datetime.date.today()
    for a_raw in automezzi:
        a = dict(a_raw)
        a["tags"] = tags_map.get(a["automezzo_id"], [])
        a["tag_ids"] = [t["tag_id"] for t in a["tags"]]

        stato = (a.get("stato") or "").strip().lower()
        has_active_trip = bool(a.get("active_viaggio_id"))
        is_trip_started = bool(a.get("active_viaggio_partenza_effettiva"))
        if stato == "in manutenzione":
            stato_eff = "in manutenzione"
        elif stato == "in uso" or is_trip_started or has_active_trip:
            stato_eff = "in uso"
        elif stato == "eliminazione":
            stato_eff = "eliminazione"
        else:
            stato_eff = "disponibile"
        a["stato_effettivo"] = stato_eff

        giorni_rim = None
        stato_scad = "non_definito"
        if (a.get("proprieta") or "").strip().lower() == "noleggio":
            d_scad_str = a.get("data_scadenza_noleggio")
            if d_scad_str:
                try:
                    d_scad = datetime.datetime.strptime(d_scad_str, "%Y-%m-%d").date()
                    giorni_rim = (d_scad - oggi).days
                    if giorni_rim < 0:
                        stato_scad = "scaduto"
                    elif giorni_rim <= 90:
                        stato_scad = "in_scadenza"
                    else:
                        stato_scad = "regolare"
                except Exception:
                    stato_scad = "non_definito"
        a["giorni_rimanenti_scadenza"] = giorni_rim
        a["stato_scadenza"] = stato_scad
        automezzi_completi.append(a)

    # Elenco automezzi considerati per il pooling e conteggi disponibilità
    automezzi_pooling = []
    totale_pooling_disponibili = 0
    totale_pooling_esclusi = 0
    for a in automezzi_completi:
        a["escluso_prenotazione"] = int(a.get("escluso_prenotazione") or 0)
        # Escludi veicoli impostati in stato Eliminazione
        if (a.get("stato") or "").strip().lower() != "eliminazione":
            if a["escluso_prenotazione"] == 1:
                totale_pooling_esclusi += 1
            else:
                totale_pooling_disponibili += 1
            automezzi_pooling.append(a)

    stats = {
        "totale_veicoli": totale_veicoli,
        "totale_sedi": len(elenco_sedi),
        "totale_servizi": len(elenco_servizi),
        "totale_disponibili": totale_disponibili,
        "totale_in_uso": totale_in_uso,
        "totale_in_manutenzione": totale_in_manutenzione,
        "totale_pooling": len(automezzi_pooling),
        "totale_pooling_disponibili": totale_pooling_disponibili,
        "totale_pooling_esclusi": totale_pooling_esclusi
    }

    return templates.TemplateResponse(r, "admin_automezzi_dislocazioni.html", {
        "request": r, "cfg": CFG, "user": user,
        "elenco_sedi": elenco_sedi,
        "elenco_servizi": elenco_servizi,
        "automezzi_completi": automezzi_completi,
        "automezzi_pooling": automezzi_pooling,
        "stats": stats,
        "marche": marche,
        "sedi": sedi,
        "reparti": reparti,
        "tipi_manutenzione": tipi_manutenzione,
        "all_tags": all_tags,
        "user_reparto_id": user_reparto_id
    })

@router.get("/admin/automezzi")
def list_automezzi():
    return RedirectResponse(url="/admin/automezzi/dislocazioni", status_code=302)

@router.get("/admin/automezzi/esporta/csv")
def export_automezzi_csv(r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/")

    user_reparto_id = None
    with engine.connect() as conn:
        if user.get("ruolo") == "fleet_manager":
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()

        if user.get("ruolo") == "fleet_manager" and user_reparto_id is not None:
            automezzi = conn.execute(text("""
                SELECT a.*, 
                       m.nome as marca_nome,
                       s_ass.nome as sede_assegnata_nome, 
                       s_att.nome as sede_attuale_nome, 
                       r.nome as reparto_assegnato_nome
                FROM automezzi a
                JOIN marche_automezzi m ON a.marca_id = m.marca_id
                LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
                LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
                LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
                WHERE a.reparto_assegnato_id = :rep
                ORDER BY a.automezzo_id DESC
            """), {"rep": user_reparto_id}).mappings().all()
        else:
            automezzi = conn.execute(text("""
                SELECT a.*, 
                       m.nome as marca_nome,
                       s_ass.nome as sede_assegnata_nome, 
                       s_att.nome as sede_attuale_nome, 
                       r.nome as reparto_assegnato_nome
                FROM automezzi a
                JOIN marche_automezzi m ON a.marca_id = m.marca_id
                LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
                LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
                LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
                ORDER BY a.automezzo_id DESC
            """)).mappings().all()

    output = io.StringIO()
    output.write('\ufeff')
    writer = csv.writer(output, delimiter=';')

    writer.writerow([
        "ID", "Targa", "Marca", "Modello", "Tipo", "Note", "Alimentazione",
        "Km Attuali", "Classe Euro", "Data Immatricolazione", "Proprietà",
        "Società Noleggio / Fornitore", "Canone Noleggio (€)", "Data Inizio Noleggio",
        "Durata Noleggio (Anni)", "Data Scadenza Noleggio",
        "Sede Assegnata", "Sede Attuale", "Reparto Assegnato", "Stato", "Escluso Prenotazione"
    ])

    for v in automezzi:
        v_dict = dict(v)
        tipo_str = "Auto" if v_dict.get("tipo") == "auto" else "Furgone" if v_dict.get("tipo") == "furgone" else (v_dict.get("tipo") or "")
        escluso_str = "Escluso" if v_dict.get("escluso_prenotazione") == 1 else "Abilitato"
        
        writer.writerow([
            v_dict.get("automezzo_id", ""),
            v_dict.get("targa", ""),
            v_dict.get("marca_nome", ""),
            v_dict.get("modello", ""),
            tipo_str,
            v_dict.get("note", "") or "",
            v_dict.get("alimentazione", "") or "",
            v_dict.get("km_attuali", 0) or 0,
            v_dict.get("classe_euro", "") or "",
            v_dict.get("data_immatricolazione", "") or "",
            v_dict.get("proprieta", "") or "",
            v_dict.get("fornitore", "") or v_dict.get("societa_noleggio", "") or "",
            v_dict.get("canone_noleggio", 0) or 0,
            v_dict.get("data_inizio_noleggio", "") or "",
            v_dict.get("durata_noleggio_anni", 0) or 0,
            v_dict.get("data_scadenza_noleggio", "") or "",
            v_dict.get("sede_assegnata_nome", "") or "",
            v_dict.get("sede_attuale_nome", "") or "",
            v_dict.get("reparto_assegnato_nome", "") or "",
            v_dict.get("stato", "") or "",
            escluso_str
        ])

    today_str = datetime.date.today().strftime("%Y%m%d")
    filename = f"automezzi_{today_str}.csv"
    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@router.get("/admin/automezzi/noleggi", response_class=HTMLResponse)
def page_scadenziario_noleggi(
    r: Request,
    q: Optional[str] = None,
    stato: Optional[str] = None,
    sede_id: Optional[int] = None,
    reparto_id: Optional[int] = None,
    sort_by: Optional[str] = "scadenza",
    sort_dir: Optional[str] = "asc"
):
    if "user" not in r.session:
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/admin/automezzi/dislocazioni?error=Accesso+riservato+ad+Amministratori+e+Global+Fleet+Manager")

    oggi = datetime.date.today()
    q_str = (q or "").strip().lower()
    stato_filter = (stato or "").strip()

    with engine.connect() as conn:
        automezzi_raw = conn.execute(text("""
            SELECT a.*, 
                   m.nome as marca_nome,
                   s_ass.nome as sede_assegnata_nome, 
                   s_att.nome as sede_attuale_nome, 
                   r.nome as reparto_assegnato_nome
            FROM automezzi a
            JOIN marche_automezzi m ON a.marca_id = m.marca_id
            LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
            LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
            LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
            WHERE a.proprieta = 'Noleggio'
            ORDER BY a.targa ASC
        """)).mappings().all()

        sedi = conn.execute(text("""
            SELECT s.sede_id, s.nome, c.nome AS comune_nome
            FROM sedi s
            LEFT JOIN comuni c ON s.comune_id = c.comune_id
            ORDER BY CASE WHEN c.nome IS NULL OR c.nome = '' THEN 1 ELSE 0 END, c.nome ASC, s.nome ASC
        """)).mappings().all()
        reparti = conn.execute(text("SELECT reparto_id, nome FROM reparti ORDER BY nome")).mappings().all()
        marche = conn.execute(text("SELECT marca_id, nome FROM marche_automezzi ORDER BY nome")).mappings().all()
        all_tags = [dict(t) for t in conn.execute(text("SELECT * FROM tag_automezzi ORDER BY nome")).mappings().all()]
        tags_map = _get_tags_map_for_automezzi(conn)

    all_noleggi = []
    totale_spesa_mensile = 0.0

    for row in automezzi_raw:
        item = dict(row)
        item["tags"] = tags_map.get(item["automezzo_id"], [])
        item["tag_ids"] = [t["tag_id"] for t in item["tags"]]
        canone = float(item.get("canone_noleggio") or 0.0)
        item["canone_noleggio_val"] = canone
        totale_spesa_mensile += canone

        # Calcolo o riallineamento data di scadenza
        d_scad_str = item.get("data_scadenza_noleggio")
        d_ini_str = item.get("data_inizio_noleggio")
        dur_anni = item.get("durata_noleggio_anni")

        if not d_scad_str and d_ini_str and dur_anni:
            d_scad_str = calcola_scadenza_noleggio(d_ini_str, dur_anni)
            item["data_scadenza_noleggio"] = d_scad_str

        giorni_rim = None
        stato_scad = "Non Definito"
        stato_badge = "secondary"
        tempo_label = "Date non specificate"

        if d_scad_str:
            try:
                d_scad = datetime.datetime.strptime(d_scad_str.strip(), "%Y-%m-%d").date()
                giorni_rim = (d_scad - oggi).days
                if giorni_rim < 0:
                    stato_scad = "Scaduto"
                    stato_badge = "danger"
                    giorni_fa = abs(giorni_rim)
                    tempo_label = f"Scaduto da {giorni_fa} {'giorno' if giorni_fa == 1 else 'giorni'}"
                elif giorni_rim <= 90:
                    stato_scad = "In Scadenza"
                    stato_badge = "warning"
                    tempo_label = f"Scade tra {giorni_rim} {'giorno' if giorni_rim == 1 else 'giorni'}"
                else:
                    stato_scad = "Regolare"
                    stato_badge = "success"
                    if giorni_rim >= 365:
                        anni = round(giorni_rim / 365.25, 1)
                        tempo_label = f"Scade tra {anni} anni ({giorni_rim} gg)"
                    else:
                        mesi = max(1, round(giorni_rim / 30.4))
                        tempo_label = f"Scade tra ~{mesi} mesi ({giorni_rim} gg)"
            except Exception:
                stato_scad = "Non Definito"
                stato_badge = "secondary"
                tempo_label = "Data non valida"

        item["giorni_rimanenti"] = giorni_rim
        item["stato_scadenza"] = stato_scad
        item["stato_badge"] = stato_badge
        item["tempo_label"] = tempo_label

        all_noleggi.append(item)

    # Calcolo KPI prima del filtraggio
    totale_noleggi = len(all_noleggi)
    totale_regolari = sum(1 for v in all_noleggi if v["stato_scadenza"] == "Regolare")
    totale_in_scadenza = sum(1 for v in all_noleggi if v["stato_scadenza"] == "In Scadenza")
    totale_scaduti = sum(1 for v in all_noleggi if v["stato_scadenza"] == "Scaduto")
    totale_non_definiti = sum(1 for v in all_noleggi if v["stato_scadenza"] == "Non Definito")
    totale_spesa_annua = totale_spesa_mensile * 12

    # Applicazione filtri
    filtered = []
    for v in all_noleggi:
        if q_str:
            targa_norm = (v.get("targa") or "").lower().replace(" ", "").replace("-", "")
            q_norm = q_str.replace(" ", "").replace("-", "")
            marca_mod = f"{v.get('marca_nome', '')} {v.get('modello', '')}".lower()
            fornitore = (v.get("fornitore") or "").lower()
            note = (v.get("note") or "").lower()
            if q_norm not in targa_norm and q_str not in marca_mod and q_str not in fornitore and q_str not in note:
                continue

        if stato_filter and v["stato_scadenza"] != stato_filter:
            continue

        if sede_id and v.get("sede_assegnata_id") != sede_id and v.get("sede_attuale_id") != sede_id:
            continue

        if reparto_id and v.get("reparto_assegnato_id") != reparto_id:
            continue

        filtered.append(v)

    # Ordinamento
    reverse_sort = (sort_dir.lower() == "desc") if sort_dir else False
    if sort_by == "scadenza":
        filtered.sort(
            key=lambda x: (x.get("giorni_rimanenti") is None, x.get("giorni_rimanenti") if x.get("giorni_rimanenti") is not None else 999999),
            reverse=reverse_sort
        )
    elif sort_by == "canone":
        filtered.sort(key=lambda x: x.get("canone_noleggio_val", 0.0), reverse=reverse_sort)
    elif sort_by == "targa":
        filtered.sort(key=lambda x: (x.get("targa") or "").lower(), reverse=reverse_sort)
    elif sort_by == "veicolo":
        filtered.sort(key=lambda x: f"{x.get('marca_nome', '')} {x.get('modello', '')}".lower(), reverse=reverse_sort)
    elif sort_by == "fornitore":
        filtered.sort(key=lambda x: (x.get("fornitore") or "").lower(), reverse=reverse_sort)

    stats = {
        "totale_noleggi": totale_noleggi,
        "totale_regolari": totale_regolari,
        "totale_in_scadenza": totale_in_scadenza,
        "totale_scaduti": totale_scaduti,
        "totale_non_definiti": totale_non_definiti,
        "totale_spesa_mensile": totale_spesa_mensile,
        "totale_spesa_annua": totale_spesa_annua
    }

    return templates.TemplateResponse(r, "admin_automezzi_scadenziario_noleggi.html", {
        "request": r,
        "cfg": CFG,
        "user": user,
        "veicoli": filtered,
        "stats": stats,
        "sedi": sedi,
        "reparti": reparti,
        "marche": marche,
        "all_tags": all_tags,
        "filters": {
            "q": q or "",
            "stato": stato or "",
            "sede_id": sede_id,
            "reparto_id": reparto_id,
            "sort_by": sort_by or "scadenza",
            "sort_dir": sort_dir or "asc"
        }
    })


@router.get("/admin/automezzi/noleggi/esporta/csv")
def export_scadenziario_noleggi_csv(
    r: Request,
    q: Optional[str] = None,
    stato: Optional[str] = None,
    sede_id: Optional[int] = None,
    reparto_id: Optional[int] = None
):
    if "user" not in r.session:
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/admin/automezzi/dislocazioni")

    oggi = datetime.date.today()
    q_str = (q or "").strip().lower()
    stato_filter = (stato or "").strip()

    with engine.connect() as conn:
        automezzi_raw = conn.execute(text("""
            SELECT a.*, 
                   m.nome as marca_nome,
                   s_ass.nome as sede_assegnata_nome, 
                   s_att.nome as sede_attuale_nome, 
                   r.nome as reparto_assegnato_nome
            FROM automezzi a
            JOIN marche_automezzi m ON a.marca_id = m.marca_id
            LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
            LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
            LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
            WHERE a.proprieta = 'Noleggio'
            ORDER BY a.targa ASC
        """)).mappings().all()

    output = io.StringIO()
    output.write('\ufeff')
    writer = csv.writer(output, delimiter=';')

    writer.writerow([
        "Targa", "Marca", "Modello", "Tipo", "Sede Assegnata", "Sede Attuale", "Reparto Assegnato",
        "Società Noleggio / Fornitore", "Canone Noleggio (€/mese)", "Data Inizio Noleggio",
        "Durata (Anni)", "Data Scadenza Noleggio", "Giorni Rimanenti", "Stato Scadenza", "Km Attuali", "Note"
    ])

    for row in automezzi_raw:
        v = dict(row)
        d_scad_str = v.get("data_scadenza_noleggio")
        d_ini_str = v.get("data_inizio_noleggio")
        dur_anni = v.get("durata_noleggio_anni")

        if not d_scad_str and d_ini_str and dur_anni:
            d_scad_str = calcola_scadenza_noleggio(d_ini_str, dur_anni)

        giorni_rim = None
        stato_scad = "Non Definito"

        if d_scad_str:
            try:
                d_scad = datetime.datetime.strptime(d_scad_str.strip(), "%Y-%m-%d").date()
                giorni_rim = (d_scad - oggi).days
                if giorni_rim < 0:
                    stato_scad = "Scaduto"
                elif giorni_rim <= 90:
                    stato_scad = "In Scadenza"
                else:
                    stato_scad = "Regolare"
            except Exception:
                stato_scad = "Non Definito"

        if q_str:
            targa_norm = (v.get("targa") or "").lower().replace(" ", "").replace("-", "")
            q_norm = q_str.replace(" ", "").replace("-", "")
            marca_mod = f"{v.get('marca_nome', '')} {v.get('modello', '')}".lower()
            fornitore = (v.get("fornitore") or "").lower()
            if q_norm not in targa_norm and q_str not in marca_mod and q_str not in fornitore:
                continue

        if stato_filter and stato_scad != stato_filter:
            continue

        if sede_id and v.get("sede_assegnata_id") != sede_id and v.get("sede_attuale_id") != sede_id:
            continue

        if reparto_id and v.get("reparto_assegnato_id") != reparto_id:
            continue

        tipo_str = "Auto" if v.get("tipo") == "auto" else "Furgone" if v.get("tipo") == "furgone" else (v.get("tipo") or "")

        writer.writerow([
            v.get("targa", ""),
            v.get("marca_nome", ""),
            v.get("modello", ""),
            tipo_str,
            v.get("sede_assegnata_nome", "") or "",
            v.get("sede_attuale_nome", "") or "",
            v.get("reparto_assegnato_nome", "") or "",
            v.get("fornitore", "") or "",
            v.get("canone_noleggio", 0) or 0,
            v.get("data_inizio_noleggio", "") or "",
            v.get("durata_noleggio_anni", 0) or "",
            d_scad_str or "",
            giorni_rim if giorni_rim is not None else "",
            stato_scad,
            v.get("km_attuali", 0) or 0,
            v.get("note", "") or ""
        ])

    today_str = datetime.date.today().strftime("%Y%m%d")
    filename = f"scadenziario_noleggi_{today_str}.csv"
    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@router.post("/veicolo/nuovo")
async def add_vehicle(
    r: Request,
    targa: str = Form(...),
    marca_id: int = Form(...),
    modello: str = Form(...),
    tipo: str = Form(...),
    note: str = Form(None),
    alimentazione: str = Form(None),
    data_immatricolazione: str = Form(None),
    proprieta: str = Form(None),
    canone_noleggio: float = Form(0.0),
    data_inizio_noleggio: str = Form(None),
    durata_noleggio_anni: int = Form(None),
    km_attuali: int = Form(0),
    stato: str = Form("Disponibile"),
    sede_assegnata_id: int = Form(None),
    sede_attuale_id: int = Form(None),
    reparto_assegnato_id: int = Form(None),
    fornitore: str = Form(None),
    classe_euro: str = Form(None),
    tipi_manutenzione_ids: list[int] = Form(None),
    tag_ids: list[int] = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/admin/automezzi/dislocazioni?error=Solo+i+Global+Fleet+Manager+possono+inserire+nuovi+veicoli", status_code=303)
        
    clean_targa = targa.strip().upper()
    norm_targa = clean_targa.replace(" ", "").replace("-", "")

    clean_data_inizio_noleggio = None
    clean_durata_noleggio = 0
    data_scad_noleggio = None
    if proprieta == "Noleggio":
        clean_data_inizio_noleggio = data_inizio_noleggio.strip() if data_inizio_noleggio and isinstance(data_inizio_noleggio, str) and data_inizio_noleggio.strip() else None
        try:
            clean_durata_noleggio = int(durata_noleggio_anni) if durata_noleggio_anni and int(durata_noleggio_anni) > 0 else 0
        except (ValueError, TypeError):
            clean_durata_noleggio = 0
        data_scad_noleggio = calcola_scadenza_noleggio(clean_data_inizio_noleggio, clean_durata_noleggio)
    else:
        canone_noleggio = 0.0

    clean_sede_ass = sede_assegnata_id if isinstance(sede_assegnata_id, int) else None
    clean_sede_att = sede_attuale_id if isinstance(sede_attuale_id, int) else clean_sede_ass
    clean_rep_ass = reparto_assegnato_id if isinstance(reparto_assegnato_id, int) else None

    try:
        clean_canone = float(canone_noleggio) if canone_noleggio else 0.0
    except (ValueError, TypeError):
        clean_canone = 0.0

    try:
        clean_km = int(km_attuali) if km_attuali else 0
    except (ValueError, TypeError):
        clean_km = 0

    with engine.begin() as conn:
        # Duplicate targa check before inserting
        dup = conn.execute(text("""
            SELECT automezzo_id FROM automezzi
            WHERE UPPER(REPLACE(REPLACE(targa, ' ', ''), '-', '')) = :targa
        """), {"targa": norm_targa}).scalar()
        if dup:
            return RedirectResponse(url=f"/admin/automezzi/dislocazioni?error=Impossibile+creare+il+veicolo:+la+targa+{clean_targa}+è+già+presente+in+archivio", status_code=303)

        try:
            conn.execute(text("""
                INSERT INTO automezzi (
                    targa, marca_id, modello, tipo, note, alimentazione, data_immatricolazione, 
                    proprieta, canone_noleggio, data_inizio_noleggio, durata_noleggio_anni, data_scadenza_noleggio,
                    km_attuali, stato, 
                    sede_assegnata_id, sede_attuale_id, reparto_assegnato_id,
                    fornitore, classe_euro
                ) VALUES (
                    :targa, :marca_id, :modello, :tipo, :note, :alimentazione, :data_immatricolazione, 
                    :proprieta, :canone_noleggio, :data_inizio_noleggio, :durata_noleggio_anni, :data_scadenza_noleggio,
                    :km_attuali, :stato, 
                    :sede_assegnata_id, :sede_attuale_id, :reparto_assegnato_id,
                    :fornitore, :classe_euro
                )
            """), {
                "targa": clean_targa,
                "marca_id": marca_id,
                "modello": modello.strip() if isinstance(modello, str) else str(modello),
                "tipo": tipo if isinstance(tipo, str) else "Auto",
                "note": note.strip() if note and isinstance(note, str) else None,
                "alimentazione": alimentazione.strip() if alimentazione and isinstance(alimentazione, str) else None,
                "data_immatricolazione": data_immatricolazione if data_immatricolazione and isinstance(data_immatricolazione, str) else None,
                "proprieta": proprieta if isinstance(proprieta, str) else "Proprietà",
                "canone_noleggio": clean_canone,
                "data_inizio_noleggio": clean_data_inizio_noleggio,
                "durata_noleggio_anni": clean_durata_noleggio,
                "data_scadenza_noleggio": data_scad_noleggio,
                "km_attuali": clean_km,
                "stato": stato if isinstance(stato, str) else "Disponibile",
                "sede_assegnata_id": clean_sede_ass,
                "sede_attuale_id": clean_sede_att,
                "reparto_assegnato_id": clean_rep_ass,
                "fornitore": fornitore.strip() if fornitore and isinstance(fornitore, str) else None,
                "classe_euro": classe_euro.strip() if classe_euro and isinstance(classe_euro, str) else None
            })
        except IntegrityError:
            return RedirectResponse(url=f"/admin/automezzi/dislocazioni?error=Attenzione:+la+targa+{clean_targa}+è+già+presente+in+archivio", status_code=303)
        
        # Save associated maintenance types
        new_id = get_last_inserted_id(conn)
        registra_storico_km(conn, new_id, km_attuali, "Manuale", user_id=user.get("id"), note="Inserimento Veicolo Iniziale")

        if tipi_manutenzione_ids and isinstance(tipi_manutenzione_ids, (list, tuple)):
            form_data = await r.form()
            for tid in tipi_manutenzione_ids:
                d_inizio = form_data.get(f"data_inizio_{tid}")
                km_part = form_data.get(f"km_partenza_{tid}")
                
                din = d_inizio if d_inizio else None
                kmp = int(km_part) if km_part else None
                
                conn.execute(text("""
                    INSERT INTO automezzi_tipi_manutenzione (automezzo_id, tipo_manutenzione_id, data_inizio_calcolo, km_partenza_calcolo)
                    VALUES (:aid, :tid, :din, :kmp)
                """), {"aid": new_id, "tid": int(tid), "din": din, "kmp": kmp})

        # Save associated tags
        if tag_ids and isinstance(tag_ids, (list, tuple)):
            for tid in tag_ids:
                try:
                    conn.execute(text("INSERT INTO automezzi_tag (automezzo_id, tag_id) VALUES (:aid, :tid)"), {"aid": new_id, "tid": int(tid)})
                except Exception:
                    pass
                
    return RedirectResponse(url="/admin/automezzi/dislocazioni", status_code=303)

@router.post("/veicolo/modifica/{id}")
async def edit_vehicle(
    id: int,
    r: Request,
    targa: str = Form(...),
    marca_id: int = Form(...),
    modello: str = Form(...),
    tipo: str = Form(...),
    note: str = Form(None),
    alimentazione: str = Form(None),
    data_immatricolazione: str = Form(None),
    proprieta: str = Form(None),
    canone_noleggio: float = Form(0.0),
    data_inizio_noleggio: str = Form(None),
    durata_noleggio_anni: int = Form(None),
    km_attuali: int = Form(0),
    stato: str = Form(...),
    sede_assegnata_id: int = Form(None),
    sede_attuale_id: int = Form(None),
    reparto_assegnato_id: int = Form(None),
    fornitore: str = Form(None),
    classe_euro: str = Form(None),
    escluso_prenotazione: int = Form(0),
    tipi_manutenzione_ids: list[int] = Form(None),
    tag_ids: list[int] = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    clean_targa = targa.strip().upper()
    norm_targa = clean_targa.replace(" ", "").replace("-", "")

    clean_data_inizio_noleggio = None
    clean_durata_noleggio = 0
    data_scad_noleggio = None
    if proprieta == "Noleggio":
        clean_data_inizio_noleggio = data_inizio_noleggio.strip() if data_inizio_noleggio and data_inizio_noleggio.strip() else None
        clean_durata_noleggio = int(durata_noleggio_anni) if durata_noleggio_anni and int(durata_noleggio_anni) > 0 else 0
        data_scad_noleggio = calcola_scadenza_noleggio(clean_data_inizio_noleggio, clean_durata_noleggio)
    else:
        canone_noleggio = 0.0

    with engine.begin() as conn:
        if user.get("ruolo") == "fleet_manager":
            user_rep_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            target_rep = conn.execute(text("SELECT reparto_assegnato_id FROM automezzi WHERE automezzo_id = :id"), {"id": id}).scalar()
            if target_rep != user_rep_id:
                return RedirectResponse(url="/admin/automezzi/dislocazioni?error=Non+hai+i+permessi+per+modificare+questo+veicolo", status_code=303)
            if user_rep_id:
                reparto_assegnato_id = user_rep_id

        # Duplicate targa check before updating
        dup = conn.execute(text("""
            SELECT automezzo_id FROM automezzi
            WHERE UPPER(REPLACE(REPLACE(targa, ' ', ''), '-', '')) = :targa
              AND automezzo_id != :id
        """), {"targa": norm_targa, "id": id}).scalar()
        if dup:
            return RedirectResponse(url=f"/admin/automezzi/dislocazioni?error=Impossibile+salvare:+la+targa+{clean_targa}+appartiene+già+ad+un+altro+veicolo+in+archivio", status_code=303)

        old_km = conn.execute(text("SELECT km_attuali FROM automezzi WHERE automezzo_id = :id"), {"id": id}).scalar() or 0

        try:
            conn.execute(text("""
                UPDATE automezzi SET
                    targa = :targa,
                    marca_id = :marca_id,
                    modello = :modello,
                    tipo = :tipo,
                    note = :note,
                    alimentazione = :alimentazione,
                    data_immatricolazione = :data_immatricolazione,
                    proprieta = :proprieta,
                    canone_noleggio = :canone_noleggio,
                    data_inizio_noleggio = :data_inizio_noleggio,
                    durata_noleggio_anni = :durata_noleggio_anni,
                    data_scadenza_noleggio = :data_scadenza_noleggio,
                    km_attuali = :km_attuali,
                    stato = :stato,
                    sede_assegnata_id = :sede_assegnata_id,
                    sede_attuale_id = :sede_attuale_id,
                    reparto_assegnato_id = :reparto_assegnato_id,
                    fornitore = :fornitore,
                    classe_euro = :classe_euro,
                    escluso_prenotazione = :escluso_prenotazione
                WHERE automezzo_id = :id
            """), {
                "id": id,
                "targa": clean_targa,
                "marca_id": marca_id,
                "modello": modello.strip() if isinstance(modello, str) else str(modello),
                "tipo": tipo if isinstance(tipo, str) else "Auto",
                "note": note.strip() if note and isinstance(note, str) else None,
                "alimentazione": alimentazione.strip() if alimentazione and isinstance(alimentazione, str) else None,
                "data_immatricolazione": data_immatricolazione if data_immatricolazione and isinstance(data_immatricolazione, str) else None,
                "proprieta": proprieta if isinstance(proprieta, str) else "Proprietà",
                "canone_noleggio": float(canone_noleggio) if str(canone_noleggio).replace('.', '', 1).isdigit() else 0.0,
                "data_inizio_noleggio": clean_data_inizio_noleggio,
                "durata_noleggio_anni": clean_durata_noleggio,
                "data_scadenza_noleggio": data_scad_noleggio,
                "km_attuali": int(km_attuali) if str(km_attuali).isdigit() else 0,
                "stato": stato if isinstance(stato, str) else "Disponibile",
                "sede_assegnata_id": sede_assegnata_id if isinstance(sede_assegnata_id, int) else None,
                "sede_attuale_id": (sede_attuale_id if isinstance(sede_attuale_id, int) else None) or (sede_assegnata_id if isinstance(sede_assegnata_id, int) else None),
                "reparto_assegnato_id": reparto_assegnato_id if isinstance(reparto_assegnato_id, int) else None,
                "fornitore": fornitore.strip() if fornitore and isinstance(fornitore, str) else None,
                "classe_euro": classe_euro.strip() if classe_euro and isinstance(classe_euro, str) else None,
                "escluso_prenotazione": int(escluso_prenotazione) if escluso_prenotazione is not None else 0
            })
        except IntegrityError:
            return RedirectResponse(url=f"/admin/automezzi?error=Impossibile+salvare:+la+targa+{clean_targa}+appartiene+già+ad+un+altro+veicolo+in+archivio", status_code=303)
        
        if km_attuali != old_km:
            registra_storico_km(conn, id, km_attuali, "Manuale", user_id=user.get("id"), note="Aggiornamento manuale in anagrafica")

        # Sync associated maintenance types
        old_assoc = {
            row["tipo_manutenzione_id"]: dict(row)
            for row in conn.execute(text(
                "SELECT * FROM automezzi_tipi_manutenzione WHERE automezzo_id = :id"
            ), {"id": id}).mappings().all()
        }

        conn.execute(text("DELETE FROM automezzi_tipi_manutenzione WHERE automezzo_id = :id"), {"id": id})
        if tipi_manutenzione_ids and isinstance(tipi_manutenzione_ids, (list, tuple)):
            form_data = await r.form()
            for tid in tipi_manutenzione_ids:
                d_inizio = form_data.get(f"data_inizio_{tid}")
                km_part = form_data.get(f"km_partenza_{tid}")
                
                existing = old_assoc.get(int(tid), {})
                
                din = d_inizio.strip() if (d_inizio and str(d_inizio).strip()) else existing.get("data_inizio_calcolo")
                if not din and (data_immatricolazione and str(data_immatricolazione).strip()):
                    din = str(data_immatricolazione).strip()

                kmp = None
                if km_part is not None and str(km_part).strip():
                    try:
                        kmp = int(km_part)
                    except ValueError:
                        kmp = existing.get("km_partenza_calcolo")
                else:
                    kmp = existing.get("km_partenza_calcolo")

                if kmp is None:
                    kmp = km_attuali or 0

                conn.execute(text("""
                    INSERT INTO automezzi_tipi_manutenzione (automezzo_id, tipo_manutenzione_id, data_inizio_calcolo, km_partenza_calcolo)
                    VALUES (:aid, :tid, :din, :kmp)
                """), {"aid": id, "tid": int(tid), "din": din, "kmp": kmp})

        # Sync associated tags
        conn.execute(text("DELETE FROM automezzi_tag WHERE automezzo_id = :id"), {"id": id})
        if tag_ids and isinstance(tag_ids, (list, tuple)):
            for tid in tag_ids:
                try:
                    conn.execute(text("INSERT INTO automezzi_tag (automezzo_id, tag_id) VALUES (:aid, :tid)"), {"aid": id, "tid": int(tid)})
                except Exception:
                    pass
                
    referer = r.headers.get("referer") or ""
    if "noleggi" in referer:
        return RedirectResponse(url="/admin/automezzi/noleggi", status_code=303)
    if "dislocazioni" in referer:
        return RedirectResponse(url="/admin/automezzi/dislocazioni", status_code=303)
    return RedirectResponse(url="/admin/automezzi/dislocazioni", status_code=303)

@router.get("/admin/automezzi/registro-km/{automezzo_id}")
def get_registro_km_automezzo(automezzo_id: int, r: Request, format: str = Query(None)):
    wants_json = (
        (format and format.lower() == "json")
        or ("application/json" in (r.headers.get("accept") or "").lower() and "text/html" not in (r.headers.get("accept") or "").lower())
        or (r.headers.get("x-requested-with") or "").lower() == "xmlhttprequest"
    )

    if "user" not in r.session:
        return JSONResponse({"error": "Non autorizzato"}, status_code=401) if wants_json else RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return JSONResponse({"error": "Non autorizzato"}, status_code=403) if wants_json else RedirectResponse(url="/", status_code=303)

    is_sqlite = (str(DB_DRIVER or "").lower() == "sqlite")
    op_name_expr = (
        "TRIM(COALESCE(u.nome, '') || ' ' || COALESCE(u.cognome, ''))"
        if is_sqlite else
        "TRIM(CONCAT(COALESCE(u.nome, ''), ' ', COALESCE(u.cognome, '')))"
    )

    with engine.connect() as conn:
        v = conn.execute(text("""
            SELECT a.automezzo_id, a.targa, a.modello, a.km_attuali, a.reparto_assegnato_id,
                   m.nome as marca_nome,
                   r.nome as reparto_nome,
                   COALESCE(s_att.nome, s_ass.nome, '') as sede_nome
            FROM automezzi a
            JOIN marche_automezzi m ON a.marca_id = m.marca_id
            LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
            LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
            LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
            WHERE a.automezzo_id = :aid
        """), {"aid": automezzo_id}).mappings().first()

        if not v:
            return JSONResponse({"error": "Automezzo non trovato"}, status_code=404) if wants_json else RedirectResponse(url="/admin/automezzi", status_code=303)

        # Se fleet_manager, limita ai soli veicoli della propria struttura
        if user.get("ruolo") == "fleet_manager":
            user_rep_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            if user_rep_id is None or v["reparto_assegnato_id"] != user_rep_id:
                return JSONResponse({"error": "Non autorizzato per questo automezzo"}, status_code=403) if wants_json else RedirectResponse(url="/admin/automezzi", status_code=303)

        records = conn.execute(text(f"""
            SELECT r.registro_km_id, r.automezzo_id, r.data_registrazione, r.km, r.sorgente, r.note, r.created_at,
                   NULLIF({op_name_expr}, '') AS operatore_nome, u.username AS operatore_username
            FROM registro_km_automezzi r
            LEFT JOIN users u ON r.user_id = u.user_id
            WHERE r.automezzo_id = :aid
            ORDER BY r.data_registrazione DESC, r.registro_km_id DESC
        """), {"aid": automezzo_id}).mappings().all()

    veicolo_dict = dict(v)
    registro_list = [dict(rec) for rec in records]

    if wants_json:
        return JSONResponse({
            "veicolo": veicolo_dict,
            "registro": registro_list
        })

    return templates.TemplateResponse(r, "admin_automezzi_registro_km.html", {
        "request": r,
        "cfg": CFG,
        "user": user,
        "veicolo": veicolo_dict,
        "registro": registro_list,
        "today_str": datetime.date.today().isoformat()
    })


@router.post("/admin/automezzi/registro-km/{automezzo_id}")
def add_registro_km_automezzo(
    automezzo_id: int,
    r: Request,
    km: int = Form(...),
    data_registrazione: str = Form(None),
    sorgente: str = Form("Manuale"),
    note: str = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    uid = user.get("id")
    if not data_registrazione:
        data_registrazione = datetime.date.today().isoformat()

    with engine.begin() as conn:
        current_km = conn.execute(text("SELECT km_attuali FROM automezzi WHERE automezzo_id = :aid"), {"aid": automezzo_id}).scalar() or 0
        if km <= current_km:
            import urllib.parse
            err_msg = f"Il chilometraggio inserito ({km} km) deve essere strettamente maggiore del chilometraggio attuale ({current_km} km)."
            referer = r.headers.get("referer") or "/admin/automezzi"
            separator = "&" if "?" in referer else "?"
            return RedirectResponse(url=f"{referer}{separator}error={urllib.parse.quote(err_msg)}", status_code=303)

        registra_storico_km(conn, automezzo_id, km, sorgente, data_reg=data_registrazione, user_id=uid, note=note)

    referer = r.headers.get("referer") or "/admin/automezzi"
    return RedirectResponse(url=referer, status_code=303)


@router.post("/admin/automezzi/registro-km/elimina/{registro_km_id}")
def delete_registro_km_automezzo(registro_km_id: int, r: Request):
    if "user" not in r.session:
        return JSONResponse({"error": "Non autorizzato"}, status_code=401)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return JSONResponse({"error": "Non autorizzato"}, status_code=403)

    with engine.begin() as conn:
        rec = conn.execute(text("SELECT automezzo_id FROM registro_km_automezzi WHERE registro_km_id = :id"), {"id": registro_km_id}).mappings().first()
        if not rec:
            return JSONResponse({"error": "Record non trovato"}, status_code=404)

        aid = rec["automezzo_id"]
        conn.execute(text("DELETE FROM registro_km_automezzi WHERE registro_km_id = :id"), {"id": registro_km_id})

        # Recalculate max km for this vehicle after deletion
        max_km = conn.execute(text("SELECT MAX(km) FROM registro_km_automezzi WHERE automezzo_id = :aid"), {"aid": aid}).scalar()
        if max_km is not None:
            conn.execute(text("UPDATE automezzi SET km_attuali = :mkm WHERE automezzo_id = :aid"), {"mkm": max_km, "aid": aid})

    return JSONResponse({"success": True})


def _parse_km_date(d_val):
    if not d_val:
        return None
    s = str(d_val).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.datetime.strptime(s, fmt).date()
        except Exception:
            continue
    return None


def _compute_vehicle_km_window(
    km_attuali: int,
    records: list,
    months_window: list,
    window_start: datetime.date,
    window_end: datetime.date,
    today: datetime.date,
    stale_days: int = 30,
) -> dict:
    """
    Calcola per un singolo automezzo i KM mensili (delta reale) sulla finestra di 12 mesi,
    totale periodo, media mensile e flag di dati insufficienti / aggiornamento obsoleto (> 30 gg).
    `records` è una lista di tuple (date_obj, km_int) ordinate per data crescente.
    """
    recs = sorted(records, key=lambda x: (x[0], x[1]))
    flags = []

    last_rec_date = recs[-1][0] if recs else None
    days_since_update = (today - last_rec_date).days if last_rec_date else None
    max_rec_km = max((r[1] for r in recs), default=0)

    if (km_attuali or 0) <= 0 and max_rec_km <= 0:
        flags.append({"code": "km_zero", "label": "KM = 0", "badge_class": "bg-danger text-white"})
    elif len(recs) == 0:
        flags.append({"code": "nessun_registro", "label": "Nessuna rilevazione", "badge_class": "bg-danger text-white"})
    elif len(recs) == 1:
        flags.append({"code": "singola_rilevazione", "label": "Una sola rilevazione", "badge_class": "bg-warning text-dark"})

    if last_rec_date is not None and days_since_update is not None and days_since_update > stale_days:
        flags.append({
            "code": "obsoleto",
            "label": f"Agg. {days_since_update} gg fa (> {stale_days}gg)",
            "badge_class": "bg-danger-subtle text-danger border border-danger-subtle"
        })

    # Ultima rilevazione precedente alla finestra (baseline)
    baseline = None
    in_window_by_ym = {}
    in_window_count = 0
    for r_date, r_km in recs:
        if r_date < window_start:
            baseline = (r_date, r_km)
        elif r_date <= window_end:
            in_window_count += 1
            ym = (r_date.year, r_date.month)
            in_window_by_ym.setdefault(ym, []).append((r_date, r_km))

    if in_window_count == 0:
        flags.append({"code": "nessuna_nel_periodo", "label": "Nessun dato nel periodo", "badge_class": "bg-secondary text-white"})

    monthly_cells = []
    prev_km = baseline[1] if baseline else None
    prev_date = baseline[0] if baseline else None
    prev_idx = -1 if baseline else None

    totale_km = 0
    has_any_delta = False
    first_ref_date = baseline[0] if baseline else None
    last_win_date = None

    for idx, m_info in enumerate(months_window):
        ym = (m_info["year"], m_info["month"])
        m_recs = in_window_by_ym.get(ym, [])
        if not m_recs:
            monthly_cells.append({
                "km": None,
                "is_cumulative": False,
                "tooltip": "Nessuna rilevazione in questo mese",
                "letture": 0,
            })
            continue

        m_min_date, m_min_km = m_recs[0]
        m_max_date, m_max_km = m_recs[-1]
        last_win_date = m_max_date

        if prev_km is None:
            # Prima comparsa in assoluto nella finestra senza baseline precedente
            first_ref_date = m_min_date
            if len(m_recs) >= 2:
                delta = max(0, m_max_km - m_min_km)
                totale_km += delta
                has_any_delta = True
                monthly_cells.append({
                    "km": delta,
                    "is_cumulative": False,
                    "tooltip": f"{len(m_recs)} rilevazioni nel mese ({m_min_km:,} → {m_max_km:,} km)".replace(",", "."),
                    "letture": len(m_recs),
                })
            else:
                monthly_cells.append({
                    "km": None,
                    "is_cumulative": False,
                    "tooltip": f"Prima rilevazione ({m_max_km:,} km il {m_max_date.strftime('%d/%m/%Y')}): base per i mesi successivi".replace(",", "."),
                    "letture": 1,
                })
        else:
            delta = max(0, m_max_km - prev_km)
            totale_km += delta
            has_any_delta = True
            spanned = (idx - prev_idx) if (prev_idx is not None and prev_idx >= 0) else 1
            is_cum = spanned > 1
            prev_date_str = prev_date.strftime("%d/%m/%Y") if prev_date else ""
            if is_cum:
                tt = f"Cumula {spanned} mesi (dal {prev_date_str}: {prev_km:,} → {m_max_km:,} km)".replace(",", ".")
            else:
                tt = f"Dal {prev_date_str} al {m_max_date.strftime('%d/%m/%Y')} ({prev_km:,} → {m_max_km:,} km)".replace(",", ".")
            monthly_cells.append({
                "km": delta,
                "is_cumulative": is_cum,
                "tooltip": tt,
                "letture": len(m_recs),
            })

        prev_km = m_max_km
        prev_date = m_max_date
        prev_idx = idx

    # Media mensile sul periodo effettivamente coperto tra prima e ultima lettura utile
    media_mensile = None
    if has_any_delta and first_ref_date and last_win_date:
        days_span = max(1, (last_win_date - first_ref_date).days)
        months_span = max(1.0, days_span / 30.4375)
        media_mensile = round(totale_km / months_span, 1)

    return {
        "monthly_cells": monthly_cells,
        "totale_km": totale_km if has_any_delta else None,
        "media_mensile": media_mensile,
        "last_rec_date": last_rec_date.strftime("%d/%m/%Y") if last_rec_date else None,
        "last_rec_iso": last_rec_date.isoformat() if last_rec_date else None,
        "days_since_update": days_since_update,
        "tot_rilevazioni": len(recs),
        "rilevazioni_nel_periodo": in_window_count,
        "flags": flags,
        "has_insufficient_data": len(flags) > 0,
    }


def _get_analisi_km_context(conn, user, periodo: str = None, reparto_id: str = None, sede_id: str = None, q: str = None, solo_anomalie: str = None, carte_disabilitate: str = None):
    import calendar
    today = datetime.date.today()
    months_short = {
        1: "Gen", 2: "Feb", 3: "Mar", 4: "Apr", 5: "Mag", 6: "Giu",
        7: "Lug", 8: "Ago", 9: "Set", 10: "Ott", 11: "Nov", 12: "Dic"
    }

    periodo_clean = (periodo or str(today.year)).strip().lower()
    is_rolling = (periodo_clean == "rolling12")
    selected_year = today.year
    if not is_rolling:
        try:
            selected_year = int(periodo_clean)
            if selected_year < 2000 or selected_year > 2100:
                selected_year = today.year
        except Exception:
            selected_year = today.year
        periodo_clean = str(selected_year)

    months_window = []
    if is_rolling:
        # Ultimi 12 mesi incluso il mese corrente
        start_total_m = (today.year * 12 + (today.month - 1)) - 11
        for offset in range(12):
            tot_m = start_total_m + offset
            y = tot_m // 12
            m = (tot_m % 12) + 1
            months_window.append({
                "year": y,
                "month": m,
                "label": f"{months_short[m]} {str(y)[2:]}"
            })
        window_start = datetime.date(months_window[0]["year"], months_window[0]["month"], 1)
        last_y, last_m = months_window[-1]["year"], months_window[-1]["month"]
        window_end = datetime.date(last_y, last_m, calendar.monthrange(last_y, last_m)[1])
        periodo_label = f"Ultimi 12 mesi ({months_window[0]['label']} – {months_window[-1]['label']})"
    else:
        for m in range(1, 13):
            months_window.append({
                "year": selected_year,
                "month": m,
                "label": months_short[m]
            })
        window_start = datetime.date(selected_year, 1, 1)
        window_end = datetime.date(selected_year, 12, 31)
        periodo_label = f"Anno {selected_year} (Gen – Dic)"

    # Anni disponibili nel selettore
    available_years = sorted({today.year, today.year - 1, today.year - 2, selected_year}, reverse=True)
    try:
        min_d = conn.execute(text("SELECT MIN(data_registrazione) FROM registro_km_automezzi WHERE data_registrazione IS NOT NULL AND data_registrazione != ''")).scalar()
        min_parsed = _parse_km_date(min_d)
        if min_parsed and min_parsed.year < min(available_years):
            available_years = list(range(today.year, max(2018, min_parsed.year) - 1, -1))
    except Exception:
        pass

    role = user.get("ruolo")
    is_fm = (role == "fleet_manager")
    user_rep_id = None
    if is_fm:
        user_rep_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()

    where_clauses = ["1=1"]
    params = {}
    if is_fm:
        if user_rep_id is not None:
            where_clauses.append("a.reparto_assegnato_id = :fm_rep_id")
            params["fm_rep_id"] = user_rep_id
        else:
            where_clauses.append("1=0")
    else:
        if reparto_id and str(reparto_id).isdigit():
            where_clauses.append("a.reparto_assegnato_id = :f_rep_id")
            params["f_rep_id"] = int(reparto_id)

    if sede_id and str(sede_id).isdigit():
        where_clauses.append("(a.sede_assegnata_id = :f_sede_id OR a.sede_attuale_id = :f_sede_id)")
        params["f_sede_id"] = int(sede_id)

    q_clean = (q or "").strip()
    if q_clean:
        where_clauses.append("(LOWER(a.targa) LIKE LOWER(:q) OR LOWER(m.nome) LIKE LOWER(:q) OR LOWER(a.modello) LIKE LOWER(:q) OR LOWER(COALESCE(r.nome, '')) LIKE LOWER(:q))")
        params["q"] = f"%{q_clean}%"

    vehicles_rows = conn.execute(text(f"""
        SELECT a.automezzo_id, a.targa, a.modello, a.km_attuali, a.stato,
               m.nome AS marca_nome,
               r.nome AS reparto_nome,
               COALESCE(s_att.nome, s_ass.nome, '') AS sede_nome
        FROM automezzi a
        JOIN marche_automezzi m ON a.marca_id = m.marca_id
        LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
        LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
        LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY COALESCE(r.nome, ''), a.targa
    """), params).mappings().all()

    # Carica tutte le registrazioni KM per i veicoli filtrati
    reg_by_vehicle = {}
    if vehicles_rows:
        all_regs = conn.execute(text("""
            SELECT automezzo_id, data_registrazione, km
            FROM registro_km_automezzi
            ORDER BY automezzo_id, data_registrazione ASC, registro_km_id ASC
        """)).mappings().all()
        for rr in all_regs:
            d_obj = _parse_km_date(rr["data_registrazione"])
            if d_obj is None:
                continue
            try:
                km_v = int(rr["km"] or 0)
            except Exception:
                continue
            reg_by_vehicle.setdefault(rr["automezzo_id"], []).append((d_obj, km_v))

    # Identifica i veicoli la cui carta carburante più recente è esclusa dalla registrazione KM
    excluded_cards = _get_excluded_fuel_cards(conn)
    excluded_vehicle_cards = {}  # targa_norm -> pan_carta display
    if excluded_cards and vehicles_rows:
        rif_card_rows = conn.execute(text("""
            SELECT targa, pan_carta, data, ora, rifornimento_id
            FROM rifornimenti
            WHERE pan_carta IS NOT NULL AND TRIM(pan_carta) != ''
              AND targa IS NOT NULL AND TRIM(targa) != ''
        """)).all()
        latest_card_by_targa = {}
        for t_raw, p_raw, d_raw, o_raw, rid in rif_card_rows:
            t_norm = str(t_raw).upper().replace(" ", "").replace("-", "")
            p_str = str(p_raw).strip()
            if not t_norm or not p_str:
                continue
            sort_k = (_fast_iso_date(d_raw), _norm_ora(o_raw), int(rid or 0))
            prev = latest_card_by_targa.get(t_norm)
            if prev is None or sort_k > prev[0]:
                latest_card_by_targa[t_norm] = (sort_k, p_str, p_str.upper())
        for t_norm, (_, p_str, p_key) in latest_card_by_targa.items():
            if p_key in excluded_cards:
                excluded_vehicle_cards[t_norm] = p_str

    carte_mode = (carte_disabilitate or "escludi_medie").strip().lower()
    if carte_mode not in ("escludi_medie", "nascondi", "includi"):
        carte_mode = "escludi_medie"

    only_anom = str(solo_anomalie or "").strip().lower() in ("1", "true", "on", "si")
    rows_out = []
    monthly_totals = [0] * 12
    tot_km_flotta = 0
    tot_anomalie = 0
    tot_validi = 0
    tot_carte_escluse = 0

    for v in vehicles_rows:
        v_dict = dict(v)
        t_norm = (v["targa"] or "").upper().replace(" ", "").replace("-", "")
        is_card_excluded = t_norm in excluded_vehicle_cards
        excluded_from_stats = is_card_excluded and (carte_mode in ("escludi_medie", "nascondi"))
        if is_card_excluded:
            tot_carte_escluse += 1

        recs = reg_by_vehicle.get(v["automezzo_id"], [])
        calc = _compute_vehicle_km_window(
            km_attuali=v["km_attuali"] or 0,
            records=recs,
            months_window=months_window,
            window_start=window_start,
            window_end=window_end,
            today=today,
            stale_days=30,
        )
        item = {
            **v_dict,
            **calc,
            "has_excluded_card": is_card_excluded,
            "excluded_card_pan": excluded_vehicle_cards.get(t_norm, ""),
            "excluded_from_stats": excluded_from_stats,
        }
        if not excluded_from_stats and item["has_insufficient_data"]:
            tot_anomalie += 1

        if carte_mode == "nascondi" and is_card_excluded:
            continue
        if only_anom and (not item["has_insufficient_data"] or excluded_from_stats):
            continue

        if not excluded_from_stats:
            if item["totale_km"] is not None:
                tot_km_flotta += item["totale_km"]
                tot_validi += 1
            for i, cell in enumerate(item["monthly_cells"]):
                if cell["km"] is not None:
                    monthly_totals[i] += cell["km"]
        rows_out.append(item)

    reparti_opt = []
    if not is_fm:
        reparti_opt = [dict(x) for x in conn.execute(text("SELECT reparto_id, nome FROM reparti ORDER BY nome")).mappings().all()]
    sedi_opt = [dict(x) for x in conn.execute(text("SELECT sede_id, nome FROM sedi ORDER BY nome")).mappings().all()]

    return {
        "months_window": months_window,
        "monthly_totals": monthly_totals,
        "rows": rows_out,
        "periodo": periodo_clean,
        "periodo_label": periodo_label,
        "available_years": available_years,
        "reparti_opt": reparti_opt,
        "sedi_opt": sedi_opt,
        "stats": {
            "totale_veicoli": len(vehicles_rows),
            "veicoli_mostrati": len(rows_out),
            "totale_km_periodo": tot_km_flotta,
            "media_km_veicolo": round(tot_km_flotta / tot_validi, 1) if tot_validi > 0 else 0,
            "totale_anomalie": tot_anomalie,
            "totale_carte_escluse": tot_carte_escluse,
            "veicoli_in_media": tot_validi,
        },
        "filters": {
            "periodo": periodo_clean,
            "reparto_id": str(reparto_id or ""),
            "sede_id": str(sede_id or ""),
            "q": q_clean,
            "solo_anomalie": only_anom,
            "carte_disabilitate": carte_mode,
        },
    }


@router.get("/admin/automezzi/analisi-km", response_class=HTMLResponse)
def analisi_utilizzo_km(
    r: Request,
    periodo: str = Query(None),
    reparto_id: str = Query(None),
    sede_id: str = Query(None),
    q: str = Query(None),
    solo_anomalie: str = Query(None),
    carte_disabilitate: str = Query(None),
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    with engine.connect() as conn:
        ctx = _get_analisi_km_context(conn, user, periodo, reparto_id, sede_id, q, solo_anomalie, carte_disabilitate)

    return templates.TemplateResponse(r, "admin_automezzi_analisi_km.html", {
        "request": r,
        "cfg": CFG,
        "user": user,
        **ctx,
    })


@router.get("/admin/automezzi/analisi-km/esporta/csv")
def export_analisi_utilizzo_km_csv(
    r: Request,
    periodo: str = Query(None),
    reparto_id: str = Query(None),
    sede_id: str = Query(None),
    q: str = Query(None),
    solo_anomalie: str = Query(None),
    carte_disabilitate: str = Query(None),
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    with engine.connect() as conn:
        ctx = _get_analisi_km_context(conn, user, periodo, reparto_id, sede_id, q, solo_anomalie, carte_disabilitate)

    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    header = ["Targa", "Marca", "Modello", "Struttura", "Sede", "KM Attuali", "Ultimo Aggiornamento", "Stato Dati", "Carta KM Esclusa"]
    header += [m["label"] for m in ctx["months_window"]]
    header += ["Totale KM Periodo", "Media KM/Mese"]
    writer.writerow(header)

    for row in ctx["rows"]:
        anomalie_str = " | ".join(f["label"] for f in row["flags"]) if row["flags"] else "OK"
        carta_esc_str = f"Sì ({row['excluded_card_pan']})" if row.get("has_excluded_card") else "No"
        hide_km = bool(row.get("excluded_from_stats"))
        line = [
            row["targa"],
            row["marca_nome"],
            row["modello"],
            row["reparto_nome"] or "",
            row["sede_nome"] or "",
            "" if hide_km else (row["km_attuali"] or 0),
            "" if hide_km else (row["last_rec_date"] or "Mai"),
            anomalie_str,
            carta_esc_str,
        ]
        line += ["" if hide_km else (c["km"] if c["km"] is not None else "") for c in row["monthly_cells"]]
        line += [
            "" if hide_km else (row["totale_km"] if row["totale_km"] is not None else ""),
            "" if hide_km else (str(row["media_mensile"]).replace(".", ",") if row["media_mensile"] is not None else ""),
        ]
        writer.writerow(line)

    csv_bytes = ("\ufeff" + output.getvalue()).encode("utf-8")
    filename = f"analisi_utilizzo_km_{ctx['periodo']}.csv"
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/admin/automezzi/{automezzo_id}/importa-km-rifornimenti")
def import_km_from_rifornimenti(automezzo_id: int, r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    uid = user.get("id")

    with engine.begin() as conn:
        # Fetch vehicle targa and current km
        v = conn.execute(text("SELECT targa, km_attuali FROM automezzi WHERE automezzo_id = :id"), {"id": automezzo_id}).mappings().first()
        if not v:
            import urllib.parse
            referer = r.headers.get("referer") or "/admin/automezzi"
            separator = "&" if "?" in referer else "?"
            return RedirectResponse(url=f"{referer}{separator}error={urllib.parse.quote('Veicolo non trovato')}", status_code=303)

        targa = v["targa"]
        current_km = v["km_attuali"] or 0

        # Fetch latest date in existing registro_km_automezzi before import
        last_reg_date = conn.execute(text("""
            SELECT MAX(data_registrazione) FROM registro_km_automezzi WHERE automezzo_id = :aid
        """), {"aid": automezzo_id}).scalar()

        # Fetch all refuelings for this vehicle targa with valid km >= 10
        rifornimenti_list = conn.execute(text("""
            SELECT rifornimento_id, data, ora, km, prodotto, pan_carta, cod_impianto
            FROM rifornimenti
            WHERE targa = :targa AND km IS NOT NULL AND km >= 10
            ORDER BY data ASC, ora ASC, rifornimento_id ASC
        """), {"targa": targa}).mappings().all()

        if not rifornimenti_list:
            import urllib.parse
            referer = r.headers.get("referer") or "/admin/automezzi"
            separator = "&" if "?" in referer else "?"
            return RedirectResponse(url=f"{referer}{separator}error={urllib.parse.quote('Nessun rifornimento con chilometraggio valido (>= 10 km) trovato per questo veicolo')}", status_code=303)

        excluded_cards = _get_excluded_fuel_cards(conn)
        imported_count = 0
        latest_refuel_date = None
        latest_refuel_km = 0

        for r_item in rifornimenti_list:
            r_data = r_item["data"]
            r_km = r_item["km"]
            r_prodotto = r_item["prodotto"] or "Carburante"
            r_pan = (r_item["pan_carta"] or "").strip()
            if r_pan and r_pan.upper() in excluded_cards:
                continue

            # Check if this KM entry already exists in registro_km_automezzi for this vehicle
            exists = conn.execute(text("""
                SELECT COUNT(*) FROM registro_km_automezzi
                WHERE automezzo_id = :aid AND data_registrazione = :dreg AND km = :km
            """), {"aid": automezzo_id, "dreg": r_data, "km": r_km}).scalar()

            if not exists or exists == 0:
                note_str = f"Rifornimento {r_prodotto}" + (f" (Carta PAN: {r_pan})" if r_pan else "")
                conn.execute(text("""
                    INSERT INTO registro_km_automezzi (
                        automezzo_id, data_registrazione, km, sorgente, user_id, note
                    ) VALUES (
                        :aid, :dreg, :km, 'Carta Carburante', :uid, :note
                    )
                """), {
                    "aid": automezzo_id,
                    "dreg": r_data,
                    "km": r_km,
                    "uid": uid,
                    "note": note_str
                })
                imported_count += 1

            # Track latest refueling by date/km
            if not latest_refuel_date or r_data > latest_refuel_date or (r_data == latest_refuel_date and r_km > latest_refuel_km):
                latest_refuel_date = r_data
                latest_refuel_km = r_km

        # Rule check: "l'importazione dallo storico deve aggiornare il contachilometri se la data di aggiornamento è piu' vecchia dell'ultimo rifornimento o il contachilometri è 0"
        should_update_km = False
        if latest_refuel_km > 0:
            if current_km == 0:
                should_update_km = True
            elif not last_reg_date or last_reg_date <= latest_refuel_date:
                should_update_km = True
            elif latest_refuel_km > current_km:
                should_update_km = True

        if should_update_km:
            conn.execute(text("""
                UPDATE automezzi SET km_attuali = :new_km WHERE automezzo_id = :aid
            """), {"new_km": latest_refuel_km, "aid": automezzo_id})

    referer = r.headers.get("referer") or "/admin/automezzi"
    separator = "&" if "?" in referer else "?"
    return RedirectResponse(url=f"{referer}{separator}msg=import_km_ok&count={imported_count}", status_code=303)


@router.post("/veicolo/elimina/{id}")
def delete_vehicle(id: int, r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        car = conn.execute(text("SELECT targa, stato, reparto_assegnato_id FROM automezzi WHERE automezzo_id = :id"), {"id": id}).mappings().first()
        if not car:
            return RedirectResponse(url="/admin/automezzi?error=Veicolo+non+trovato", status_code=303)

        if user.get("ruolo") == "fleet_manager":
            user_rep_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            if car["reparto_assegnato_id"] != user_rep_id:
                return RedirectResponse(url="/admin/automezzi?error=Non+hai+i+permessi+per+eliminare+questo+veicolo", status_code=303)

        if car["stato"] != "Eliminazione":
            t_str = car["targa"] or ""
            return RedirectResponse(url=f"/admin/automezzi?error=Impossibile+eliminare+il+veicolo+{t_str}:+per+procedere+alla+cancellazione+deve+essere+prima+impostato+in+stato+'Eliminazione'+nell'anagrafica.", status_code=303)

        conn.execute(text("DELETE FROM automezzi_tipi_manutenzione WHERE automezzo_id = :id"), {"id": id})
        conn.execute(text("DELETE FROM manutenzioni_automezzi WHERE automezzo_id = :id"), {"id": id})
        conn.execute(text("DELETE FROM viaggi_automezzi WHERE automezzo_id = :id"), {"id": id})
        conn.execute(text("DELETE FROM automezzi WHERE automezzo_id = :id"), {"id": id})
    return RedirectResponse(url="/admin/automezzi", status_code=303)

@router.get("/admin/automezzi/gestione", response_class=HTMLResponse)
def admin_automezzi_gestione_page(r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") != "admin":
        return RedirectResponse(url="/")
    return templates.TemplateResponse(r, "admin_autopark_gestione.html", {"request": r, "cfg": CFG, "user": user})

@router.get("/admin/automezzi/impostazioni", response_class=HTMLResponse)
def admin_automezzi_impostazioni_page(r: Request, reparto_id: Optional[int] = Query(None), msg: str = None, error: str = None):
    if "user" not in r.session: 
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    role = user.get("ruolo")
    if role not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/")
        
    with engine.connect() as conn:
        user_row = conn.execute(text("SELECT reparto_id, nome, cognome, email, telefono FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).mappings().first()
        user_rep_id = user_row["reparto_id"] if user_row else None
        
        all_reparti = []
        if role in ("admin", "global_fleet_manager"):
            all_reparti = conn.execute(text("SELECT reparto_id, nome FROM reparti ORDER BY nome ASC")).mappings().all()
            if reparto_id:
                target_reparto_id = reparto_id
            elif user_rep_id:
                target_reparto_id = user_rep_id
            elif all_reparti:
                target_reparto_id = all_reparti[0]["reparto_id"]
            else:
                target_reparto_id = None
        else:
            target_reparto_id = user_rep_id

        target_reparto = None
        veicoli_reparto = []
        fleet_managers = []
        
        if target_reparto_id:
            target_reparto = conn.execute(text("""
                SELECT reparto_id, nome, descrizione, messaggio_carpooling 
                FROM reparti 
                WHERE reparto_id = :rid
            """), {"rid": target_reparto_id}).mappings().first()
            
            veicoli_reparto = conn.execute(text("""
                SELECT a.automezzo_id, a.targa, a.modello, a.stato,
                       m.nome as marca_nome, s.nome as sede_nome
                FROM automezzi a
                JOIN marche_automezzi m ON a.marca_id = m.marca_id
                LEFT JOIN sedi s ON COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0)) = s.sede_id
                WHERE a.reparto_assegnato_id = :rid
                ORDER BY a.targa ASC
            """), {"rid": target_reparto_id}).mappings().all()
            
            fleet_managers = conn.execute(text("""
                SELECT DISTINCT u.user_id, u.nome, u.cognome, u.email, u.telefono
                FROM users u
                LEFT JOIN user_roles ur ON u.user_id = ur.user_id
                WHERE u.attivo = 1
                  AND u.reparto_id = :rep_id
                  AND (u.ruolo = 'fleet_manager' OR ur.ruolo = 'fleet_manager')
                ORDER BY u.cognome, u.nome
            """), {"rep_id": target_reparto_id}).mappings().all()
            
    return templates.TemplateResponse(r, "admin_automezzi_impostazioni.html", {
        "request": r,
        "cfg": CFG,
        "user": user,
        "role": role,
        "target_reparto": target_reparto,
        "all_reparti": all_reparti,
        "veicoli_reparto": veicoli_reparto,
        "fleet_managers": fleet_managers,
        "msg": msg,
        "error": error
    })


@router.post("/admin/automezzi/impostazioni")
def save_automezzi_impostazioni(
    r: Request,
    reparto_id: int = Form(...),
    messaggio_carpooling: str = Form(None)
):
    if "user" not in r.session: 
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    role = user.get("ruolo")
    if role not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/")
        
    with engine.begin() as conn:
        if role == "fleet_manager":
            user_rep_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            if int(reparto_id) != int(user_rep_id or -1):
                err_msg = urllib.parse.quote("Non hai i permessi per modificare le impostazioni di questo reparto.")
                return RedirectResponse(url=f"/admin/automezzi/impostazioni?error={err_msg}", status_code=303)
                
        cleaned_msg = (messaggio_carpooling or "").strip()
        conn.execute(text("""
            UPDATE reparti
            SET messaggio_carpooling = :msg
            WHERE reparto_id = :rid
        """), {"msg": cleaned_msg, "rid": reparto_id})
        
    ok_msg = urllib.parse.quote("Istruzioni carpooling salvate con successo.")
    return RedirectResponse(url=f"/admin/automezzi/impostazioni?reparto_id={reparto_id}&msg={ok_msg}", status_code=303)


@router.get("/admin/automezzi/esporta")
def export_automezzi_csv(r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") != "admin":
        return RedirectResponse(url="/")
        
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT a.targa, m.nome as marca, a.modello, a.tipo, a.note, a.alimentazione, a.data_immatricolazione, 
                   a.proprieta, a.canone_noleggio, a.km_attuali, a.stato, 
                   s_ass.nome as sede_assegnata, s_att.nome as sede_attuale, r_ass.nome as reparto_assegnato,
                   a.fornitore, a.classe_euro
            FROM automezzi a
            JOIN marche_automezzi m ON a.marca_id = m.marca_id
            LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
            LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
            LEFT JOIN reparti r_ass ON a.reparto_assegnato_id = r_ass.reparto_id
            ORDER BY a.automezzo_id ASC
        """)).all()
        
    output = io.StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow([
        "targa", "marca", "modello", "tipo", "note", "alimentazione", "data_immatricolazione",
        "proprieta", "canone_noleggio", "km_attuali", "stato", "sede_assegnata", "sede_attuale", "reparto_assegnato",
        "fornitore", "classe_euro"
    ])
    for row in rows:
        writer.writerow([val if val is not None else "" for val in row])
        
    csv_data = output.getvalue()
    output.close()
    
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=automezzi.csv"}
    )

def resolve_sede_id(conn, raw_val):
    if not raw_val:
        return None
    val = str(raw_val).strip()
    if not val or val.lower() in ("none", "null", "0", ""):
        return None
        
    s_id = conn.execute(text("SELECT sede_id FROM sedi WHERE LOWER(nome) = LOWER(:nome)"), {"nome": val}).scalar()
    if s_id:
        return s_id
        
    if val.isdigit():
        s_id = conn.execute(text("SELECT sede_id FROM sedi WHERE sede_id = :id"), {"id": int(val)}).scalar()
        if s_id:
            return s_id
            
    conn.execute(text("INSERT INTO sedi (nome) VALUES (:nome)"), {"nome": val})
    return conn.execute(text("SELECT sede_id FROM sedi WHERE LOWER(nome) = LOWER(:nome)"), {"nome": val}).scalar()

def resolve_reparto_id(conn, raw_val):
    if not raw_val:
        return None
    val = str(raw_val).strip()
    if not val or val.lower() in ("none", "null", "0", ""):
        return None
        
    r_id = conn.execute(text("SELECT reparto_id FROM reparti WHERE LOWER(nome) = LOWER(:nome)"), {"nome": val}).scalar()
    if r_id:
        return r_id
        
    if val.isdigit():
        r_id = conn.execute(text("SELECT reparto_id FROM reparti WHERE reparto_id = :id"), {"id": int(val)}).scalar()
        if r_id:
            return r_id
            
    conn.execute(text("INSERT INTO reparti (nome) VALUES (:nome)"), {"nome": val})
    return conn.execute(text("SELECT reparto_id FROM reparti WHERE LOWER(nome) = LOWER(:nome)"), {"nome": val}).scalar()

@router.post("/admin/automezzi/importa")
def import_automezzi_csv(r: Request, file: UploadFile = File(...)):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") != "admin":
        return RedirectResponse(url="/", status_code=303)
        
    try:
        contents = file.file.read().decode("utf-8-sig")
        stream = io.StringIO(contents)
        first_line = contents.split('\n')[0]
        delimiter = ';' if ';' in first_line else ','
        reader = csv.reader(stream, delimiter=delimiter)
    except Exception:
        return RedirectResponse(url="/admin/automezzi/gestione?msg=import_err", status_code=303)
        
    headers = next(reader, None)
    if not headers:
        return RedirectResponse(url="/admin/automezzi/gestione?msg=import_err", status_code=303)
        
    headers = [h.strip().lower() for h in headers]
    imported_count = 0
    
    with engine.begin() as conn:
        for row in reader:
            if not row or len(row) < 3:
                continue
            data = dict(zip(headers, [val.strip() for val in row]))
            
            if "targa" not in data or "marca" not in data or "modello" not in data:
                continue
                
            targa = data["targa"].upper()
            marca_nome = data["marca"].strip()
            modello = data["modello"]
            tipo = data.get("tipo", "auto")
            note = data.get("note") or data.get("colore")
            alimentazione = data.get("alimentazione")
            
            data_immatricolazione = data.get("data_immatricolazione")
            if data_immatricolazione:
                data_immatricolazione = data_immatricolazione.strip()
                parsed = None
                for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y", "%Y-%m-%d", "%Y/%m/%d"):
                    try:
                        parsed = datetime.datetime.strptime(data_immatricolazione, fmt)
                        break
                    except ValueError:
                        continue
                if parsed:
                    data_immatricolazione = parsed.strftime("%Y-%m-%d")
                    
            proprieta = data.get("proprieta", "Proprietà")
            fornitore = data.get("fornitore")
            classe_euro = data.get("classe_euro")
            
            # resolve or insert brand name to get marca_id
            marca_id = conn.execute(text("SELECT marca_id FROM marche_automezzi WHERE LOWER(nome) = LOWER(:nome)"), {"nome": marca_nome}).scalar()
            if not marca_id:
                conn.execute(text("INSERT INTO marche_automezzi (nome) VALUES (:nome)"), {"nome": marca_nome})
                marca_id = conn.execute(text("SELECT marca_id FROM marche_automezzi WHERE nome = :nome"), {"nome": marca_nome}).scalar()
            
            try:
                canone_noleggio = float(data.get("canone_noleggio") or 0.0)
            except ValueError:
                canone_noleggio = 0.0
                
            try:
                km_attuali = int(data.get("km_attuali") or 0)
            except ValueError:
                km_attuali = 0
                
            stato = data.get("stato", "Disponibile")
            
            data_inizio_noleggio = data.get("data_inizio_noleggio") or data.get("data_inizio") or None
            if data_inizio_noleggio:
                data_inizio_noleggio = str(data_inizio_noleggio).strip() or None
            try:
                durata_noleggio_anni = int(data.get("durata_noleggio_anni") or data.get("durata_anni") or 0)
            except ValueError:
                durata_noleggio_anni = 0
            
            data_scadenza_noleggio = data.get("data_scadenza_noleggio") or None
            if proprieta == "Noleggio" and not data_scadenza_noleggio and data_inizio_noleggio and durata_noleggio_anni > 0:
                data_scadenza_noleggio = calcola_scadenza_noleggio(data_inizio_noleggio, durata_noleggio_anni)

            raw_sede_assegnata = data.get("sede_assegnata") or data.get("sede_assegnata_nome") or data.get("sede_assegnata_id")
            raw_sede_attuale = data.get("sede_attuale") or data.get("sede_attuale_nome") or data.get("sede_attuale_id")
            raw_reparto_assegnato = data.get("reparto_assegnato") or data.get("reparto_assegnato_nome") or data.get("reparto_assegnato_id")

            sede_assegnata_id = resolve_sede_id(conn, raw_sede_assegnata)
            sede_attuale_id = resolve_sede_id(conn, raw_sede_attuale) or sede_assegnata_id
            reparto_assegnato_id = resolve_reparto_id(conn, raw_reparto_assegnato)
            
            existing = conn.execute(text("SELECT automezzo_id FROM automezzi WHERE targa = :targa"), {"targa": targa}).scalar()
            if existing:
                conn.execute(text("""
                    UPDATE automezzi SET
                        marca_id = :marca_id, modello = :modello, tipo = :tipo, note = :note,
                        alimentazione = :alimentazione, data_immatricolazione = :data_immatricolazione,
                        proprieta = :proprieta, canone_noleggio = :canone_noleggio,
                        data_inizio_noleggio = :data_inizio_noleggio, durata_noleggio_anni = :durata_noleggio_anni, data_scadenza_noleggio = :data_scadenza_noleggio,
                        km_attuali = :km_attuali,
                        stato = :stato, sede_assegnata_id = :sede_assegnata_id, sede_attuale_id = :sede_attuale_id,
                        reparto_assegnato_id = :reparto_assegnato_id, fornitore = :fornitore, classe_euro = :classe_euro,
                        escluso_prenotazione = 1
                    WHERE automezzo_id = :id
                """), {
                    "id": existing, "targa": targa, "marca_id": marca_id, "modello": modello, "tipo": tipo, "note": note,
                    "alimentazione": alimentazione, "data_immatricolazione": data_immatricolazione, "proprieta": proprieta,
                    "canone_noleggio": canone_noleggio,
                    "data_inizio_noleggio": data_inizio_noleggio, "durata_noleggio_anni": durata_noleggio_anni, "data_scadenza_noleggio": data_scadenza_noleggio,
                    "km_attuali": km_attuali, "stato": stato,
                    "sede_assegnata_id": sede_assegnata_id, "sede_attuale_id": sede_attuale_id,
                    "reparto_assegnato_id": reparto_assegnato_id,
                    "fornitore": fornitore.strip() if fornitore else None,
                    "classe_euro": classe_euro.strip() if classe_euro else None
                })
            else:
                conn.execute(text("""
                    INSERT INTO automezzi (
                        targa, marca_id, modello, tipo, note, alimentazione, data_immatricolazione,
                        proprieta, canone_noleggio, data_inizio_noleggio, durata_noleggio_anni, data_scadenza_noleggio,
                        km_attuali, stato, sede_assegnata_id, sede_attuale_id,
                        reparto_assegnato_id, fornitore, classe_euro, escluso_prenotazione
                    ) VALUES (
                        :targa, :marca_id, :modello, :tipo, :note, :alimentazione, :data_immatricolazione,
                        :proprieta, :canone_noleggio, :data_inizio_noleggio, :durata_noleggio_anni, :data_scadenza_noleggio,
                        :km_attuali, :stato, :sede_assegnata_id, :sede_attuale_id,
                        :reparto_assegnato_id, :fornitore, :classe_euro, 1
                    )
                """), {
                    "targa": targa, "marca_id": marca_id, "modello": modello, "tipo": tipo, "note": note,
                    "alimentazione": alimentazione, "data_immatricolazione": data_immatricolazione, "proprieta": proprieta,
                    "canone_noleggio": canone_noleggio,
                    "data_inizio_noleggio": data_inizio_noleggio, "durata_noleggio_anni": durata_noleggio_anni, "data_scadenza_noleggio": data_scadenza_noleggio,
                    "km_attuali": km_attuali, "stato": stato,
                    "sede_assegnata_id": sede_assegnata_id, "sede_attuale_id": sede_attuale_id,
                    "reparto_assegnato_id": reparto_assegnato_id,
                    "fornitore": fornitore.strip() if fornitore else None,
                    "classe_euro": classe_euro.strip() if classe_euro else None
                })
            
            imported_count += 1
                
    if imported_count == 0:
        return RedirectResponse(url="/admin/automezzi/gestione?msg=import_err", status_code=303)
        
    return RedirectResponse(url=f"/admin/automezzi/gestione?msg=import_ok&count={imported_count}", status_code=303)

@router.post("/admin/automezzi/svuota")
def empty_automezzi(r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") != "admin":
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM automezzi_tipi_manutenzione"))
        conn.execute(text("DELETE FROM manutenzioni_automezzi"))
        conn.execute(text("DELETE FROM viaggi_automezzi"))
        conn.execute(text("DELETE FROM automezzi"))
        
    return RedirectResponse(url="/admin/automezzi/gestione?msg=clear_ok", status_code=303)

def _get_manutenzioni_programmate(conn, reparto_id=None, restrict_empty: bool = False):
    if restrict_empty:
        return []

    active_maint_set = set()
    active_rows = conn.execute(text("""
        SELECT automezzo_id, LOWER(TRIM(tipo_servizio)) as tipo_norm
        FROM manutenzioni_automezzi
        WHERE (data_fine IS NULL OR data_fine = '')
    """)).mappings().all()
    for am in active_rows:
        if am["tipo_norm"]:
            active_maint_set.add((am["automezzo_id"], am["tipo_norm"]))

    where_rep = "WHERE a.reparto_assegnato_id = :rep_id" if reparto_id is not None else ""
    q_params = {"rep_id": reparto_id} if reparto_id is not None else {}

    programmate_query = conn.execute(text(f"""
        SELECT 
            a.automezzo_id, a.targa, b.nome as marca, a.modello, a.km_attuali, a.data_immatricolazione,
            tm.tipo_manutenzione_id, tm.nome as tipo_nome, tm.scadenza_mesi, tm.scadenza_anni, tm.scadenza_km,
            atm.data_inizio_calcolo, atm.km_partenza_calcolo,
            (SELECT MAX(r.data_registrazione) FROM registro_km_automezzi r WHERE r.automezzo_id = a.automezzo_id) as data_aggiornamento_km
        FROM automezzi a
        JOIN marche_automezzi b ON a.marca_id = b.marca_id
        JOIN automezzi_tipi_manutenzione atm ON a.automezzo_id = atm.automezzo_id
        JOIN tipi_manutenzione tm ON atm.tipo_manutenzione_id = tm.tipo_manutenzione_id
        {where_rep}
        ORDER BY b.nome, a.modello, tm.nome
    """), q_params).mappings().all()

    def add_months(sourcedate, months):
        month = sourcedate.month - 1 + months
        year = sourcedate.year + month // 12
        month = month % 12 + 1
        day = min(sourcedate.day, [31, 29 if year%4==0 and (not year%100==0 or year%400==0) else 28, 31,30,31,30,31,31,30,31,30,31][month-1])
        return datetime.date(year, month, day)

    tags_map = _get_tags_map_for_automezzi(conn)
    manutenzioni_programmate = []
    oggi = datetime.date.today()

    for row in programmate_query:
        prog = dict(row)
        prog['tags'] = tags_map.get(prog['automezzo_id'], [])
        prog['tag_ids'] = [t['tag_id'] for t in prog['tags']]
        t_norm = (prog.get('tipo_nome') or '').strip().lower()

        d_imm = prog.get('data_immatricolazione')
        prog['data_immatricolazione_formatted'] = None
        if d_imm:
            try:
                d_str = str(d_imm).strip()
                if len(d_str) >= 10 and d_str[4] in ('-', '/'):
                    parts = d_str[:10].split(d_str[4])
                    if len(parts) == 3 and len(parts[0]) == 4:
                        prog['data_immatricolazione_formatted'] = f"{parts[2]}/{parts[1]}/{parts[0]}"
                    else:
                        prog['data_immatricolazione_formatted'] = d_str[:10]
                else:
                    prog['data_immatricolazione_formatted'] = d_str
            except Exception:
                prog['data_immatricolazione_formatted'] = str(d_imm)

        d_agg = prog.get('data_aggiornamento_km')
        prog['data_aggiornamento_km_formatted'] = None
        if d_agg:
            try:
                d_str = str(d_agg).strip()
                if len(d_str) >= 10 and d_str[4] in ('-', '/'):
                    parts = d_str[:10].split(d_str[4])
                    if len(parts) == 3:
                        if len(parts[0]) == 4:
                            prog['data_aggiornamento_km_formatted'] = f"{parts[2]}/{parts[1]}/{parts[0]}"
                        else:
                            prog['data_aggiornamento_km_formatted'] = d_str[:10]
                else:
                    prog['data_aggiornamento_km_formatted'] = d_str
            except Exception:
                prog['data_aggiornamento_km_formatted'] = str(d_agg)

        prog['scadenza_stimata_data'] = None
        prog['giorni_rimanenti'] = None
        prog['mesi_rimanenti'] = None
        tot_mesi = (prog.get('scadenza_mesi') or 0) + (prog.get('scadenza_anni') or 0) * 12
        if tot_mesi > 0 and prog['data_inizio_calcolo']:
            try:
                d_inizio = datetime.datetime.strptime(prog['data_inizio_calcolo'], "%Y-%m-%d").date()
                d_scadenza = add_months(d_inizio, tot_mesi)
                prog['scadenza_stimata_data'] = d_scadenza
                prog['giorni_rimanenti'] = (d_scadenza - oggi).days
                prog['mesi_rimanenti'] = int(math.floor(prog['giorni_rimanenti'] / 30.4375))
            except Exception:
                pass
        
        prog['scadenza_stimata_km'] = None
        prog['km_rimanenti'] = None
        prog['km_migliaia_rimanenti'] = None
        if prog['scadenza_km'] and prog['km_partenza_calcolo'] is not None:
            prog['scadenza_stimata_km'] = prog['km_partenza_calcolo'] + prog['scadenza_km']
            if prog['km_attuali'] is not None:
                prog['km_rimanenti'] = prog['scadenza_stimata_km'] - prog['km_attuali']
                prog['km_migliaia_rimanenti'] = int(math.floor(prog['km_rimanenti'] / 1000.0))
        
        is_scaduta = False
        is_warning = False
        
        if prog['giorni_rimanenti'] is not None:
            if prog['giorni_rimanenti'] < 0:
                is_scaduta = True
            elif prog['giorni_rimanenti'] <= 30:
                is_warning = True
                
        if prog['km_rimanenti'] is not None:
            if prog['km_rimanenti'] < 0:
                is_scaduta = True
            elif prog['km_rimanenti'] <= 1000:
                is_warning = True
                
        if (prog['automezzo_id'], t_norm) in active_maint_set:
            prog['stato_scadenza'] = "In Corso"
            prog['alert_class'] = "info text-dark"
            prog['is_in_corso'] = True
        elif is_scaduta:
            prog['stato_scadenza'] = "Scaduta"
            prog['alert_class'] = "danger"
            prog['is_in_corso'] = False
        elif is_warning:
            prog['stato_scadenza'] = "In Scadenza"
            prog['alert_class'] = "warning text-dark"
            prog['is_in_corso'] = False
        else:
            prog['stato_scadenza'] = "Regolare"
            prog['alert_class'] = "success"
            prog['is_in_corso'] = False
            
        manutenzioni_programmate.append(prog)

    return manutenzioni_programmate


@router.get("/admin/automezzi/manutenzioni", response_class=HTMLResponse)
def list_manutenzioni(r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    with engine.connect() as conn:
        is_fm = (user.get("ruolo") == "fleet_manager")
        user_reparto_id = None
        if is_fm:
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()

        rep_where = ""
        rep_params = {}
        if is_fm:
            if user_reparto_id is not None:
                rep_where = "WHERE a.reparto_assegnato_id = :rep_id"
                rep_params["rep_id"] = user_reparto_id
            else:
                rep_where = "WHERE 1=0"

        all_tags = [dict(t) for t in conn.execute(text("SELECT * FROM tag_automezzi ORDER BY nome")).mappings().all()]
        tags_map = _get_tags_map_for_automezzi(conn)

        maint_rows = conn.execute(text(f"""
            SELECT m.*, a.targa, b.nome as marca, a.modello, a.proprieta
            FROM manutenzioni_automezzi m
            JOIN automezzi a ON m.automezzo_id = a.automezzo_id
            JOIN marche_automezzi b ON a.marca_id = b.marca_id
            {rep_where}
            ORDER BY m.manutenzione_id DESC
        """), rep_params).mappings().all()

        manutenzioni = []
        for m_raw in maint_rows:
            m_dict = dict(m_raw)
            m_dict["tags"] = tags_map.get(m_dict["automezzo_id"], [])
            m_dict["tag_ids"] = [t["tag_id"] for t in m_dict["tags"]]
            manutenzioni.append(m_dict)
        
        veicoli = conn.execute(text(f"""
            SELECT a.automezzo_id, a.targa, b.nome as marca, a.modello, a.km_attuali, a.data_immatricolazione 
            FROM automezzi a 
            JOIN marche_automezzi b ON a.marca_id = b.marca_id 
            {rep_where}
            ORDER BY b.nome, a.modello
        """), rep_params).all()
        
        manutenzioni_programmate = _get_manutenzioni_programmate(
            conn,
            reparto_id=user_reparto_id if is_fm else None,
            restrict_empty=(is_fm and user_reparto_id is None)
        )
            
        # Fetch tipi_manutenzione for the add modal
        tipi_manutenzione_mappings = conn.execute(text("SELECT * FROM tipi_manutenzione ORDER BY nome")).mappings().all()
        tipi_manutenzione = [dict(t) for t in tipi_manutenzione_mappings]
        
        # Map last completed maintenance for each (automezzo_id, tipo_servizio)
        last_maint_map = {}
        for row in conn.execute(text("""
            SELECT m.automezzo_id, m.tipo_servizio, m.data_fine, m.data_inizio, m.km_fine, m.km_registrati
            FROM manutenzioni_automezzi m
            INNER JOIN (
                SELECT automezzo_id, tipo_servizio, MAX(manutenzione_id) as max_id
                FROM manutenzioni_automezzi
                WHERE data_fine IS NOT NULL AND data_fine != ''
                GROUP BY automezzo_id, tipo_servizio
            ) latest ON m.manutenzione_id = latest.max_id
        """)).mappings().all():
            serv_key = (row["tipo_servizio"] or "").strip().lower()
            key = f"{row['automezzo_id']}_{serv_key}"
            last_maint_map[key] = {
                "data": row["data_fine"] or row["data_inizio"],
                "km": row["km_fine"] or row["km_registrati"] or 0
            }

    import_result = r.session.pop("import_manutenzioni_result", None)

    return templates.TemplateResponse(r, "admin_automezzi_manutenzioni.html", {
        "request": r, "cfg": CFG, "user": user, "manutenzioni": manutenzioni, "veicoli": veicoli, 
        "manutenzioni_programmate": manutenzioni_programmate, "tipi_manutenzione": tipi_manutenzione,
        "last_maint_map": last_maint_map, "import_result": import_result, "all_tags": all_tags
    })


@router.get("/admin/automezzi/manutenzioni/programmate", response_class=HTMLResponse)
def list_manutenzioni_programmate(
    r: Request,
    page: typing.Any = Query(1),
    per_page: typing.Any = Query(50),
    targa: str = Query(None),
    stato: str = Query(None),
    tag_id: typing.Any = Query(None),
    mesi_da: typing.Any = Query(None),
    mesi_a: typing.Any = Query(None),
    sort_by: str = Query(None),
    sort_dir: str = Query("asc")
):
    if "user" not in r.session:
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    def _to_int(val, default_val):
        try:
            return max(1, int(getattr(val, 'default', val)))
        except (ValueError, TypeError):
            return default_val

    def _to_str(val):
        if val is None:
            return ""
        v = getattr(val, 'default', val)
        if v is None or isinstance(v, type(Ellipsis)):
            return ""
        return str(v).strip()

    page = _to_int(page, 1)
    per_page = _to_int(per_page, 50)
    if per_page not in (25, 50, 100, 200):
        per_page = 50

    targa_str = _to_str(targa).upper()
    stato_str = _to_str(stato)
    tag_id_str = _to_str(tag_id)
    tag_id_val = int(tag_id_str) if tag_id_str.isdigit() else None

    mesi_da_str = _to_str(mesi_da)
    mesi_da_val = int(mesi_da_str) if mesi_da_str.isdigit() or (mesi_da_str.startswith('-') and mesi_da_str[1:].isdigit()) else None

    mesi_a_str = _to_str(mesi_a)
    mesi_a_val = int(mesi_a_str) if mesi_a_str.isdigit() or (mesi_a_str.startswith('-') and mesi_a_str[1:].isdigit()) else None

    with engine.connect() as conn:
        is_fm = (user.get("ruolo") == "fleet_manager")
        user_reparto_id = None
        if is_fm:
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()

        rep_where = ""
        rep_and = ""
        rep_params = {}
        if is_fm:
            if user_reparto_id is not None:
                rep_where = "WHERE a.reparto_assegnato_id = :rep_id"
                rep_and = "AND reparto_assegnato_id = :rep_id"
                rep_params["rep_id"] = user_reparto_id
            else:
                rep_where = "WHERE 1=0"
                rep_and = "AND 1=0"

        all_tags = [dict(t) for t in conn.execute(text("SELECT * FROM tag_automezzi ORDER BY nome")).mappings().all()]
        tags_map = _get_tags_map_for_automezzi(conn)
        all_programmate = _get_manutenzioni_programmate(
            conn,
            reparto_id=user_reparto_id if is_fm else None,
            restrict_empty=(is_fm and user_reparto_id is None)
        )

        veicoli = conn.execute(text(f"""
            SELECT a.automezzo_id, a.targa, b.nome as marca, a.modello, a.km_attuali, a.data_immatricolazione 
            FROM automezzi a 
            JOIN marche_automezzi b ON a.marca_id = b.marca_id 
            {rep_where}
            ORDER BY b.nome, a.modello
        """), rep_params).all()

        tipi_manutenzione_mappings = conn.execute(text("SELECT * FROM tipi_manutenzione ORDER BY nome")).mappings().all()
        tipi_manutenzione = [dict(t) for t in tipi_manutenzione_mappings]

        last_maint_map = {}
        for row in conn.execute(text("""
            SELECT m.automezzo_id, m.tipo_servizio, m.data_fine, m.data_inizio, m.km_fine, m.km_registrati
            FROM manutenzioni_automezzi m
            INNER JOIN (
                SELECT automezzo_id, tipo_servizio, MAX(manutenzione_id) as max_id
                FROM manutenzioni_automezzi
                WHERE data_fine IS NOT NULL AND data_fine != ''
                GROUP BY automezzo_id, tipo_servizio
            ) latest ON m.manutenzione_id = latest.max_id
        """)).mappings().all():
            serv_key = (row["tipo_servizio"] or "").strip().lower()
            key = f"{row['automezzo_id']}_{serv_key}"
            last_maint_map[key] = {
                "data": row["data_fine"] or row["data_inizio"],
                "km": row["km_fine"] or row["km_registrati"] or 0
            }

        opt_targhe = [row[0] for row in conn.execute(text(f"SELECT DISTINCT targa FROM automezzi WHERE targa IS NOT NULL AND targa != '' {rep_and} ORDER BY targa"), rep_params).all()]

        veicoli_senza_prog_raw = conn.execute(text("""
            SELECT 
                a.automezzo_id, a.targa, b.nome as marca, a.modello, a.km_attuali, a.stato, a.data_immatricolazione,
                (SELECT MAX(r.data_registrazione) FROM registro_km_automezzi r WHERE r.automezzo_id = a.automezzo_id) as data_aggiornamento_km
            FROM automezzi a
            JOIN marche_automezzi b ON a.marca_id = b.marca_id
            WHERE a.automezzo_id NOT IN (
                SELECT DISTINCT automezzo_id FROM automezzi_tipi_manutenzione
            )
            ORDER BY b.nome, a.modello
        """)).mappings().all()

        veicoli_senza_programmazione = []
        for v in veicoli_senza_prog_raw:
            v_dict = dict(v)
            v_dict["tags"] = tags_map.get(v_dict["automezzo_id"], [])
            v_dict["tag_ids"] = [t["tag_id"] for t in v_dict["tags"]]

            d_imm = v_dict.get('data_immatricolazione')
            v_dict['data_immatricolazione_formatted'] = None
            if d_imm:
                try:
                    d_str = str(d_imm).strip()
                    if len(d_str) >= 10 and d_str[4] in ('-', '/'):
                        parts = d_str[:10].split(d_str[4])
                        if len(parts) == 3 and len(parts[0]) == 4:
                            v_dict['data_immatricolazione_formatted'] = f"{parts[2]}/{parts[1]}/{parts[0]}"
                        else:
                            v_dict['data_immatricolazione_formatted'] = d_str[:10]
                    else:
                        v_dict['data_immatricolazione_formatted'] = d_str
                except Exception:
                    v_dict['data_immatricolazione_formatted'] = str(d_imm)

            d_agg = v_dict.get('data_aggiornamento_km')
            v_dict['data_aggiornamento_km_formatted'] = None
            if d_agg:
                try:
                    d_str = str(d_agg).strip()
                    if len(d_str) >= 10 and d_str[4] in ('-', '/'):
                        parts = d_str[:10].split(d_str[4])
                        if len(parts) == 3:
                            if len(parts[0]) == 4:
                                v_dict['data_aggiornamento_km_formatted'] = f"{parts[2]}/{parts[1]}/{parts[0]}"
                            else:
                                v_dict['data_aggiornamento_km_formatted'] = d_str[:10]
                    else:
                        v_dict['data_aggiornamento_km_formatted'] = d_str
                except Exception:
                    v_dict['data_aggiornamento_km_formatted'] = str(d_agg)

            t_clean = (v_dict.get("targa") or "").strip().upper()
            if targa_str:
                norm_search = targa_str.replace(" ", "").replace("-", "")
                norm_targa = t_clean.replace(" ", "").replace("-", "")
                if norm_search not in norm_targa:
                    continue
            if tag_id_val and tag_id_val not in v_dict.get("tag_ids", []):
                continue
            if mesi_da_val is not None or mesi_a_val is not None:
                continue

            veicoli_senza_programmazione.append(v_dict)

    filtered = []
    totale_in_corso = 0
    totale_scadute = 0
    totale_in_scadenza = 0
    totale_regolari = 0

    for prog in all_programmate:
        if prog["stato_scadenza"] == "In Corso":
            totale_in_corso += 1
        elif prog["stato_scadenza"] == "Scaduta":
            totale_scadute += 1
        elif prog["stato_scadenza"] == "In Scadenza":
            totale_in_scadenza += 1
        else:
            totale_regolari += 1

        t_clean = (prog.get("targa") or "").strip().upper()
        if targa_str:
            norm_search = targa_str.replace(" ", "").replace("-", "")
            norm_targa = t_clean.replace(" ", "").replace("-", "")
            if norm_search not in norm_targa:
                continue

        if stato_str and prog.get("stato_scadenza") != stato_str:
            continue

        if tag_id_val and tag_id_val not in prog.get("tag_ids", []):
            continue

        m_rim = prog.get("mesi_rimanenti")
        if mesi_da_val is not None:
            if m_rim is None or m_rim < mesi_da_val:
                continue
        if mesi_a_val is not None:
            if m_rim is None or m_rim > mesi_a_val:
                continue

        filtered.append(prog)

    sort_by_str = _to_str(sort_by)
    sort_dir_str = _to_str(sort_dir).lower()
    if sort_dir_str not in ("asc", "desc"):
        sort_dir_str = "asc"

    if sort_by_str:
        def get_sort_key(item):
            if sort_by_str == "veicolo":
                return (item.get("marca", "") + " " + item.get("modello", "")).lower()
            elif sort_by_str == "targa":
                return item.get("targa", "").lower()
            elif sort_by_str == "immatricolazione":
                return item.get("data_immatricolazione", "") or ""
            elif sort_by_str == "tipo":
                return (item.get("tipo_nome", "") or "").lower()
            elif sort_by_str == "km_attuali":
                return item.get("km_attuali") or 0
            elif sort_by_str == "scadenza_data":
                return str(item.get("scadenza_stimata_data") or "")
            elif sort_by_str == "mesi_mancanti":
                return item.get("mesi_rimanenti") if item.get("mesi_rimanenti") is not None else 999999
            elif sort_by_str == "scadenza_km":
                return item.get("scadenza_stimata_km") or 0
            elif sort_by_str == "km_mancanti":
                return item.get("km_migliaia_rimanenti") if item.get("km_migliaia_rimanenti") is not None else 999999
            elif sort_by_str == "stato":
                return (item.get("stato_scadenza", "") or "").lower()
            return 0

        filtered.sort(key=get_sort_key, reverse=(sort_dir_str == "desc"))

    totale_programmate = len(all_programmate)
    total_items = len(filtered)
    total_pages = max(1, math.ceil(total_items / per_page))
    if page > total_pages:
        page = total_pages
    offset = (page - 1) * per_page
    programmate_page = filtered[offset : offset + per_page]

    start_p = max(1, page - 3)
    end_p = min(total_pages, start_p + 6)
    if end_p - start_p < 6:
        start_p = max(1, end_p - 6)
    page_numbers = list(range(start_p, end_p + 1))

    from urllib.parse import urlencode

    def make_url(p_num, size=per_page):
        p_num = max(1, min(p_num, total_pages))
        params_dict = {"page": p_num, "per_page": size}
        if targa_str: params_dict["targa"] = targa_str
        if stato_str: params_dict["stato"] = stato_str
        if tag_id_val: params_dict["tag_id"] = tag_id_val
        if mesi_da_val is not None: params_dict["mesi_da"] = mesi_da_val
        if mesi_a_val is not None: params_dict["mesi_a"] = mesi_a_val
        if sort_by_str: params_dict["sort_by"] = sort_by_str
        if sort_dir_str: params_dict["sort_dir"] = sort_dir_str
        return f"/admin/automezzi/manutenzioni/programmate?{urlencode(params_dict)}"

    pagination = {
        "page": page,
        "per_page": per_page,
        "total_items": total_items,
        "total_pages": total_pages,
        "has_prev": page > 1,
        "has_next": page < total_pages,
        "prev_page": page - 1,
        "next_page": page + 1,
        "first_url": make_url(1),
        "prev_url": make_url(page - 1),
        "next_url": make_url(page + 1),
        "last_url": make_url(total_pages),
        "pages": [{"num": p, "url": make_url(p), "is_active": p == page} for p in page_numbers],
        "per_page_options": [{"count": n, "url": make_url(1, n), "is_selected": n == per_page} for n in (25, 50, 100, 200)],
        "page_start": offset + 1 if total_items > 0 else 0,
        "page_end": min(offset + per_page, total_items)
    }

    return templates.TemplateResponse(r, "admin_automezzi_manutenzioni_programmate.html", {
        "request": r, "cfg": CFG, "user": user,
        "manutenzioni_programmate": programmate_page,
        "veicoli": veicoli,
        "veicoli_senza_programmazione": veicoli_senza_programmazione,
        "tipi_manutenzione": tipi_manutenzione,
        "last_maint_map": last_maint_map,
        "totale_programmate": totale_programmate,
        "totale_in_corso": totale_in_corso,
        "totale_scadute": totale_scadute,
        "totale_in_scadenza": totale_in_scadenza,
        "totale_regolari": totale_regolari,
        "opt_targhe": opt_targhe,
        "all_tags": all_tags,
        "pagination": pagination,
        "sort_by": sort_by_str,
        "sort_dir": sort_dir_str,
        "filters": {"targa": targa_str, "stato": stato_str, "tag_id": tag_id_val, "mesi_da": mesi_da_val, "mesi_a": mesi_a_val, "sort_by": sort_by_str, "sort_dir": sort_dir_str}
    })


@router.get("/admin/automezzi/manutenzioni/storico", response_class=HTMLResponse)
def list_manutenzioni_storico(
    r: Request,
    page: typing.Any = Query(1),
    per_page: typing.Any = Query(50),
    q: str = Query(None),
    targa: str = Query(None),
    data_dal: str = Query(None),
    data_al: str = Query(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    def _to_int(val, default_val):
        try:
            return max(1, int(getattr(val, 'default', val)))
        except (ValueError, TypeError):
            return default_val

    page = _to_int(page, 1)
    per_page = _to_int(per_page, 50)
    if per_page not in (25, 50, 100, 200):
        per_page = 50

    def _to_str(val):
        if val is None:
            return ""
        v = getattr(val, 'default', val)
        if v is None or isinstance(v, type(Ellipsis)):
            return ""
        return str(v).strip()

    q_str = _to_str(q)
    targa_str = _to_str(targa).upper()
    data_dal_str = _to_str(data_dal)
    data_al_str = _to_str(data_al)

    with engine.connect() as conn:
        is_fm = (user.get("ruolo") == "fleet_manager")
        user_reparto_id = None
        if is_fm:
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()

        rep_and_a = ""
        rep_and_plain = ""
        rep_params = {}
        if is_fm:
            if user_reparto_id is not None:
                rep_and_a = "AND a.reparto_assegnato_id = :rep_id"
                rep_and_plain = "AND reparto_assegnato_id = :rep_id"
                rep_params["rep_id"] = user_reparto_id
            else:
                rep_and_a = "AND 1=0"
                rep_and_plain = "AND 1=0"

        all_completed = conn.execute(text(f"""
            SELECT m.*, a.targa, b.nome as marca, a.modello, a.proprieta
            FROM manutenzioni_automezzi m
            JOIN automezzi a ON m.automezzo_id = a.automezzo_id
            JOIN marche_automezzi b ON a.marca_id = b.marca_id
            WHERE m.data_fine IS NOT NULL AND m.data_fine != '' {rep_and_a}
            ORDER BY m.manutenzione_id DESC
        """), rep_params).mappings().all()

        opt_targhe = [row[0] for row in conn.execute(text(f"SELECT DISTINCT targa FROM automezzi WHERE targa IS NOT NULL AND targa != '' {rep_and_plain} ORDER BY targa"), rep_params).all()]

    filtered = []
    for m in all_completed:
        m_dict = dict(m)
        t_clean = str(m_dict.get("targa") or "").strip().upper()
        if targa_str and t_clean != targa_str:
            continue

        d_fine = str(m_dict.get("data_fine") or m_dict.get("data_inizio") or "").strip()
        if data_dal_str and d_fine < data_dal_str:
            continue
        if data_al_str and d_fine > data_al_str:
            continue

        if q_str:
            needle = q_str.lower()
            haystack = f"{t_clean} {m_dict.get('marca') or ''} {m_dict.get('modello') or ''} {m_dict.get('luogo') or ''} {m_dict.get('tipo_servizio') or ''} {m_dict.get('note') or ''}".lower()
            if needle not in haystack:
                continue

        filtered.append(m_dict)

    totale_completate = len(filtered)
    totale_costo = sum(float(m.get("costo") or 0) for m in filtered)
    veicoli_coinvolti = len(set(m.get("targa") for m in filtered if m.get("targa")))

    total_items = len(filtered)
    total_pages = max(1, math.ceil(total_items / per_page))
    if page > total_pages:
        page = total_pages
    offset = (page - 1) * per_page
    storico_page = filtered[offset : offset + per_page]

    start_p = max(1, page - 3)
    end_p = min(total_pages, start_p + 6)
    if end_p - start_p < 6:
        start_p = max(1, end_p - 6)
    page_numbers = list(range(start_p, end_p + 1))

    from urllib.parse import urlencode

    def make_url(p_num, size=per_page):
        p_num = max(1, min(p_num, total_pages))
        params_dict = {"page": p_num, "per_page": size}
        if q_str: params_dict["q"] = q_str
        if targa_str: params_dict["targa"] = targa_str
        if data_dal_str: params_dict["data_dal"] = data_dal_str
        if data_al_str: params_dict["data_al"] = data_al_str
        return f"/admin/automezzi/manutenzioni/storico?{urlencode(params_dict)}"

    pagination = {
        "page": page,
        "per_page": per_page,
        "total_items": total_items,
        "total_pages": total_pages,
        "has_prev": page > 1,
        "has_next": page < total_pages,
        "prev_page": page - 1,
        "next_page": page + 1,
        "first_url": make_url(1),
        "prev_url": make_url(page - 1),
        "next_url": make_url(page + 1),
        "last_url": make_url(total_pages),
        "pages": [{"num": p, "url": make_url(p), "is_active": p == page} for p in page_numbers],
        "per_page_options": [{"count": n, "url": make_url(1, n), "is_selected": n == per_page} for n in (25, 50, 100, 200)],
        "page_start": offset + 1 if total_items > 0 else 0,
        "page_end": min(offset + per_page, total_items)
    }

    import_result = r.session.pop("import_manutenzioni_result", None)

    return templates.TemplateResponse(r, "admin_automezzi_manutenzioni_storico.html", {
        "request": r, "cfg": CFG, "user": user,
        "manutenzioni_storico": storico_page,
        "totale_completate": totale_completate,
        "totale_costo": round(totale_costo, 2),
        "veicoli_coinvolti": veicoli_coinvolti,
        "opt_targhe": opt_targhe,
        "pagination": pagination,
        "import_result": import_result,
        "filters": {"q": q_str, "targa": targa_str, "data_dal": data_dal_str, "data_al": data_al_str}
    })

@router.post("/admin/automezzi/manutenzioni/nuova")
def add_manutenzione(
    r: Request,
    automezzo_id: int = Form(...),
    tipo_servizio: str = Form(...),
    data_inizio: str = Form(...),
    ora_inizio: str = Form(...),
    km_registrati: int = Form(...),
    luogo: str = Form(None),
    bloccante: int = Form(0),
    note: str = Form(None)
):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO manutenzioni_automezzi (
                automezzo_id, tipo_servizio, data_inizio, ora_inizio, km_registrati, luogo, bloccante, note
            ) VALUES (
                :automezzo_id, :tipo_servizio, :data_inizio, :ora_inizio, :km_registrati, :luogo, :bloccante, :note
            )
        """), {
            "automezzo_id": automezzo_id, "tipo_servizio": tipo_servizio, "data_inizio": data_inizio,
            "ora_inizio": ora_inizio, "km_registrati": km_registrati,
            "luogo": (luogo or "").strip() or "Officina non specificata",
            "bloccante": bloccante,
            "note": note
        })
        
        if bloccante == 1:
            conn.execute(text("""
                UPDATE automezzi 
                SET stato = 'In Manutenzione', km_attuali = CASE WHEN :km_registrati > km_attuali THEN :km_registrati ELSE km_attuali END
                WHERE automezzo_id = :automezzo_id
            """), {"automezzo_id": automezzo_id, "km_registrati": km_registrati})
        else:
            conn.execute(text("""
                UPDATE automezzi 
                SET km_attuali = CASE WHEN :km_registrati > km_attuali THEN :km_registrati ELSE km_attuali END
                WHERE automezzo_id = :automezzo_id
            """), {"automezzo_id": automezzo_id, "km_registrati": km_registrati})
            
    return RedirectResponse(url="/admin/automezzi/manutenzioni", status_code=303)

@router.post("/admin/automezzi/manutenzioni/completa/{id}")
def complete_manutenzione(
    id: int,
    r: Request,
    data_fine: str = Form(...),
    ora_fine: str = Form(...),
    km_fine: int = Form(...),
    costo: str = Form(None),
    note_finali: str = Form(None)
):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    costo_val = None
    if costo and str(costo).strip():
        try:
            costo_val = float(str(costo).strip().replace("€", "").replace(" ", "").replace(",", "."))
        except (ValueError, TypeError):
            costo_val = None

    with engine.begin() as conn:
        m = conn.execute(text("SELECT automezzo_id, bloccante, note FROM manutenzioni_automezzi WHERE manutenzione_id = :id"), {"id": id}).first()
        if m:
            note_complete = (m.note or "") + (f" | Resoconto finale: {note_finali}" if note_finali else "")
            conn.execute(text("""
                UPDATE manutenzioni_automezzi
                SET data_fine = :data_fine, ora_fine = :ora_fine, km_fine = :km_fine, costo = :costo, note = :note
                WHERE manutenzione_id = :id
            """), {"id": id, "data_fine": data_fine, "ora_fine": ora_fine, "km_fine": km_fine, "costo": costo_val, "note": note_complete})
            
            conn.execute(text("""
                UPDATE automezzi
                SET stato = 'Disponibile', km_attuali = CASE WHEN :km_fine > km_attuali THEN :km_fine ELSE km_attuali END
                WHERE automezzo_id = :automezzo_id
            """), {"automezzo_id": m.automezzo_id, "km_fine": km_fine})
            
    return RedirectResponse(url="/admin/automezzi/manutenzioni", status_code=303)

@router.post("/admin/automezzi/manutenzioni/modifica/{id}")
def edit_manutenzione_completata(
    id: int,
    r: Request,
    data_fine: typing.Optional[str] = Form(None),
    km_fine: typing.Optional[int] = Form(None),
    costo: typing.Optional[float] = Form(None),
    luogo: typing.Optional[str] = Form(None),
    note: typing.Optional[str] = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    with engine.begin() as conn:
        m = conn.execute(text("SELECT automezzo_id FROM manutenzioni_automezzi WHERE manutenzione_id = :id"), {"id": id}).mappings().first()
        if m:
            conn.execute(text("""
                UPDATE manutenzioni_automezzi
                SET data_fine = :data_fine,
                    km_fine = :km_fine,
                    km_registrati = COALESCE(:km_fine, km_registrati),
                    costo = :costo,
                    luogo = :luogo,
                    note = :note
                WHERE manutenzione_id = :id
            """), {
                "id": id,
                "data_fine": data_fine.strip() if data_fine else None,
                "km_fine": km_fine,
                "costo": costo,
                "luogo": (luogo or "").strip() or "Officina non specificata",
                "note": note.strip() if note else None
            })
            if km_fine and km_fine > 0:
                conn.execute(text("""
                    UPDATE automezzi
                    SET km_attuali = CASE WHEN :km_fine > COALESCE(km_attuali, 0) THEN :km_fine ELSE km_attuali END
                    WHERE automezzo_id = :aid
                """), {"aid": m["automezzo_id"], "km_fine": km_fine})

    referer = r.headers.get("referer", "")
    target = "/admin/automezzi/manutenzioni/storico" if "/storico" in referer else "/admin/automezzi/manutenzioni"
    return RedirectResponse(url=f"{target}?msg=updated", status_code=303)

@router.post("/admin/automezzi/manutenzioni/elimina/{id}")
def delete_manutenzione(id: int, r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        m = conn.execute(text("SELECT automezzo_id, data_fine, bloccante FROM manutenzioni_automezzi WHERE manutenzione_id = :id"), {"id": id}).first()
        if m and not m.data_fine and m.bloccante == 1:
            conn.execute(text("UPDATE automezzi SET stato = 'Disponibile' WHERE automezzo_id = :automezzo_id"), {"automezzo_id": m.automezzo_id})
        conn.execute(text("DELETE FROM manutenzioni_automezzi WHERE manutenzione_id = :id"), {"id": id})
        
    referer = r.headers.get("referer", "")
    target = "/admin/automezzi/manutenzioni/storico" if "/storico" in referer else "/admin/automezzi/manutenzioni"
    return RedirectResponse(url=f"{target}?msg=deleted", status_code=303)

@router.post("/admin/automezzi/manutenzioni/programma")
def programma_manutenzione_automezzo(
    automezzo_id: int = Form(...),
    tipo_manutenzione_id: int = Form(...),
    km_partenza_calcolo: typing.Optional[int] = Form(None),
    data_inizio_calcolo: typing.Optional[str] = Form(None),
    r: Request = None
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    with engine.begin() as conn:
        if not data_inizio_calcolo or km_partenza_calcolo is None:
            tm = conn.execute(text("SELECT nome FROM tipi_manutenzione WHERE tipo_manutenzione_id = :tid"), {"tid": tipo_manutenzione_id}).mappings().first()
            if tm:
                last_m = conn.execute(text("""
                    SELECT data_fine, data_inizio, km_fine, km_registrati 
                    FROM manutenzioni_automezzi 
                    WHERE automezzo_id = :aid AND LOWER(tipo_servizio) = LOWER(:tnome) AND data_fine IS NOT NULL AND data_fine != ''
                    ORDER BY manutenzione_id DESC LIMIT 1
                """), {"aid": automezzo_id, "tnome": tm["nome"]}).mappings().first()

                if last_m:
                    if not data_inizio_calcolo:
                        data_inizio_calcolo = last_m["data_fine"] or last_m["data_inizio"]
                    if km_partenza_calcolo is None:
                        km_partenza_calcolo = last_m["km_fine"] or last_m["km_registrati"] or 0
                else:
                    if not data_inizio_calcolo:
                        car_imm = conn.execute(text("SELECT data_immatricolazione FROM automezzi WHERE automezzo_id = :aid"), {"aid": automezzo_id}).scalar()
                        if car_imm and str(car_imm).strip():
                            data_inizio_calcolo = str(car_imm).strip()
                        else:
                            data_inizio_calcolo = datetime.date.today().strftime("%Y-%m-%d")
                    if km_partenza_calcolo is None:
                        car_km = conn.execute(text("SELECT km_attuali FROM automezzi WHERE automezzo_id = :aid"), {"aid": automezzo_id}).scalar()
                        km_partenza_calcolo = car_km or 0

        existing = conn.execute(text("""
            SELECT 1 FROM automezzi_tipi_manutenzione 
            WHERE automezzo_id = :aid AND tipo_manutenzione_id = :tid
        """), {"aid": automezzo_id, "tid": tipo_manutenzione_id}).first()

        if existing:
            conn.execute(text("""
                UPDATE automezzi_tipi_manutenzione 
                SET data_inizio_calcolo = :data_i, km_partenza_calcolo = :km_p 
                WHERE automezzo_id = :aid AND tipo_manutenzione_id = :tid
            """), {
                "aid": automezzo_id, "tid": tipo_manutenzione_id,
                "data_i": data_inizio_calcolo, "km_p": km_partenza_calcolo
            })
        else:
            conn.execute(text("""
                INSERT INTO automezzi_tipi_manutenzione (automezzo_id, tipo_manutenzione_id, data_inizio_calcolo, km_partenza_calcolo)
                VALUES (:aid, :tid, :data_i, :km_p)
            """), {
                "aid": automezzo_id, "tid": tipo_manutenzione_id,
                "data_i": data_inizio_calcolo, "km_p": km_partenza_calcolo
            })

    referer = r.headers.get("referer", "")
    target_url = "/admin/automezzi/manutenzioni/programmate?msg=prog_added" if "programmate" in referer else "/admin/automezzi/manutenzioni?msg=prog_added"
    return RedirectResponse(url=target_url, status_code=303)

@router.post("/admin/automezzi/manutenzioni/programma/elimina")
def elimina_programma_manutenzione(
    automezzo_id: int = Form(...),
    tipo_manutenzione_id: int = Form(...),
    r: Request = None
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    with engine.begin() as conn:
        conn.execute(text("""
            DELETE FROM automezzi_tipi_manutenzione 
            WHERE automezzo_id = :aid AND tipo_manutenzione_id = :tid
        """), {"aid": automezzo_id, "tid": tipo_manutenzione_id})

    referer = r.headers.get("referer", "")
    target_url = "/admin/automezzi/manutenzioni/programmate?msg=prog_deleted" if "programmate" in referer else "/admin/automezzi/manutenzioni?msg=prog_deleted"
    return RedirectResponse(url=target_url, status_code=303)


@router.post("/admin/automezzi/manutenzioni/genera-revisioni")
def genera_revisioni_automatiche(r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    count_created = 0
    oggi = datetime.date.today()

    def add_months_local(sourcedate, months):
        month = sourcedate.month - 1 + months
        year = sourcedate.year + month // 12
        month = month % 12 + 1
        day = min(sourcedate.day, [31, 29 if year % 4 == 0 and (not year % 100 == 0 or year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
        return datetime.date(year, month, day)

    def add_years_local(d, years):
        return add_months_local(d, years * 12)

    with engine.begin() as conn:
        def _get_or_create_tipo(nome: str, anni: int):
            row = conn.execute(text("SELECT tipo_manutenzione_id FROM tipi_manutenzione WHERE LOWER(TRIM(nome)) = LOWER(TRIM(:n))"), {"n": nome}).scalar()
            if row:
                return row
            conn.execute(text("""
                INSERT INTO tipi_manutenzione (nome, categoria, scadenza_anni, scadenza_mesi, scadenza_km)
                VALUES (:n, 'Revisione', :anni, 0, 0)
            """), {"n": nome, "anni": anni})
            return conn.execute(text("SELECT tipo_manutenzione_id FROM tipi_manutenzione WHERE LOWER(TRIM(nome)) = LOWER(TRIM(:n))"), {"n": nome}).scalar()

        id_rev_4 = _get_or_create_tipo("Revisione 4 anni", 4)
        id_rev_2 = _get_or_create_tipo("Revisione 2 anni", 2)

        veicoli = conn.execute(text("""
            SELECT automezzo_id, targa, km_attuali, data_immatricolazione 
            FROM automezzi 
            WHERE data_immatricolazione IS NOT NULL AND TRIM(data_immatricolazione) != ''
        """)).mappings().all()

        for v in veicoli:
            aid = v["automezzo_id"]
            d_imm_str = str(v["data_immatricolazione"]).strip()[:10]

            imm_date = None
            try:
                parts = d_imm_str.replace('/', '-').split('-')
                if len(parts) == 3:
                    if len(parts[0]) == 4:
                        imm_date = datetime.date(int(parts[0]), int(parts[1]), int(parts[2]))
                    elif len(parts[2]) == 4:
                        imm_date = datetime.date(int(parts[2]), int(parts[1]), int(parts[0]))
            except Exception:
                imm_date = None

            if not imm_date:
                continue

            # Check if vehicle ALREADY has a revision with a FUTURE expiration date
            has_future_rev = False

            # 1. Active (in-progress) revision in manutenzioni_automezzi
            in_prog = conn.execute(text("""
                SELECT 1 FROM manutenzioni_automezzi
                WHERE automezzo_id = :aid 
                  AND LOWER(tipo_servizio) LIKE '%revisione%'
                  AND (data_fine IS NULL OR data_fine = '')
            """), {"aid": aid}).first()
            if in_prog:
                has_future_rev = True

            # 2. Scheduled revision in automezzi_tipi_manutenzione with future expiration date
            if not has_future_rev:
                progs = conn.execute(text("""
                    SELECT atm.data_inizio_calcolo, tm.scadenza_anni, tm.scadenza_mesi
                    FROM automezzi_tipi_manutenzione atm
                    JOIN tipi_manutenzione tm ON atm.tipo_manutenzione_id = tm.tipo_manutenzione_id
                    WHERE atm.automezzo_id = :aid AND LOWER(tm.nome) LIKE '%revisione%'
                """), {"aid": aid}).mappings().all()

                for p in progs:
                    d_i_str = p.get("data_inizio_calcolo")
                    if not d_i_str:
                        continue
                    try:
                        d_i = datetime.datetime.strptime(str(d_i_str).strip()[:10], "%Y-%m-%d").date()
                        tot_mesi = (p.get("scadenza_mesi") or 0) + (p.get("scadenza_anni") or 0) * 12
                        if tot_mesi > 0:
                            scad = add_months_local(d_i, tot_mesi)
                            if scad >= oggi:
                                has_future_rev = True
                                break
                    except Exception:
                        pass

            # 3. Completed revision in manutenzioni_automezzi with future expiration (data_fine + 24 months >= oggi)
            if not has_future_rev:
                completed = conn.execute(text("""
                    SELECT data_fine FROM manutenzioni_automezzi
                    WHERE automezzo_id = :aid 
                      AND LOWER(tipo_servizio) LIKE '%revisione%'
                      AND data_fine IS NOT NULL AND data_fine != ''
                    ORDER BY manutenzione_id DESC LIMIT 1
                """), {"aid": aid}).mappings().first()

                if completed and completed.get("data_fine"):
                    try:
                        d_f = datetime.datetime.strptime(str(completed["data_fine"]).strip()[:10], "%Y-%m-%d").date()
                        scad = add_months_local(d_f, 24)
                        if scad >= oggi:
                            has_future_rev = True
                    except Exception:
                        pass

            if has_future_rev:
                continue

            # Calculate next future revision date as a multiple of 2 years starting from data_immatricolazione
            first_rev_date = add_years_local(imm_date, 4)

            if oggi < first_rev_date:
                # Vehicle registered less than 4 years ago
                target_tipo_id = id_rev_4
                data_inizio_calcolo = imm_date
            else:
                # Vehicle 4 years old or more: 2-year interval cycle
                target_tipo_id = id_rev_2
                next_rev_date = first_rev_date
                while next_rev_date < oggi:
                    next_rev_date = add_years_local(next_rev_date, 2)
                data_inizio_calcolo = add_years_local(next_rev_date, -2)

            # Delete any stale/expired scheduled revisions for this vehicle before inserting the updated active schedule
            conn.execute(text("""
                DELETE FROM automezzi_tipi_manutenzione 
                WHERE automezzo_id = :aid 
                  AND tipo_manutenzione_id IN (
                      SELECT tipo_manutenzione_id FROM tipi_manutenzione WHERE LOWER(nome) LIKE '%revisione%'
                  )
            """), {"aid": aid})

            conn.execute(text("""
                INSERT INTO automezzi_tipi_manutenzione (automezzo_id, tipo_manutenzione_id, data_inizio_calcolo, km_partenza_calcolo)
                VALUES (:aid, :tid, :data_i, :km_p)
            """), {
                "aid": aid,
                "tid": target_tipo_id,
                "data_i": data_inizio_calcolo.strftime("%Y-%m-%d"),
                "km_p": v["km_attuali"] or 0
            })
            count_created += 1

    return RedirectResponse(url=f"/admin/automezzi/manutenzioni/programmate?msg=revisioni_generate&count={count_created}", status_code=303)


@router.post("/admin/automezzi/manutenzioni/uniforma-targhe")
def uniforma_targhe_manutenzioni(r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    with engine.begin() as conn:
        conn.execute(text("UPDATE automezzi SET targa = UPPER(REPLACE(targa, ' ', '')) WHERE targa IS NOT NULL AND targa LIKE '% %'"))
        try:
            conn.execute(text("UPDATE rifornimenti SET targa = UPPER(REPLACE(targa, ' ', '')) WHERE targa IS NOT NULL AND targa LIKE '% %'"))
        except Exception:
            pass
        try:
            conn.execute(text("UPDATE viaggi_automezzi SET targa = UPPER(REPLACE(targa, ' ', '')) WHERE targa IS NOT NULL AND targa LIKE '% %'"))
        except Exception:
            pass

    return RedirectResponse(url="/admin/automezzi/manutenzioni?msg=targhe_uniformate", status_code=303)


def parse_csv_date(date_str: str) -> str:
    if not date_str or not str(date_str).strip():
        return ""
    s = str(date_str).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y"):
        try:
            dt = datetime.datetime.strptime(s, fmt)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s

def parse_csv_float(val) -> float:
    if val is None:
        return 0.0
    s = str(val).strip().replace("€", "").replace(" ", "").replace(",", ".")
    try:
        return float(s)
    except (ValueError, TypeError):
        return 0.0

def parse_csv_int(val) -> int:
    if val is None:
        return 0
    s = str(val).strip().replace(" ", "").replace(".", "").replace(",", "")
    try:
        return int(float(s))
    except (ValueError, TypeError):
        return 0


@router.post("/admin/automezzi/manutenzioni/importa")
def import_manutenzioni_csv(
    r: Request,
    file: UploadFile = File(...)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    content = file.file.read()
    text_content = content.decode("utf-8-sig", errors="ignore")
    delimiter = ";" if ";" in text_content else ","

    reader = csv.DictReader(io.StringIO(text_content), delimiter=delimiter)

    imported_count = 0
    duplicate_count = 0
    unmapped_count = 0
    invalid_type_count = 0
    discarded_records = []

    with engine.begin() as conn:
        # 0. Map registered tipi_manutenzione by normalized name
        valid_tipi_dict = {}
        for tm in conn.execute(text("SELECT LOWER(TRIM(nome)) as nome_norm, nome FROM tipi_manutenzione")).mappings().all():
            if tm["nome_norm"]:
                valid_tipi_dict[tm["nome_norm"]] = tm["nome"]

        # 1. Map existing automezzi by normalized targa
        veh_map = {}
        for v in conn.execute(text("SELECT automezzo_id, UPPER(REPLACE(REPLACE(targa, ' ', ''), '-', '')) as targa_norm, km_attuali FROM automezzi")).mappings().all():
            if v["targa_norm"]:
                veh_map[v["targa_norm"]] = dict(v)

        # 2. Map existing maintenance records by (targa_norm, data_str, costo_round)
        existing_records = set()
        for rec in conn.execute(text("""
            SELECT UPPER(REPLACE(REPLACE(a.targa, ' ', ''), '-', '')) as targa_norm, 
                   m.data_fine, m.data_inizio, m.costo
            FROM manutenzioni_automezzi m
            JOIN automezzi a ON m.automezzo_id = a.automezzo_id
        """)).mappings().all():
            t_n = rec["targa_norm"]
            d_val = rec["data_fine"] or rec["data_inizio"]
            c_val = round(float(rec["costo"] or 0.0), 2)
            if t_n and d_val:
                existing_records.add((t_n, d_val, c_val))

        line_num = 1
        for row in reader:
            line_num += 1
            if not row:
                continue

            # Normalize keys
            norm_row = {}
            for k, v in row.items():
                if k:
                    norm_row[k.strip().lower().replace(" ", "_")] = v

            def get_val(aliases):
                for a in aliases:
                    if a in norm_row and norm_row[a] is not None:
                        return str(norm_row[a]).strip()
                return ""

            raw_tipo = get_val(["tipo_intervento", "tipo_servizio", "tipo", "tipointervento", "servizio"])
            raw_targa = get_val(["targa", "targa_veicolo", "automezzo"])
            targa_norm = raw_targa.upper().replace(" ", "").replace("-", "")
            raw_data = get_val(["data", "data_fine", "data_intervento", "dataintervento", "data_inizio"])
            data_formatted = parse_csv_date(raw_data)
            raw_km = get_val(["km", "chilometraggio", "km_fine", "km_registrati"])
            km_val = parse_csv_int(raw_km)
            descrizione = get_val(["descrizione", "note", "resoconto", "dettagli"])
            officina = get_val(["officina", "luogo_officina", "luogo", "fornitore", "struttura"])
            raw_importo = get_val(["importo", "costo", "costo_intervento", "prezzo", "totale"])
            importo_val = parse_csv_float(raw_importo)

            # Validation check: tipo_intervento must be registered in tipi_manutenzione
            tipo_norm = raw_tipo.strip().lower() if raw_tipo else ""
            if not tipo_norm or tipo_norm not in valid_tipi_dict:
                invalid_type_count += 1
                discarded_records.append({
                    "linea": line_num,
                    "targa": raw_targa or "NON SPECIFICATA",
                    "data": data_formatted or raw_data,
                    "tipo": raw_tipo or "NON SPECIFICATO",
                    "officina": officina or "N/D",
                    "importo": importo_val,
                    "motivo": f"Tipo intervento '{raw_tipo}' non presente nei Tipi Manutenzione registrati",
                    "is_unmapped": True
                })
                continue

            official_tipo_nome = valid_tipi_dict[tipo_norm]

            # Validation check: missing vehicle in DB
            if not targa_norm or targa_norm not in veh_map:
                unmapped_count += 1
                discarded_records.append({
                    "linea": line_num,
                    "targa": raw_targa or "NON SPECIFICATA",
                    "data": data_formatted or raw_data,
                    "tipo": official_tipo_nome,
                    "officina": officina or "N/D",
                    "importo": importo_val,
                    "motivo": f"Autoveicolo '{raw_targa}' non trovato in anagrafica",
                    "is_unmapped": True
                })
                continue

            # Duplicate check: (targa, data, importo)
            costo_key = round(importo_val, 2)
            combo_key = (targa_norm, data_formatted, costo_key)
            if combo_key in existing_records:
                duplicate_count += 1
                discarded_records.append({
                    "linea": line_num,
                    "targa": raw_targa,
                    "data": data_formatted,
                    "tipo": official_tipo_nome,
                    "officina": officina or "N/D",
                    "importo": importo_val,
                    "motivo": f"Intervento duplicato (stessa targa, data {data_formatted} ed importo € {costo_key:.2f})",
                    "is_unmapped": False
                })
                continue

            # Valid record -> insert into DB
            automezzo_id = veh_map[targa_norm]["automezzo_id"]
            conn.execute(text("""
                INSERT INTO manutenzioni_automezzi (
                    automezzo_id, tipo_servizio, data_inizio, ora_inizio, data_fine, ora_fine,
                    km_registrati, km_fine, luogo, bloccante, note, costo
                ) VALUES (
                    :aid, :tipo, :data_i, '08:00', :data_f, '18:00',
                    :km_reg, :km_f, :luogo, 0, :note, :costo
                )
            """), {
                "aid": automezzo_id,
                "tipo": official_tipo_nome,
                "data_i": data_formatted or datetime.date.today().strftime("%Y-%m-%d"),
                "data_f": data_formatted or datetime.date.today().strftime("%Y-%m-%d"),
                "km_reg": km_val,
                "km_f": km_val,
                "luogo": officina or "Officina non specificata",
                "note": descrizione or None,
                "costo": importo_val
            })

            # Update vehicle km_attuali if km_val is greater
            if km_val > (veh_map[targa_norm]["km_attuali"] or 0):
                conn.execute(text("UPDATE automezzi SET km_attuali = :km WHERE automezzo_id = :aid"), {"km": km_val, "aid": automezzo_id})
                veh_map[targa_norm]["km_attuali"] = km_val

            # Register into existing_records to prevent duplicates within same CSV file
            existing_records.add(combo_key)
            imported_count += 1

    r.session["import_manutenzioni_result"] = {
        "imported_count": imported_count,
        "duplicate_count": duplicate_count,
        "unmapped_count": unmapped_count,
        "invalid_type_count": invalid_type_count,
        "discarded_records": discarded_records
    }

    return RedirectResponse(url="/admin/automezzi/manutenzioni/storico", status_code=303)

@router.get("/admin/automezzi/marche", response_class=HTMLResponse)
def list_marche(r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") != "admin":
        return RedirectResponse(url="/")
        
    with engine.connect() as conn:
        marche = conn.execute(text("SELECT * FROM marche_automezzi ORDER BY nome")).mappings().all()
        
    return templates.TemplateResponse(r, "admin_automezzi_marche.html", {
        "request": r, "cfg": CFG, "user": user, "marche": marche
    })

@router.post("/admin/automezzi/marche/nuova")
def add_marca(r: Request, nome: str = Form(...)):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") != "admin":
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        nome_clean = nome.strip()
        exists = conn.execute(text("SELECT COUNT(*) FROM marche_automezzi WHERE nome = :nome"), {"nome": nome_clean}).scalar()
        if not exists:
            conn.execute(text("INSERT INTO marche_automezzi (nome) VALUES (:nome)"), {"nome": nome_clean})
        
    return RedirectResponse(url="/admin/automezzi/marche", status_code=303)

@router.post("/admin/automezzi/marche/modifica/{id}")
def edit_marca(id: int, r: Request, nome: str = Form(...)):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") != "admin":
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        conn.execute(text("UPDATE marche_automezzi SET nome = :nome WHERE marca_id = :id"), {"id": id, "nome": nome.strip()})
        
    return RedirectResponse(url="/admin/automezzi/marche", status_code=303)

@router.post("/admin/automezzi/marche/elimina/{id}")
def delete_marca(id: int, r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") != "admin":
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM marche_automezzi WHERE marca_id = :id"), {"id": id})
        
    return RedirectResponse(url="/admin/automezzi/marche", status_code=303)

# Tag Automezzi CRUD
@router.get("/admin/automezzi/tag", response_class=HTMLResponse)
def list_tags(r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/")
        
    with engine.begin() as conn:
        _ensure_tag_tables(conn)
        tags_rows = conn.execute(text("""
            SELECT t.tag_id, t.nome, t.colore, t.descrizione,
                   (SELECT COUNT(*) FROM automezzi_tag at WHERE at.tag_id = t.tag_id) as count_veicoli
            FROM tag_automezzi t
            ORDER BY t.nome
        """)).mappings().all()
        tags = [dict(t) for t in tags_rows]
        
    return templates.TemplateResponse(r, "admin_automezzi_tag.html", {
        "request": r, "cfg": CFG, "user": user, "tags": tags
    })

@router.post("/admin/automezzi/tag/nuovo")
def add_tag(r: Request, nome: str = Form(...), colore: str = Form("#0d6efd"), descrizione: str = Form(None)):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    nome_clean = nome.strip()
    colore_clean = colore.strip() if colore else "#0d6efd"
    desc_clean = descrizione.strip() if descrizione else None
    
    if not nome_clean:
        return RedirectResponse(url=f"/admin/automezzi/tag?error={urllib.parse.quote('Il nome del tag non può essere vuoto.')}", status_code=303)

    try:
        with engine.begin() as conn:
            exists = conn.execute(text("SELECT COUNT(*) FROM tag_automezzi WHERE LOWER(nome) = LOWER(:nome)"), {"nome": nome_clean}).scalar()
            if exists:
                err_msg = f"Esiste già un tag con il nome '{nome_clean}'."
                return RedirectResponse(url=f"/admin/automezzi/tag?error={urllib.parse.quote(err_msg)}", status_code=303)
            conn.execute(text("""
                INSERT INTO tag_automezzi (nome, colore, descrizione)
                VALUES (:nome, :colore, :desc)
            """), {"nome": nome_clean, "colore": colore_clean, "desc": desc_clean})
    except Exception as e:
        err_msg = f"Errore durante la creazione del tag: {e}"
        return RedirectResponse(url=f"/admin/automezzi/tag?error={urllib.parse.quote(err_msg)}", status_code=303)
        
    return RedirectResponse(url=f"/admin/automezzi/tag?success={urllib.parse.quote('Tag creato con successo.')}", status_code=303)

@router.post("/admin/automezzi/tag/modifica/{id}")
def edit_tag(id: int, r: Request, nome: str = Form(...), colore: str = Form("#0d6efd"), descrizione: str = Form(None)):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    nome_clean = nome.strip()
    colore_clean = colore.strip() if colore else "#0d6efd"
    desc_clean = descrizione.strip() if descrizione else None
    
    if not nome_clean:
        return RedirectResponse(url=f"/admin/automezzi/tag?error={urllib.parse.quote('Il nome del tag non può essere vuoto.')}", status_code=303)

    try:
        with engine.begin() as conn:
            exists = conn.execute(text("""
                SELECT COUNT(*) FROM tag_automezzi 
                WHERE LOWER(nome) = LOWER(:nome) AND tag_id != :id
            """), {"nome": nome_clean, "id": id}).scalar()
            if exists:
                err_msg = f"Esiste già un altro tag denominato '{nome_clean}'."
                return RedirectResponse(url=f"/admin/automezzi/tag?error={urllib.parse.quote(err_msg)}", status_code=303)
            conn.execute(text("""
                UPDATE tag_automezzi
                SET nome = :nome, colore = :colore, descrizione = :desc
                WHERE tag_id = :id
            """), {"id": id, "nome": nome_clean, "colore": colore_clean, "desc": desc_clean})
    except Exception as e:
        err_msg = f"Errore durante la modifica del tag: {e}"
        return RedirectResponse(url=f"/admin/automezzi/tag?error={urllib.parse.quote(err_msg)}", status_code=303)
        
    return RedirectResponse(url=f"/admin/automezzi/tag?success={urllib.parse.quote('Tag modificato con successo.')}", status_code=303)

@router.post("/admin/automezzi/tag/elimina/{id}")
def delete_tag(id: int, r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM tag_automezzi WHERE tag_id = :id"), {"id": id})
    except Exception as e:
        err_msg = f"Errore durante l'eliminazione del tag: {e}"
        return RedirectResponse(url=f"/admin/automezzi/tag?error={urllib.parse.quote(err_msg)}", status_code=303)
        
    return RedirectResponse(url=f"/admin/automezzi/tag?success={urllib.parse.quote('Tag eliminato con successo.')}", status_code=303)

@router.get("/admin/automezzi/viaggi", response_class=HTMLResponse)
def list_viaggi(r: Request):
    if "user" not in r.session: 
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/")
        
    with engine.connect() as conn:
        if user.get("ruolo") == "fleet_manager":
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar() or 0
            
            viaggi_in_corso = conn.execute(text("""
                SELECT v.*, a.targa, b.nome as marca, a.modello,
                       s_part.nome as sede_partenza_nome,
                       u.nome as user_nome, u.cognome as user_cognome
                FROM viaggi_automezzi v
                JOIN automezzi a ON v.automezzo_id = a.automezzo_id
                JOIN marche_automezzi b ON a.marca_id = b.marca_id
                JOIN sedi s_part ON v.sede_partenza_id = s_part.sede_id
                LEFT JOIN users u ON v.user_id = u.user_id
                WHERE a.reparto_assegnato_id = :rep 
                  AND v.ora_partenza_effettiva IS NOT NULL 
                  AND (v.ora_arrivo IS NULL OR v.km_finali IS NULL)
                ORDER BY v.data_viaggio DESC, v.ora_partenza DESC
            """), {"rep": user_reparto_id}).mappings().all()

            prenotazioni = conn.execute(text("""
                SELECT v.*, a.targa, b.nome as marca, a.modello,
                       s_part.nome as sede_partenza_nome,
                       u.nome as user_nome, u.cognome as user_cognome
                FROM viaggi_automezzi v
                JOIN automezzi a ON v.automezzo_id = a.automezzo_id
                JOIN marche_automezzi b ON a.marca_id = b.marca_id
                JOIN sedi s_part ON v.sede_partenza_id = s_part.sede_id
                LEFT JOIN users u ON v.user_id = u.user_id
                WHERE a.reparto_assegnato_id = :rep 
                  AND v.ora_partenza_effettiva IS NULL 
                  AND (v.ora_arrivo IS NULL OR v.km_finali IS NULL)
                ORDER BY v.data_viaggio DESC, v.ora_partenza DESC
            """), {"rep": user_reparto_id}).mappings().all()
            
            viaggi_completati = conn.execute(text("""
                SELECT v.*, a.targa, b.nome as marca, a.modello,
                       s_part.nome as sede_partenza_nome,
                       s_arr.nome as sede_arrivo_nome,
                       u.nome as user_nome, u.cognome as user_cognome
                FROM viaggi_automezzi v
                JOIN automezzi a ON v.automezzo_id = a.automezzo_id
                JOIN marche_automezzi b ON a.marca_id = b.marca_id
                JOIN sedi s_part ON v.sede_partenza_id = s_part.sede_id
                JOIN sedi s_arr ON v.sede_arrivo_id = s_arr.sede_id
                LEFT JOIN users u ON v.user_id = u.user_id
                WHERE a.reparto_assegnato_id = :rep AND v.ora_arrivo IS NOT NULL AND v.km_finali IS NOT NULL
                ORDER BY v.data_viaggio DESC, v.ora_arrivo DESC
            """), {"rep": user_reparto_id}).mappings().all()
            
            veicoli = conn.execute(text("""
                SELECT a.automezzo_id, a.targa, b.nome as marca, a.modello, a.km_attuali, a.sede_attuale_id, s.nome as sede_attuale_nome
                FROM automezzi a 
                JOIN marche_automezzi b ON a.marca_id = b.marca_id 
                LEFT JOIN sedi s ON a.sede_attuale_id = s.sede_id
                WHERE a.reparto_assegnato_id = :rep
                ORDER BY a.targa ASC
            """), {"rep": user_reparto_id}).mappings().all()
        else:
            viaggi_in_corso = conn.execute(text("""
                SELECT v.*, a.targa, b.nome as marca, a.modello,
                       s_part.nome as sede_partenza_nome,
                       u.nome as user_nome, u.cognome as user_cognome
                FROM viaggi_automezzi v
                JOIN automezzi a ON v.automezzo_id = a.automezzo_id
                JOIN marche_automezzi b ON a.marca_id = b.marca_id
                JOIN sedi s_part ON v.sede_partenza_id = s_part.sede_id
                LEFT JOIN users u ON v.user_id = u.user_id
                WHERE v.ora_partenza_effettiva IS NOT NULL 
                  AND (v.ora_arrivo IS NULL OR v.km_finali IS NULL)
                ORDER BY v.data_viaggio DESC, v.ora_partenza DESC
            """)).mappings().all()

            prenotazioni_raw = conn.execute(text("""
                SELECT v.*, a.targa, b.nome as marca, a.modello,
                       a.posizione_parcheggio as auto_posizione_parcheggio,
                       s_att.nome as auto_sede_attuale_nome,
                       s_part.nome as sede_partenza_nome,
                       u.nome as user_nome, u.cognome as user_cognome,
                       prenotato.nome as prenotante_nome, prenotato.cognome as prenotante_cognome
                FROM viaggi_automezzi v
                JOIN automezzi a ON v.automezzo_id = a.automezzo_id
                JOIN marche_automezzi b ON a.marca_id = b.marca_id
                LEFT JOIN sedi s_att ON COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0)) = s_att.sede_id
                JOIN sedi s_part ON v.sede_partenza_id = s_part.sede_id
                LEFT JOIN users u ON v.user_id = u.user_id
                LEFT JOIN users prenotato ON v.prenotato_da_id = prenotato.user_id
                WHERE v.ora_partenza_effettiva IS NULL 
                  AND (v.ora_arrivo IS NULL OR v.km_finali IS NULL)
                ORDER BY v.data_viaggio DESC, v.ora_partenza DESC
            """)).mappings().all()

            prenotazioni = []
            for p in prenotazioni_raw:
                p_dict = dict(p)
                for k, val in p_dict.items():
                    if isinstance(val, (datetime.date, datetime.datetime, datetime.time)):
                        p_dict[k] = str(val)
                prenotazioni.append(p_dict)
            
            viaggi_completati = conn.execute(text("""
                SELECT v.*, a.targa, b.nome as marca, a.modello,
                       s_part.nome as sede_partenza_nome,
                       s_arr.nome as sede_arrivo_nome,
                       u.nome as user_nome, u.cognome as user_cognome
                FROM viaggi_automezzi v
                JOIN automezzi a ON v.automezzo_id = a.automezzo_id
                JOIN marche_automezzi b ON a.marca_id = b.marca_id
                JOIN sedi s_part ON v.sede_partenza_id = s_part.sede_id
                JOIN sedi s_arr ON v.sede_arrivo_id = s_arr.sede_id
                LEFT JOIN users u ON v.user_id = u.user_id
                WHERE v.ora_arrivo IS NOT NULL AND v.km_finali IS NOT NULL
                ORDER BY v.data_viaggio DESC, v.ora_arrivo DESC
            """)).mappings().all()
            
            veicoli = conn.execute(text("""
                SELECT a.automezzo_id, a.targa, b.nome as marca, a.modello, a.km_attuali, a.sede_attuale_id, s.nome as sede_attuale_nome
                FROM automezzi a 
                JOIN marche_automezzi b ON a.marca_id = b.marca_id 
                LEFT JOIN sedi s ON a.sede_attuale_id = s.sede_id
                ORDER BY a.targa ASC
            """)).mappings().all()
            
        operatori = conn.execute(text("""
            SELECT user_id, nome, cognome, ruolo, reparto_id 
            FROM users 
            WHERE attivo = 1 
            ORDER BY cognome, nome
        """)).mappings().all()
        
        sedi = conn.execute(text("""
            SELECT s.sede_id, s.nome, c.nome AS comune_nome
            FROM sedi s
            LEFT JOIN comuni c ON s.comune_id = c.comune_id
            ORDER BY CASE WHEN c.nome IS NULL OR c.nome = '' THEN 1 ELSE 0 END, c.nome ASC, s.nome ASC
        """)).mappings().all()
        reparti = conn.execute(text("SELECT reparto_id, nome FROM reparti ORDER BY nome")).mappings().all()
        
    return templates.TemplateResponse(r, "admin_automezzi_viaggi.html", {
        "request": r, "cfg": CFG, "user": user, "today_str": datetime.date.today().isoformat(),
        "viaggi_in_corso": viaggi_in_corso, "prenotazioni": prenotazioni, "viaggi_completati": viaggi_completati,
        "veicoli": veicoli, "operatori": operatori, "sedi": sedi, "reparti": reparti
    })

@router.get("/admin/automezzi/viaggi/stampa-registro", response_class=HTMLResponse)
def stampa_registro_viaggi(
    r: Request,
    anno: typing.Optional[int] = None,
    mese: typing.Optional[int] = None,
    modalita: typing.Optional[str] = "separata"
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    import calendar
    today = datetime.date.today()
    if not anno:
        anno = today.year
    if not mese:
        mese = today.month

    if mese < 1:
        mese = 1
    elif mese > 12:
        mese = 12

    _, num_days = calendar.monthrange(anno, mese)
    start_date_str = f"{anno:04d}-{mese:02d}-01"
    end_date_str = f"{anno:04d}-{mese:02d}-{num_days:02d}"

    mesi_it = {
        1: "Gennaio", 2: "Febbraio", 3: "Marzo", 4: "Aprile",
        5: "Maggio", 6: "Giugno", 7: "Luglio", 8: "Agosto",
        9: "Settembre", 10: "Ottobre", 11: "Novembre", 12: "Dicembre"
    }
    nome_mese = mesi_it.get(mese, "")

    # Parsing automezzi selezionati (supporto selezione multipla)
    automezzi_ids_raw = r.query_params.getlist("automezzo_id")
    automezzi_ids = []
    for aid in automezzi_ids_raw:
        try:
            aid_int = int(aid)
            if aid_int > 0 and aid_int not in automezzi_ids:
                automezzi_ids.append(aid_int)
        except ValueError:
            pass

    with engine.connect() as conn:
        user_rep_id = None
        if user.get("ruolo") == "fleet_manager":
            user_rep_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar() or 0

        # Query veicoli selezionati (oppure tutti se automezzi_ids è vuoto), ordinati rigorosamente per targa
        query_cars = """
            SELECT a.*, b.nome as marca, s_ass.nome as sede_assegnata_nome, r.nome as reparto_nome
            FROM automezzi a
            JOIN marche_automezzi b ON a.marca_id = b.marca_id
            LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
            LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
            WHERE 1=1
        """
        params_cars = {}
        if user_rep_id is not None:
            query_cars += " AND a.reparto_assegnato_id = :rep"
            params_cars["rep"] = user_rep_id

        if automezzi_ids:
            placeholders = ", ".join(f":aid_{i}" for i in range(len(automezzi_ids)))
            query_cars += f" AND a.automezzo_id IN ({placeholders})"
            for i, aid in enumerate(automezzi_ids):
                params_cars[f"aid_{i}"] = aid

        query_cars += " ORDER BY a.targa ASC"
        veicoli_list = [dict(row) for row in conn.execute(text(query_cars), params_cars).mappings().all()]

        # Query viaggi completati del mese per i veicoli selezionati
        base_query = """
            SELECT v.*, a.targa, b.nome as marca, a.modello,
                   s_part.nome as sede_partenza_nome,
                   s_arr.nome as sede_arrivo_nome,
                   u.nome as user_nome, u.cognome as user_cognome
            FROM viaggi_automezzi v
            JOIN automezzi a ON v.automezzo_id = a.automezzo_id
            JOIN marche_automezzi b ON a.marca_id = b.marca_id
            JOIN sedi s_part ON v.sede_partenza_id = s_part.sede_id
            LEFT JOIN sedi s_arr ON v.sede_arrivo_id = s_arr.sede_id
            LEFT JOIN users u ON v.user_id = u.user_id
            WHERE v.data_viaggio >= :start_date 
              AND v.data_viaggio <= :end_date
              AND v.km_finali IS NOT NULL
        """
        params = {"start_date": start_date_str, "end_date": end_date_str}

        if user_rep_id is not None:
            base_query += " AND a.reparto_assegnato_id = :rep"
            params["rep"] = user_rep_id

        if automezzi_ids:
            placeholders = ", ".join(f":aid_{i}" for i in range(len(automezzi_ids)))
            base_query += f" AND v.automezzo_id IN ({placeholders})"
            for i, aid in enumerate(automezzi_ids):
                params[f"aid_{i}"] = aid

        base_query += " ORDER BY v.data_viaggio ASC, v.ora_partenza ASC"

        viaggi_raw = conn.execute(text(base_query), params).mappings().all()
        viaggi = []
        tot_km = 0
        min_km_mese = None
        max_km_mese = None

        for v in viaggi_raw:
            v_dict = dict(v)
            km_p = 0
            if v_dict.get("km_finali") is not None and v_dict.get("km_iniziali") is not None:
                km_p = max(0, v_dict["km_finali"] - v_dict["km_iniziali"])
            v_dict["km_percorsi"] = km_p
            tot_km += km_p

            if v_dict.get("km_iniziali") is not None:
                if min_km_mese is None or v_dict["km_iniziali"] < min_km_mese:
                    min_km_mese = v_dict["km_iniziali"]
            if v_dict.get("km_finali") is not None:
                if max_km_mese is None or v_dict["km_finali"] > max_km_mese:
                    max_km_mese = v_dict["km_finali"]

            viaggi.append(v_dict)

        totale_viaggi = len(viaggi)

        # Costruzione report: per ciascun veicolo (default) o cumulativo unico
        veicoli_report = []
        if modalita == "cumulativa":
            veicoli_report.append({
                "veicolo": veicoli_list[0] if len(veicoli_list) == 1 else None,
                "viaggi": viaggi,
                "totale_viaggi": totale_viaggi,
                "tot_km": tot_km,
                "min_km_mese": min_km_mese,
                "max_km_mese": max_km_mese
            })
        else:
            trips_by_vehicle = {v["automezzo_id"]: [] for v in veicoli_list}
            for tr in viaggi:
                aid = tr["automezzo_id"]
                if aid in trips_by_vehicle:
                    trips_by_vehicle[aid].append(tr)

            for v in veicoli_list:
                v_trips = trips_by_vehicle.get(v["automezzo_id"], [])
                v_tot_km = sum(tr["km_percorsi"] for tr in v_trips)
                v_min_km = min((tr["km_iniziali"] for tr in v_trips if tr.get("km_iniziali") is not None), default=None)
                v_max_km = max((tr["km_finali"] for tr in v_trips if tr.get("km_finali") is not None), default=None)
                veicoli_report.append({
                    "veicolo": v,
                    "viaggi": v_trips,
                    "totale_viaggi": len(v_trips),
                    "tot_km": v_tot_km,
                    "min_km_mese": v_min_km,
                    "max_km_mese": v_max_km
                })

        if not veicoli_report:
            veicoli_report.append({
                "veicolo": None,
                "viaggi": [],
                "totale_viaggi": 0,
                "tot_km": 0,
                "min_km_mese": None,
                "max_km_mese": None
            })

        veicolo_selezionato = veicoli_list[0] if len(veicoli_list) == 1 else None
        if len(veicoli_list) == 0:
            veicoli_selezionati_label = "Nessun veicolo trovato"
        elif len(veicoli_list) <= 4:
            veicoli_selezionati_label = ", ".join(v["targa"] for v in veicoli_list)
        else:
            veicoli_selezionati_label = f"{len(veicoli_list)} veicoli flotta"

    return templates.TemplateResponse(r, "stampa_registro_viaggi.html", {
        "request": r,
        "cfg": CFG,
        "user": user,
        "anno": anno,
        "mese": mese,
        "nome_mese": nome_mese,
        "start_date": datetime.datetime.strptime(start_date_str, "%Y-%m-%d").strftime("%d/%m/%Y"),
        "end_date": datetime.datetime.strptime(end_date_str, "%Y-%m-%d").strftime("%d/%m/%Y"),
        "modalita": modalita,
        "veicolo": veicolo_selezionato,
        "veicoli_report": veicoli_report,
        "veicoli_selezionati_label": veicoli_selezionati_label,
        "viaggi": viaggi,
        "totale_viaggi": totale_viaggi,
        "tot_km": tot_km,
        "min_km_mese": min_km_mese,
        "max_km_mese": max_km_mese,
        "data_stampa": datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
    })

@router.post("/admin/automezzi/viaggi/nuovo")
def add_viaggio(
    r: Request,
    automezzo_id: int = Form(...),
    data_viaggio: str = Form(...),
    ora_partenza: str = Form(...),
    ora_arrivo: str = Form(None),
    km_iniziali: int = Form(...),
    km_finali: int = Form(None),
    sede_partenza_id: int = Form(...),
    sede_arrivo_id: int = Form(None),
    destinazione: typing.Optional[str] = Form(None),
    user_id: typing.Optional[int] = Form(None),
    note: str = Form(None),
    numero_passeggeri: int = Form(1),
    prenotazione_id: typing.Optional[int] = Form(None)
):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    if user.get("ruolo") == "fleet_manager":
        with engine.connect() as conn:
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            car_reparto_id = conn.execute(text("SELECT reparto_assegnato_id FROM automezzi WHERE automezzo_id = :id"), {"id": automezzo_id}).scalar()
        if car_reparto_id != user_reparto_id:
            import urllib.parse
            return RedirectResponse(url=f"/admin/automezzi/viaggi?error={urllib.parse.quote('Non sei autorizzato a inserire viaggi per veicoli di altri reparti.')}", status_code=303)
        
    ora_arrivo = ora_arrivo.strip() if ora_arrivo and ora_arrivo.strip() else None
    km_finali_val = km_finali if km_finali is not None else None
    sede_arrivo_id_val = sede_arrivo_id if sede_arrivo_id else None
    user_id_val = user_id if user_id else None
    destinazione_val = destinazione.strip() if destinazione and destinazione.strip() else None

    try:
        num_passeggeri = int(numero_passeggeri)
        if num_passeggeri < 1:
            num_passeggeri = 1
        elif num_passeggeri > 5:
            num_passeggeri = 5
    except Exception:
        num_passeggeri = 1
    
    with engine.begin() as conn:
        # Se viene registrato un viaggio per una prenotazione, elimina la prenotazione corrispondente
        if prenotazione_id:
            old_p = conn.execute(text("SELECT numero_passeggeri FROM viaggi_automezzi WHERE viaggio_id = :pid"), {"pid": prenotazione_id}).mappings().first()
            if old_p and old_p.get("numero_passeggeri") and (numero_passeggeri == 1 or numero_passeggeri is None):
                num_passeggeri = old_p["numero_passeggeri"]
            conn.execute(text("DELETE FROM viaggi_automezzi WHERE viaggio_id = :pid"), {"pid": prenotazione_id})
        else:
            # Se esiste una prenotazione attiva (non ancora avviata) per lo stesso veicolo e data, eliminala per evitare duplicazioni
            conn.execute(text("""
                DELETE FROM viaggi_automezzi 
                WHERE automezzo_id = :aid 
                  AND data_viaggio = :dv 
                  AND ora_partenza_effettiva IS NULL 
                  AND (ora_arrivo IS NULL OR ora_arrivo = '')
                  AND (:uid IS NULL OR user_id = :uid)
            """), {"aid": automezzo_id, "dv": data_viaggio, "uid": user_id_val})

        conn.execute(text("""
            INSERT INTO viaggi_automezzi (
                automezzo_id, data_viaggio, ora_partenza, ora_partenza_effettiva, ora_arrivo, 
                km_iniziali, km_finali, sede_partenza_id, sede_arrivo_id, destinazione, user_id, note, numero_passeggeri
            ) VALUES (
                :automezzo_id, :data_viaggio, :ora_partenza, :ora_partenza, :ora_arrivo,
                :km_iniziali, :km_finali, :sede_partenza_id, :sede_arrivo_id, :destinazione, :user_id, :note, :numero_passeggeri
            )
        """), {
            "automezzo_id": automezzo_id, "data_viaggio": data_viaggio, "ora_partenza": ora_partenza,
            "ora_arrivo": ora_arrivo, "km_iniziali": km_iniziali, "km_finali": km_finali_val,
            "sede_partenza_id": sede_partenza_id, "sede_arrivo_id": sede_arrivo_id_val,
            "destinazione": destinazione_val,
            "user_id": user_id_val, "note": note,
            "numero_passeggeri": num_passeggeri
        })
        
        if ora_arrivo and km_finali_val is not None:
            conn.execute(text("""
                UPDATE automezzi
                SET stato = 'Disponibile', 
                    km_attuali = CASE WHEN :km_finali > km_attuali THEN :km_finali ELSE km_attuali END,
                    sede_attuale_id = COALESCE(:sede_arrivo_id, sede_attuale_id)
                WHERE automezzo_id = :automezzo_id
            """), {
                "km_finali": km_finali_val,
                "sede_arrivo_id": sede_arrivo_id_val,
                "automezzo_id": automezzo_id
            })
        else:
            conn.execute(text("""
                UPDATE automezzi
                SET stato = 'In Uso',
                    km_attuali = CASE WHEN :km_iniziali > km_attuali THEN :km_iniziali ELSE km_attuali END,
                    sede_attuale_id = :sede_partenza_id
                WHERE automezzo_id = :automezzo_id
            """), {
                "km_iniziali": km_iniziali,
                "sede_partenza_id": sede_partenza_id,
                "automezzo_id": automezzo_id
            })
            
    return RedirectResponse(url="/admin/automezzi/viaggi", status_code=303)

@router.post("/admin/automezzi/viaggi/completa/{id}")
def complete_viaggio(
    id: int,
    r: Request,
    ora_arrivo: str = Form(...),
    km_finali: int = Form(...),
    sede_arrivo_id: int = Form(...),
    note_finali: str = Form(None),
    posizione_parcheggio: str = Form(None)
):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    if user.get("ruolo") == "fleet_manager":
        with engine.connect() as conn:
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            car_reparto_id = conn.execute(text("""
                SELECT a.reparto_assegnato_id 
                FROM viaggi_automezzi v 
                JOIN automezzi a ON v.automezzo_id = a.automezzo_id 
                WHERE v.viaggio_id = :vid
            """), {"vid": id}).scalar()
        if car_reparto_id != user_reparto_id:
            import urllib.parse
            return RedirectResponse(url=f"/admin/automezzi/viaggi?error={urllib.parse.quote('Non sei autorizzato a completare viaggi per veicoli di altri reparti.')}", status_code=303)
        
    pos_parch_clean = posizione_parcheggio.strip() if posizione_parcheggio and posizione_parcheggio.strip() else None

    with engine.begin() as conn:
        v = conn.execute(text("SELECT automezzo_id, note FROM viaggi_automezzi WHERE viaggio_id = :id"), {"id": id}).first()
        if v:
            note_complete = (v.note or "") + (f" | Arrivo: {note_finali}" if note_finali else "")
            conn.execute(text("""
                UPDATE viaggi_automezzi
                SET ora_arrivo = :ora_arrivo, km_finali = :km_finali, sede_arrivo_id = :sede_arrivo_id, note = :note,
                    posizione_parcheggio = :pos_parch
                WHERE viaggio_id = :id
            """), {
                "id": id, "ora_arrivo": ora_arrivo.strip(), "km_finali": km_finali,
                "sede_arrivo_id": sede_arrivo_id, "note": note_complete,
                "pos_parch": pos_parch_clean
            })
            
            conn.execute(text("""
                UPDATE automezzi
                SET stato = 'Disponibile', 
                    km_attuali = CASE WHEN :km_finali > km_attuali THEN :km_finali ELSE km_attuali END,
                    sede_attuale_id = :sede_arrivo_id,
                    posizione_parcheggio = COALESCE(:pos_parch, posizione_parcheggio)
                WHERE automezzo_id = :automezzo_id
            """), {
                "automezzo_id": v.automezzo_id,
                "km_finali": km_finali,
                "sede_arrivo_id": sede_arrivo_id,
                "pos_parch": pos_parch_clean
            })
            
    return RedirectResponse(url="/admin/automezzi/viaggi", status_code=303)

@router.post("/admin/automezzi/viaggi/elimina/{id}")
def delete_viaggio(
    id: int,
    r: Request,
    background_tasks: BackgroundTasks,
    nuovi_km: int = Form(None),
    motivo_cancellazione: typing.Optional[str] = Form(None)
):
    if "user" not in r.session: 
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    if user.get("ruolo") == "fleet_manager":
        with engine.connect() as conn:
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            car_reparto_id = conn.execute(text("""
                SELECT a.reparto_assegnato_id 
                FROM viaggi_automezzi v 
                JOIN automezzi a ON v.automezzo_id = a.automezzo_id 
                WHERE v.viaggio_id = :vid
            """), {"vid": id}).scalar()
        if car_reparto_id != user_reparto_id:
            import urllib.parse
            return RedirectResponse(url=f"/admin/automezzi/viaggi?error={urllib.parse.quote('Non sei autorizzato a eliminare viaggi per veicoli di altri reparti.')}", status_code=303)
        
    with engine.begin() as conn:
        v = conn.execute(text("""
            SELECT automezzo_id, ora_arrivo, ora_partenza_effettiva, data_viaggio, ora_partenza,
                   ora_riconsegna_prevista, sede_partenza_id, sede_arrivo_id, user_id, prenotato_da_id, email_conducente, note
            FROM viaggi_automezzi
            WHERE viaggio_id = :id
        """), {"id": id}).mappings().first()
        if v:
            aid = v["automezzo_id"]
            if not v["ora_arrivo"]:
                conn.execute(text("UPDATE automezzi SET stato = 'Disponibile' WHERE automezzo_id = :automezzo_id"), {"automezzo_id": aid})
            
            if nuovi_km is not None:
                conn.execute(text("UPDATE automezzi SET km_attuali = :km WHERE automezzo_id = :aid"), {"km": nuovi_km, "aid": aid})
                
            conn.execute(text("DELETE FROM viaggi_automezzi WHERE viaggio_id = :id"), {"id": id})

            # Se era una prenotazione (non ancora avviata e non conclusa), notifica i Fleet Manager del reparto e utente/conducente
            if not v.get("ora_partenza_effettiva") and not v.get("ora_arrivo"):
                autore_display = f"{user.get('nome', '')} {user.get('cognome', '')}".strip() or user.get("username", "Utente")
                
                arr_sede = v.get("sede_arrivo_id")
                part_sede = v.get("sede_partenza_id")
                avviso_dislocazione = None
                if arr_sede and arr_sede != part_sede:
                    subsequent_at_arr = conn.execute(text("""
                        SELECT v2.viaggio_id, v2.data_viaggio, v2.ora_partenza, s.nome as sede_partenza_nome
                        FROM viaggi_automezzi v2
                        LEFT JOIN sedi s ON v2.sede_partenza_id = s.sede_id
                        WHERE v2.automezzo_id = :aid
                          AND v2.viaggio_id != :id
                          AND v2.ora_arrivo IS NULL
                          AND v2.sede_partenza_id = :arr_sede
                          AND (v2.data_viaggio > :dv OR (v2.data_viaggio = :dv AND v2.ora_partenza >= :op))
                        ORDER BY v2.data_viaggio ASC, v2.ora_partenza ASC
                    """), {
                        "aid": v["automezzo_id"],
                        "id": id,
                        "arr_sede": arr_sede,
                        "dv": v["data_viaggio"],
                        "op": v.get("ora_riconsegna_prevista") or v.get("ora_partenza") or "00:00"
                    }).mappings().first()
                    if subsequent_at_arr:
                        sede_arr_nome = subsequent_at_arr.get("sede_partenza_nome") or f"Sede ID {arr_sede}"
                        avviso_dislocazione = (
                            f"Avviso Logistica Cancellazione: Con l'annullamento di questa prenotazione, il veicolo non verrà trasferito "
                            f"presso la sede di riconsegna prevista ({sede_arr_nome}). "
                            f"Attenzione: per tale sede è già programmata una successiva prenotazione il {subsequent_at_arr['data_viaggio']} alle {subsequent_at_arr['ora_partenza']}."
                        )

                background_tasks.add_task(
                    notifica_fleet_managers_prenotazione,
                    azione="cancellata",
                    automezzo_id=v["automezzo_id"],
                    data_viaggio=v["data_viaggio"],
                    ora_partenza=v.get("ora_partenza") or "",
                    ora_riconsegna_prevista=v.get("ora_riconsegna_prevista") or "",
                    sede_partenza_id=v.get("sede_partenza_id"),
                    sede_arrivo_id=v.get("sede_arrivo_id"),
                    conducente_id=v.get("user_id"),
                    conducente_email=v.get("email_conducente"),
                    note=v.get("note"),
                    autore_nome=autore_display,
                    autore_email=user.get("email"),
                    prenotato_da_id=v.get("prenotato_da_id"),
                    motivo_cancellazione=motivo_cancellazione,
                    cancellato_da_nome=autore_display,
                    cancellato_da_email=user.get("email"),
                    avviso_discrepanza_logistica=avviso_dislocazione
                )
            
    return RedirectResponse(url="/admin/automezzi/viaggi", status_code=303)

@router.get("/autopark", response_class=HTMLResponse)
def get_autopark(r: Request, msg: str = None, error: str = None):
    if "user" not in r.session: 
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if not CFG.get('modulo_autopark', True):
        return RedirectResponse(url="/")
    
    uid = user.get("id")
    role = user.get("ruolo")
    
    with engine.begin() as conn:
        # Automatic purge: eliminate unrecorded bookings older than 5 days
        try:
            cutoff_5days = (datetime.date.today() - datetime.timedelta(days=5)).isoformat()
            conn.execute(text("""
                DELETE FROM viaggi_automezzi
                WHERE ora_arrivo IS NULL AND data_viaggio < :cutoff
            """), {"cutoff": cutoff_5days})
        except Exception as e_purge:
            print("Purge error in get_autopark:", e_purge)

    with engine.connect() as conn:
        # Get user's own reparto_id and sede_id
        user_row = conn.execute(text("SELECT reparto_id, sede_id FROM users WHERE user_id = :uid"), {"uid": uid}).mappings().first()
        user_reparto_id = user_row["reparto_id"] if user_row else None
        user_sede_id = user_row["sede_id"] if user_row else None
        user_ctx = {**user, "sede_id": user_sede_id} if user_sede_id else user
        
        # Fetch colleagues in the same department (or all users if admin/global)
        if role in ("admin", "global_fleet_manager"):
            colleghi_raw = conn.execute(text("""
                SELECT user_id, nome, cognome, email, username, reparto_id, sede_id
                FROM users
                WHERE attivo = 1 AND email IS NOT NULL AND TRIM(email) != ''
                ORDER BY cognome ASC, nome ASC, username ASC
            """)).mappings().all()
        elif user_reparto_id is not None:
            colleghi_raw = conn.execute(text("""
                SELECT user_id, nome, cognome, email, username, reparto_id, sede_id
                FROM users
                WHERE attivo = 1 AND reparto_id = :rep_id AND email IS NOT NULL AND TRIM(email) != ''
                ORDER BY cognome ASC, nome ASC, username ASC
            """), {"rep_id": user_reparto_id}).mappings().all()
        else:
            colleghi_raw = conn.execute(text("""
                SELECT user_id, nome, cognome, email, username, reparto_id, sede_id
                FROM users
                WHERE user_id = :uid AND attivo = 1
            """), {"uid": uid}).mappings().all()

        colleghi_list = [dict(c) for c in colleghi_raw]
        if not any(c.get("user_id") == uid for c in colleghi_list):
            curr_u = conn.execute(text("SELECT user_id, nome, cognome, email, username, reparto_id, sede_id FROM users WHERE user_id = :uid"), {"uid": uid}).mappings().first()
            if curr_u:
                colleghi_list.insert(0, dict(curr_u))

        # Fetch all vehicles
        veicoli_all = conn.execute(text("""
            SELECT a.*,
                   a.sede_assegnata_id,
                   a.sede_attuale_id,
                   COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0), 0) AS sede_attuale_id_resolved,
                   m.nome AS marca_nome,
                   s_att.nome AS sede_attuale_nome,
                   s_ass.nome AS sede_assegnata_nome,
                   r.messaggio_carpooling AS messaggio_carpooling
            FROM automezzi a
            JOIN marche_automezzi m ON a.marca_id = m.marca_id
            LEFT JOIN sedi s_att ON COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0)) = s_att.sede_id
            LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
            LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
            ORDER BY m.nome, a.modello
        """)).mappings().all()
        
        veicoli_dicts = []
        for v in veicoli_all:
            veicoli_dicts.append({
                "automezzo_id": v["automezzo_id"],
                "targa": v["targa"],
                "marca_nome": v["marca_nome"],
                "modello": v["modello"],
                "km_attuali": v["km_attuali"],
                "stato": v["stato"],
                "escluso_prenotazione": v["escluso_prenotazione"],
                "sede_assegnata_id": v["sede_assegnata_id"] or 0,
                "sede_assegnata_nome": v["sede_assegnata_nome"] or "",
                "sede_attuale_id": v["sede_attuale_id_resolved"],
                "sede_attuale_reale_id": v["sede_attuale_id"] or 0,
                "sede_attuale_nome": v["sede_attuale_nome"] or "Tutte le Sedi",
                "posizione_parcheggio": v["posizione_parcheggio"] or "",
                "messaggio_carpooling": v.get("messaggio_carpooling") or ""
            })
        
        # Build query for bookings
        base_query = """
            SELECT v.*, a.modello, a.targa, m.nome AS marca_nome,
                   a.sede_assegnata_id AS auto_sede_assegnata_id,
                   s_ass.nome AS auto_sede_assegnata_nome,
                   s.nome AS sede_partenza_nome,
                   s_arr.nome AS sede_arrivo_nome,
                   a.posizione_parcheggio AS auto_posizione_parcheggio,
                   s_att.nome AS auto_sede_attuale_nome,
                   u.nome AS driver_nome, u.cognome AS driver_cognome, u.email AS driver_email,
                   prenotato.nome AS prenotante_nome, prenotato.cognome AS prenotante_cognome, prenotato.email AS prenotante_email
            FROM viaggi_automezzi v
            JOIN automezzi a ON v.automezzo_id = a.automezzo_id
            JOIN marche_automezzi m ON a.marca_id = m.marca_id
            LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
            LEFT JOIN sedi s ON v.sede_partenza_id = s.sede_id
            LEFT JOIN sedi s_arr ON v.sede_arrivo_id = s_arr.sede_id
            LEFT JOIN sedi s_att ON COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0)) = s_att.sede_id
            JOIN users u ON v.user_id = u.user_id
            LEFT JOIN users prenotato ON v.prenotato_da_id = prenotato.user_id
        """
        
        if role in ("admin", "global_fleet_manager"):
            bookings_raw = conn.execute(text(base_query + " ORDER BY v.data_viaggio DESC, v.ora_partenza DESC")).mappings().all()
        elif role == "fleet_manager" and user_reparto_id is not None:
            bookings_raw = conn.execute(text(base_query + """
                WHERE u.reparto_id = :rep_id OR prenotato.reparto_id = :rep_id
                ORDER BY v.data_viaggio DESC, v.ora_partenza DESC
            """), {"rep_id": user_reparto_id}).mappings().all()
        else:
            bookings_raw = conn.execute(text(base_query + """
                WHERE v.user_id = :uid OR v.prenotato_da_id = :uid
                ORDER BY v.data_viaggio DESC, v.ora_partenza DESC
            """), {"uid": uid}).mappings().all()
            
        now = datetime.datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        attive_list = []
        passate_list = []
        
        for p in bookings_raw:
            p_dict = dict(p)
            has_started = bool(p.get("ora_partenza_effettiva"))
            has_ended = bool(p.get("ora_arrivo"))
            
            p_dict["is_in_corso"] = has_started and not has_ended
            p_dict["in_pausa"] = bool(p.get("in_pausa", 0))
            p_dict["can_start"] = not has_started and not has_ended
            p_dict["can_complete"] = has_started and not has_ended

            # Controllo discrepanza sedi rispetto alla sede assegnata dell'auto
            auto_sede_ass_id = p_dict.get("auto_sede_assegnata_id")
            partenza_id = p_dict.get("sede_partenza_id")
            arrivo_id = p_dict.get("sede_arrivo_id") or partenza_id
            p_dict["sede_arrivo_nome_effettiva"] = p_dict.get("sede_arrivo_nome") or p_dict.get("sede_partenza_nome")
            p_dict["partenza_diversa_da_assegnata"] = bool(auto_sede_ass_id and partenza_id and int(auto_sede_ass_id) != int(partenza_id))
            p_dict["arrivo_diverso_da_assegnato"] = bool(auto_sede_ass_id and arrivo_id and int(auto_sede_ass_id) != int(arrivo_id))
            p_dict["fuori_sede_assegnata"] = p_dict["partenza_diversa_da_assegnata"] or p_dict["arrivo_diverso_da_assegnato"]
            
            # Booking belongs to past if already completed OR trip day has passed
            is_past_day = p["data_viaggio"] < today_str
            p_dict["is_unrecorded"] = not has_ended
            
            # Within 5-day grace period check for past unrecorded bookings
            try:
                t_date = datetime.date.fromisoformat(p["data_viaggio"])
                days_diff = (now.date() - t_date).days
                p_dict["within_grace_period"] = (0 <= days_diff <= 5)
            except Exception:
                p_dict["within_grace_period"] = False

            # Check 48 hours cancellation window from booking date/time
            try:
                b_dt = datetime.datetime.strptime(f"{p['data_viaggio']} {p.get('ora_partenza') or '00:00'}", "%Y-%m-%d %H:%M")
                hours_diff = (now - b_dt).total_seconds() / 3600.0
                p_dict["can_delete_48h"] = (hours_diff <= 48.0)
            except Exception:
                try:
                    t_date = datetime.date.fromisoformat(p["data_viaggio"])
                    p_dict["can_delete_48h"] = ((now.date() - t_date).days <= 2)
                except Exception:
                    p_dict["can_delete_48h"] = False
                
            if has_ended:
                passate_list.append(p_dict)
            elif is_past_day:
                passate_list.append(p_dict)
            else:
                # Same day (whole day) or future day and not completed -> stays in active bookings
                attive_list.append(p_dict)
                
        prenotazioni_sede_attive = []
        user_sede_nome = ""
        if user_sede_id:
            s_row = conn.execute(text("SELECT nome FROM sedi WHERE sede_id = :sid"), {"sid": user_sede_id}).first()
            if s_row:
                user_sede_nome = s_row[0]

        # Per utenti normali ed operatori: query prenotazioni attive degli autoveicoli della propria sede (escluse le proprie)
        if role not in ("admin", "global_fleet_manager", "fleet_manager") and user_sede_id:
            sede_raw = conn.execute(text(base_query + """
                WHERE (v.user_id != :uid AND (v.prenotato_da_id IS NULL OR v.prenotato_da_id != :uid))
                  AND (v.sede_partenza_id = :sid OR COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0)) = :sid)
                  AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '')
                  AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL)
                ORDER BY v.data_viaggio ASC, v.ora_partenza ASC
            """), {"uid": uid, "sid": user_sede_id, "today": today_str}).mappings().all()

            for p in sede_raw:
                p_dict = dict(p)
                has_started = bool(p.get("ora_partenza_effettiva"))
                p_dict["is_in_corso"] = has_started
                p_dict["in_pausa"] = bool(p.get("in_pausa", 0))

                auto_sede_ass_id = p_dict.get("auto_sede_assegnata_id")
                partenza_id = p_dict.get("sede_partenza_id")
                arrivo_id = p_dict.get("sede_arrivo_id") or partenza_id
                p_dict["sede_arrivo_nome_effettiva"] = p_dict.get("sede_arrivo_nome") or p_dict.get("sede_partenza_nome")
                p_dict["partenza_diversa_da_assegnata"] = bool(auto_sede_ass_id and partenza_id and int(auto_sede_ass_id) != int(partenza_id))
                p_dict["arrivo_diverso_da_assegnato"] = bool(auto_sede_ass_id and arrivo_id and int(auto_sede_ass_id) != int(arrivo_id))
                p_dict["fuori_sede_assegnata"] = p_dict["partenza_diversa_da_assegnata"] or p_dict["arrivo_diverso_da_assegnato"]

                prenotazioni_sede_attive.append(p_dict)
                
        # Fetch all locations (sedi) with count of available vehicles (assigned or delivered to the location)
        sedi_list = conn.execute(text("""
            SELECT s.sede_id, s.nome, c.nome AS comune_nome,
                   (SELECT COUNT(DISTINCT a.automezzo_id) FROM automezzi a 
                    WHERE (a.sede_assegnata_id = s.sede_id OR a.sede_attuale_id = s.sede_id)
                      AND a.stato = 'Disponibile' 
                      AND a.escluso_prenotazione = 0) AS auto_disponibili
            FROM sedi s
            LEFT JOIN comuni c ON s.comune_id = c.comune_id
            ORDER BY CASE WHEN c.nome IS NULL OR c.nome = '' THEN 1 ELSE 0 END, c.nome ASC, s.nome ASC
        """)).mappings().all()

        active_schedule = conn.execute(text("""
            SELECT v.viaggio_id, v.automezzo_id, v.data_viaggio, v.ora_partenza, v.ora_riconsegna_prevista,
                   v.sede_partenza_id, v.sede_arrivo_id, s.nome as sede_partenza_nome, s_arr.nome as sede_arrivo_nome
            FROM viaggi_automezzi v
            LEFT JOIN sedi s ON v.sede_partenza_id = s.sede_id
            LEFT JOIN sedi s_arr ON v.sede_arrivo_id = s_arr.sede_id
            WHERE v.ora_arrivo IS NULL
              AND v.data_viaggio >= :today
            ORDER BY v.data_viaggio ASC, v.ora_partenza ASC
        """), {"today": today_str}).mappings().all()
        active_schedule_list = [dict(row) for row in active_schedule]
        
        # Instant booking properties
        instant_mode = r.query_params.get("instant") == "1"
        instant_date = now.strftime("%Y-%m-%d")
        instant_hour = now.strftime("%H:00")
        instant_actual_time = now.strftime("%H:%M")
        info = r.query_params.get("info")

    # URL registrato nel file di configurazione (config.json)
    pwa_url = (CFG.get("webapp_url") or CFG.get("pwa_url") or "").strip()
    if not pwa_url:
        base = str(r.base_url).rstrip("/")
        pwa_url = f"{base}/pwa/"

    qr_code_b64 = ""
    try:
        import qrcode, io, base64
        qr = qrcode.QRCode(version=1, box_size=6, border=2)
        qr.add_data(pwa_url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#1e3c72", back_color="white")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        qr_code_b64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode('utf-8')
    except Exception:
        pass
        
    # Check for booked vehicle information to display instructions and fleet manager contacts
    booked_info = None
    booked_vid = r.query_params.get("vid")
    if msg == "booked" and booked_vid:
        try:
            b_vid = int(booked_vid)
            with engine.connect() as conn:
                car_info = conn.execute(text("""
                    SELECT a.automezzo_id, a.targa, a.modello, a.reparto_assegnato_id,
                           a.posizione_parcheggio,
                           s_att.nome AS sede_attuale_nome,
                           m.nome AS marca_nome, r.nome AS reparto_nome, r.messaggio_carpooling
                    FROM automezzi a
                    JOIN marche_automezzi m ON a.marca_id = m.marca_id
                    LEFT JOIN sedi s_att ON COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0)) = s_att.sede_id
                    LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
                    WHERE a.automezzo_id = :aid
                """), {"aid": b_vid}).mappings().first()

                if car_info:
                    rep_id = car_info.get("reparto_assegnato_id")
                    fms = []
                    if rep_id:
                        fms = conn.execute(text("""
                            SELECT DISTINCT u.user_id, u.nome, u.cognome, u.email, u.telefono
                            FROM users u
                            LEFT JOIN user_roles ur ON u.user_id = ur.user_id
                            WHERE u.attivo = 1
                              AND u.reparto_id = :rep_id
                              AND (u.ruolo = 'fleet_manager' OR ur.ruolo = 'fleet_manager')
                            ORDER BY u.cognome, u.nome
                        """), {"rep_id": rep_id}).mappings().all()
                    if not fms:
                        fms = conn.execute(text("""
                            SELECT DISTINCT u.user_id, u.nome, u.cognome, u.email, u.telefono
                            FROM users u
                            LEFT JOIN user_roles ur ON u.user_id = ur.user_id
                            WHERE u.attivo = 1
                              AND (u.ruolo IN ('global_fleet_manager', 'fleet_manager') OR ur.ruolo IN ('global_fleet_manager', 'fleet_manager'))
                            ORDER BY u.cognome, u.nome
                        """)).mappings().all()

                    booked_info = {
                        "automezzo_id": car_info["automezzo_id"],
                        "targa": car_info["targa"],
                        "marca_nome": car_info["marca_nome"],
                        "modello": car_info["modello"],
                        "reparto_nome": car_info["reparto_nome"] or "Aziendale",
                        "sede_attuale_nome": car_info.get("sede_attuale_nome") or "",
                        "posizione_parcheggio": (car_info.get("posizione_parcheggio") or "").strip(),
                        "istruzioni": (car_info.get("messaggio_carpooling") or "").strip(),
                        "fleet_managers": [dict(fm) for fm in fms]
                    }
        except Exception as e_bi:
            print("Error loading booked_info:", e_bi)

    return templates.TemplateResponse(r, "autopark.html", {
        "request": r, 
        "cfg": CFG, 
        "user": user_ctx, 
        "veicoli": veicoli_dicts, 
        "prenotazioni_attive": attive_list, 
        "prenotazioni_sede_attive": prenotazioni_sede_attive,
        "active_schedule": active_schedule_list,
        "user_sede_id": user_sede_id,
        "user_sede_nome": user_sede_nome,
        "prenotazioni_passate": passate_list, 
        "sedi": sedi_list,
        "colleghi": colleghi_list,
        "msg": msg,
        "error": error,
        "info": info,
        "instant": instant_mode,
        "instant_date": instant_date,
        "instant_hour": instant_hour,
        "instant_actual_time": instant_actual_time,
        "today_str": now.strftime("%Y-%m-%d"),
        "webapp_url": pwa_url,
        "pwa_url": pwa_url,
        "qr_code_b64": qr_code_b64,
        "booked_info": booked_info
    })


@router.get("/autopark/stampa-indisponibilita", response_class=HTMLResponse)
def stampa_indisponibilita_autopark(
    r: Request,
    sede_id: int = Query(...),
    data_viaggio: str = Query(...),
    ora_partenza: str = Query(...),
    ora_riconsegna_prevista: str = Query(...),
    note: str = Query(None),
    email_conducente: str = Query(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user_session = r.session.get("user")
    
    driver_email = email_conducente or user_session.get("email")
    driver_nome = user_session.get("nome", "")
    driver_cognome = user_session.get("cognome", "")
    driver_ruolo = user_session.get("ruolo", "Utente")
    driver_sede_nome = ""

    sede_nome = "Sede Non Trovata"

    with engine.begin() as conn:
        s_row = conn.execute(text("SELECT nome FROM sedi WHERE sede_id = :sid"), {"sid": sede_id}).mappings().first()
        if s_row:
            sede_nome = s_row["nome"]
            
        if driver_email:
            u_row = conn.execute(text("""
                SELECT u.nome, u.cognome, u.ruolo, s.nome AS sede_nome
                FROM utenti u
                LEFT JOIN sedi s ON u.sede_id = s.sede_id
                WHERE u.email = :email
            """), {"email": driver_email}).mappings().first()
            if u_row:
                driver_nome = u_row["nome"]
                driver_cognome = u_row["cognome"]
                driver_ruolo = u_row["ruolo"]
                driver_sede_nome = u_row["sede_nome"]

    formatted_date = data_viaggio
    try:
        parts = data_viaggio.split("-")
        if len(parts) == 3:
            formatted_date = f"{parts[2]}/{parts[1]}/{parts[0]}"
    except Exception:
        pass

    now_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")

    return templates.TemplateResponse(r, "stampa_indisponibilita.html", {
        "request": r,
        "driver_nome": driver_nome,
        "driver_cognome": driver_cognome,
        "driver_email": driver_email,
        "driver_ruolo": driver_ruolo,
        "driver_sede_nome": driver_sede_nome,
        "sede_nome": sede_nome,
        "data_viaggio_formatted": formatted_date,
        "ora_partenza": ora_partenza,
        "ora_riconsegna_prevista": ora_riconsegna_prevista,
        "note": note,
        "ora_generazione": now_str
    })

def get_veicolo_sede_prevista(conn, automezzo_id: int, data_viaggio: str, ora_partenza: str) -> dict:
    """
    Determina la sede in cui si troverà il veicolo alla data e ora richiesta,
    e verifica se esiste una prenotazione successiva che richiede una specifica sede di rientro.
    Ritorna:
    {
        "sede_prevista_id": int,
        "sede_prevista_nome": str,
        "prossima_prenotazione": dict or None
    }
    """
    car = conn.execute(text("""
        SELECT a.automezzo_id, a.sede_attuale_id, a.sede_assegnata_id, a.escluso_prenotazione, a.stato,
               s_att.nome as sede_attuale_nome, s_ass.nome as sede_assegnata_nome
        FROM automezzi a
        LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
        LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
        WHERE a.automezzo_id = :aid
    """), {"aid": automezzo_id}).mappings().first()
    if not car:
        return {"sede_prevista_id": 0, "sede_prevista_nome": "", "prossima_prenotazione": None}

    base_sede_id = (car["sede_attuale_id"] or car["sede_assegnata_id"] or 0)
    base_sede_nome = (car["sede_attuale_nome"] or car["sede_assegnata_nome"] or "")
    req_start = f"{data_viaggio} {ora_partenza}"

    bookings = conn.execute(text("""
        SELECT v.viaggio_id, v.data_viaggio, v.ora_partenza, v.ora_riconsegna_prevista,
               v.sede_partenza_id, v.sede_arrivo_id,
               s_part.nome as sede_partenza_nome, s_arr.nome as sede_arrivo_nome
        FROM viaggi_automezzi v
        LEFT JOIN sedi s_part ON v.sede_partenza_id = s_part.sede_id
        LEFT JOIN sedi s_arr ON v.sede_arrivo_id = s_arr.sede_id
        WHERE v.automezzo_id = :aid
          AND v.ora_arrivo IS NULL
        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC
    """), {"aid": automezzo_id}).mappings().all()

    sede_prevista_id = base_sede_id
    sede_prevista_nome = base_sede_nome
    prior_end = ""
    prossima_prenotazione = None

    for b in bookings:
        b_start = f"{b['data_viaggio']} {b['ora_partenza']}"
        b_end = f"{b['data_viaggio']} {b['ora_riconsegna_prevista'] or b['ora_partenza']}"
        b_arr_id = b["sede_arrivo_id"] or b["sede_partenza_id"]
        b_arr_nome = b["sede_arrivo_nome"] or b["sede_partenza_nome"]

        if b_end <= req_start:
            if b_end > prior_end:
                prior_end = b_end
                sede_prevista_id = b_arr_id
                sede_prevista_nome = b_arr_nome
        elif b_start >= req_start:
            if prossima_prenotazione is None:
                prossima_prenotazione = dict(b)

    return {
        "sede_prevista_id": sede_prevista_id,
        "sede_prevista_nome": sede_prevista_nome,
        "prossima_prenotazione": prossima_prenotazione
    }


@router.post("/autopark/prenota")
def prenota_automezzo(
    r: Request,
    background_tasks: BackgroundTasks,
    automezzo_id: int = Form(...),
    data_viaggio: str = Form(...),
    ora_partenza: str = Form(...),
    ora_riconsegna_prevista: str = Form(...),
    sede_partenza_id: int = Form(...),
    sede_arrivo_id: typing.Optional[int] = Form(None),
    restituzione_stessa_sede: typing.Optional[str] = Form(None),
    conferma_impegno_trasferimento: typing.Optional[int] = Form(None),
    destinazione: typing.Optional[str] = Form(None),
    destinazione_custom: typing.Optional[str] = Form(None),
    email_conducente: str = Form(None),
    note: str = Form(None),
    numero_passeggeri: int = Form(1)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    uid = user.get("id")
    role = user.get("ruolo")
    current_email = user.get("email")

    try:
        travel_dt = datetime.datetime.strptime(f"{data_viaggio} {ora_partenza}", "%Y-%m-%d %H:%M")
        now = datetime.datetime.now()
        today_str = now.strftime("%Y-%m-%d")
        current_hour_str = now.strftime("%H:00")
        current_hour_dt = datetime.datetime.strptime(f"{today_str} {current_hour_str}", "%Y-%m-%d %H:%M")

        if data_viaggio < today_str:
            import urllib.parse
            err_msg = urllib.parse.quote("Non è possibile effettuare prenotazioni per date antecedenti ad oggi.")
            return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)
    except Exception:
        import urllib.parse
        err_msg = urllib.parse.quote("Formato data o ora non valido.")
        return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)

    # Validate return hour is after departure hour
    if ora_riconsegna_prevista <= ora_partenza:
        import urllib.parse
        err_msg = urllib.parse.quote("L'ora di riconsegna deve essere successiva all'ora di partenza.")
        return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)

    destinazione_val = (destinazione or "").strip()
    if destinazione_val == "__custom__":
        destinazione_val = (destinazione_custom or "").strip()

    is_stessa_sede = bool(restituzione_stessa_sede and str(restituzione_stessa_sede).lower() in ("true", "1", "on", "yes"))
    if not is_stessa_sede or (sede_arrivo_id and int(sede_arrivo_id) != int(sede_partenza_id)):
        if sede_arrivo_id and str(sede_arrivo_id).isdigit() and int(sede_arrivo_id) != int(sede_partenza_id):
            sede_arrivo_id_val = int(sede_arrivo_id)
            is_stessa_sede = False
        elif not is_stessa_sede:
            import urllib.parse
            err_msg = urllib.parse.quote("Selezionare la sede di riconsegna (destinazione).")
            return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)
        else:
            sede_arrivo_id_val = sede_partenza_id
            is_stessa_sede = True
    else:
        sede_arrivo_id_val = sede_partenza_id
        is_stessa_sede = True
    
    # 1. Resolve final_email of the driver (standard users can choose colleagues from same department)
    if email_conducente and email_conducente.strip():
        final_email = email_conducente.strip().lower()
    else:
        final_email = current_email.strip().lower() if current_email else ""
        
    with engine.connect() as conn:
        # Check if the driver user exists and is active
        driver = conn.execute(text("""
            SELECT user_id, reparto_id, email, nome, cognome 
            FROM users 
            WHERE LOWER(email) = LOWER(:email) AND attivo = 1
        """), {"email": final_email}).first()
        
        user_row = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": uid}).first()
        user_rep_id = user_row.reparto_id if user_row else None
        
    if not driver:
        import urllib.parse
        err_msg = urllib.parse.quote("Nessun utente attivo trovato con l'email del conducente indicata.")
        return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)
        
    # Check department constraint: standard users & fleet managers can only book for users in their same department
    if role not in ("admin", "global_fleet_manager") and driver.user_id != uid:
        if user_rep_id is None or driver.reparto_id != user_rep_id:
            import urllib.parse
            err_msg = urllib.parse.quote("Puoi selezionare solo colleghi appartenenti al tuo stesso reparto.")
            return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)
            
    with engine.begin() as conn:
        # 3. Check if the vehicle exists, is not excluded, and is expected or assigned at this location
        car = conn.execute(text("SELECT stato, km_attuali, escluso_prenotazione, sede_assegnata_id, sede_attuale_id FROM automezzi WHERE automezzo_id = :id"), {"id": automezzo_id}).first()
        if not car or car.escluso_prenotazione == 1:
            import urllib.parse
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote('Il veicolo selezionato non è disponibile per la prenotazione.')}", status_code=303)

        sede_info = get_veicolo_sede_prevista(conn, automezzo_id, data_viaggio, ora_partenza)
        sede_prevista_id = sede_info["sede_prevista_id"]
        car_ass_id = car.sede_assegnata_id or 0
        if sede_prevista_id != 0 and sede_prevista_id != sede_partenza_id and car_ass_id != sede_partenza_id:
            nome_prev = sede_info["sede_prevista_nome"] or f"Sede ID {sede_prevista_id}"
            import urllib.parse
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(f'Il veicolo selezionato non si troverà presso questa sede di partenza alla data/ora indicata (sede prevista: {nome_prev}).')}", status_code=303)
            
        km_iniziali = car.km_attuali or 0
        
        # 4. Check for time-slot overlap with existing bookings for this vehicle on this date
        overlap = conn.execute(text("""
            SELECT viaggio_id FROM viaggi_automezzi
            WHERE automezzo_id = :automezzo_id
              AND data_viaggio = :data_viaggio
              AND ora_arrivo IS NULL
              AND ora_partenza < :ora_riconsegna
              AND ora_riconsegna_prevista > :ora_partenza
        """), {
            "automezzo_id": automezzo_id,
            "data_viaggio": data_viaggio,
            "ora_partenza": ora_partenza,
            "ora_riconsegna": ora_riconsegna_prevista
        }).first()
        
        if overlap:
            import urllib.parse
            err_msg = urllib.parse.quote("Il veicolo è già prenotato in questa fascia oraria.")
            return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)
            
        # 5. Check for driver time-slot overlap on this date
        driver_overlap = conn.execute(text("""
            SELECT viaggio_id FROM viaggi_automezzi
            WHERE user_id = :driver_id
              AND data_viaggio = :data_viaggio
              AND ora_arrivo IS NULL
              AND ora_partenza < :ora_riconsegna
              AND ora_riconsegna_prevista > :ora_partenza
        """), {
            "driver_id": driver.user_id,
            "data_viaggio": data_viaggio,
            "ora_partenza": ora_partenza,
            "ora_riconsegna": ora_riconsegna_prevista
        }).first()
        
        if driver_overlap:
            import urllib.parse
            err_msg = urllib.parse.quote("Il guidatore indicato ha già un'altra prenotazione attiva in questa fascia oraria.")
            return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)
        
        # 6. Insert new voyage record
        try:
            num_passeggeri = int(numero_passeggeri)
            if num_passeggeri < 1:
                num_passeggeri = 1
            elif num_passeggeri > 5:
                num_passeggeri = 5
        except Exception:
            num_passeggeri = 1

        if not is_stessa_sede:
            s_dest = conn.execute(text("SELECT nome FROM sedi WHERE sede_id = :sid"), {"sid": sede_arrivo_id_val}).first()
            destinazione_val = s_dest.nome if s_dest and s_dest.nome else f"Sede ID {sede_arrivo_id_val}"
        else:
            if not destinazione_val:
                s_dest = conn.execute(text("SELECT nome FROM sedi WHERE sede_id = :sid"), {"sid": sede_arrivo_id_val}).first()
                destinazione_val = s_dest.nome if s_dest and s_dest.nome else "Ritorno in sede"

        # Verifica se per il veicolo esiste una prenotazione successiva che parte da un'altra sede
        next_b = sede_info.get("prossima_prenotazione")
        avviso_discrepanza = None
        if next_b and next_b.get("sede_partenza_id") and next_b["sede_partenza_id"] != sede_arrivo_id_val:
            next_sede_nome = next_b.get("sede_partenza_nome") or f"Sede ID {next_b['sede_partenza_id']}"
            if not conferma_impegno_trasferimento:
                import urllib.parse
                err_msg = urllib.parse.quote(
                    f"Attenzione: per prenotare questo mezzo con riconsegna in altra sede è obbligatorio approvare "
                    f"l'impegno a far trovare l'auto presso la sede '{next_sede_nome}' prima della successiva prenotazione "
                    f"del {next_b['data_viaggio']} alle ore {next_b['ora_partenza']}."
                )
                return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)

            avviso_discrepanza = (
                f"Impegno formalmente confermato dall'utente: l'utente si è impegnato a garantire la presenza del mezzo "
                f"presso la sede '{next_sede_nome}' entro il {next_b['data_viaggio']} alle {next_b['ora_partenza']} "
                f"per la successiva prenotazione già programmata."
            )
            impegno_tag = f"[Impegno formale: trasferimento a '{next_sede_nome}' entro {next_b['data_viaggio']} {next_b['ora_partenza']}]"
            note = f"{note}\n{impegno_tag}".strip() if note else impegno_tag

        conn.execute(text("""
            INSERT INTO viaggi_automezzi (
                automezzo_id, data_viaggio, ora_partenza, ora_riconsegna_prevista, ora_arrivo, 
                km_iniziali, km_finali, sede_partenza_id, sede_arrivo_id, destinazione, user_id, email_conducente, ora_partenza_effettiva, note, prenotato_da_id, numero_passeggeri
            ) VALUES (
                :automezzo_id, :data_viaggio, :ora_partenza, :ora_riconsegna_prevista, NULL,
                :km_iniziali, NULL, :sede_partenza_id, :sede_arrivo_id, :destinazione, :user_id, :email_conducente, NULL, :note, :prenotato_da_id, :numero_passeggeri
            )
        """), {
            "automezzo_id": automezzo_id,
            "data_viaggio": data_viaggio,
            "ora_partenza": ora_partenza,
            "ora_riconsegna_prevista": ora_riconsegna_prevista,
            "km_iniziali": km_iniziali,
            "sede_partenza_id": sede_partenza_id,
            "sede_arrivo_id": sede_arrivo_id_val,
            "destinazione": destinazione_val,
            "user_id": driver.user_id,
            "email_conducente": driver.email,
            "note": note,
            "prenotato_da_id": uid,
            "numero_passeggeri": num_passeggeri
        })
        
        # Notifica email ai Fleet Manager del reparto di appartenenza del veicolo
        autore_display = f"{user.get('nome', '')} {user.get('cognome', '')}".strip() or user.get("username", "Utente")
        driver_nome = f"{driver.nome} {driver.cognome}".strip() if hasattr(driver, "nome") else ""
        background_tasks.add_task(
            notifica_fleet_managers_prenotazione,
            azione="nuova",
            automezzo_id=automezzo_id,
            data_viaggio=data_viaggio,
            ora_partenza=ora_partenza,
            ora_riconsegna_prevista=ora_riconsegna_prevista,
            sede_partenza_id=sede_partenza_id,
            sede_arrivo_id=sede_arrivo_id_val,
            conducente_id=driver.user_id,
            conducente_email=driver.email,
            conducente_nome=driver_nome,
            note=note,
            autore_nome=autore_display,
            autore_email=current_email,
            avviso_discrepanza_logistica=avviso_discrepanza
        )
        
    return RedirectResponse(url=f"/autopark?msg=booked&vid={automezzo_id}", status_code=303)

@router.post("/autopark/parti/{id}")
def parti_viaggio(id: int, r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    uid = user.get("id")
    
    with engine.begin() as conn:
        v = conn.execute(text("""
            SELECT viaggio_id, ora_partenza_effettiva
            FROM viaggi_automezzi
            WHERE viaggio_id = :id AND (user_id = :uid OR prenotato_da_id = :uid) AND ora_arrivo IS NULL
        """), {"id": id, "uid": uid}).first()
        
        if not v:
            import urllib.parse
            err_msg = urllib.parse.quote("Prenotazione non trovata.")
            return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)
        
        if v.ora_partenza_effettiva:
            import urllib.parse
            err_msg = urllib.parse.quote("Il viaggio è già stato avviato.")
            return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)
        
        now_str = datetime.datetime.now().strftime("%H:%M")
        conn.execute(text("""
            UPDATE viaggi_automezzi SET ora_partenza_effettiva = :ora WHERE viaggio_id = :id
        """), {"ora": now_str, "id": id})
    
    return RedirectResponse(url="/autopark?msg=started", status_code=303)

@router.post("/autopark/completa/{id}")
def completa_prenotazione(
    id: int,
    r: Request,
    km_finali: int = Form(...),
    sede_arrivo_id: int = Form(...),
    ora_arrivo: str = Form(...),
    note_finali: str = Form(None),
    posizione_parcheggio: str = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    uid = user.get("id")
    
    with engine.begin() as conn:
        # Fetch the voyage, verifying it belongs to the user
        v = conn.execute(text("""
            SELECT automezzo_id, km_iniziali, note, data_viaggio, ora_partenza, ora_partenza_effettiva, in_pausa, inizio_pausa, minuti_fermo
            FROM viaggi_automezzi 
            WHERE viaggio_id = :id AND (user_id = :uid OR prenotato_da_id = :uid) AND ora_arrivo IS NULL
        """), {"id": id, "uid": uid}).first()
        
        if not v:
            import urllib.parse
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote('Prenotazione non trovata o già completata.')}", status_code=303)
        
        if not v.ora_partenza_effettiva:
            import urllib.parse
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote('Devi prima avviare il viaggio con il pulsante Registra Viaggio.')}", status_code=303)

        # Validate that ora_arrivo is greater than ora_partenza_effettiva
        if ora_arrivo <= v.ora_partenza_effettiva:
            import urllib.parse
            err_msg = urllib.parse.quote(f"L'orario di rientro ({ora_arrivo}) deve essere successivo all'orario di partenza effettiva ({v.ora_partenza_effettiva}).")
            return RedirectResponse(url=f"/autopark?error={err_msg}", status_code=303)

        # Check if date has changed (compare today's date with data_viaggio)
        today_str = datetime.date.today().isoformat()
        warning_msg = None
        if today_str != v.data_viaggio:
            warning_msg = "Attenzione: la data corrente è diversa da quella di partenza. Il viaggio è stato registrato con data di fine pari alla data di partenza."
            
        import datetime as dt_mod
        minutes_fermo = v.minuti_fermo or 0
        if v.in_pausa and v.inizio_pausa:
            try:
                # Calculate pause duration up to the return time on data_viaggio
                inizio = dt_mod.datetime.fromisoformat(v.inizio_pausa)
                rientro_dt = dt_mod.datetime.strptime(f"{v.data_viaggio} {ora_arrivo}", "%Y-%m-%d %H:%M")
                if rientro_dt > inizio:
                    delta = rientro_dt - inizio
                    minutes_fermo += int(delta.total_seconds() / 60)
            except Exception:
                pass
            
        if km_finali < v.km_iniziali:
            import urllib.parse
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(f'I km finali ({km_finali}) non possono essere inferiori a quelli iniziali ({v.km_iniziali}).')}", status_code=303)
            
        note_complete = (v.note or "") + (f" | Rientro: {note_finali}" if note_finali else "")
        pos_parch_clean = posizione_parcheggio.strip() if posizione_parcheggio and posizione_parcheggio.strip() else None
        
        # Update voyage record
        conn.execute(text("""
            UPDATE viaggi_automezzi
            SET ora_arrivo = :ora_arrivo, km_finali = :km_finali, sede_arrivo_id = :sede_arrivo_id, note = :note,
                posizione_parcheggio = :pos_parch,
                in_pausa = 0, inizio_pausa = NULL, minuti_fermo = :minuti_fermo
            WHERE viaggio_id = :id
        """), {
            "id": id,
            "ora_arrivo": ora_arrivo,
            "km_finali": km_finali,
            "sede_arrivo_id": sede_arrivo_id,
            "note": note_complete,
            "pos_parch": pos_parch_clean,
            "minuti_fermo": minutes_fermo
        })
        
        # Update vehicle km and location
        conn.execute(text("""
            UPDATE automezzi
            SET km_attuali = CASE WHEN :km_finali > km_attuali THEN :km_finali ELSE km_attuali END,
                sede_attuale_id = :sede_arrivo_id,
                posizione_parcheggio = COALESCE(:pos_parch, posizione_parcheggio)
            WHERE automezzo_id = :automezzo_id
        """), {
            "automezzo_id": v.automezzo_id,
            "km_finali": km_finali,
            "sede_arrivo_id": sede_arrivo_id,
            "pos_parch": pos_parch_clean
        })
        
        registra_storico_km(conn, v.automezzo_id, km_finali, "Viaggio", data_reg=v.data_viaggio, user_id=uid, note=f"Chiusura Viaggio #{id}")
        
    import urllib.parse
    if warning_msg:
        return RedirectResponse(url=f"/autopark?msg={urllib.parse.quote(warning_msg)}", status_code=303)
    else:
        return RedirectResponse(url="/autopark?msg=completed", status_code=303)


@router.post("/autopark/annulla-viaggio/{id}")
def annulla_viaggio_fleet(id: int, r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    uid = user.get("id")
    role = user.get("ruolo")
    
    import urllib.parse
    with engine.begin() as conn:
        booking = conn.execute(text("SELECT user_id, prenotato_da_id, ora_partenza_effettiva FROM viaggi_automezzi WHERE viaggio_id = :id"), {"id": id}).mappings().first()
        if not booking:
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote('Prenotazione non trovata.')}", status_code=303)
        if booking["user_id"] != uid and booking.get("prenotato_da_id") != uid and role not in ("admin", "global_fleet_manager"):
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote('Non sei autorizzato ad annullare questo viaggio.')}", status_code=303)
            
        conn.execute(text("UPDATE viaggi_automezzi SET ora_partenza_effettiva = NULL, in_pausa = 0 WHERE viaggio_id = :id"), {"id": id})
        
    return RedirectResponse(url=f"/autopark?msg={urllib.parse.quote('Avvio viaggio annullato. Stato prenotazione ripristinato.')}", status_code=303)


@router.post("/autopark/elimina/{id}")
def elimina_prenotazione(
    id: int,
    r: Request,
    background_tasks: BackgroundTasks,
    nuovi_km: int = Form(None),
    motivo_cancellazione: typing.Optional[str] = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    uid = user.get("id")
    role = user.get("ruolo")
    
    import urllib.parse
    with engine.begin() as conn:
        fields = "automezzo_id, km_iniziali, km_finali, user_id, prenotato_da_id, ora_partenza_effettiva, ora_arrivo, data_viaggio, ora_partenza, ora_riconsegna_prevista, sede_partenza_id, sede_arrivo_id, email_conducente, note"
        if role in ("admin", "global_fleet_manager"):
            v = conn.execute(text(f"SELECT {fields} FROM viaggi_automezzi WHERE viaggio_id = :id"), {"id": id}).mappings().first()
        elif role == "fleet_manager":
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": uid}).scalar() or 0
            v = conn.execute(text(f"""
                SELECT v.automezzo_id, v.km_iniziali, v.km_finali, v.user_id, v.prenotato_da_id, v.ora_partenza_effettiva, v.data_viaggio,
                       v.ora_partenza, v.ora_riconsegna_prevista, v.sede_partenza_id, v.sede_arrivo_id, v.email_conducente, v.note
                FROM viaggi_automezzi v
                JOIN users u ON v.user_id = u.user_id
                WHERE v.viaggio_id = :id AND (u.reparto_id = :rep OR v.user_id = :uid OR v.prenotato_da_id = :uid)
            """), {"id": id, "rep": user_reparto_id, "uid": uid}).mappings().first()
        else:
            # Normal user / operator: can delete booking if they are driver or booker, and not started yet
            v = conn.execute(
                text(f"SELECT {fields} FROM viaggi_automezzi WHERE viaggio_id = :id AND (user_id = :uid OR prenotato_da_id = :uid)"),
                {"id": id, "uid": uid},
            ).mappings().first()
            
        if not v:
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote('Prenotazione non trovata o non sei autorizzato a eliminarla.')}", status_code=303)

        today_str = datetime.date.today().isoformat()
        now = datetime.datetime.now()
        
        # Regola: un utente puo' cancellare un viaggio prenotato o registrato fino a 48 ore dalla data di prenotazione
        if role not in ("admin", "fleet_manager", "global_fleet_manager"):
            can_delete_user = False
            try:
                b_dt = datetime.datetime.strptime(f"{v['data_viaggio']} {v.get('ora_partenza') or '00:00'}", "%Y-%m-%d %H:%M")
                hours_diff = (now - b_dt).total_seconds() / 3600.0
                if hours_diff <= 48.0:
                    can_delete_user = True
                else:
                    t_date = datetime.date.fromisoformat(v["data_viaggio"])
                    if (now.date() - t_date).days <= 2:
                        can_delete_user = True
            except Exception:
                try:
                    t_date = datetime.date.fromisoformat(v["data_viaggio"])
                    can_delete_user = ((now.date() - t_date).days <= 2)
                except Exception:
                    can_delete_user = False
            
            if not can_delete_user:
                return RedirectResponse(url=f"/autopark?error={urllib.parse.quote('Non è più possibile cancellare questo viaggio: sono trascorse più di 48 ore dalla data di prenotazione.')}", status_code=303)
            
        if v:
            k_init = v["km_iniziali"] or 0
            k_fin = v["km_finali"]
            aid = v["automezzo_id"]
            if k_fin is not None:
                diff = k_fin - k_init
                msg_text = f"Viaggio eliminato con successo! Il tragitto comprendeva {diff} km (KM Partenza: {k_init}, KM Arrivo: {k_fin})."
            else:
                msg_text = f"Prenotazione eliminata con successo! (KM iniziali veicolo: {k_init})."
                
            if nuovi_km is not None and role in ("admin", "fleet_manager", "global_fleet_manager"):
                conn.execute(text("UPDATE automezzi SET km_attuali = :km WHERE automezzo_id = :aid"), {"km": nuovi_km, "aid": aid})
                msg_text += f" I chilometri dell'auto sono stati impostati a {nuovi_km} km."
                
            conn.execute(text("DELETE FROM viaggi_automezzi WHERE viaggio_id = :id"), {"id": id})

            # Se era una prenotazione per oggi o futura (non ancora avviata), notifica i Fleet Manager del reparto e utente/conducente
            if not v.get("ora_partenza_effettiva") and not v.get("ora_arrivo") and v["data_viaggio"] >= today_str:
                autore_display = f"{user.get('nome', '')} {user.get('cognome', '')}".strip() or user.get("username", "Utente")
                
                arr_sede = v.get("sede_arrivo_id")
                part_sede = v.get("sede_partenza_id")
                avviso_dislocazione = None
                if arr_sede and arr_sede != part_sede:
                    subsequent_at_arr = conn.execute(text("""
                        SELECT v2.viaggio_id, v2.data_viaggio, v2.ora_partenza, s.nome as sede_partenza_nome
                        FROM viaggi_automezzi v2
                        LEFT JOIN sedi s ON v2.sede_partenza_id = s.sede_id
                        WHERE v2.automezzo_id = :aid
                          AND v2.viaggio_id != :id
                          AND v2.ora_arrivo IS NULL
                          AND v2.sede_partenza_id = :arr_sede
                          AND (v2.data_viaggio > :dv OR (v2.data_viaggio = :dv AND v2.ora_partenza >= :op))
                        ORDER BY v2.data_viaggio ASC, v2.ora_partenza ASC
                    """), {
                        "aid": v["automezzo_id"],
                        "id": id,
                        "arr_sede": arr_sede,
                        "dv": v["data_viaggio"],
                        "op": v.get("ora_riconsegna_prevista") or v.get("ora_partenza") or "00:00"
                    }).mappings().first()
                    if subsequent_at_arr:
                        sede_arr_nome = subsequent_at_arr.get("sede_partenza_nome") or f"Sede ID {arr_sede}"
                        avviso_dislocazione = (
                            f"Avviso Logistica Cancellazione: Con l'annullamento di questa prenotazione, il veicolo non verrà trasferito "
                            f"presso la sede di riconsegna prevista ({sede_arr_nome}). "
                            f"Attenzione: per tale sede è già programmata una successiva prenotazione per il {subsequent_at_arr['data_viaggio']} alle {subsequent_at_arr['ora_partenza']}."
                        )

                background_tasks.add_task(
                    notifica_fleet_managers_prenotazione,
                    azione="cancellata",
                    automezzo_id=v["automezzo_id"],
                    data_viaggio=v["data_viaggio"],
                    ora_partenza=v.get("ora_partenza") or "",
                    ora_riconsegna_prevista=v.get("ora_riconsegna_prevista") or "",
                    sede_partenza_id=v.get("sede_partenza_id"),
                    sede_arrivo_id=v.get("sede_arrivo_id"),
                    conducente_id=v.get("user_id"),
                    conducente_email=v.get("email_conducente"),
                    note=v.get("note"),
                    autore_nome=autore_display,
                    autore_email=user.get("email"),
                    prenotato_da_id=v.get("prenotato_da_id"),
                    motivo_cancellazione=motivo_cancellazione,
                    cancellato_da_nome=autore_display,
                    cancellato_da_email=user.get("email"),
                    avviso_discrepanza_logistica=avviso_dislocazione
                )

            return RedirectResponse(url=f"/autopark?msg={urllib.parse.quote(msg_text)}", status_code=303)
            
    return RedirectResponse(url="/autopark?msg=deleted", status_code=303)

@router.post("/autopark/modifica/{id}")
@router.post("/admin/automezzi/viaggi/modifica/{id}")
def modifica_viaggio(
    id: int,
    r: Request,
    ora_partenza: str = Form(...),
    ora_arrivo: typing.Optional[str] = Form(None),
    km_finali: typing.Optional[int] = Form(None),
    destinazione: typing.Optional[str] = Form(None),
    note: typing.Optional[str] = Form(None),
    posizione_parcheggio: typing.Optional[str] = Form(None),
    numero_passeggeri: typing.Optional[int] = Form(None),
    return_url: typing.Optional[str] = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    uid = user.get("id")
    role = user.get("ruolo")
    user_email = (user.get("email") or "").strip().lower()
    
    redirect_target = return_url or ("/admin/automezzi/viaggi" if r.url.path.startswith("/admin/") else "/autopark")
    import urllib.parse

    with engine.begin() as conn:
        if role in ("admin", "global_fleet_manager"):
            v = conn.execute(text("SELECT * FROM viaggi_automezzi WHERE viaggio_id = :id"), {"id": id}).mappings().first()
        elif role == "fleet_manager":
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": uid}).scalar() or 0
            v = conn.execute(text("""
                SELECT v.*
                FROM viaggi_automezzi v
                JOIN automezzi a ON v.automezzo_id = a.automezzo_id
                WHERE v.viaggio_id = :id AND (a.reparto_assegnato_id = :rep OR v.user_id = :uid)
            """), {"id": id, "rep": user_reparto_id, "uid": uid}).mappings().first()
        else:
            # Normal user or operator (assistenza): can edit own recorded trip
            v = conn.execute(text("""
                SELECT *
                FROM viaggi_automezzi
                WHERE viaggio_id = :id AND (user_id = :uid OR (email_conducente IS NOT NULL AND LOWER(email_conducente) = :email AND :email != ''))
            """), {"id": id, "uid": uid, "email": user_email}).mappings().first()

        if not v:
            err_msg = urllib.parse.quote("Viaggio non trovato o non sei autorizzato a modificarlo.")
            sep = "&" if "?" in redirect_target else "?"
            return RedirectResponse(url=f"{redirect_target}{sep}error={err_msg}", status_code=303)

        # Regola: i viaggi già registrati/completati non possono essere modificati dall'utente, ma solo da Fleet Manager e Admin
        if v.get("ora_arrivo") and role not in ("admin", "fleet_manager", "global_fleet_manager"):
            err_msg = urllib.parse.quote("I viaggi già registrati possono essere modificati esclusivamente da un Fleet Manager o Amministratore.")
            sep = "&" if "?" in redirect_target else "?"
            return RedirectResponse(url=f"{redirect_target}{sep}error={err_msg}", status_code=303)

        ora_partenza_clean = ora_partenza.strip()
        ora_arrivo_clean = ora_arrivo.strip() if ora_arrivo and ora_arrivo.strip() else None
        km_finali_val = km_finali if km_finali is not None else None
        km_iniziali_orig = v["km_iniziali"] or 0
        pos_parch_clean = posizione_parcheggio.strip() if posizione_parcheggio and posizione_parcheggio.strip() else None

        if km_finali_val is not None and km_finali_val < km_iniziali_orig:
            err_msg = urllib.parse.quote(f"I km di arrivo ({km_finali_val}) non possono essere inferiori ai km di partenza ({km_iniziali_orig}).")
            sep = "&" if "?" in redirect_target else "?"
            return RedirectResponse(url=f"{redirect_target}{sep}error={err_msg}", status_code=303)

        if ora_arrivo_clean and ora_arrivo_clean <= ora_partenza_clean:
            err_msg = urllib.parse.quote(f"L'orario di arrivo ({ora_arrivo_clean}) deve essere successivo all'orario di partenza ({ora_partenza_clean}).")
            sep = "&" if "?" in redirect_target else "?"
            return RedirectResponse(url=f"{redirect_target}{sep}error={err_msg}", status_code=303)

        aid = v["automezzo_id"]

        dest_clean = destinazione.strip() if destinazione and destinazione.strip() else None

        num_pass_val = None
        if numero_passeggeri is not None:
            try:
                num_pass_val = max(1, min(5, int(numero_passeggeri)))
            except Exception:
                num_pass_val = 1

        # Update editable fields: ora_partenza, ora_arrivo, km_finali, destinazione, note, posizione_parcheggio, numero_passeggeri
        conn.execute(text("""
            UPDATE viaggi_automezzi
            SET ora_partenza = :ora_p,
                ora_partenza_effettiva = COALESCE(ora_partenza_effettiva, :ora_p),
                ora_arrivo = :ora_a,
                ora_riconsegna_prevista = COALESCE(:ora_a, ora_riconsegna_prevista),
                km_finali = :km_f,
                destinazione = COALESCE(:dest, destinazione),
                note = :note,
                posizione_parcheggio = COALESCE(:pos_parch, posizione_parcheggio),
                numero_passeggeri = COALESCE(:num_pass, numero_passeggeri)
            WHERE viaggio_id = :id
        """), {
            "id": id,
            "ora_p": ora_partenza_clean,
            "ora_a": ora_arrivo_clean,
            "km_f": km_finali_val,
            "dest": dest_clean,
            "note": note,
            "pos_parch": pos_parch_clean,
            "num_pass": num_pass_val
        })

        if pos_parch_clean:
            conn.execute(text("UPDATE automezzi SET posizione_parcheggio = :pos_parch WHERE automezzo_id = :aid"), {"pos_parch": pos_parch_clean, "aid": aid})

        if km_finali_val is not None:
            max_km = conn.execute(text("SELECT MAX(COALESCE(km_finali, km_iniziali)) FROM viaggi_automezzi WHERE automezzo_id = :aid"), {"aid": aid}).scalar()
            if max_km is not None:
                conn.execute(text("UPDATE automezzi SET km_attuali = :km WHERE automezzo_id = :aid"), {"km": max_km, "aid": aid})

            registra_storico_km(conn, aid, km_finali_val, "Modifica Viaggio", data_reg=v["data_viaggio"], user_id=uid, note=f"Modifica Viaggio #{id}")

    succ_msg = urllib.parse.quote("Viaggio modificato con successo.")
    sep = "&" if "?" in redirect_target else "?"
    return RedirectResponse(url=f"{redirect_target}{sep}msg={succ_msg}", status_code=303)

@router.post("/admin/automezzi/{id}/toggle-prenotazione")
def toggle_prenotazione_veicolo(id: int, r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        # Check vehicle reparto
        car = conn.execute(text("SELECT reparto_assegnato_id, escluso_prenotazione FROM automezzi WHERE automezzo_id = :id"), {"id": id}).first()
        if not car:
            return RedirectResponse(url="/admin/automezzi", status_code=303)
            
        if user.get("ruolo") == "fleet_manager":
            # Fetch fleet manager's reparto_id
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            if car.reparto_assegnato_id != user_reparto_id:
                import urllib.parse
                return RedirectResponse(url=f"/admin/automezzi?error={urllib.parse.quote('Non sei autorizzato a gestire i veicoli di altri reparti.')}", status_code=303)
                
        new_val = 1 if car.escluso_prenotazione == 0 else 0
        conn.execute(text("UPDATE automezzi SET escluso_prenotazione = :new_val WHERE automezzo_id = :id"), {"new_val": new_val, "id": id})
        
    return RedirectResponse(url="/admin/automezzi/dislocazioni?tab=pooling", status_code=303)


@router.post("/admin/automezzi/{id}/disponibilita-prenotazione")
def update_disponibilita_prenotazione_veicolo(id: int, r: Request, escluso_prenotazione: int = Form(...)):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        car = conn.execute(text("SELECT targa, reparto_assegnato_id, escluso_prenotazione FROM automezzi WHERE automezzo_id = :id"), {"id": id}).first()
        if not car:
            return RedirectResponse(url="/admin/automezzi/dislocazioni?tab=pooling&error=Veicolo+non+trovato", status_code=303)
            
        if user.get("ruolo") == "fleet_manager":
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            if car.reparto_assegnato_id != user_reparto_id:
                import urllib.parse
                return RedirectResponse(url=f"/admin/automezzi/dislocazioni?tab=pooling&error={urllib.parse.quote('Non sei autorizzato a gestire i veicoli di altri reparti.')}", status_code=303)
                
        new_val = 1 if int(escluso_prenotazione) == 1 else 0
        conn.execute(text("UPDATE automezzi SET escluso_prenotazione = :new_val WHERE automezzo_id = :id"), {"new_val": new_val, "id": id})
        
    import urllib.parse
    stato_lbl = "escluso dalle prenotazioni" if new_val == 1 else "reso disponibile per la prenotazione"
    msg = urllib.parse.quote(f"Veicolo {car.targa} {stato_lbl} con successo.")
    return RedirectResponse(url=f"/admin/automezzi/dislocazioni?tab=pooling&msg={msg}", status_code=303)


@router.post("/autopark/registra-viaggio")
def registra_viaggio(r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    uid = user.get("id")
    today_str = datetime.date.today().isoformat()
    
    with engine.begin() as conn:
        # Find any active booking for the user today/past that has not started yet
        b = conn.execute(text("""
            SELECT viaggio_id FROM viaggi_automezzi
            WHERE user_id = :uid AND data_viaggio <= :today AND ora_partenza_effettiva IS NULL AND ora_arrivo IS NULL
            ORDER BY data_viaggio ASC, ora_partenza ASC
        """), {"uid": uid, "today": today_str}).mappings().first()
        
        if b:
            now_str = datetime.datetime.now().strftime("%H:%M")
            conn.execute(text("""
                UPDATE viaggi_automezzi
                SET ora_partenza_effettiva = :now_time, in_pausa = 0
                WHERE viaggio_id = :id
            """), {"now_time": now_str, "id": b["viaggio_id"]})
            return RedirectResponse(url="/autopark?msg=started", status_code=303)
        else:
            return RedirectResponse(url="/autopark?instant=1&info=no_booking", status_code=303)


@router.post("/autopark/registra-viaggio/{id}")
def registra_viaggio_posteriori_autopark(
    id: int,
    r: Request,
    ora_partenza: str = Form(...),
    km_iniziali: int = Form(...),
    km_finali: int = Form(...),
    ora_arrivo: str = Form(...),
    destinazione: typing.Optional[str] = Form(None),
    note: str = Form(None),
    sede_arrivo_id: int = Form(None),
    posizione_parcheggio: str = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    uid = user.get("id")
    role = user.get("ruolo")

    with engine.begin() as conn:
        v = conn.execute(text("""
            SELECT automezzo_id, data_viaggio, km_iniziali, user_id, sede_partenza_id
            FROM viaggi_automezzi
            WHERE viaggio_id = :id AND ora_arrivo IS NULL
        """), {"id": id}).mappings().first()

        if not v:
            import urllib.parse
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote('Prenotazione non trovata o già completata.')}", status_code=303)

        if v["user_id"] != uid and v.get("prenotato_da_id") != uid and role not in ("admin", "fleet_manager", "global_fleet_manager"):
            import urllib.parse
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote('Non sei autorizzato a registrare questo viaggio.')}", status_code=303)

        cutoff_5days = (datetime.date.today() - datetime.timedelta(days=5)).isoformat()
        if v["data_viaggio"] < cutoff_5days and role not in ("admin", "fleet_manager", "global_fleet_manager"):
            import urllib.parse
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote('Sono trascorsi più di 5 giorni dalla data del viaggio: la registrazione è scaduta.')}", status_code=303)

        if ora_arrivo <= ora_partenza:
            import urllib.parse
            err_txt = f"L'orario di ritorno ({ora_arrivo}) deve essere successivo all'orario di partenza ({ora_partenza})."
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(err_txt)}", status_code=303)

        now = datetime.datetime.now()
        now_time_str = now.strftime("%H:%M")
        today_str = now.strftime("%Y-%m-%d")

        if v["data_viaggio"] > today_str:
            import urllib.parse
            err_txt = f"Impossibile registrare il viaggio prima della data prenotata ({v['data_viaggio']})."
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(err_txt)}", status_code=303)

        if v["data_viaggio"] == today_str and ora_arrivo > now_time_str:
            import urllib.parse
            err_txt = f"L'orario di rientro ({ora_arrivo}) non può essere nel futuro rispetto all'orario attuale ({now_time_str})."
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(err_txt)}", status_code=303)

        if km_finali < km_iniziali:
            import urllib.parse
            err_txt = f"I km di arrivo ({km_finali}) non possono essere inferiori ai km di partenza ({km_iniziali})."
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(err_txt)}", status_code=303)

        # Check if there is already a completed trip for this vehicle in a later date/time
        later_trip = conn.execute(text("""
            SELECT viaggio_id, data_viaggio, ora_partenza, ora_arrivo
            FROM viaggi_automezzi
            WHERE automezzo_id = :aid
              AND viaggio_id != :id
              AND ora_arrivo IS NOT NULL
              AND (
                  data_viaggio > :data_v
                  OR (data_viaggio = :data_v AND ora_partenza > :ora_p)
              )
            ORDER BY data_viaggio ASC, ora_partenza ASC
            LIMIT 1
        """), {
            "aid": v["automezzo_id"],
            "id": id,
            "data_v": v["data_viaggio"],
            "ora_p": ora_partenza
        }).mappings().first()

        if later_trip:
            import urllib.parse
            formatted_later_date = later_trip['data_viaggio']
            try:
                parts = later_trip['data_viaggio'].split("-")
                if len(parts) == 3:
                    formatted_later_date = f"{parts[2]}/{parts[1]}/{parts[0]}"
            except Exception:
                pass
            err_msg = f"Impossibile registrare il viaggio: è già presente un viaggio completato in data/ora successiva ({formatted_later_date} alle {later_trip['ora_partenza']}) per questo veicolo."
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(err_msg)}", status_code=303)

        s_arr = sede_arrivo_id or v["sede_partenza_id"]
        pos_parch_clean = posizione_parcheggio.strip() if posizione_parcheggio and posizione_parcheggio.strip() else None
        dest_clean = destinazione.strip() if destinazione and destinazione.strip() else None

        conn.execute(text("""
            UPDATE viaggi_automezzi
            SET ora_partenza_effettiva = :ora_p,
                ora_partenza = :ora_p,
                km_iniziali = :km_i,
                km_finali = :km_f,
                ora_arrivo = :ora_a,
                ora_riconsegna_prevista = :ora_a,
                sede_arrivo_id = :s_arr,
                destinazione = COALESCE(:dest, destinazione),
                note = COALESCE(:note, note),
                posizione_parcheggio = :pos_parch
            WHERE viaggio_id = :id
        """), {
            "id": id,
            "ora_p": ora_partenza,
            "km_i": km_iniziali,
            "km_f": km_finali,
            "ora_a": ora_arrivo,
            "s_arr": s_arr,
            "dest": dest_clean,
            "note": note,
            "pos_parch": pos_parch_clean
        })

        conn.execute(text("""
            UPDATE automezzi
            SET km_attuali = :km_f,
                sede_attuale_id = :s_arr,
                posizione_parcheggio = COALESCE(:pos_parch, posizione_parcheggio)
            WHERE automezzo_id = :aid
        """), {
            "km_f": km_finali,
            "s_arr": s_arr,
            "aid": v["automezzo_id"],
            "pos_parch": pos_parch_clean
        })

        registra_storico_km(conn, v["automezzo_id"], km_finali, "Viaggio", data_reg=v["data_viaggio"], user_id=uid, note=f"Registrazione Viaggio #{id}")

    return RedirectResponse(url="/autopark?msg=completed", status_code=303)


@router.post("/autopark/registra-viaggio-istantaneo")
def registra_viaggio_istantaneo(
    r: Request,
    automezzo_id: int = Form(...),
    sede_partenza_id: int = Form(...),
    sede_arrivo_id: typing.Optional[int] = Form(None),
    restituzione_stessa_sede: typing.Optional[str] = Form(None),
    conferma_impegno_trasferimento: typing.Optional[int] = Form(None),
    ora_riconsegna_prevista: str = Form(...),
    destinazione: typing.Optional[str] = Form(None),
    destinazione_custom: typing.Optional[str] = Form(None),
    note: str = Form(None),
    numero_passeggeri: int = Form(1)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    uid = user.get("id")
    
    now = datetime.datetime.now()
    data_viaggio = now.strftime("%Y-%m-%d")
    ora_partenza = now.strftime("%H:00")
    ora_partenza_eff = now.strftime("%H:%M")
    
    import urllib.parse
    if ora_riconsegna_prevista <= ora_partenza:
        err_msg = "L'ora di riconsegna deve essere successiva all'ora di partenza."
        return RedirectResponse(url=f"/autopark?instant=1&error={urllib.parse.quote(err_msg)}", status_code=303)

    destinazione_val = (destinazione or "").strip()
    if destinazione_val == "__custom__":
        destinazione_val = (destinazione_custom or "").strip()

    is_stessa_sede = bool(restituzione_stessa_sede and str(restituzione_stessa_sede).lower() in ("true", "1", "on", "yes"))
    if not is_stessa_sede or (sede_arrivo_id and int(sede_arrivo_id) != int(sede_partenza_id)):
        if sede_arrivo_id and str(sede_arrivo_id).isdigit() and int(sede_arrivo_id) != int(sede_partenza_id):
            sede_arrivo_id_val = int(sede_arrivo_id)
            is_stessa_sede = False
        elif not is_stessa_sede:
            import urllib.parse
            err_msg = "Selezionare la sede di riconsegna (destinazione)."
            return RedirectResponse(url=f"/autopark?instant=1&error={urllib.parse.quote(err_msg)}", status_code=303)
        else:
            sede_arrivo_id_val = sede_partenza_id
            is_stessa_sede = True
    else:
        sede_arrivo_id_val = sede_partenza_id
        is_stessa_sede = True
        
    with engine.connect() as conn:
        # Check if user active
        driver = conn.execute(text("""
            SELECT user_id, reparto_id, email, nome, cognome 
            FROM users 
            WHERE user_id = :uid AND attivo = 1
        """), {"uid": uid}).first()
        
    if not driver:
        err_msg = "Utente conducente non trovato o non attivo."
        return RedirectResponse(url=f"/autopark?instant=1&error={urllib.parse.quote(err_msg)}", status_code=303)
        
    with engine.begin() as conn:
        # Check vehicle status and location
        car = conn.execute(
            text("SELECT km_attuali, escluso_prenotazione, sede_attuale_id, sede_assegnata_id FROM automezzi WHERE automezzo_id = :id"),
            {"id": automezzo_id},
        ).first()
        car_sede_att = car.sede_attuale_id or 0 if car else 0
        car_sede_ass = car.sede_assegnata_id or 0 if car else 0
        is_sede_ok = (sede_partenza_id in (car_sede_att, car_sede_ass)) or (car_sede_att == 0 and car_sede_ass == 0)
        
        if not car or car.escluso_prenotazione == 1 or not is_sede_ok:
            err_msg = "Il veicolo selezionato non è disponibile per questa sede di partenza."
            return RedirectResponse(url=f"/autopark?instant=1&error={urllib.parse.quote(err_msg)}", status_code=303)
            
        # Vehicle overlap
        overlap = conn.execute(text("""
            SELECT viaggio_id FROM viaggi_automezzi
            WHERE automezzo_id = :aid AND data_viaggio = :dv AND ora_arrivo IS NULL
              AND ora_partenza < :orc AND ora_riconsegna_prevista > :op
        """), {
            "aid": automezzo_id, "dv": data_viaggio,
            "op": ora_partenza, "orc": ora_riconsegna_prevista,
        }).first()
        
        if overlap:
            err_msg = "Il veicolo è già prenotato in questa fascia oraria."
            return RedirectResponse(url=f"/autopark?instant=1&error={urllib.parse.quote(err_msg)}", status_code=303)
            
        # Driver overlap
        driver_overlap = conn.execute(text("""
            SELECT viaggio_id FROM viaggi_automezzi
            WHERE user_id = :driver_id AND data_viaggio = :dv AND ora_arrivo IS NULL
              AND ora_partenza < :orc AND ora_riconsegna_prevista > :op
        """), {
            "driver_id": uid, "dv": data_viaggio,
            "op": ora_partenza, "orc": ora_riconsegna_prevista,
        }).first()
        
        if driver_overlap:
            err_msg = "Hai già un'altra prenotazione attiva in questa fascia oraria."
            return RedirectResponse(url=f"/autopark?instant=1&error={urllib.parse.quote(err_msg)}", status_code=303)
            
        km_iniziali = car.km_attuali or 0
        try:
            num_passeggeri = int(numero_passeggeri)
            if num_passeggeri < 1:
                num_passeggeri = 1
            elif num_passeggeri > 5:
                num_passeggeri = 5
        except Exception:
            num_passeggeri = 1

        if not is_stessa_sede:
            s_dest = conn.execute(text("SELECT nome FROM sedi WHERE sede_id = :sid"), {"sid": sede_arrivo_id_val}).first()
            destinazione_val = s_dest.nome if s_dest and s_dest.nome else f"Sede ID {sede_arrivo_id_val}"
        else:
            if not destinazione_val:
                s_dest = conn.execute(text("SELECT nome FROM sedi WHERE sede_id = :sid"), {"sid": sede_arrivo_id_val}).first()
                destinazione_val = s_dest.nome if s_dest and s_dest.nome else "Ritorno in sede"

        # Verifica eventuale prenotazione successiva con partenza da altra sede
        sede_info = get_veicolo_sede_prevista(conn, automezzo_id, data_viaggio, ora_partenza)
        next_b = sede_info.get("prossima_prenotazione")
        if next_b and next_b.get("sede_partenza_id") and next_b["sede_partenza_id"] != sede_arrivo_id_val:
            next_sede_nome = next_b.get("sede_partenza_nome") or f"Sede ID {next_b['sede_partenza_id']}"
            if not conferma_impegno_trasferimento:
                err_msg = f"Attenzione: è obbligatorio approvare l'impegno a far trovare il veicolo presso la sede '{next_sede_nome}' prima della successiva prenotazione ({next_b['data_viaggio']} ore {next_b['ora_partenza']})."
                return RedirectResponse(url=f"/autopark?instant=1&error={urllib.parse.quote(err_msg)}", status_code=303)
            impegno_tag = f"[Impegno formale: trasferimento a '{next_sede_nome}' entro {next_b['data_viaggio']} {next_b['ora_partenza']}]"
            note = f"{note}\n{impegno_tag}".strip() if note else impegno_tag

        conn.execute(text("""
            INSERT INTO viaggi_automezzi (
                automezzo_id, data_viaggio, ora_partenza, ora_riconsegna_prevista,
                ora_arrivo, km_iniziali, km_finali,
                sede_partenza_id, sede_arrivo_id, destinazione, user_id, email_conducente, ora_partenza_effettiva, note, in_pausa, numero_passeggeri
            ) VALUES (
                :aid, :dv, :op, :orc, NULL, :km, NULL, :sp, :sa, :dest, :driver_uid, :email, :ora_partenza_eff, :note, 0, :numero_passeggeri
            )
        """), {
            "aid": automezzo_id, "dv": data_viaggio,
            "op": ora_partenza, "orc": ora_riconsegna_prevista,
            "km": km_iniziali, "sp": sede_partenza_id,
            "sa": sede_arrivo_id_val,
            "dest": destinazione_val,
            "driver_uid": uid, "email": driver.email, "ora_partenza_eff": ora_partenza_eff, "note": note,
            "numero_passeggeri": num_passeggeri
        })
        
    return RedirectResponse(url="/autopark?msg=started", status_code=303)


@router.post("/autopark/avvia/{id}")
def avvia_prenotazione_id(id: int, r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    uid = user.get("id")
    
    with engine.begin() as conn:
        booking = conn.execute(text("SELECT user_id, ora_partenza_effettiva, data_viaggio FROM viaggi_automezzi WHERE viaggio_id = :id"), {"id": id}).first()
        import urllib.parse
        if not booking:
            err_msg = "Prenotazione non trovata."
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(err_msg)}", status_code=303)
        if booking.user_id != uid and user.get("ruolo") not in ("admin", "global_fleet_manager"):
            err_msg = "Non sei autorizzato ad avviare questo viaggio."
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(err_msg)}", status_code=303)
            
        today_str = datetime.date.today().isoformat()
        if booking.data_viaggio > today_str:
            err_msg = f"Impossibile avviare il viaggio prima della data prenotata ({booking.data_viaggio})."
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(err_msg)}", status_code=303)

        now_str = datetime.datetime.now().strftime("%H:%M")
        conn.execute(text("UPDATE viaggi_automezzi SET ora_partenza_effettiva = :now, in_pausa = 0 WHERE viaggio_id = :id"), {"now": now_str, "id": id})
        
    return RedirectResponse(url="/autopark?msg=started", status_code=303)


@router.post("/autopark/pausa/{id}")
def toggle_pausa(id: int, r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    uid = user.get("id")
    
    with engine.begin() as conn:
        booking = conn.execute(text("SELECT user_id, in_pausa, inizio_pausa, minuti_fermo FROM viaggi_automezzi WHERE viaggio_id = :id"), {"id": id}).first()
        import urllib.parse
        if not booking:
            err_msg = "Prenotazione non trovata."
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(err_msg)}", status_code=303)
        if booking.user_id != uid and user.get("ruolo") not in ("admin", "global_fleet_manager"):
            err_msg = "Non sei autorizzato a modificare questo viaggio."
            return RedirectResponse(url=f"/autopark?error={urllib.parse.quote(err_msg)}", status_code=303)
            
        now = datetime.datetime.now()
        if not booking.in_pausa:
            # Entering pause
            conn.execute(text("""
                UPDATE viaggi_automezzi 
                SET in_pausa = 1, inizio_pausa = :inizio 
                WHERE viaggio_id = :id
            """), {"inizio": now.isoformat(), "id": id})
            msg_type = "paused"
        else:
            # Resuming from pause
            minutes_elapsed = 0
            if booking.inizio_pausa:
                try:
                    inizio = datetime.datetime.fromisoformat(booking.inizio_pausa)
                    delta = now - inizio
                    minutes_elapsed = int(delta.total_seconds() / 60)
                except Exception:
                    pass
            conn.execute(text("""
                UPDATE viaggi_automezzi 
                SET in_pausa = 0, inizio_pausa = NULL, minuti_fermo = COALESCE(minuti_fermo, 0) + :elapsed 
                WHERE viaggio_id = :id
            """), {"elapsed": minutes_elapsed, "id": id})
            msg_type = "resumed"
        
    return RedirectResponse(url=f"/autopark?msg={msg_type}", status_code=303)


@router.get("/admin/automezzi/tipi-manutenzione", response_class=HTMLResponse)
def list_tipi_manutenzione(r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/")
        
    with engine.connect() as conn:
        tipi_mappings = conn.execute(text("SELECT * FROM tipi_manutenzione ORDER BY nome")).mappings().all()
        tipi = [dict(t) for t in tipi_mappings]
        
    return templates.TemplateResponse(r, "admin_automezzi_tipi_manutenzione.html", {
        "request": r,
        "cfg": CFG,
        "user": user,
        "tipi": tipi
    })

@router.post("/admin/automezzi/tipi-manutenzione/aggiungi")
def add_tipo_manutenzione(
    r: Request,
    nome: str = Form(...),
    categoria: str = Form(...),
    scadenza_anni: int = Form(None),
    scadenza_mesi: int = Form(None),
    scadenza_km: int = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO tipi_manutenzione (nome, categoria, scadenza_anni, scadenza_mesi, scadenza_km)
            VALUES (:nome, :categoria, :scadenza_anni, :scadenza_mesi, :scadenza_km)
        """), {
            "nome": nome.strip(),
            "categoria": categoria,
            "scadenza_anni": scadenza_anni if scadenza_anni else None,
            "scadenza_mesi": scadenza_mesi if scadenza_mesi else None,
            "scadenza_km": scadenza_km if scadenza_km else None
        })
    return RedirectResponse(url="/admin/automezzi/tipi-manutenzione", status_code=303)

@router.post("/admin/automezzi/tipi-manutenzione/modifica/{id}")
def edit_tipo_manutenzione(
    id: int,
    r: Request,
    nome: str = Form(...),
    categoria: str = Form(...),
    scadenza_anni: int = Form(None),
    scadenza_mesi: int = Form(None),
    scadenza_km: int = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE tipi_manutenzione SET
                nome = :nome,
                categoria = :categoria,
                scadenza_anni = :scadenza_anni,
                scadenza_mesi = :scadenza_mesi,
                scadenza_km = :scadenza_km
            WHERE tipo_manutenzione_id = :id
        """), {
            "id": id,
            "nome": nome.strip(),
            "categoria": categoria,
            "scadenza_anni": scadenza_anni if scadenza_anni else None,
            "scadenza_mesi": scadenza_mesi if scadenza_mesi else None,
            "scadenza_km": scadenza_km if scadenza_km else None
        })
    return RedirectResponse(url="/admin/automezzi/tipi-manutenzione", status_code=303)

@router.post("/admin/automezzi/tipi-manutenzione/elimina/{id}")
def delete_tipo_manutenzione(id: int, r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM automezzi_tipi_manutenzione WHERE tipo_manutenzione_id = :id"), {"id": id})
        conn.execute(text("DELETE FROM tipi_manutenzione WHERE tipo_manutenzione_id = :id"), {"id": id})
    return RedirectResponse(url="/admin/automezzi/tipi-manutenzione", status_code=303)


# --------------------------------------------------------------------------
# RIFORNIMENTI CARBURANTE
# --------------------------------------------------------------------------

@router.get("/admin/automezzi/rifornimenti", response_class=HTMLResponse)
def list_rifornimenti(
    r: Request,
    page: typing.Any = Query(1),
    per_page: typing.Any = Query(50),
    q: str = Query(None),
    targa: str = Query(None),
    prodotto: str = Query(None),
    pan_carta: str = Query(None),
    citta: str = Query(None),
    tipo_servizio: str = Query(None),
    data_dal: str = Query(None),
    data_al: str = Query(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    # Convert and sanitize pagination parameters safely
    try:
        p_val = int(getattr(page, 'default', page))
    except (ValueError, TypeError):
        p_val = 1
    page = max(1, p_val)

    try:
        pp_val = int(getattr(per_page, 'default', per_page))
    except (ValueError, TypeError):
        pp_val = 50
    per_page = max(1, pp_val)

    with engine.connect() as conn:
        user_reparto_id = None
        if user.get("ruolo") == "fleet_manager":
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()

        where_clauses = ["1=1"]
        params = {}

        # Sanitize query parameters
        q_str = str(q).strip() if q and isinstance(q, str) and str(q).strip() else None
        targa_str = str(targa).strip().upper() if targa and isinstance(targa, str) and str(targa).strip() else None
        prodotto_str = str(prodotto).strip() if prodotto and isinstance(prodotto, str) and str(prodotto).strip() else None
        pan_carta_str = str(pan_carta).strip() if pan_carta and isinstance(pan_carta, str) and str(pan_carta).strip() else None
        citta_str = str(citta).strip() if citta and isinstance(citta, str) and str(citta).strip() else None
        tipo_servizio_str = str(tipo_servizio).strip() if tipo_servizio and isinstance(tipo_servizio, str) and str(tipo_servizio).strip() else None
        data_dal_str = str(data_dal).strip() if data_dal and isinstance(data_dal, str) and str(data_dal).strip() else None
        data_al_str = str(data_al).strip() if data_al and isinstance(data_al, str) and str(data_al).strip() else None

        if user.get("ruolo") == "fleet_manager":
            if user_reparto_id is not None:
                where_clauses.append("UPPER(TRIM(r.targa)) IN (SELECT UPPER(TRIM(targa)) FROM automezzi WHERE reparto_assegnato_id = :rep_id)")
                params["rep_id"] = user_reparto_id
            else:
                where_clauses.append("1=0")

        if q_str:
            where_clauses.append("(LOWER(r.targa) LIKE LOWER(:q) OR LOWER(r.prodotto) LIKE LOWER(:q) OR LOWER(r.cod_impianto) LIKE LOWER(:q) OR LOWER(r.citta) LIKE LOWER(:q) OR LOWER(r.pan_carta) LIKE LOWER(:q) OR LOWER(r.tipo_servizio) LIKE LOWER(:q))")
            params["q"] = f"%{q_str}%"
        if targa_str:
            where_clauses.append("r.targa = :targa")
            params["targa"] = targa_str
        if prodotto_str:
            where_clauses.append("r.prodotto = :prodotto")
            params["prodotto"] = prodotto_str
        if pan_carta_str:
            where_clauses.append("r.pan_carta = :pan_carta")
            params["pan_carta"] = pan_carta_str
        if citta_str:
            where_clauses.append("r.citta = :citta")
            params["citta"] = citta_str
        if tipo_servizio_str:
            where_clauses.append("r.tipo_servizio = :tipo_servizio")
            params["tipo_servizio"] = tipo_servizio_str
        if data_dal_str:
            where_clauses.append("r.data >= :data_dal")
            params["data_dal"] = data_dal_str
        if data_al_str:
            where_clauses.append("r.data <= :data_al")
            params["data_al"] = data_al_str

        where_sql = " AND ".join(where_clauses)
        
        all_rifornimenti_raw = conn.execute(text(f"""
            SELECT r.*
            FROM rifornimenti r
            WHERE {where_sql}
            ORDER BY 
                CASE 
                    WHEN r.data LIKE '__/__/____' THEN SUBSTR(r.data,7,4)||'-'||SUBSTR(r.data,4,2)||'-'||SUBSTR(r.data,1,2)
                    WHEN r.data LIKE '__-__-____' THEN SUBSTR(r.data,7,4)||'-'||SUBSTR(r.data,4,2)||'-'||SUBSTR(r.data,1,2)
                    ELSE r.data 
                END DESC,
                CASE 
                    WHEN LENGTH(COALESCE(r.ora, '')) = 7 THEN '0' || r.ora 
                    WHEN LENGTH(COALESCE(r.ora, '')) = 4 THEN '0' || r.ora 
                    ELSE COALESCE(r.ora, '') 
                END DESC,
                r.rifornimento_id DESC
        """), params).mappings().all()

        def get_sort_key(row):
            d = str(row.get("data") or "").strip()
            if len(d) == 10 and d[2] in ('/', '-') and d[5] in ('/', '-'):
                d = f"{d[6:10]}-{d[3:5]}-{d[0:2]}"
            o = str(row.get("ora") or "").strip()
            if len(o) == 7:
                o = "0" + o
            elif len(o) == 4:
                o = "0" + o
            r_id = int(row.get("rifornimento_id") or 0)
            return (d, o, r_id)

        all_rifornimenti = sorted(all_rifornimenti_raw, key=get_sort_key, reverse=True)

        totale_operazioni = len(all_rifornimenti)
        totale_volume = sum(row["volume"] or 0 for row in all_rifornimenti)
        totale_spesa = sum(row["imp_scontato"] or row["imp_intero"] or 0 for row in all_rifornimenti)
        veicoli_unici = len(set(row["targa"] for row in all_rifornimenti if row["targa"]))

        # Volume & Spesa breakdown per fuel product type
        riepilogo_per_prodotto = {}
        volume_per_prodotto = {}
        for row in all_rifornimenti:
            prod_key = (row["prodotto"] or "Non specificato").strip()
            vol_val = float(row["volume"] or 0)
            spesa_val = float(row["imp_scontato"] or row["imp_intero"] or 0)

            if prod_key not in riepilogo_per_prodotto:
                riepilogo_per_prodotto[prod_key] = {"volume": 0.0, "spesa": 0.0}
            riepilogo_per_prodotto[prod_key]["volume"] += vol_val
            riepilogo_per_prodotto[prod_key]["spesa"] += spesa_val
            volume_per_prodotto[prod_key] = volume_per_prodotto.get(prod_key, 0.0) + vol_val

        riepilogo_per_prodotto = {
            k: {"volume": round(v["volume"], 2), "spesa": round(v["spesa"], 2)}
            for k, v in sorted(riepilogo_per_prodotto.items(), key=lambda x: x[1]["volume"], reverse=True)
        }
        volume_per_prodotto = {k: round(v, 2) for k, v in sorted(volume_per_prodotto.items(), key=lambda x: x[1], reverse=True)}

        if user.get("ruolo") == "fleet_manager":
            if user_reparto_id is not None:
                rif_rep_and = "AND UPPER(TRIM(targa)) IN (SELECT UPPER(TRIM(targa)) FROM automezzi WHERE reparto_assegnato_id = :rep_id)"
                auto_rep_where = "WHERE reparto_assegnato_id = :rep_id"
                opt_params = {"rep_id": user_reparto_id}
            else:
                rif_rep_and = "AND 1=0"
                auto_rep_where = "WHERE 1=0"
                opt_params = {}
        else:
            rif_rep_and = ""
            auto_rep_where = ""
            opt_params = {}

        opt_targhe = [row[0] for row in conn.execute(text(f"SELECT DISTINCT targa FROM rifornimenti WHERE targa IS NOT NULL AND targa != '' {rif_rep_and} ORDER BY targa"), opt_params).all()]
        opt_prodotti = [row[0] for row in conn.execute(text(f"SELECT DISTINCT prodotto FROM rifornimenti WHERE prodotto IS NOT NULL AND prodotto != '' {rif_rep_and} ORDER BY prodotto"), opt_params).all()]
        opt_carte = [row[0] for row in conn.execute(text(f"SELECT DISTINCT pan_carta FROM rifornimenti WHERE pan_carta IS NOT NULL AND pan_carta != '' {rif_rep_and} ORDER BY pan_carta"), opt_params).all()]
        opt_citta = [row[0] for row in conn.execute(text(f"SELECT DISTINCT citta FROM rifornimenti WHERE citta IS NOT NULL AND citta != '' {rif_rep_and} ORDER BY citta"), opt_params).all()]
        opt_servizi = [row[0] for row in conn.execute(text(f"SELECT DISTINCT tipo_servizio FROM rifornimenti WHERE tipo_servizio IS NOT NULL AND tipo_servizio != '' {rif_rep_and} ORDER BY tipo_servizio"), opt_params).all()]
        automezzi_list = conn.execute(text(f"SELECT automezzo_id, targa, modello FROM automezzi {auto_rep_where} ORDER BY targa"), opt_params).mappings().all()

    # Pagination calculation
    from urllib.parse import urlencode

    total_items = len(all_rifornimenti)
    total_pages = max(1, math.ceil(total_items / per_page))
    if page > total_pages:
        page = total_pages
    offset = (page - 1) * per_page
    rifornimenti_page = all_rifornimenti[offset : offset + per_page]

    start_p = max(1, page - 3)
    end_p = min(total_pages, start_p + 6)
    if end_p - start_p < 6:
        start_p = max(1, end_p - 6)
    page_numbers = list(range(start_p, end_p + 1))

    def make_url(p_num, size=per_page):
        p_num = max(1, min(p_num, total_pages))
        params_dict = {"page": p_num, "per_page": size}
        if q_str: params_dict["q"] = q_str
        if targa_str: params_dict["targa"] = targa_str
        if prodotto_str: params_dict["prodotto"] = prodotto_str
        if pan_carta_str: params_dict["pan_carta"] = pan_carta_str
        if citta_str: params_dict["citta"] = citta_str
        if tipo_servizio_str: params_dict["tipo_servizio"] = tipo_servizio_str
        if data_dal_str: params_dict["data_dal"] = data_dal_str
        if data_al_str: params_dict["data_al"] = data_al_str
        return f"/admin/automezzi/rifornimenti?{urlencode(params_dict)}"

    pagination = {
        "page": page,
        "per_page": per_page,
        "total_items": total_items,
        "total_pages": total_pages,
        "has_prev": page > 1,
        "has_next": page < total_pages,
        "prev_page": page - 1,
        "next_page": page + 1,
        "first_url": make_url(1),
        "prev_url": make_url(page - 1),
        "next_url": make_url(page + 1),
        "last_url": make_url(total_pages),
        "pages": [{"num": p, "url": make_url(p), "is_active": p == page} for p in page_numbers],
        "per_page_options": [{"count": n, "url": make_url(1, n), "is_selected": n == per_page} for n in (25, 50, 100, 200)],
        "page_start": offset + 1 if total_items > 0 else 0,
        "page_end": min(offset + per_page, total_items)
    }

    import_result = r.session.pop("import_rifornimenti_result", None)

    return templates.TemplateResponse(r, "admin_automezzi_rifornimenti.html", {
        "request": r,
        "cfg": CFG,
        "user": user,
        "rifornimenti": rifornimenti_page,
        "totale_operazioni": totale_operazioni,
        "totale_volume": round(totale_volume, 2),
        "totale_spesa": round(totale_spesa, 2),
        "veicoli_unici": veicoli_unici,
        "volume_per_prodotto": volume_per_prodotto,
        "riepilogo_per_prodotto": riepilogo_per_prodotto,
        "opt_targhe": opt_targhe,
        "opt_prodotti": opt_prodotti,
        "opt_carte": opt_carte,
        "opt_citta": opt_citta,
        "opt_servizi": opt_servizi,
        "automezzi_list": automezzi_list,
        "import_result": import_result,
        "pagination": pagination,
        "filters": {
            "q": q or "",
            "targa": targa or "",
            "prodotto": prodotto or "",
            "pan_carta": pan_carta or "",
            "citta": citta or "",
            "tipo_servizio": tipo_servizio or "",
            "data_dal": data_dal or "",
            "data_al": data_al or ""
        }
    })


@router.get("/admin/automezzi/rifornimenti/esporta/csv")
def export_rifornimenti_csv(
    r: Request,
    q: str = Query(None),
    targa: str = Query(None),
    prodotto: str = Query(None),
    pan_carta: str = Query(None),
    citta: str = Query(None),
    tipo_servizio: str = Query(None),
    data_dal: str = Query(None),
    data_al: str = Query(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)
        
    with engine.connect() as conn:
        user_reparto_id = None
        if user.get("ruolo") == "fleet_manager":
            user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()

        where_clauses = ["1=1"]
        params = {}

        if user.get("ruolo") == "fleet_manager":
            if user_reparto_id is not None:
                where_clauses.append("UPPER(TRIM(r.targa)) IN (SELECT UPPER(TRIM(targa)) FROM automezzi WHERE reparto_assegnato_id = :rep_id)")
                params["rep_id"] = user_reparto_id
            else:
                where_clauses.append("1=0")

        if q:
            where_clauses.append("(LOWER(r.targa) LIKE LOWER(:q) OR LOWER(r.prodotto) LIKE LOWER(:q) OR LOWER(r.cod_impianto) LIKE LOWER(:q) OR LOWER(r.citta) LIKE LOWER(:q) OR LOWER(r.pan_carta) LIKE LOWER(:q) OR LOWER(r.tipo_servizio) LIKE LOWER(:q))")
            params["q"] = f"%{q.strip()}%"
        if targa:
            where_clauses.append("r.targa = :targa")
            params["targa"] = targa.strip().upper()
        if prodotto:
            where_clauses.append("r.prodotto = :prodotto")
            params["prodotto"] = prodotto
        if pan_carta:
            where_clauses.append("r.pan_carta = :pan_carta")
            params["pan_carta"] = pan_carta
        if citta:
            where_clauses.append("r.citta = :citta")
            params["citta"] = citta
        if tipo_servizio:
            where_clauses.append("r.tipo_servizio = :tipo_servizio")
            params["tipo_servizio"] = tipo_servizio.strip()
        if data_dal:
            where_clauses.append("r.data >= :data_dal")
            params["data_dal"] = data_dal
        if data_al:
            where_clauses.append("r.data <= :data_al")
            params["data_al"] = data_al

        where_sql = " AND ".join(where_clauses)
        
        rows = conn.execute(text(f"""
            SELECT r.rifornimento_id, r.pan_carta, r.data, r.ora, r.prodotto, r.targa, r.km,
                   r.cod_terminale, r.cod_impianto, r.indirizzo, r.citta, r.imp_intero,
                   r.imp_intero_no_iva, r.volume, r.prezzo_eur_l, r.sconto_eur_l,
                   r.prezzo_scontato, r.imp_scontato, r.iva, r.imp_scontato_no_iva, r.tipo_servizio
            FROM rifornimenti r
            WHERE {where_sql}
            ORDER BY 
                CASE 
                    WHEN r.data LIKE '__/__/____' THEN SUBSTR(r.data,7,4)||'-'||SUBSTR(r.data,4,2)||'-'||SUBSTR(r.data,1,2)
                    WHEN r.data LIKE '__-__-____' THEN SUBSTR(r.data,7,4)||'-'||SUBSTR(r.data,4,2)||'-'||SUBSTR(r.data,1,2)
                    ELSE r.data 
                END DESC,
                CASE 
                    WHEN LENGTH(COALESCE(r.ora, '')) = 7 THEN '0' || r.ora 
                    WHEN LENGTH(COALESCE(r.ora, '')) = 4 THEN '0' || r.ora 
                    ELSE COALESCE(r.ora, '') 
                END DESC,
                r.rifornimento_id DESC
        """), params).all()

    output = io.StringIO()
    output.write('\ufeff')
    writer = csv.writer(output, delimiter=';')
    writer.writerow([
        "ID", "PAN_Carta", "Data", "Ora", "Prodotto", "Targa", "Km",
        "Cod_terminale", "Cod_impianto", "Indirizzo", "Citta", "Imp_intero",
        "Imp_intero_no_IVA", "Volume", "Prezzo_EUR_l", "Sconto_EUR_l",
        "Prezzo_Scontato", "Imp_Scontato", "IVA", "Imp_scontato_no_IVA", "Tipo_servizio"
    ])
    for row in rows:
        writer.writerow([val if val is not None else "" for val in row])

    today_str = datetime.date.today().strftime("%Y%m%d")
    filename = f"rifornimenti_{today_str}.csv"
    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@router.post("/admin/automezzi/rifornimenti/nuovo")
def add_rifornimento(
    r: Request,
    pan_carta: str = Form(None),
    data: str = Form(...),
    ora: str = Form(None),
    prodotto: str = Form(None),
    targa: str = Form(...),
    km: int = Form(0),
    cod_terminale: str = Form(None),
    cod_impianto: str = Form(None),
    indirizzo: str = Form(None),
    citta: str = Form(None),
    imp_intero: float = Form(0.0),
    imp_intero_no_iva: float = Form(0.0),
    volume: float = Form(0.0),
    prezzo_eur_l: float = Form(0.0),
    sconto_eur_l: float = Form(0.0),
    prezzo_scontato: float = Form(0.0),
    imp_scontato: float = Form(0.0),
    iva: float = Form(0.0),
    imp_scontato_no_iva: float = Form(0.0),
    tipo_servizio: str = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO rifornimenti (
                pan_carta, data, ora, prodotto, targa, km, cod_terminale, cod_impianto,
                indirizzo, citta, imp_intero, imp_intero_no_iva, volume, prezzo_eur_l,
                sconto_eur_l, prezzo_scontato, imp_scontato, iva, imp_scontato_no_iva, tipo_servizio
            ) VALUES (
                :pan_carta, :data, :ora, :prodotto, :targa, :km, :cod_terminale, :cod_impianto,
                :indirizzo, :citta, :imp_intero, :imp_intero_no_iva, :volume, :prezzo_eur_l,
                :sconto_eur_l, :prezzo_scontato, :imp_scontato, :iva, :imp_scontato_no_iva, :tipo_servizio
            )
        """), {
            "pan_carta": pan_carta.strip() if pan_carta else None,
            "data": data.strip(),
            "ora": ora.strip() if ora else None,
            "prodotto": prodotto.strip() if prodotto else None,
            "targa": targa.strip().upper(),
            "km": km,
            "cod_terminale": cod_terminale.strip() if cod_terminale else None,
            "cod_impianto": cod_impianto.strip() if cod_impianto else None,
            "indirizzo": indirizzo.strip() if indirizzo else None,
            "citta": citta.strip() if citta else None,
            "imp_intero": imp_intero,
            "imp_intero_no_iva": imp_intero_no_iva,
            "volume": volume,
            "prezzo_eur_l": prezzo_eur_l,
            "sconto_eur_l": sconto_eur_l,
            "prezzo_scontato": prezzo_scontato if prezzo_scontato else (imp_scontato / volume if volume > 0 else 0.0),
            "imp_scontato": imp_scontato,
            "iva": iva,
            "imp_scontato_no_iva": imp_scontato_no_iva,
            "tipo_servizio": tipo_servizio.strip() if tipo_servizio else None
        })

    return RedirectResponse(url="/admin/automezzi/rifornimenti", status_code=303)


@router.post("/admin/automezzi/rifornimenti/modifica/{id}")
def edit_rifornimento(
    id: int,
    r: Request,
    pan_carta: typing.Any = Form(None),
    data: typing.Any = Form(...),
    ora: typing.Any = Form(None),
    prodotto: typing.Any = Form(None),
    targa: typing.Any = Form(...),
    km: typing.Any = Form(0),
    cod_terminale: typing.Any = Form(None),
    cod_impianto: typing.Any = Form(None),
    indirizzo: typing.Any = Form(None),
    citta: typing.Any = Form(None),
    imp_intero: typing.Any = Form(0.0),
    imp_intero_no_iva: typing.Any = Form(0.0),
    volume: typing.Any = Form(0.0),
    prezzo_eur_l: typing.Any = Form(0.0),
    sconto_eur_l: typing.Any = Form(0.0),
    prezzo_scontato: typing.Any = Form(0.0),
    imp_scontato: typing.Any = Form(0.0),
    iva: typing.Any = Form(0.0),
    imp_scontato_no_iva: typing.Any = Form(0.0),
    tipo_servizio: typing.Any = Form(None)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    def _to_float(v):
        try:
            return float(getattr(v, 'default', v) or 0.0)
        except Exception:
            return 0.0

    def _to_int(v):
        try:
            return int(getattr(v, 'default', v) or 0)
        except Exception:
            return 0

    def _to_str(v):
        val = str(getattr(v, 'default', v) or '').strip()
        return val if val else None

    v_volume = _to_float(volume)
    v_imp_scontato = _to_float(imp_scontato)
    v_prezzo_scontato = _to_float(prezzo_scontato)
    calc_prezzo = v_prezzo_scontato if v_prezzo_scontato > 0 else (v_imp_scontato / v_volume if v_volume > 0 else 0.0)

    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE rifornimenti SET
                pan_carta = :pan_carta,
                data = :data,
                ora = :ora,
                prodotto = :prodotto,
                targa = :targa,
                km = :km,
                cod_terminale = :cod_terminale,
                cod_impianto = :cod_impianto,
                indirizzo = :indirizzo,
                citta = :citta,
                imp_intero = :imp_intero,
                imp_intero_no_iva = :imp_intero_no_iva,
                volume = :volume,
                prezzo_eur_l = :prezzo_eur_l,
                sconto_eur_l = :sconto_eur_l,
                prezzo_scontato = :prezzo_scontato,
                imp_scontato = :imp_scontato,
                iva = :iva,
                imp_scontato_no_iva = :imp_scontato_no_iva,
                tipo_servizio = :tipo_servizio
            WHERE rifornimento_id = :id
        """), {
            "id": id,
            "pan_carta": _to_str(pan_carta),
            "data": _to_str(data) or "",
            "ora": _to_str(ora),
            "prodotto": _to_str(prodotto),
            "targa": (_to_str(targa) or "").upper(),
            "km": _to_int(km),
            "cod_terminale": _to_str(cod_terminale),
            "cod_impianto": _to_str(cod_impianto),
            "indirizzo": _to_str(indirizzo),
            "citta": _to_str(citta),
            "imp_intero": _to_float(imp_intero),
            "imp_intero_no_iva": _to_float(imp_intero_no_iva),
            "volume": v_volume,
            "prezzo_eur_l": _to_float(prezzo_eur_l),
            "sconto_eur_l": _to_float(sconto_eur_l),
            "prezzo_scontato": calc_prezzo,
            "imp_scontato": v_imp_scontato,
            "iva": _to_float(iva),
            "imp_scontato_no_iva": _to_float(imp_scontato_no_iva),
            "tipo_servizio": _to_str(tipo_servizio)
        })

    return RedirectResponse(url="/admin/automezzi/rifornimenti?msg=updated", status_code=303)


@router.post("/admin/automezzi/rifornimenti/elimina/{id}")
def delete_rifornimento(id: int, r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM rifornimenti WHERE rifornimento_id = :id"), {"id": id})

    return RedirectResponse(url="/admin/automezzi/rifornimenti?msg=deleted", status_code=303)


@router.post("/admin/automezzi/rifornimenti/importa")
def import_rifornimenti(
    r: Request,
    file: UploadFile = File(...),
    aggiorna_km_auto: bool = Form(False)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    content = file.file.read()
    text_content = content.decode("utf-8-sig", errors="ignore")
    delimiter = ";" if ";" in text_content else ","

    reader = csv.DictReader(io.StringIO(text_content), delimiter=delimiter)

    # Specific Supplier & Custom Mapping requested by user
    HEADER_MAP = {
        "pan carta": "pan_carta",
        "pan_carta": "pan_carta",
        "pan": "pan_carta",
        
        "data": "data",
        "ora": "ora",
        
        "prod.": "prodotto",
        "prod": "prodotto",
        "prodotto": "prodotto",
        
        "targa": "targa",
        "targa veicolo": "targa",
        "km": "km",
        
        "cod. term.": "cod_terminale",
        "cod. term": "cod_terminale",
        "cod_terminale": "cod_terminale",
        "terminale": "cod_terminale",
        
        "impianto": "cod_impianto",
        "cod_impianto": "cod_impianto",
        "indirizzo": "indirizzo",
        
        "città": "citta",
        "citta": "citta",
        
        "imp. intero": "imp_intero",
        "imp_intero": "imp_intero",
        
        "imp. intero no iva": "imp_intero_no_iva",
        "imp_intero_no_iva": "imp_intero_no_iva",
        
        "volume": "volume",
        "litri": "volume",
        
        "prezzo eur/l": "prezzo_eur_l",
        "prezzo_eur_l": "prezzo_eur_l",
        
        "sconto eur/l": "sconto_eur_l",
        "sconto_eur_l": "sconto_eur_l",
        
        "prezzo scontato": "prezzo_scontato",
        "prezzo_scontato": "prezzo_scontato",
        
        "imp. scontato": "imp_scontato",
        "imp_scontato": "imp_scontato",
        
        "iva": "iva",
        
        "imp. scontato no iva": "imp_scontato_no_iva",
        "imp_scontato_no_iva": "imp_scontato_no_iva",
        
        "tipo servizio": "tipo_servizio",
        "tipo_servizio": "tipo_servizio"
    }

    def parse_date(d_val):
        if not d_val:
            return None
        s = str(d_val).strip()
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%y", "%Y/%m/%d"):
            try:
                return datetime.datetime.strptime(s, fmt).strftime("%Y-%m-%d")
            except ValueError:
                pass
        return s

    def parse_float(val):
        if val is None or str(val).strip() == "":
            return 0.0
        s = str(val).strip().replace("€", "").replace(" ", "")
        if "," in s:
            s = s.replace(".", "").replace(",", ".")
        try:
            return float(s)
        except (ValueError, TypeError):
            return 0.0

    def parse_int(val):
        if val is None or str(val).strip() == "":
            return 0
        s = str(val).strip().replace(".", "").replace(",", "").replace(" ", "")
        try:
            return int(float(s))
        except (ValueError, TypeError):
            return 0

    imported_count = 0
    discarded_list = []
    seen_in_file = set()
    km_updated_vehicles = set()
    uid = user.get("id")

    rifornimenti_to_insert = []
    registro_km_to_insert = []
    vehicles_to_update = {}  # aid -> new_km

    with engine.begin() as conn:
        # Pre-fetch existing refuelings for fast in-memory duplicate check
        db_rifornimenti_set = set()
        for row in conn.execute(text("SELECT targa, data, COALESCE(ora, ''), COALESCE(volume, 0), COALESCE(imp_scontato, imp_intero, 0), COALESCE(km, 0) FROM rifornimenti")).all():
            db_rifornimenti_set.add(_rifornimento_dedup_key(row[0], row[1], row[2], row[3], row[4], row[5]))

        # Pre-fetch vehicles map
        automezzi_map = {}
        for row in conn.execute(text("SELECT automezzo_id, targa, km_attuali FROM automezzi")).mappings().all():
            t_norm = row["targa"].upper().replace(" ", "").replace("-", "") if row["targa"] else ""
            automezzi_map[t_norm] = {"automezzo_id": row["automezzo_id"], "km_attuali": row["km_attuali"] or 0}

        # Pre-fetch max registered dates
        max_km_dates = {}
        for row in conn.execute(text("SELECT automezzo_id, MAX(data_registrazione) as max_d FROM registro_km_automezzi GROUP BY automezzo_id")).mappings().all():
            max_km_dates[row["automezzo_id"]] = row["max_d"]

        # Pre-fetch registered km entries (date normalizzate ISO YYYY-MM-DD per confronto affidabile)
        km_reg_set = set()
        for row in conn.execute(text("SELECT automezzo_id, data_registrazione, km FROM registro_km_automezzi")).all():
            d_norm_obj = _parse_km_date(row[1])
            d_norm_str = d_norm_obj.isoformat() if d_norm_obj else str(row[1] or "").strip()
            km_reg_set.add((row[0], d_norm_str, int(row[2] or 0)))

        excluded_cards = _get_excluded_fuel_cards(conn)

        for line_idx, row in enumerate(reader, start=2):
            mapped_data = {}
            for col_name, col_val in row.items():
                if not col_name:
                    continue
                norm_key = col_name.strip().lower()
                if norm_key in HEADER_MAP:
                    mapped_field = HEADER_MAP[norm_key]
                    mapped_data[mapped_field] = col_val.strip() if col_val else None

            targa_raw = mapped_data.get("targa")
            targa = targa_raw.upper().replace(" ", "").replace("-", "") if targa_raw else ""
            
            raw_data = mapped_data.get("data")
            parsed_data = parse_date(raw_data)
            ora_val = mapped_data.get("ora")
            if ora_val:
                ora_val = ora_val.strip()

            row_km = parse_int(mapped_data.get("km"))

            # Regola speciale: se KM == 1, significa che il rifornimento è stato fatto con la scheda carburante di un'altra auto.
            # Il rifornimento deve essere comunque caricato a sistema, ma con targa vuota ("").
            is_km_1 = (row_km == 1)
            targa_effettiva = "" if is_km_1 else targa

            if not is_km_1 and not targa:
                discarded_list.append({
                    "linea": line_idx,
                    "targa": "-",
                    "data": raw_data or "-",
                    "motivo": "Campo 'Targa' mancante o vuoto"
                })
                continue

            if not parsed_data:
                discarded_list.append({
                    "linea": line_idx,
                    "targa": targa or "-",
                    "data": raw_data or "-",
                    "motivo": "Campo 'Data' mancante o formato non riconosciuto"
                })
                continue

            # Optional vehicle KM odometer update logic: registra tutte le rilevazioni valide (>= 10 km) nello storico
            # indipendentemente dall'ordine delle righe nel CSV o da date più recenti già presenti, e aggiorna km_attuali al massimo.
            # Salta le carte carburante marcate come escluse dalla registrazione KM.
            pan_norm = (mapped_data.get("pan_carta") or "").strip().upper()
            if aggiorna_km_auto and row_km >= 10 and targa and (not pan_norm or pan_norm not in excluded_cards):
                car = automezzi_map.get(targa)
                if car:
                    aid = car["automezzo_id"]
                    curr_km = vehicles_to_update.get(aid, car["km_attuali"])

                    if (aid, parsed_data, row_km) not in km_reg_set:
                        note_km = f"Importato da Rifornimento {mapped_data.get('prodotto') or 'Carburante'}" + (f" (Carta PAN: {mapped_data.get('pan_carta')})" if mapped_data.get("pan_carta") else "")
                        registro_km_to_insert.append({
                            "aid": aid,
                            "dreg": parsed_data,
                            "km": row_km,
                            "uid": uid,
                            "note": note_km
                        })
                        km_reg_set.add((aid, parsed_data, row_km))

                    if row_km > curr_km or curr_km == 0:
                        vehicles_to_update[aid] = row_km
                        automezzi_map[targa]["km_attuali"] = row_km
                        km_updated_vehicles.add(aid)

            # Duplicate Check logic (sia interno al CSV sia contro record già presenti nel DB)
            imp_ref = parse_float(mapped_data.get("imp_scontato")) or parse_float(mapped_data.get("imp_intero"))
            vol_ref = parse_float(mapped_data.get("volume"))
            db_key = _rifornimento_dedup_key(targa_effettiva, parsed_data, ora_val, vol_ref, imp_ref, row_km)
            if db_key in seen_in_file:
                discarded_list.append({
                    "linea": line_idx,
                    "targa": targa or "-",
                    "data": parsed_data or raw_data or "-",
                    "motivo": f"Record duplicato all'interno del file CSV (targa: {targa or '-'}, data: {parsed_data}, ora: {ora_val or '-'})"
                })
                continue
            if db_key in db_rifornimenti_set:
                discarded_list.append({
                    "linea": line_idx,
                    "targa": targa or "-",
                    "data": parsed_data or raw_data or "-",
                    "motivo": f"Rifornimento già presente nel database (targa: {targa or '-'}, data: {parsed_data}, ora: {ora_val or '-'})"
                })
                continue

            seen_in_file.add(db_key)
            db_rifornimenti_set.add(db_key)

            rifornimenti_to_insert.append({
                "pan_carta": mapped_data.get("pan_carta"),
                "data": parsed_data,
                "ora": ora_val,
                "prodotto": mapped_data.get("prodotto"),
                "targa": targa_effettiva,
                "km": row_km,
                "cod_terminale": mapped_data.get("cod_terminale"),
                "cod_impianto": mapped_data.get("cod_impianto"),
                "indirizzo": mapped_data.get("indirizzo"),
                "citta": mapped_data.get("citta"),
                "imp_intero": parse_float(mapped_data.get("imp_intero")),
                "imp_intero_no_iva": parse_float(mapped_data.get("imp_intero_no_iva")),
                "volume": parse_float(mapped_data.get("volume")),
                "prezzo_eur_l": parse_float(mapped_data.get("prezzo_eur_l")),
                "sconto_eur_l": parse_float(mapped_data.get("sconto_eur_l")),
                "prezzo_scontato": parse_float(mapped_data.get("prezzo_scontato")),
                "imp_scontato": parse_float(mapped_data.get("imp_scontato")),
                "iva": parse_float(mapped_data.get("iva")),
                "imp_scontato_no_iva": parse_float(mapped_data.get("imp_scontato_no_iva")),
                "tipo_servizio": mapped_data.get("tipo_servizio")
            })
            imported_count += 1

        # Bulk Database Writes
        if rifornimenti_to_insert:
            conn.execute(text("""
                INSERT INTO rifornimenti (
                    pan_carta, data, ora, prodotto, targa, km, cod_terminale, cod_impianto,
                    indirizzo, citta, imp_intero, imp_intero_no_iva, volume, prezzo_eur_l,
                    sconto_eur_l, prezzo_scontato, imp_scontato, iva, imp_scontato_no_iva, tipo_servizio
                ) VALUES (
                    :pan_carta, :data, :ora, :prodotto, :targa, :km, :cod_terminale, :cod_impianto,
                    :indirizzo, :citta, :imp_intero, :imp_intero_no_iva, :volume, :prezzo_eur_l,
                    :sconto_eur_l, :prezzo_scontato, :imp_scontato, :iva, :imp_scontato_no_iva, :tipo_servizio
                )
            """), rifornimenti_to_insert)

        if registro_km_to_insert:
            conn.execute(text("""
                INSERT INTO registro_km_automezzi (
                    automezzo_id, data_registrazione, km, sorgente, user_id, note
                ) VALUES (
                    :aid, :dreg, :km, 'Carta Carburante', :uid, :note
                )
            """), registro_km_to_insert)

        for aid, new_km in vehicles_to_update.items():
            conn.execute(text("""
                UPDATE automezzi SET km_attuali = :new_km WHERE automezzo_id = :aid
            """), {"new_km": new_km, "aid": aid})

    # Cap discarded list to top 25 items to prevent HTTP Set-Cookie header size exceeding browser limits (ERR_RESPONSE_HEADERS_TOO_BIG)
    r.session["import_rifornimenti_result"] = {
        "imported": imported_count,
        "km_updated_count": len(km_updated_vehicles),
        "discarded_count": len(discarded_list),
        "discarded": discarded_list[:25]
    }

    return RedirectResponse(url="/admin/automezzi/rifornimenti", status_code=303)


@router.post("/admin/automezzi/rifornimenti/importa-sogedi")
def import_rifornimenti_sogedi(
    r: Request,
    file: UploadFile = File(...),
    aggiorna_km_auto: bool = Form(False)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    content = file.file.read()
    text_content = content.decode("utf-8-sig", errors="ignore")
    delimiter = ";" if ";" in text_content else ","

    reader = csv.DictReader(io.StringIO(text_content), delimiter=delimiter)

    HEADER_MAP_SOGEDI = {
        "stazione": "stazione",
        "data": "data",
        "ora": "ora",
        "numero": "numero",
        "cliente_bus": "cliente_bus",
        "ragsoc": "ragsoc",
        "note": "targa",        # il campo note contiene la targa dell'automezzo
        "tipo_ragg": "tipo_ragg",
        "prodotti_bus": "prodotti_bus",
        "descr": "prodotto",    # il campo descr è il tipo di carburante
        "um": "um",
        "quantita": "volume",   # quantita -> volume
        "prezzo": "prezzo",     # prezzo
        "importo": "importo",   # importo
        "pagamento": "pagamento",
        "km": "km"              # km
    }

    def parse_date(d_val):
        if not d_val:
            return None
        s = str(d_val).strip()
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%y", "%Y/%m/%d"):
            try:
                return datetime.datetime.strptime(s, fmt).strftime("%Y-%m-%d")
            except ValueError:
                pass
        return s

    def parse_float(val):
        if val is None or str(val).strip() == "":
            return 0.0
        s = str(val).strip().replace("€", "").replace(" ", "")
        if "," in s:
            s = s.replace(".", "").replace(",", ".")
        try:
            return float(s)
        except (ValueError, TypeError):
            return 0.0

    def parse_int(val):
        if val is None or str(val).strip() == "":
            return 0
        s = str(val).strip().replace(".", "").replace(",", "").replace(" ", "")
        try:
            return int(float(s))
        except (ValueError, TypeError):
            return 0

    imported_count = 0
    discarded_list = []
    seen_in_file = set()
    km_updated_vehicles = set()
    uid = user.get("id")

    rifornimenti_to_insert = []
    registro_km_to_insert = []
    vehicles_to_update = {}

    with engine.begin() as conn:
        db_rifornimenti_set = set()
        for row in conn.execute(text("SELECT targa, data, COALESCE(ora, ''), COALESCE(volume, 0), COALESCE(imp_scontato, imp_intero, 0), COALESCE(km, 0) FROM rifornimenti")).all():
            db_rifornimenti_set.add(_rifornimento_dedup_key(row[0], row[1], row[2], row[3], row[4], row[5]))

        automezzi_map = {}
        for row in conn.execute(text("SELECT automezzo_id, targa, km_attuali FROM automezzi")).mappings().all():
            t_norm = row["targa"].upper().replace(" ", "").replace("-", "") if row["targa"] else ""
            automezzi_map[t_norm] = {"automezzo_id": row["automezzo_id"], "km_attuali": row["km_attuali"] or 0}

        max_km_dates = {}
        for row in conn.execute(text("SELECT automezzo_id, MAX(data_registrazione) as max_d FROM registro_km_automezzi GROUP BY automezzo_id")).mappings().all():
            max_km_dates[row["automezzo_id"]] = row["max_d"]

        km_reg_set = set()
        for row in conn.execute(text("SELECT automezzo_id, data_registrazione, km FROM registro_km_automezzi")).all():
            d_norm_obj = _parse_km_date(row[1])
            d_norm_str = d_norm_obj.isoformat() if d_norm_obj else str(row[1] or "").strip()
            km_reg_set.add((row[0], d_norm_str, int(row[2] or 0)))

        excluded_cards = _get_excluded_fuel_cards(conn)

        for line_idx, row in enumerate(reader, start=2):
            mapped_data = {}
            for col_name, col_val in row.items():
                if not col_name:
                    continue
                norm_key = col_name.strip().lower().replace(" ", "_")
                if norm_key in HEADER_MAP_SOGEDI:
                    mapped_field = HEADER_MAP_SOGEDI[norm_key]
                    mapped_data[mapped_field] = col_val.strip() if col_val else None

            # Targa is in NOTE field
            targa_raw = mapped_data.get("targa")
            targa = targa_raw.upper().replace(" ", "").replace("-", "") if targa_raw else ""

            raw_data = mapped_data.get("data")
            parsed_data = parse_date(raw_data)
            ora_val = mapped_data.get("ora")
            if ora_val:
                ora_val = ora_val.strip()

            row_km = parse_int(mapped_data.get("km"))
            vol_val = parse_float(mapped_data.get("volume"))
            prezzo_val = parse_float(mapped_data.get("prezzo"))
            importo_val = parse_float(mapped_data.get("importo"))
            prodotto_val = mapped_data.get("prodotto") or "Carburante"
            stazione_val = mapped_data.get("stazione") or ""

            # KM = 1 rule
            is_km_1 = (row_km == 1)
            targa_effettiva = "" if is_km_1 else targa

            if not is_km_1 and not targa:
                discarded_list.append({
                    "linea": line_idx,
                    "targa": "-",
                    "data": raw_data or "-",
                    "motivo": "Campo 'NOTE' (Targa) mancante o vuoto"
                })
                continue

            if not parsed_data:
                discarded_list.append({
                    "linea": line_idx,
                    "targa": targa or "-",
                    "data": raw_data or "-",
                    "motivo": "Campo 'DATA' mancante o formato non riconosciuto"
                })
                continue

            # Optional vehicle KM odometer update: registra tutte le rilevazioni valide (>= 10 km) nello storico
            # indipendentemente dall'ordine delle righe nel CSV o da date più recenti già presenti, e aggiorna km_attuali al massimo.
            # Salta le carte carburante marcate come escluse dalla registrazione KM.
            pan_sogedi = (mapped_data.get("pan_carta") or "").strip()
            pan_sogedi_norm = pan_sogedi.upper()
            if aggiorna_km_auto and row_km >= 10 and targa and (not pan_sogedi_norm or pan_sogedi_norm not in excluded_cards):
                car = automezzi_map.get(targa)
                if car:
                    aid = car["automezzo_id"]
                    curr_km = vehicles_to_update.get(aid, car["km_attuali"])

                    if (aid, parsed_data, row_km) not in km_reg_set:
                        note_km = f"Importato da Rifornimento Sogedi ({prodotto_val})" + (f" (Carta PAN: {pan_sogedi})" if pan_sogedi else "")
                        registro_km_to_insert.append({
                            "aid": aid,
                            "dreg": parsed_data,
                            "km": row_km,
                            "uid": uid,
                            "note": note_km
                        })
                        km_reg_set.add((aid, parsed_data, row_km))

                    if row_km > curr_km or curr_km == 0:
                        vehicles_to_update[aid] = row_km
                        automezzi_map[targa]["km_attuali"] = row_km
                        km_updated_vehicles.add(aid)

            # Duplicate Check logic (sia interno al CSV sia contro record già presenti nel DB)
            db_key = _rifornimento_dedup_key(targa_effettiva, parsed_data, ora_val, vol_val, importo_val, row_km)
            if db_key in seen_in_file:
                discarded_list.append({
                    "linea": line_idx,
                    "targa": targa or "-",
                    "data": parsed_data or raw_data or "-",
                    "motivo": f"Record duplicato all'interno del file CSV Sogedi (targa: {targa or '-'}, data: {parsed_data}, ora: {ora_val or '-'})"
                })
                continue
            if db_key in db_rifornimenti_set:
                discarded_list.append({
                    "linea": line_idx,
                    "targa": targa or "-",
                    "data": parsed_data or raw_data or "-",
                    "motivo": f"Rifornimento Sogedi già presente nel database (targa: {targa or '-'}, data: {parsed_data}, ora: {ora_val or '-'})"
                })
                continue

            seen_in_file.add(db_key)
            db_rifornimenti_set.add(db_key)

            imp_no_iva = round(importo_val / 1.22, 2) if importo_val else 0.0
            iva_val = round(importo_val - imp_no_iva, 2) if importo_val else 0.0

            rifornimenti_to_insert.append({
                "pan_carta": None,
                "data": parsed_data,
                "ora": ora_val,
                "prodotto": prodotto_val,
                "targa": targa_effettiva,
                "km": row_km,
                "cod_terminale": None,
                "cod_impianto": None,
                "indirizzo": stazione_val,
                "citta": stazione_val,
                "imp_intero": importo_val,
                "imp_intero_no_iva": imp_no_iva,
                "volume": vol_val,
                "prezzo_eur_l": prezzo_val,
                "sconto_eur_l": 0.0,
                "prezzo_scontato": prezzo_val if prezzo_val else (importo_val / vol_val if vol_val > 0 else 0.0),
                "imp_scontato": importo_val,
                "iva": iva_val,
                "imp_scontato_no_iva": imp_no_iva,
                "tipo_servizio": "Sogedi"
            })
            imported_count += 1

        # Bulk Database Writes
        if rifornimenti_to_insert:
            conn.execute(text("""
                INSERT INTO rifornimenti (
                    pan_carta, data, ora, prodotto, targa, km, cod_terminale, cod_impianto,
                    indirizzo, citta, imp_intero, imp_intero_no_iva, volume, prezzo_eur_l,
                    sconto_eur_l, prezzo_scontato, imp_scontato, iva, imp_scontato_no_iva, tipo_servizio
                ) VALUES (
                    :pan_carta, :data, :ora, :prodotto, :targa, :km, :cod_terminale, :cod_impianto,
                    :indirizzo, :citta, :imp_intero, :imp_intero_no_iva, :volume, :prezzo_eur_l,
                    :sconto_eur_l, :prezzo_scontato, :imp_scontato, :iva, :imp_scontato_no_iva, :tipo_servizio
                )
            """), rifornimenti_to_insert)

        if registro_km_to_insert:
            conn.execute(text("""
                INSERT INTO registro_km_automezzi (
                    automezzo_id, data_registrazione, km, sorgente, user_id, note
                ) VALUES (
                    :aid, :dreg, :km, 'Carta Carburante', :uid, :note
                )
            """), registro_km_to_insert)

        for aid, new_km in vehicles_to_update.items():
            conn.execute(text("""
                UPDATE automezzi SET km_attuali = :new_km WHERE automezzo_id = :aid
            """), {"new_km": new_km, "aid": aid})

    r.session["import_rifornimenti_result"] = {
        "imported": imported_count,
        "km_updated_count": len(km_updated_vehicles),
        "discarded_count": len(discarded_list),
        "discarded": discarded_list[:25]
    }

    return RedirectResponse(url="/admin/automezzi/rifornimenti", status_code=303)


@router.post("/admin/automezzi/rifornimenti/sincronizza-km")
def sync_km_from_all_rifornimenti(r: Request):
    """
    Sincronizza retroattivamente il Registro Storico KM (registro_km_automezzi) e
    automezzi.km_attuali a partire da tutti i rifornimenti già presenti in archivio
    con targa valida e km >= 10.
    """
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    role = user.get("ruolo")
    if role not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    uid = user.get("id")
    registro_km_to_insert = []
    vehicles_to_update = {}

    with engine.begin() as conn:
        rep_where = ""
        rep_params = {}
        if role == "fleet_manager":
            user_rep_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": uid}).scalar()
            if user_rep_id is not None:
                rep_where = "WHERE reparto_assegnato_id = :rep_id"
                rep_params["rep_id"] = user_rep_id
            else:
                rep_where = "WHERE 1=0"

        automezzi_map = {}
        for row in conn.execute(text(f"SELECT automezzo_id, targa, km_attuali FROM automezzi {rep_where}"), rep_params).mappings().all():
            t_norm = (row["targa"] or "").upper().replace(" ", "").replace("-", "")
            if t_norm:
                automezzi_map[t_norm] = {"automezzo_id": row["automezzo_id"], "km_attuali": int(row["km_attuali"] or 0)}

        km_reg_set = set()
        for row in conn.execute(text("SELECT automezzo_id, data_registrazione, km FROM registro_km_automezzi")).all():
            d_obj = _parse_km_date(row[1])
            d_str = d_obj.isoformat() if d_obj else str(row[1] or "").strip()
            km_reg_set.add((row[0], d_str, int(row[2] or 0)))

        excluded_cards = _get_excluded_fuel_cards(conn)

        rif_rows = conn.execute(text("""
            SELECT targa, data, km, prodotto, pan_carta, tipo_servizio
            FROM rifornimenti
            WHERE km >= 10 AND targa IS NOT NULL AND targa != ''
        """)).mappings().all()

        for rf in rif_rows:
            pan_norm = (rf["pan_carta"] or "").strip().upper()
            if pan_norm and pan_norm in excluded_cards:
                continue
            t_norm = (rf["targa"] or "").upper().replace(" ", "").replace("-", "")
            car = automezzi_map.get(t_norm)
            if not car:
                continue

            d_obj = _parse_km_date(rf["data"])
            if not d_obj:
                continue
            d_iso = d_obj.isoformat()
            try:
                r_km = int(rf["km"] or 0)
            except Exception:
                continue
            if r_km < 10:
                continue

            aid = car["automezzo_id"]
            if (aid, d_iso, r_km) not in km_reg_set:
                src_label = rf["tipo_servizio"] or rf["prodotto"] or "Carburante"
                note_km = f"Sincronizzato da Rifornimento ({src_label})" + (f" (Carta PAN: {rf['pan_carta']})" if rf["pan_carta"] else "")
                registro_km_to_insert.append({
                    "aid": aid,
                    "dreg": d_iso,
                    "km": r_km,
                    "uid": uid,
                    "note": note_km,
                })
                km_reg_set.add((aid, d_iso, r_km))

            curr_km = vehicles_to_update.get(aid, car["km_attuali"])
            if r_km > curr_km or curr_km == 0:
                vehicles_to_update[aid] = r_km
                car["km_attuali"] = r_km

        if registro_km_to_insert:
            conn.execute(text("""
                INSERT INTO registro_km_automezzi (
                    automezzo_id, data_registrazione, km, sorgente, user_id, note
                ) VALUES (
                    :aid, :dreg, :km, 'Carta Carburante', :uid, :note
                )
            """), registro_km_to_insert)

        for aid, new_km in vehicles_to_update.items():
            conn.execute(text("UPDATE automezzi SET km_attuali = :new_km WHERE automezzo_id = :aid"), {"new_km": new_km, "aid": aid})

    referer = r.headers.get("referer") or "/admin/automezzi/rifornimenti"
    base_url = referer.split("?")[0]
    if base_url.endswith("/admin/automezzi/analisi-km"):
        target = f"/admin/automezzi/analisi-km?sync_km_records={len(registro_km_to_insert)}&sync_km_vehicles={len(vehicles_to_update)}"
    else:
        target = f"/admin/automezzi/rifornimenti?sync_km_records={len(registro_km_to_insert)}&sync_km_vehicles={len(vehicles_to_update)}"
    return RedirectResponse(url=target, status_code=303)


def _rifornimento_dedup_key(targa, data_val, ora_val, volume_val, importo_val, km_val):
    t_norm = (str(targa or "").upper().replace(" ", "").replace("-", "")).strip()
    d_obj = _parse_km_date(data_val)
    d_norm = d_obj.isoformat() if d_obj else str(data_val or "").strip()
    o_norm = str(ora_val or "").strip()
    if len(o_norm) == 4 and o_norm[1] == ":":
        o_norm = "0" + o_norm
    elif len(o_norm) == 7 and o_norm[1] == ":":
        o_norm = "0" + o_norm
    if len(o_norm) >= 5:
        o_norm = o_norm[:5]
    try:
        v_norm = round(float(volume_val or 0.0), 2)
    except Exception:
        v_norm = 0.0
    try:
        i_norm = round(float(importo_val or 0.0), 2)
    except Exception:
        i_norm = 0.0
    try:
        k_norm = int(float(km_val or 0))
    except Exception:
        k_norm = 0
    return (t_norm, d_norm, o_norm, v_norm, i_norm, k_norm)


@router.post("/admin/automezzi/rifornimenti/pulisci-duplicati")
def pulisci_duplicati_rifornimenti(r: Request):
    """
    Individua e rimuove i rifornimenti duplicati/triplicati dalla tabella `rifornimenti`,
    mantenendo per ogni chiave logica (targa, data, ora, volume, importo, km)
    il record più vecchio (MIN rifornimento_id).
    """
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    role = user.get("ruolo")
    if role not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    removed_count = 0
    with engine.begin() as conn:
        where_sql = "1=1"
        params = {}
        if role == "fleet_manager":
            user_rep_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            if user_rep_id is not None:
                where_sql = "UPPER(TRIM(targa)) IN (SELECT UPPER(TRIM(targa)) FROM automezzi WHERE reparto_assegnato_id = :rep_id)"
                params["rep_id"] = user_rep_id
            else:
                where_sql = "1=0"

        rows = conn.execute(text(f"""
            SELECT rifornimento_id, targa, data, ora, volume, imp_scontato, imp_intero, km
            FROM rifornimenti
            WHERE {where_sql}
            ORDER BY rifornimento_id ASC
        """), params).mappings().all()

        seen_keys = set()
        ids_to_delete = []
        for row in rows:
            imp = row["imp_scontato"] if (row["imp_scontato"] is not None and float(row["imp_scontato"] or 0) != 0) else (row["imp_intero"] or 0)
            k = _rifornimento_dedup_key(row["targa"], row["data"], row["ora"], row["volume"], imp, row["km"])
            if k in seen_keys:
                ids_to_delete.append(row["rifornimento_id"])
            else:
                seen_keys.add(k)

        # Eliminazione in blocchi per sicurezza su grandi tabelle
        chunk_size = 200
        for i in range(0, len(ids_to_delete), chunk_size):
            chunk = ids_to_delete[i : i + chunk_size]
            placeholders = ", ".join(f":id_{j}" for j in range(len(chunk)))
            del_params = {f"id_{j}": val for j, val in enumerate(chunk)}
            conn.execute(text(f"DELETE FROM rifornimenti WHERE rifornimento_id IN ({placeholders})"), del_params)

        removed_count = len(ids_to_delete)

    return RedirectResponse(url=f"/admin/automezzi/rifornimenti?dedup_removed={removed_count}", status_code=303)


_CARTE_CARBURANTE_READY = False


def _ensure_carte_carburante_table(conn=None):
    global _CARTE_CARBURANTE_READY
    if _CARTE_CARBURANTE_READY:
        return
    ddl = text("""
        CREATE TABLE IF NOT EXISTS carte_carburante (
            pan_carta VARCHAR(191) PRIMARY KEY,
            escludi_km INTEGER DEFAULT 0,
            note TEXT,
            aggiornato_il TEXT,
            aggiornato_da INTEGER
        )
    """)
    if conn is not None:
        conn.execute(ddl)
    else:
        with engine.begin() as c:
            c.execute(ddl)
    _CARTE_CARBURANTE_READY = True


def _get_excluded_fuel_cards(conn) -> set:
    """Restituisce l'insieme (uppercase, trimmed) dei PAN carta esclusi dalla registrazione KM."""
    try:
        rows = conn.execute(text(
            "SELECT pan_carta FROM carte_carburante WHERE escludi_km = 1 AND pan_carta IS NOT NULL AND pan_carta != ''"
        )).all()
        return {str(row[0]).strip().upper() for row in rows if row[0]}
    except Exception:
        return set()


def _fast_iso_date(val) -> str:
    """Converte rapidamente una data in YYYY-MM-DD senza strptime nei formati standard."""
    if not val:
        return ""
    if isinstance(val, datetime.datetime):
        return val.date().isoformat()
    if isinstance(val, datetime.date):
        return val.isoformat()
    s = str(val).strip()
    if len(s) >= 10:
        s10 = s[:10]
        if s10[4] == "-" and s10[7] == "-" and s10[:4].isdigit():
            return s10
        if (s10[2] == "/" and s10[5] == "/") or (s10[2] == "-" and s10[5] == "-"):
            if s10[6:10].isdigit():
                return f"{s10[6:10]}-{s10[3:5]}-{s10[0:2]}"
    d_obj = _parse_km_date(s)
    return d_obj.isoformat() if d_obj else s


def _norm_ora(val) -> str:
    o_str = str(val or "").strip()
    if len(o_str) == 4 and o_str[1] == ":":
        return "0" + o_str
    if len(o_str) == 7 and o_str[1] == ":":
        return "0" + o_str
    return o_str


def _analyze_card_rifornimenti(rif_list, include_enriched=True):
    """
    Ordina cronologicamente i rifornimenti di una carta e verifica la sequenzialità stretta dei KM:
    confronta solo i km valorizzati (>= 10), ignorando 0/vuoti, e segnala anomalia quando km < prev_km.
    """
    # Pre-calcola (d_iso, o_norm, rif_id, row) una sola volta per evitare parsing ripetuti nel sort
    prepared = []
    for row in rif_list:
        d_iso = _fast_iso_date(row.get("data"))
        o_norm = _norm_ora(row.get("ora"))
        rid = int(row.get("rifornimento_id") or 0)
        prepared.append((d_iso, o_norm, rid, row))
    prepared.sort(key=lambda x: (x[0], x[1], x[2]))

    prev_km = None
    prev_data = None
    anomalies = []
    enriched = [] if include_enriched else None
    ultimo_km = 0

    for d_iso, o_norm, rid, row in prepared:
        raw_km = row.get("km")
        try:
            km_val = int(raw_km) if raw_km else 0
        except Exception:
            km_val = 0

        is_anomalia = False
        delta_km = None
        anom_prev_km = None
        anom_prev_data = None

        if km_val >= 10:
            ultimo_km = km_val
            if prev_km is not None and km_val < prev_km:
                is_anomalia = True
                delta_km = km_val - prev_km
                anom_prev_km = prev_km
                anom_prev_data = prev_data
                anomalies.append({
                    "rifornimento_id": rid,
                    "data": d_iso,
                    "ora": row.get("ora") or "",
                    "targa": row.get("targa") or "",
                    "prev_km": prev_km,
                    "prev_data": prev_data,
                    "km": km_val,
                    "delta_km": delta_km,
                })
            prev_km = km_val
            prev_data = d_iso

        if include_enriched:
            imp_val = float(row.get("imp_scontato") or row.get("imp_intero") or 0.0)
            enriched.append({
                "rifornimento_id": rid,
                "pan_carta": (row.get("pan_carta") or "").strip(),
                "data": d_iso,
                "ora": row.get("ora") or "",
                "targa": (row.get("targa") or "").strip().upper(),
                "prodotto": row.get("prodotto") or "",
                "km": km_val,
                "volume": round(float(row.get("volume") or 0.0), 2),
                "importo": round(imp_val, 2),
                "citta": row.get("citta") or "",
                "tipo_servizio": row.get("tipo_servizio") or "",
                "is_anomalia": is_anomalia,
                "prev_km": anom_prev_km,
                "prev_data": anom_prev_data,
                "delta_km": delta_km,
            })

    prima_data = prepared[0][0] if prepared else ""
    ultima_data = prepared[-1][0] if prepared else ""
    return enriched, anomalies, ultimo_km, prima_data, ultima_data


def _get_fleet_manager_targhe_scope(conn, user):
    """Per fleet_manager restituisce (is_scoped, set_targhe_norm); per admin/global_fleet_manager (False, None)."""
    if user.get("ruolo") != "fleet_manager":
        return False, None
    user_rep_id = conn.execute(
        text("SELECT reparto_id FROM users WHERE user_id = :uid"),
        {"uid": user.get("id")},
    ).scalar()
    if user_rep_id is None:
        return True, set()
    rows = conn.execute(
        text("SELECT targa FROM automezzi WHERE reparto_assegnato_id = :rep_id AND targa IS NOT NULL"),
        {"rep_id": user_rep_id},
    ).all()
    return True, {str(r[0]).upper().replace(" ", "").replace("-", "") for r in rows if r[0]}


@router.get("/admin/automezzi/carte-carburante", response_class=HTMLResponse)
def list_carte_carburante(
    r: Request,
    q: str = Query(None),
    reparto_id: str = Query(None),
    stato_anomalie: str = Query(None),
    stato_km: str = Query(None),
    tipo_servizio: str = Query(None),
):
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    q_str = (q or "").strip()
    reparto_id_str = (reparto_id or "").strip()
    stato_anomalie_str = (stato_anomalie or "").strip().lower()
    stato_km_str = (stato_km or "").strip().lower()
    tipo_servizio_str = (tipo_servizio or "").strip()

    _ensure_carte_carburante_table()

    with engine.connect() as conn:
        is_scoped, allowed_targhe = _get_fleet_manager_targhe_scope(conn, user)

        # Mappa automezzi -> dettagli (modello, reparto, id)
        auto_rows = conn.execute(text("""
            SELECT a.automezzo_id, a.targa, a.modello, a.km_attuali,
                   COALESCE(rep.nome, '') AS reparto_nome, a.reparto_assegnato_id
            FROM automezzi a
            LEFT JOIN reparti rep ON rep.reparto_id = a.reparto_assegnato_id
        """)).mappings().all()
        automezzi_by_targa = {}
        for a in auto_rows:
            tn = (a["targa"] or "").upper().replace(" ", "").replace("-", "")
            if tn:
                automezzi_by_targa[tn] = dict(a)

        opt_reparti = []
        if not is_scoped:
            opt_reparti = [
                dict(x) for x in conn.execute(text("SELECT reparto_id, nome FROM reparti ORDER BY nome")).mappings().all()
            ]

        # Configurazioni carte salvate
        cfg_rows = conn.execute(text(
            "SELECT pan_carta, escludi_km, note, aggiornato_il FROM carte_carburante"
        )).mappings().all()
        card_cfg = {
            str(row["pan_carta"]).strip().upper(): {
                "escludi_km": bool(row["escludi_km"]),
                "note": row["note"] or "",
                "aggiornato_il": row["aggiornato_il"] or "",
            }
            for row in cfg_rows if row["pan_carta"]
        }
        has_excluded_cards = any(v["escludi_km"] for v in card_cfg.values())

        # Tutti i rifornimenti con pan_carta valorizzato (solo colonne necessarie)
        rif_rows = conn.execute(text("""
            SELECT rifornimento_id, pan_carta, data, ora, targa, km,
                   volume, imp_scontato, imp_intero, tipo_servizio
            FROM rifornimenti
            WHERE pan_carta IS NOT NULL AND TRIM(pan_carta) != ''
        """)).mappings().all()

        # Pre-indicizza registro_km_automezzi UNA SOLA VOLTA in O(M) solo se ci sono carte escluse
        km_reg_ids_by_pan = {}
        km_reg_ids_by_tuple = {}
        if has_excluded_cards:
            import re as _re
            pan_re = _re.compile(r"CARTA PAN:\s*([^)\s]+)", _re.IGNORECASE)
            km_reg_rows = conn.execute(text("""
                SELECT registro_km_id, automezzo_id, data_registrazione, km, note
                FROM registro_km_automezzi
                WHERE sorgente = 'Carta Carburante'
            """)).all()
            for rkid, aid, dreg, km_v, note_v in km_reg_rows:
                d_iso = _fast_iso_date(dreg)
                tup = (aid, d_iso, int(km_v or 0))
                s_t = km_reg_ids_by_tuple.get(tup)
                if s_t is None:
                    km_reg_ids_by_tuple[tup] = {rkid}
                else:
                    s_t.add(rkid)
                if note_v:
                    m = pan_re.search(str(note_v))
                    if m:
                        pk = m.group(1).strip().upper()
                        s_p = km_reg_ids_by_pan.get(pk)
                        if s_p is None:
                            km_reg_ids_by_pan[pk] = {rkid}
                        else:
                            s_p.add(rkid)

    # Raggruppa rifornimenti per pan_carta (preservando il formato originale)
    by_pan = {}
    pan_display = {}
    for row in rif_rows:
        pan_raw = str(row["pan_carta"] or "").strip()
        if not pan_raw:
            continue
        pan_key = pan_raw.upper()
        lst = by_pan.get(pan_key)
        if lst is None:
            by_pan[pan_key] = [row]
            pan_display[pan_key] = pan_raw
        else:
            lst.append(row)

    all_servizi_set = set()
    cards_all = []

    for pan_key, rows in by_pan.items():
        # Se fleet_manager, verifica che almeno un rifornimento della carta riguardi un automezzo del proprio reparto
        if is_scoped:
            has_allowed = any(
                (str(x["targa"] or "").upper().replace(" ", "").replace("-", "") in allowed_targhe)
                for x in rows
            )
            if not has_allowed:
                continue

        _, anomalies, ultimo_km, prima_data, ultima_data = _analyze_card_rifornimenti(rows, include_enriched=False)

        # Aggregazioni veloci in un unico passaggio
        targa_counts = {}
        targa_last_date = {}
        servizi_card = set()
        tot_litri = 0.0
        tot_spesa = 0.0
        cfg_c = card_cfg.get(pan_key, {"escludi_km": False, "note": "", "aggiornato_il": ""})
        is_excluded = cfg_c["escludi_km"]
        matched_rk_ids = set(km_reg_ids_by_pan.get(pan_key, ())) if is_excluded else None

        for x in rows:
            tot_litri += float(x["volume"] or 0.0)
            tot_spesa += float(x["imp_scontato"] or x["imp_intero"] or 0.0)
            srv = x["tipo_servizio"]
            if srv:
                servizi_card.add(srv)
                all_servizi_set.add(srv)
            t_raw = x["targa"]
            if t_raw:
                t_norm = str(t_raw).upper().replace(" ", "").replace("-", "")
                if t_norm:
                    targa_counts[t_norm] = targa_counts.get(t_norm, 0) + 1
                    d_iso = _fast_iso_date(x["data"])
                    if d_iso > targa_last_date.get(t_norm, ""):
                        targa_last_date[t_norm] = d_iso
                    if is_excluded and x["km"] and int(x["km"] or 0) >= 10:
                        car = automezzi_by_targa.get(t_norm)
                        if car:
                            hit = km_reg_ids_by_tuple.get((car["automezzo_id"], d_iso, int(x["km"])))
                            if hit:
                                matched_rk_ids.update(hit)

        sorted_targhe = sorted(
            targa_counts.keys(),
            key=lambda t: (targa_last_date.get(t, ""), targa_counts[t]),
            reverse=True,
        )
        targhe_info = []
        reparti_list = []
        reparto_ids = set()
        seen_rep_names = set()
        for t_norm in sorted_targhe:
            car = automezzi_by_targa.get(t_norm)
            rep_id = car["reparto_assegnato_id"] if car else None
            rep_nome = (car["reparto_nome"] or "").strip() if car else ""
            targhe_info.append({
                "targa": car["targa"] if car else t_norm,
                "targa_norm": t_norm,
                "count": targa_counts[t_norm],
                "automezzo_id": car["automezzo_id"] if car else None,
                "modello": car["modello"] if car else "",
                "reparto_id": rep_id,
                "reparto_nome": rep_nome,
                "km_attuali": int(car["km_attuali"] or 0) if car else None,
            })
            if rep_nome and rep_nome not in seen_rep_names:
                seen_rep_names.add(rep_nome)
                reparti_list.append({"id": rep_id, "nome": rep_nome})
            if rep_id is not None:
                reparto_ids.add(int(rep_id))

        pan_str = pan_display[pan_key]
        km_storico_count = len(matched_rk_ids) if matched_rk_ids is not None else 0

        cards_all.append({
            "pan_carta": pan_str,
            "pan_key": pan_key,
            "targhe_info": targhe_info,
            "targa_principale": targhe_info[0]["targa"] if targhe_info else "",
            "reparti_list": reparti_list,
            "reparto_ids": reparto_ids,
            "servizi": sorted(servizi_card),
            "num_rifornimenti": len(rows),
            "litri_totali": round(tot_litri, 2),
            "litri_medi": round(tot_litri / len(rows), 2) if rows else 0.0,
            "spesa_totale": round(tot_spesa, 2),
            "prima_data": prima_data,
            "ultima_data": ultima_data,
            "ultimo_km": ultimo_km,
            "anomalie_count": len(anomalies),
            "anomalie_preview": anomalies[:3],
            "escludi_km": is_excluded,
            "note": cfg_c["note"],
            "aggiornato_il": cfg_c["aggiornato_il"],
            "km_storico_count": km_storico_count,
        })

    # Ordinamento: prima carte con anomalie decrescenti, poi per ultimo utilizzo decrescente
    cards_all.sort(key=lambda c: (c["anomalie_count"] > 0, c["anomalie_count"], c["ultima_data"]), reverse=True)

    # KPI globali (su tutte le carte accessibili)
    kpi = {
        "totale_carte": len(cards_all),
        "carte_con_anomalie": sum(1 for c in cards_all if c["anomalie_count"] > 0),
        "carte_escluse": sum(1 for c in cards_all if c["escludi_km"]),
        "totale_rifornimenti": sum(c["num_rifornimenti"] for c in cards_all),
        "totale_anomalie": sum(c["anomalie_count"] for c in cards_all),
    }

    # Applica filtri UI
    cards_filtered = []
    q_low = q_str.lower()
    for c in cards_all:
        if q_low:
            haystack = " ".join([
                c["pan_carta"],
                c["note"],
                " ".join(t["targa"] + " " + t["modello"] + " " + t["reparto_nome"] for t in c["targhe_info"]),
                " ".join(c["servizi"]),
            ]).lower()
            if q_low not in haystack:
                continue
        if not is_scoped and reparto_id_str:
            if reparto_id_str == "none":
                if c["reparti_list"]:
                    continue
            elif reparto_id_str.isdigit():
                if int(reparto_id_str) not in c["reparto_ids"]:
                    continue
        if stato_anomalie_str == "anomalie" and c["anomalie_count"] == 0:
            continue
        if stato_anomalie_str == "ok" and c["anomalie_count"] > 0:
            continue
        if stato_km_str == "valida" and c["escludi_km"]:
            continue
        if stato_km_str == "esclusa" and not c["escludi_km"]:
            continue
        if tipo_servizio_str and tipo_servizio_str not in c["servizi"]:
            continue
        cards_filtered.append(c)

    return templates.TemplateResponse(r, "admin_automezzi_carte_carburante.html", {
        "request": r,
        "cfg": CFG,
        "user": user,
        "cards": cards_filtered,
        "kpi": kpi,
        "opt_servizi": sorted(all_servizi_set),
        "opt_reparti": opt_reparti,
        "filters": {
            "q": q_str,
            "reparto_id": reparto_id_str,
            "stato_anomalie": stato_anomalie_str,
            "stato_km": stato_km_str,
            "tipo_servizio": tipo_servizio_str,
        },
    })


@router.get("/admin/automezzi/carte-carburante/dettaglio")
def dettaglio_carta_carburante(r: Request, pan_carta: str = Query(...)):
    if "user" not in r.session:
        return JSONResponse({"error": "Non autenticato"}, status_code=401)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return JSONResponse({"error": "Non autorizzato"}, status_code=403)

    pan_clean = (pan_carta or "").strip()
    if not pan_clean:
        return JSONResponse({"error": "PAN carta mancante"}, status_code=400)

    _ensure_carte_carburante_table()

    with engine.connect() as conn:
        is_scoped, allowed_targhe = _get_fleet_manager_targhe_scope(conn, user)

        rif_rows = conn.execute(text("""
            SELECT rifornimento_id, pan_carta, data, ora, prodotto, targa, km,
                   volume, imp_scontato, imp_intero, citta, tipo_servizio
            FROM rifornimenti
            WHERE UPPER(TRIM(pan_carta)) = UPPER(:pan)
        """), {"pan": pan_clean}).mappings().all()

        if is_scoped:
            has_allowed = any(
                (str(x.get("targa") or "").upper().replace(" ", "").replace("-", "") in allowed_targhe)
                for x in rif_rows
            )
            if not has_allowed:
                return JSONResponse({"error": "Carta non appartenente al tuo reparto"}, status_code=403)

        cfg_row = conn.execute(
            text("SELECT escludi_km, note FROM carte_carburante WHERE UPPER(TRIM(pan_carta)) = UPPER(:pan)"),
            {"pan": pan_clean},
        ).mappings().first()

    enriched, anomalies, ultimo_km, _, _ = _analyze_card_rifornimenti([dict(x) for x in rif_rows], include_enriched=True)
    return JSONResponse({
        "pan_carta": pan_clean,
        "escludi_km": bool(cfg_row["escludi_km"]) if cfg_row else False,
        "note": (cfg_row["note"] or "") if cfg_row else "",
        "anomalie_count": len(anomalies),
        "ultimo_km": ultimo_km,
        "rifornimenti": enriched,
    })


@router.post("/admin/automezzi/carte-carburante/stato")
def update_carta_carburante_stato(
    r: Request,
    pan_carta: typing.Any = Form(...),
    escludi_km: typing.Any = Form(0),
    note: typing.Any = Form(""),
):
    wants_json = (
        "application/json" in (r.headers.get("accept") or "").lower()
        or (r.headers.get("x-requested-with") or "").lower() == "xmlhttprequest"
    )

    if "user" not in r.session:
        if wants_json:
            return JSONResponse({"ok": False, "error": "Sessione scaduta, effettua nuovamente il login."}, status_code=401)
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        if wants_json:
            return JSONResponse({"ok": False, "error": "Permessi insufficienti."}, status_code=403)
        return RedirectResponse(url="/", status_code=303)

    pan_clean = str(getattr(pan_carta, "default", pan_carta) or "").strip()
    if not pan_clean:
        if wants_json:
            return JSONResponse({"ok": False, "error": "PAN carta mancante."}, status_code=400)
        return RedirectResponse(url="/admin/automezzi/carte-carburante", status_code=303)

    raw_esc = getattr(escludi_km, "default", escludi_km)
    escludi_flag = 1 if str(raw_esc or "0").strip().lower() in ("1", "true", "on", "yes", "si") else 0
    note_clean = str(getattr(note, "default", note) or "").strip()
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    uid = user.get("id") or user.get("user_id")

    try:
        _ensure_carte_carburante_table()
        with engine.begin() as conn:
            is_scoped, allowed_targhe = _get_fleet_manager_targhe_scope(conn, user)
            if is_scoped:
                rif_targhe = conn.execute(
                    text("SELECT DISTINCT targa FROM rifornimenti WHERE UPPER(TRIM(pan_carta)) = UPPER(:pan)"),
                    {"pan": pan_clean},
                ).all()
                if not any(str(t[0] or "").upper().replace(" ", "").replace("-", "") in allowed_targhe for t in rif_targhe):
                    if wants_json:
                        return JSONResponse({"ok": False, "error": "Carta non associata al tuo reparto."}, status_code=403)
                    return RedirectResponse(url="/admin/automezzi/carte-carburante?error=non_autorizzato", status_code=303)

            existing = conn.execute(
                text("SELECT pan_carta FROM carte_carburante WHERE UPPER(TRIM(pan_carta)) = UPPER(:pan)"),
                {"pan": pan_clean},
            ).scalar()

            if existing:
                conn.execute(text("""
                    UPDATE carte_carburante
                    SET escludi_km = :esc, note = :note, aggiornato_il = :ts, aggiornato_da = :uid
                    WHERE pan_carta = :pan
                """), {"esc": escludi_flag, "note": note_clean, "ts": now_str, "uid": uid, "pan": existing})
            else:
                conn.execute(text("""
                    INSERT INTO carte_carburante (pan_carta, escludi_km, note, aggiornato_il, aggiornato_da)
                    VALUES (:pan, :esc, :note, :ts, :uid)
                """), {"pan": pan_clean, "esc": escludi_flag, "note": note_clean, "ts": now_str, "uid": uid})
    except Exception as exc:
        print(f"[CARTE CARBURANTE ERROR] Salvataggio stato carta '{pan_clean}': {exc}")
        if wants_json:
            return JSONResponse({"ok": False, "error": f"Errore database: {exc}"}, status_code=500)
        return RedirectResponse(url=f"/admin/automezzi/carte-carburante?error={urllib.parse.quote(str(exc))}", status_code=303)

    if wants_json:
        return JSONResponse({
            "ok": True,
            "pan_carta": pan_clean,
            "escludi_km": bool(escludi_flag),
            "note": note_clean,
        })

    return RedirectResponse(
        url=f"/admin/automezzi/carte-carburante?updated_card={urllib.parse.quote(pan_clean)}&esclusa={escludi_flag}",
        status_code=303,
    )


@router.post("/admin/automezzi/carte-carburante/rimuovi-km")
def rimuovi_km_carta_carburante(
    r: Request,
    pan_carta: str = Form(...),
):
    """
    Rimuove da registro_km_automezzi i record generati dalla carta carburante indicata
    e ricalcola automezzi.km_attuali per gli automezzi interessati.
    """
    if "user" not in r.session:
        return RedirectResponse(url="/login", status_code=303)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return RedirectResponse(url="/", status_code=303)

    pan_clean = (pan_carta or "").strip()
    if not pan_clean:
        return RedirectResponse(url="/admin/automezzi/carte-carburante", status_code=303)

    removed_records = 0
    affected_vehicles = set()

    _ensure_carte_carburante_table()

    with engine.begin() as conn:
        is_scoped, allowed_targhe = _get_fleet_manager_targhe_scope(conn, user)

        rif_rows = conn.execute(text("""
            SELECT targa, data, km
            FROM rifornimenti
            WHERE UPPER(TRIM(pan_carta)) = UPPER(:pan)
        """), {"pan": pan_clean}).mappings().all()

        if is_scoped:
            if not any(str(x["targa"] or "").upper().replace(" ", "").replace("-", "") in allowed_targhe for x in rif_rows):
                return RedirectResponse(url="/admin/automezzi/carte-carburante?error=non_autorizzato", status_code=303)

        # Mappa targa -> automezzo_id
        auto_rows = conn.execute(text("SELECT automezzo_id, targa FROM automezzi")).mappings().all()
        auto_by_targa = {
            (a["targa"] or "").upper().replace(" ", "").replace("-", ""): a["automezzo_id"]
            for a in auto_rows if a["targa"]
        }

        rif_match_set = set()
        for rf in rif_rows:
            t_norm = (rf["targa"] or "").upper().replace(" ", "").replace("-", "")
            aid = auto_by_targa.get(t_norm)
            d_obj = _parse_km_date(rf["data"])
            d_iso = d_obj.isoformat() if d_obj else str(rf["data"] or "").strip()
            try:
                km_v = int(rf["km"] or 0)
            except Exception:
                km_v = 0
            if aid and d_iso and km_v >= 10:
                rif_match_set.add((aid, d_iso, km_v))

        pan_marker = f"CARTA PAN: {pan_clean.upper()}"
        reg_rows = conn.execute(text("""
            SELECT registro_km_id, automezzo_id, data_registrazione, km, note
            FROM registro_km_automezzi
            WHERE sorgente = 'Carta Carburante'
        """)).mappings().all()

        ids_to_delete = []
        for kr in reg_rows:
            note_up = str(kr["note"] or "").upper()
            d_obj = _parse_km_date(kr["data_registrazione"])
            d_iso = d_obj.isoformat() if d_obj else str(kr["data_registrazione"] or "").strip()
            if pan_marker in note_up or (kr["automezzo_id"], d_iso, int(kr["km"] or 0)) in rif_match_set:
                ids_to_delete.append(kr["registro_km_id"])
                affected_vehicles.add(kr["automezzo_id"])

        for i in range(0, len(ids_to_delete), 200):
            chunk = ids_to_delete[i : i + 200]
            placeholders = ", ".join(f":id_{j}" for j in range(len(chunk)))
            del_params = {f"id_{j}": val for j, val in enumerate(chunk)}
            conn.execute(text(f"DELETE FROM registro_km_automezzi WHERE registro_km_id IN ({placeholders})"), del_params)

        removed_records = len(ids_to_delete)

        # Ricalcola km_attuali per ciascun automezzo impattato in base al MAX residuo nello storico KM
        for aid in affected_vehicles:
            max_km = conn.execute(
                text("SELECT COALESCE(MAX(km), 0) FROM registro_km_automezzi WHERE automezzo_id = :aid"),
                {"aid": aid},
            ).scalar()
            conn.execute(
                text("UPDATE automezzi SET km_attuali = :new_km WHERE automezzo_id = :aid"),
                {"new_km": int(max_km or 0), "aid": aid},
            )

    return RedirectResponse(
        url=f"/admin/automezzi/carte-carburante?removed_km={removed_records}&recalc_vehicles={len(affected_vehicles)}&card={urllib.parse.quote(pan_clean)}",
        status_code=303,
    )


@router.post("/admin/automezzi/carte-carburante/correggi-rifornimento/{rifornimento_id}")
def correggi_rifornimento_da_carta(
    rifornimento_id: int,
    r: Request,
    km: int = Form(...),
    data: str = Form(None),
    ora: str = Form(None),
    targa: str = Form(None),
):
    """Consente la correzione rapida di un rifornimento (km, data, ora, targa) dal dettaglio carta."""
    if "user" not in r.session:
        return JSONResponse({"error": "Non autenticato"}, status_code=401)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return JSONResponse({"error": "Non autorizzato"}, status_code=403)

    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT rifornimento_id, targa, data, ora, km FROM rifornimenti WHERE rifornimento_id = :rid"),
            {"rid": rifornimento_id},
        ).mappings().first()
        if not row:
            return JSONResponse({"error": "Rifornimento non trovato"}, status_code=404)

        is_scoped, allowed_targhe = _get_fleet_manager_targhe_scope(conn, user)
        if is_scoped:
            t_curr = str(row["targa"] or "").upper().replace(" ", "").replace("-", "")
            if t_curr not in allowed_targhe:
                return JSONResponse({"error": "Non autorizzato su questo automezzo"}, status_code=403)

        new_data = (data or "").strip() or row["data"]
        new_ora = (ora or "").strip() if ora is not None else row["ora"]
        new_targa = (targa or "").strip().upper() if targa is not None and (targa or "").strip() else row["targa"]
        new_km = max(0, int(km or 0))

        conn.execute(text("""
            UPDATE rifornimenti
            SET km = :km, data = :data, ora = :ora, targa = :targa
            WHERE rifornimento_id = :rid
        """), {
            "km": new_km,
            "data": new_data,
            "ora": new_ora,
            "targa": new_targa,
            "rid": rifornimento_id,
        })

    return JSONResponse({"ok": True, "rifornimento_id": rifornimento_id, "km": new_km})


def _compute_card_auto_fix_plan(enriched_rows, custom_km_per_litro: Optional[float] = None):
    """
    Calcola la media km/litro sugli intervalli validi e plausibili (3..40 km/L) della carta
    e propone i KM presunti per picchi errati isolati e regressioni (lasciando invariati i km < 10).
    """
    valid_rows = [row for row in enriched_rows if int(row.get("km") or 0) >= 10]

    sum_delta_km = 0.0
    sum_litri = 0.0
    valid_intervals = 0
    for idx in range(1, len(valid_rows)):
        prev_r = valid_rows[idx - 1]
        curr_r = valid_rows[idx]
        d_km = int(curr_r["km"]) - int(prev_r["km"])
        litri = float(curr_r.get("volume") or 0.0)
        if d_km > 0 and litri > 0:
            ratio = d_km / litri
            if 3.0 <= ratio <= 40.0:
                sum_delta_km += d_km
                sum_litri += litri
                valid_intervals += 1

    computed_km_l = round(sum_delta_km / sum_litri, 2) if sum_litri > 0 else 14.0
    used_fallback = (valid_intervals == 0)
    km_per_litro = (
        round(float(custom_km_per_litro), 2)
        if (custom_km_per_litro is not None and float(custom_km_per_litro) > 0)
        else computed_km_l
    )

    proposals = []
    if len(valid_rows) < 2:
        return {
            "km_per_litro": km_per_litro,
            "computed_km_per_litro": computed_km_l,
            "valid_intervals": valid_intervals,
            "used_fallback": used_fallback,
            "proposals": proposals,
        }

    # Gestione eventuale picco isolato sulla primissima riga (es. 500500 -> 50000 -> 50400)
    last_good_km = int(valid_rows[0]["km"])
    if (
        len(valid_rows) >= 3
        and int(valid_rows[0]["km"]) > int(valid_rows[1]["km"])
        and int(valid_rows[2]["km"]) >= int(valid_rows[1]["km"])
    ):
        litri_next = float(valid_rows[1].get("volume") or 0.0)
        est0 = max(10, int(valid_rows[1]["km"]) - int(round(litri_next * km_per_litro)))
        if est0 > int(valid_rows[1]["km"]):
            est0 = int(valid_rows[1]["km"])
        proposals.append({
            "rifornimento_id": valid_rows[0]["rifornimento_id"],
            "data": valid_rows[0]["data"],
            "ora": valid_rows[0].get("ora") or "",
            "targa": valid_rows[0].get("targa") or "",
            "litri": round(float(valid_rows[0].get("volume") or 0.0), 2),
            "motivo": "Picco iniziale errato",
            "prev_km": None,
            "km_attuale": int(valid_rows[0]["km"]),
            "km_proposto": est0,
        })
        last_good_km = est0

    for i in range(1, len(valid_rows)):
        curr = valid_rows[i]
        curr_km = int(curr["km"])
        litri = float(curr.get("volume") or 0.0)

        # 1. Riconoscimento picco isolato errato (es. 50.000 -> 500.500 -> 50.900)
        if i + 1 < len(valid_rows):
            nxt_km = int(valid_rows[i + 1]["km"])
            if curr_km > nxt_km and nxt_km >= last_good_km:
                est = last_good_km + int(round(litri * km_per_litro))
                if est > nxt_km:
                    est = (last_good_km + nxt_km) // 2
                proposals.append({
                    "rifornimento_id": curr["rifornimento_id"],
                    "data": curr["data"],
                    "ora": curr.get("ora") or "",
                    "targa": curr.get("targa") or "",
                    "litri": round(litri, 2),
                    "motivo": "Picco errato",
                    "prev_km": last_good_km,
                    "km_attuale": curr_km,
                    "km_proposto": est,
                })
                last_good_km = est
                continue

        # 2. Regressione KM rispetto al precedente valore valido
        if curr_km < last_good_km:
            est = last_good_km + int(round(litri * km_per_litro))
            if i + 1 < len(valid_rows):
                nxt_km = int(valid_rows[i + 1]["km"])
                if nxt_km >= last_good_km and est > nxt_km:
                    est = (last_good_km + nxt_km) // 2
            proposals.append({
                "rifornimento_id": curr["rifornimento_id"],
                "data": curr["data"],
                "ora": curr.get("ora") or "",
                "targa": curr.get("targa") or "",
                "litri": round(litri, 2),
                "motivo": "Regressione KM",
                "prev_km": last_good_km,
                "km_attuale": curr_km,
                "km_proposto": est,
            })
            last_good_km = est
            continue

        last_good_km = curr_km

    return {
        "km_per_litro": km_per_litro,
        "computed_km_per_litro": computed_km_l,
        "valid_intervals": valid_intervals,
        "used_fallback": used_fallback,
        "proposals": proposals,
    }


@router.get("/admin/automezzi/carte-carburante/anteprima-correzione-km")
def anteprima_correzione_km_carta(
    r: Request,
    pan_carta: str = Query(...),
    km_per_litro: Optional[float] = Query(None),
):
    if "user" not in r.session:
        return JSONResponse({"error": "Non autenticato"}, status_code=401)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return JSONResponse({"error": "Non autorizzato"}, status_code=403)

    pan_clean = (pan_carta or "").strip()
    if not pan_clean:
        return JSONResponse({"error": "PAN carta mancante"}, status_code=400)

    with engine.connect() as conn:
        is_scoped, allowed_targhe = _get_fleet_manager_targhe_scope(conn, user)
        rif_rows = conn.execute(text("""
            SELECT rifornimento_id, pan_carta, data, ora, prodotto, targa, km,
                   volume, imp_scontato, imp_intero, citta, tipo_servizio
            FROM rifornimenti
            WHERE UPPER(TRIM(pan_carta)) = UPPER(:pan)
        """), {"pan": pan_clean}).mappings().all()

        if is_scoped:
            has_allowed = any(
                (str(x.get("targa") or "").upper().replace(" ", "").replace("-", "") in allowed_targhe)
                for x in rif_rows
            )
            if not has_allowed:
                return JSONResponse({"error": "Carta non appartenente al tuo reparto"}, status_code=403)

    enriched, _, _, _, _ = _analyze_card_rifornimenti([dict(x) for x in rif_rows], include_enriched=True)
    plan = _compute_card_auto_fix_plan(enriched, custom_km_per_litro=km_per_litro)
    return JSONResponse({"ok": True, "pan_carta": pan_clean, **plan})


@router.post("/admin/automezzi/carte-carburante/auto-correggi-km")
async def applica_correzione_km_carta(r: Request):
    """
    Applica le correzioni KM confermate per una carta carburante su `rifornimenti`
    e, se la carta non è esclusa dai KM, aggiorna anche eventuali record corrispondenti
    in `registro_km_automezzi` ricalcolando `automezzi.km_attuali`.
    """
    if "user" not in r.session:
        return JSONResponse({"ok": False, "error": "Non autenticato"}, status_code=401)
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "fleet_manager", "global_fleet_manager"):
        return JSONResponse({"ok": False, "error": "Non autorizzato"}, status_code=403)

    try:
        payload = await r.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "Payload JSON non valido"}, status_code=400)

    pan_clean = str((payload or {}).get("pan_carta") or "").strip()
    corrections = (payload or {}).get("corrections") or []
    if not pan_clean or not isinstance(corrections, list) or len(corrections) == 0:
        return JSONResponse({"ok": False, "error": "Nessuna correzione da applicare"}, status_code=400)

    updated_rif = 0
    updated_storico = 0
    affected_vehicles = set()

    _ensure_carte_carburante_table()

    with engine.begin() as conn:
        is_scoped, allowed_targhe = _get_fleet_manager_targhe_scope(conn, user)

        excluded_cards = _get_excluded_fuel_cards(conn)
        is_card_excluded = pan_clean.upper() in excluded_cards

        auto_by_targa = {}
        if not is_card_excluded:
            for a in conn.execute(text("SELECT automezzo_id, targa FROM automezzi")).mappings().all():
                tn = (a["targa"] or "").upper().replace(" ", "").replace("-", "")
                if tn:
                    auto_by_targa[tn] = a["automezzo_id"]

        for item in corrections:
            try:
                rid = int(item.get("rifornimento_id"))
                new_km = max(0, int(item.get("km")))
            except Exception:
                continue

            row = conn.execute(text("""
                SELECT rifornimento_id, pan_carta, targa, data, km
                FROM rifornimenti
                WHERE rifornimento_id = :rid
            """), {"rid": rid}).mappings().first()
            if not row:
                continue
            if str(row["pan_carta"] or "").strip().upper() != pan_clean.upper():
                continue
            t_norm = str(row["targa"] or "").upper().replace(" ", "").replace("-", "")
            if is_scoped and t_norm not in allowed_targhe:
                continue

            old_km = int(row["km"] or 0)
            if old_km == new_km:
                continue

            conn.execute(
                text("UPDATE rifornimenti SET km = :new_km WHERE rifornimento_id = :rid"),
                {"new_km": new_km, "rid": rid},
            )
            updated_rif += 1

            if not is_card_excluded and t_norm in auto_by_targa:
                aid = auto_by_targa[t_norm]
                d_iso = _fast_iso_date(row["data"])
                reg_matches = conn.execute(text("""
                    SELECT registro_km_id, data_registrazione
                    FROM registro_km_automezzi
                    WHERE automezzo_id = :aid AND km = :old_km AND sorgente = 'Carta Carburante'
                """), {"aid": aid, "old_km": old_km}).all()
                for rkid, dreg in reg_matches:
                    if _fast_iso_date(dreg) == d_iso:
                        conn.execute(
                            text("UPDATE registro_km_automezzi SET km = :new_km WHERE registro_km_id = :rkid"),
                            {"new_km": new_km, "rkid": rkid},
                        )
                        updated_storico += 1
                        affected_vehicles.add(aid)

        for aid in affected_vehicles:
            max_km = conn.execute(
                text("SELECT COALESCE(MAX(km), 0) FROM registro_km_automezzi WHERE automezzo_id = :aid"),
                {"aid": aid},
            ).scalar()
            conn.execute(
                text("UPDATE automezzi SET km_attuali = :new_km WHERE automezzo_id = :aid"),
                {"new_km": int(max_km or 0), "aid": aid},
            )

    return JSONResponse({
        "ok": True,
        "updated_rifornimenti": updated_rif,
        "updated_storico_km": updated_storico,
        "recalc_vehicles": len(affected_vehicles),
    })




