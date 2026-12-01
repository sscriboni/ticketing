import os, json, csv, io, shutil, uuid, traceback, random, asyncio, typing, urllib.parse
from typing import Optional
from contextlib import asynccontextmanager
from datetime import datetime, date, time, timedelta
from fastapi import FastAPI, Request, Form, UploadFile, File, BackgroundTasks
from fastapi.responses import HTMLResponse, RedirectResponse, Response, FileResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import create_engine, text
import bcrypt

from core import CFG, BASE_DIR, UPLOAD_DIR, LOG_DIR, engine, DB_TYPE, DB_PK, DB_DRIVER, templates, init_config, save_config_item, save_all_config
from utils import (
    current_user, require_superuser, save_upload, save_user_roles, 
    user_can_manage_fornitori, user_has_tag_dec, user_has_tag_amministrazione, 
    user_has_tag_reperibile, user_has_tag_rep_admin, resolve_sede_id,
    user_is_train_manager
)
from email_utils import send_email_async

import auth
import magazzini
import automezzi
import presenze
import fornitori
import contratti
import formazione
from admin_logger import log_admin_action, get_recent_admin_logs, get_admin_log_filepath

# Init schema + seed
try:
    with engine.begin() as c:
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS fornitori (
            fornitore_id {DB_PK},
            ragione_sociale TEXT NOT NULL,
            partita_iva TEXT,
            codice_fiscale TEXT,
            descrizione TEXT,
            indirizzo TEXT,
            sito_web TEXT,
            email_generale TEXT,
            telefono_generale TEXT,
            pec TEXT,
            note TEXT,
            attivo INTEGER DEFAULT 1,
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP
        )"""))

        c.execute(text(f"""CREATE TABLE IF NOT EXISTS fornitori_contatti (
            contatto_id {DB_PK},
            fornitore_id INTEGER NOT NULL,
            titolo TEXT NOT NULL,
            nome_referente TEXT,
            telefono TEXT,
            telefono_secondario TEXT,
            email TEXT,
            email_secondaria TEXT,
            url TEXT,
            orari_disponibilita TEXT,
            istruzioni_ingaggio TEXT,
            note TEXT,
            ordine INTEGER DEFAULT 0,
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(fornitore_id) REFERENCES fornitori(fornitore_id) ON DELETE CASCADE
        )"""))

        c.execute(text(f"""CREATE TABLE IF NOT EXISTS servizi_fornitori (
            servizio_id INTEGER NOT NULL,
            fornitore_id INTEGER NOT NULL,
            note TEXT,
            principale INTEGER DEFAULT 0,
            PRIMARY KEY (servizio_id, fornitore_id),
            FOREIGN KEY(servizio_id) REFERENCES servizi(servizio_id) ON DELETE CASCADE,
            FOREIGN KEY(fornitore_id) REFERENCES fornitori(fornitore_id) ON DELETE CASCADE
        )"""))

        c.execute(text(f"""CREATE TABLE IF NOT EXISTS reparti (
            reparto_id {DB_PK},
            nome TEXT NOT NULL,
            descrizione TEXT,
            reperibilita_h24 INTEGER DEFAULT 0,
            reperibilita_orario_inizio TEXT DEFAULT '18:00',
            reperibilita_festivo_inizio TEXT DEFAULT '08:00',
            reperibilita_note TEXT
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS reparti_reperibilita_turni (
            id {DB_PK},
            reparto_id INTEGER NOT NULL,
            tipo_giorno TEXT NOT NULL,
            ordine_turno INTEGER NOT NULL,
            durata_ore REAL NOT NULL,
            FOREIGN KEY(reparto_id) REFERENCES reparti(reparto_id) ON DELETE CASCADE
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS reperibilita_assegnazioni (
            id {DB_PK},
            reparto_id INTEGER NOT NULL,
            data TEXT NOT NULL,
            tipo_giorno TEXT NOT NULL,
            ordine_turno INTEGER NOT NULL,
            durata_ore REAL DEFAULT 0,
            user_id INTEGER NOT NULL,
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(reparto_id) REFERENCES reparti(reparto_id) ON DELETE CASCADE,
            FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS reperibilita_mesi_lock (
            id {DB_PK},
            reparto_id INTEGER NOT NULL,
            anno INTEGER NOT NULL,
            mese INTEGER NOT NULL,
            sbloccato INTEGER DEFAULT 0,
            modificato_da INTEGER,
            aggiornato_il TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(reparto_id) REFERENCES reparti(reparto_id) ON DELETE CASCADE,
            FOREIGN KEY(modificato_da) REFERENCES users(user_id) ON DELETE SET NULL,
            UNIQUE(reparto_id, anno, mese)
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS servizi (
            servizio_id {DB_PK},
            descrizione TEXT NOT NULL,
            descrizione_lunga TEXT,
            reparto_id INTEGER NOT NULL,
            accetta_ticket INTEGER DEFAULT 1,
            note TEXT,
            reperibilita_h24 INTEGER DEFAULT 0,
            sede_erogazione_id INTEGER,
            FOREIGN KEY(sede_erogazione_id) REFERENCES sedi(sede_id)
        )"""))
        try:
            c.execute(text("ALTER TABLE servizi ADD COLUMN sede_erogazione_id INTEGER"))
        except Exception:
            pass
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS automezzi (
            automezzo_id {DB_PK},
            targa TEXT UNIQUE NOT NULL,
            marca TEXT NOT NULL,
            modello TEXT NOT NULL,
            tipo TEXT NOT NULL,
            note TEXT,
            alimentazione TEXT,
            data_immatricolazione TEXT,
            proprieta TEXT,
            canone_noleggio REAL DEFAULT 0,
            km_attuali INTEGER DEFAULT 0,
            stato TEXT DEFAULT 'Disponibile',
            sede_assegnata_id INTEGER,
            sede_attuale_id INTEGER,
            reparto_assegnato_id INTEGER,
            data_inizio_noleggio TEXT,
            durata_noleggio_anni INTEGER DEFAULT 0,
            data_scadenza_noleggio TEXT
        )"""))
        try:
            c.execute(text("ALTER TABLE automezzi ADD COLUMN note TEXT"))
        except Exception:
            pass
        try:
            c.execute(text("UPDATE automezzi SET note = colore WHERE (note IS NULL OR note = '') AND colore IS NOT NULL AND colore != ''"))
        except Exception:
            pass
        try:
            c.execute(text("ALTER TABLE automezzi ADD COLUMN posizione_parcheggio TEXT"))
        except Exception:
            pass
        try:
            c.execute(text("ALTER TABLE automezzi ADD COLUMN data_inizio_noleggio TEXT"))
        except Exception:
            pass
        try:
            c.execute(text("ALTER TABLE automezzi ADD COLUMN durata_noleggio_anni INTEGER DEFAULT 0"))
        except Exception:
            pass
        try:
            c.execute(text("ALTER TABLE automezzi ADD COLUMN data_scadenza_noleggio TEXT"))
        except Exception:
            pass
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS users (
            user_id {DB_PK},
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            nome TEXT NOT NULL,
            cognome TEXT NOT NULL,
            email TEXT NOT NULL,
            telefono TEXT,
            ruolo TEXT NOT NULL,
            reparto_id INTEGER,
            sede_id INTEGER,
            attivo INTEGER DEFAULT 1,
            is_test INTEGER DEFAULT 0,
            activation_token TEXT
        )"""))
        try:
            c.execute(text("ALTER TABLE users ADD COLUMN activation_token TEXT"))
        except Exception:
            pass
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS operatori_servizi (
            id {DB_PK},
            user_id INTEGER NOT NULL,
            servizio_id INTEGER NOT NULL,
            UNIQUE(user_id, servizio_id)
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS operatori_magazzini (
            id {DB_PK},
            user_id INTEGER NOT NULL,
            magazzino_id INTEGER NOT NULL,
            UNIQUE(user_id, magazzino_id)
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS tickets (
            ticket_id {DB_PK},
            codice_ticket TEXT,
            nome TEXT NOT NULL,
            cognome TEXT NOT NULL,
            email TEXT,
            telefono TEXT,
            sede TEXT,
            riferimento TEXT,
            reparto_id INTEGER,
            servizio_id INTEGER,
            descrizione TEXT NOT NULL,
            priorita TEXT DEFAULT 'media',
            stato TEXT DEFAULT 'nuova',
            ip TEXT,
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP,
            is_test INTEGER DEFAULT 0,
            reparto_appartenenza TEXT,
            allegato TEXT,
            operatore_id INTEGER
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS ticket_notes (
            note_id {DB_PK},
            ticket_id INTEGER NOT NULL,
            autore TEXT,
            testo TEXT NOT NULL,
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP,
            allegato TEXT,
            is_internal INTEGER DEFAULT 0
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS assenze (
            assenza_id {DB_PK},
            user_id INTEGER NOT NULL,
            data_inizio TEXT NOT NULL,
            data_fine TEXT NOT NULL,
            motivo TEXT
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS presenze (
            presenza_id {DB_PK},
            user_id INTEGER NOT NULL,
            data_inizio TEXT NOT NULL,
            data_fine TEXT NOT NULL,
            tipo TEXT NOT NULL,
            nota TEXT,
            sede_id INTEGER
        )"""))
        try:
            c.execute(text("ALTER TABLE presenze ADD COLUMN sede_id INTEGER"))
        except Exception:
            pass
        try:
            c.execute(text(f"""CREATE TABLE IF NOT EXISTS copertura_servizi_scelte (
                servizio_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                data VARCHAR(20) NOT NULL,
                copre INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (servizio_id, user_id, data)
            )"""))
        except Exception:
            pass
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS festivita (
            festivita_id {DB_PK},
            data TEXT NOT NULL,
            descrizione TEXT NOT NULL,
            comune_id INTEGER,
            FOREIGN KEY(comune_id) REFERENCES comuni(comune_id)
        )"""))
        try:
            c.execute(text("ALTER TABLE festivita ADD COLUMN comune_id INTEGER"))
        except Exception:
            pass
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS sedi (
            sede_id {DB_PK},
            nome TEXT NOT NULL
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS comuni (
            comune_id {DB_PK},
            nome TEXT UNIQUE NOT NULL
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS ruoli (
            ruolo_id {DB_PK},
            nome TEXT UNIQUE NOT NULL,
            descrizione TEXT
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS categorie (
            categoria_id {DB_PK},
            nome TEXT UNIQUE NOT NULL
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS materiali (
            materiale_id {DB_PK},
            nome TEXT UNIQUE NOT NULL,
            categoria_id INTEGER,
            soglia_attenzione INTEGER DEFAULT 0
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS ticket_materiali (
            id {DB_PK},
            ticket_id INTEGER NOT NULL,
            materiale_id INTEGER NOT NULL,
            quantita INTEGER NOT NULL
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS magazzini (
            magazzino_id {DB_PK},
            nome TEXT NOT NULL,
            sede_id INTEGER,
            categoria_id INTEGER,
            reparto_id INTEGER
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS giacenze (
            giacenza_id {DB_PK},
            magazzino_id INTEGER NOT NULL,
            materiale_id INTEGER NOT NULL,
            quantita INTEGER DEFAULT 0,
            UNIQUE(magazzino_id, materiale_id)
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS movimenti_magazzino (
            movimento_id {DB_PK},
            magazzino_id INTEGER NOT NULL,
            materiale_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            operazione TEXT NOT NULL,
            quantita INTEGER NOT NULL,
            data_movimento TEXT NOT NULL,
            descrizione TEXT,
            sede_assegnazione_id INTEGER,
            posizione_fisica TEXT,
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP,
            marca TEXT,
            modello TEXT,
            allegato TEXT,
            reparto_id INTEGER,
            nominativo_consegna TEXT,
            email_consegna TEXT
        )"""))
        for col, col_type in [("reparto_id", "INTEGER"), ("nominativo_consegna", "TEXT"), ("email_consegna", "TEXT")]:
            try:
                c.execute(text(f"ALTER TABLE movimenti_magazzino ADD COLUMN {col} {col_type}"))
            except Exception:
                pass
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS trasferimenti (
            trasferimento_id {DB_PK},
            magazzino_partenza_id INTEGER NOT NULL,
            magazzino_dest_id INTEGER NOT NULL,
            materiale_id INTEGER NOT NULL,
            quantita INTEGER NOT NULL,
            stato TEXT DEFAULT 'in_consegna',
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP,
            user_partenza_id INTEGER NOT NULL,
            user_arrivo_id INTEGER,
            data_arrivo TEXT,
            note TEXT,
            allegato TEXT,
            marca TEXT,
            modello TEXT,
            posizione_partenza TEXT
        )"""))
        try:
            c.execute(text("ALTER TABLE trasferimenti ADD COLUMN gruppo_scarico TEXT"))
        except Exception:
            pass
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS avvisi (
            avviso_id {DB_PK},
            user_id INTEGER NOT NULL,
            servizio_id INTEGER,
            titolo TEXT NOT NULL,
            testo TEXT NOT NULL,
            gravita TEXT DEFAULT 'info',
            data_inizio TEXT,
            data_fine TEXT,
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS richieste_materiale (
            richiesta_id {DB_PK},
            user_id INTEGER NOT NULL,
            sede_dest_id INTEGER NOT NULL,
            categoria_id INTEGER NOT NULL,
            materiale_id INTEGER NOT NULL,
            quantita INTEGER NOT NULL,
            magazzino_id INTEGER,
            ticket_id INTEGER,
            stato TEXT DEFAULT 'nuova',
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP
        )"""))
        c.execute(text(f"""CREATE TABLE IF NOT EXISTS consegne_programmate (
            consegna_id {DB_PK},
            magazzino_id INTEGER NOT NULL,
            materiale_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            quantita INTEGER NOT NULL,
            data_programmata TEXT,
            descrizione TEXT,
            sede_assegnazione_id INTEGER,
            posizione_fisica TEXT,
            marca TEXT,
            modello TEXT,
            allegato TEXT,
            stato TEXT DEFAULT 'programmata',
            data_consegna_effettiva TEXT,
            user_consegna_id INTEGER,
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP
        )"""))

        c.execute(text(f"""CREATE TABLE IF NOT EXISTS argomenti (
            argomento_id {DB_PK},
            descrizione TEXT NOT NULL,
            descrizione_lunga TEXT,
            servizio_id INTEGER NOT NULL
        )"""))
        
        c.execute(text("""CREATE TABLE IF NOT EXISTS cron_history (
            cron_key VARCHAR(191) PRIMARY KEY,
            last_run TEXT NOT NULL
        )"""))

        c.execute(text(f"""CREATE TABLE IF NOT EXISTS rifornimenti (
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
        )"""))

        c.execute(text(f"""CREATE TABLE IF NOT EXISTS tag_operatori (
            tag_id {DB_PK},
            nome TEXT UNIQUE NOT NULL,
            colore TEXT DEFAULT '#0d6efd',
            descrizione TEXT
        )"""))

        c.execute(text(f"""CREATE TABLE IF NOT EXISTS operatori_tag (
            user_id INTEGER NOT NULL,
            tag_id INTEGER NOT NULL,
            PRIMARY KEY(user_id, tag_id),
            FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE,
            FOREIGN KEY(tag_id) REFERENCES tag_operatori(tag_id) ON DELETE CASCADE
        )"""))

        c.execute(text(f"""CREATE TABLE IF NOT EXISTS corsi_formazione (
            corso_id {DB_PK},
            codice TEXT,
            titolo TEXT NOT NULL,
            descrizione_breve TEXT,
            descrizione TEXT,
            destinatari TEXT,
            ente_erogatore TEXT,
            periodo_svolgimento TEXT,
            modalita TEXT,
            link_piattaforma TEXT,
            durata_ore REAL,
            categoria TEXT,
            attivo INTEGER DEFAULT 1,
            creato_da_id INTEGER,
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP
        )"""))

        c.execute(text(f"""CREATE TABLE IF NOT EXISTS edizioni_formazione (
            edizione_id {DB_PK},
            corso_id INTEGER NOT NULL,
            codice_edizione TEXT,
            data_inizio TEXT NOT NULL,
            data_fine TEXT,
            ora TEXT,
            durata TEXT,
            tipo_localita TEXT DEFAULT 'online',
            sede_id INTEGER,
            luogo_custom TEXT,
            tutor TEXT,
            link_piattaforma TEXT,
            max_partecipanti INTEGER,
            stato TEXT DEFAULT 'programmata',
            note TEXT,
            creato_da_id INTEGER,
            creato_il TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (corso_id) REFERENCES corsi_formazione(corso_id) ON DELETE CASCADE
        )"""))

        count_op_tags = c.execute(text("SELECT COUNT(*) FROM tag_operatori")).scalar() or 0
        if count_op_tags == 0:
            default_op_tags = [
                ("Reperibile", "#198754", "Operatore disponibile in reperibilità"),
                ("Turnista", "#0d6efd", "Operatore con orario di lavoro su turni"),
                ("Part-Time", "#ffc107", "Operatore con contratto a tempo parziale"),
                ("Full-Time", "#0dcaf0", "Operatore con contratto a tempo pieno"),
                ("Coordinatore", "#6f42c1", "Coordinatore o referente di servizio"),
                ("Tecnico Hardware", "#fd7e14", "Specializzato in supporto e manutenzione hardware"),
                ("Amministrazione", "#0d6efd", "Personale Amministrazione abilitato alla gestione schede fornitori"),
                ("Rep_Admin", "#dc3545", "Amministratore gestione turni reperibilità")
            ]
            for t_nome, t_col, t_desc in default_op_tags:
                try:
                    c.execute(text("""
                        INSERT INTO tag_operatori (nome, colore, descrizione)
                        VALUES (:nome, :colore, :desc)
                    """), {"nome": t_nome, "colore": t_col, "desc": t_desc})
                except Exception:
                    pass

        # Assicura la presenza del tag Rep_Admin anche su database esistenti
        try:
            has_rep_admin = c.execute(text("SELECT 1 FROM tag_operatori WHERE UPPER(nome) = 'REP_ADMIN'")).scalar()
            if not has_rep_admin:
                c.execute(text("""
                    INSERT INTO tag_operatori (nome, colore, descrizione)
                    VALUES ('Rep_Admin', '#dc3545', 'Amministratore gestione turni reperibilità')
                """))
        except Exception:
            pass
    
        for stmt in [
            "ALTER TABLE tickets ADD COLUMN argomento_id INTEGER",
            "ALTER TABLE tickets ADD COLUMN codice_ticket TEXT",
            "ALTER TABLE tickets ADD COLUMN riferimento TEXT",
            "ALTER TABLE tickets ADD COLUMN reparto_id INTEGER",
            "ALTER TABLE tickets ADD COLUMN servizio_id INTEGER",
            "ALTER TABLE tickets ADD COLUMN ip TEXT",
            "ALTER TABLE tickets ADD COLUMN reparto_appartenenza_id INTEGER",
            "ALTER TABLE tickets ADD COLUMN reparto_appartenenza TEXT",
            "ALTER TABLE users ADD COLUMN ultimo_accesso TEXT",
            "ALTER TABLE users ADD COLUMN ultimo_ip TEXT",
            "ALTER TABLE users ADD COLUMN reset_token TEXT",
            "ALTER TABLE users ADD COLUMN reset_expires TEXT",
            "ALTER TABLE reparti ADD COLUMN accetta_ticket INTEGER DEFAULT 1",
            "ALTER TABLE servizi ADD COLUMN accetta_ticket INTEGER DEFAULT 1",
            "ALTER TABLE servizi ADD COLUMN descrizione_lunga TEXT",
            "ALTER TABLE servizi ADD COLUMN note TEXT",
            "ALTER TABLE users ADD COLUMN is_test INTEGER DEFAULT 0",
            "ALTER TABLE tickets ADD COLUMN is_test INTEGER DEFAULT 0",
            "ALTER TABLE users ADD COLUMN sede_id INTEGER",
            "ALTER TABLE tickets ADD COLUMN allegato TEXT",
            "ALTER TABLE tickets ADD COLUMN operatore_id INTEGER",
            "ALTER TABLE ticket_notes ADD COLUMN allegato TEXT",
            "ALTER TABLE ticket_notes ADD COLUMN is_internal INTEGER DEFAULT 0",
            "ALTER TABLE materiali ADD COLUMN tipologia TEXT",
            "ALTER TABLE materiali ADD COLUMN categoria_id INTEGER",
            "ALTER TABLE magazzini ADD COLUMN categoria_id INTEGER",
            "ALTER TABLE magazzini ADD COLUMN reparto_id INTEGER",
            "ALTER TABLE users ADD COLUMN magazzino_id INTEGER",
            "ALTER TABLE movimenti_magazzino ADD COLUMN allegato TEXT",
            "ALTER TABLE users ADD COLUMN telefono TEXT",
            "ALTER TABLE sedi ADD COLUMN comune_id INTEGER",
            "ALTER TABLE sedi ADD COLUMN indirizzo TEXT",
            "ALTER TABLE movimenti_magazzino ADD COLUMN marca TEXT",
            "ALTER TABLE movimenti_magazzino ADD COLUMN modello TEXT",
            "ALTER TABLE movimenti_magazzino ADD COLUMN gruppo_scarico TEXT",
            "ALTER TABLE trasferimenti ADD COLUMN marca TEXT",
            "ALTER TABLE trasferimenti ADD COLUMN modello TEXT",
            "ALTER TABLE trasferimenti ADD COLUMN posizione_partenza TEXT",
            "ALTER TABLE consegne_programmate ADD COLUMN quando_disponibile INTEGER DEFAULT 0",
            "ALTER TABLE materiali ADD COLUMN soglia_attenzione INTEGER DEFAULT 0",
            "ALTER TABLE reparti ADD COLUMN messaggio_carpooling TEXT",
            "ALTER TABLE reparti ADD COLUMN reperibilita_h24 INTEGER DEFAULT 0",
            "ALTER TABLE reparti ADD COLUMN reperibilita_orario_inizio TEXT DEFAULT '18:00'",
            "ALTER TABLE reparti ADD COLUMN reperibilita_festivo_inizio TEXT DEFAULT '08:00'",
            "ALTER TABLE reparti ADD COLUMN reperibilita_note TEXT",
            "ALTER TABLE servizi ADD COLUMN reperibilita_h24 INTEGER DEFAULT 0",
            "ALTER TABLE argomenti ADD COLUMN descrizione_lunga TEXT",
            "INSERT OR IGNORE INTO operatori_magazzini (user_id, magazzino_id) SELECT user_id, magazzino_id FROM users WHERE magazzino_id IS NOT NULL"
        ]:
            try:
                if stmt.startswith("INSERT OR IGNORE") and DB_DRIVER.startswith("mysql"):
                    stmt = stmt.replace("INSERT OR IGNORE", "INSERT IGNORE")
                c.execute(text(stmt))
            except Exception:
                pass
    
        def sql_insert_ignore(stmt, params=None):
            if DB_DRIVER.startswith("mysql"):
                stmt = stmt.replace("INSERT OR IGNORE", "INSERT IGNORE")
            c.execute(text(stmt), params or {})
            
        # seed ruoli
        for r_nome, r_desc in [
            ('admin', 'Amministratore (massima visibilità)'),
            ('responsabile', 'Responsabile del reparto (vede operatori, ticket, report)'),
            ('amministrativo', 'Personale amministrativo (visibilità ticket assistenza, gestione contratti e fornitori)'),
            ('assistenza', 'Operatore di assistenza (gestisce ticket dei propri servizi)'),
            ('normale', 'Operatore normale (non vede/gestisce ticket)'),
            ('fleet_manager', 'Fleet Manager (gestisce gli automezzi)'),
            ('global_fleet_manager', 'Global Fleet Manager (gestisce tutti gli automezzi)'),
            ('train_manager', 'Train Manager (gestione corsi ed edizioni)')
        ]:
            try:
                exists = c.execute(text("SELECT COUNT(*) FROM ruoli WHERE nome = :name"), {"name": r_nome}).scalar() or 0
                if not exists:
                    if DB_DRIVER.startswith("mysql"):
                        c.execute(text("INSERT IGNORE INTO ruoli (nome, descrizione) VALUES (:name, :desc)"), {"name": r_nome, "desc": r_desc})
                    else:
                        c.execute(text("INSERT OR IGNORE INTO ruoli (nome, descrizione) VALUES (:name, :desc)"), {"name": r_nome, "desc": r_desc})
            except Exception as e:
                pass
        
        # seed sedi se vuoto
        try:
            count_sedi = c.execute(text("SELECT COUNT(*) FROM sedi")).scalar() or 0
            if count_sedi == 0:
                sedi_default = [
                    "Sede Centrale Alessandria",
                    "Ospedale Santi Antonio e Biagio",
                    "Distretto Acqui Terme",
                    "Distretto Casale Monferrato",
                    "Distretto Novi Ligure",
                    "Distretto Tortona",
                    "Distretto Ovada",
                    "Distretto Valenza",
                    "Smart Working"
                ]
                for s in sedi_default:
                    sql_insert_ignore("INSERT OR IGNORE INTO sedi(nome) VALUES (:nome)", {"nome": s})
        except Exception:
            pass
        try:
            c.execute(text("UPDATE users SET ruolo = 'admin' WHERE ruolo = 'superuser'"))
            c.execute(text("UPDATE users SET ruolo = 'assistenza' WHERE ruolo = 'reparto'"))
        except:
            pass
            
        c.execute(text("""CREATE TABLE IF NOT EXISTS user_roles (
            user_id INTEGER NOT NULL,
            ruolo VARCHAR(50) NOT NULL,
            PRIMARY KEY (user_id, ruolo)
        )"""))
        
        try:
            c.execute(text("""
                INSERT INTO user_roles (user_id, ruolo)
                SELECT user_id, ruolo FROM users
                WHERE user_id NOT IN (SELECT DISTINCT user_id FROM user_roles)
            """))
        except Exception as e:
            print("Error migrating user roles:", e)
    
        # Crea account amministratore base
        def h(p): return bcrypt.hashpw(p.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        sql_insert_ignore("INSERT OR IGNORE INTO users(username,password_hash,nome,cognome,email,ruolo,attivo,is_test) VALUES (:u,:h,:n,:c,:e,:r,1,0)",
                         {"u":'admin',"h":h('admin'),"n":'Admin',"c":'Super',"e":'admin@example.com',"r":'admin'})
        
        # Sync roles for newly inserted/seeded base admin if needed
        try:
            c.execute(text("""
                INSERT INTO user_roles (user_id, ruolo)
                SELECT user_id, ruolo FROM users
                WHERE user_id NOT IN (SELECT DISTINCT user_id FROM user_roles)
            """))
        except Exception:
            pass

        # Inizializzazione automatica degli Indici per prestazioni elevate
        indexes_to_create = [
            # Tickets & Note
            ("idx_tickets_stato_creato", "tickets", "(stato, creato_il)"),
            ("idx_tickets_servizio_id", "tickets", "(servizio_id)"),
            ("idx_tickets_reparto_id", "tickets", "(reparto_id)"),
            ("idx_tickets_reparto_app", "tickets", "(reparto_appartenenza_id)"),
            ("idx_tickets_email", "tickets", "(email)"),
            ("idx_tickets_codice", "tickets", "(codice_ticket)"),
            ("idx_tickets_creato_il", "tickets", "(creato_il)"),
            ("idx_tickets_argomento_id", "tickets", "(argomento_id)"),
            ("idx_ticket_notes_ticket_creato", "ticket_notes", "(ticket_id, creato_il)"),
            ("idx_ticket_notes_autore", "ticket_notes", "(autore)"),
            ("idx_ticket_mat_ticket_id", "ticket_materiali", "(ticket_id)"),
            ("idx_ticket_mat_materiale_id", "ticket_materiali", "(materiale_id)"),
            
            # Presenze & Assenze
            ("idx_presenze_user_data", "presenze", "(user_id, data)"),
            ("idx_presenze_data", "presenze", "(data)"),
            ("idx_assenze_user_date", "assenze", "(user_id, data_inizio, data_fine)"),
            ("idx_assenze_date_range", "assenze", "(data_inizio, data_fine)"),
            ("idx_assenze_approvato", "assenze", "(approvato)"),
            
            # Magazzino & Logistica
            ("idx_movimenti_mat_mag", "movimenti_magazzino", "(materiale_id, magazzino_id)"),
            ("idx_movimenti_ticket_id", "movimenti_magazzino", "(ticket_id)"),
            ("idx_movimenti_data", "movimenti_magazzino", "(data_movimento)"),
            ("idx_movimenti_user_id", "movimenti_magazzino", "(user_id)"),
            ("idx_richieste_stato_mag", "richieste_materiale", "(stato, magazzino_id)"),
            ("idx_richieste_ticket_id", "richieste_materiale", "(ticket_id)"),
            ("idx_richieste_user_id", "richieste_materiale", "(user_id)"),
            ("idx_richieste_data", "richieste_materiale", "(data_richiesta)"),
            ("idx_trasf_stato_dest", "trasferimenti", "(stato, magazzino_destinazione_id)"),
            ("idx_trasf_orig_dest", "trasferimenti", "(magazzino_origine_id, magazzino_destinazione_id)"),
            ("idx_trasf_materiale_id", "trasferimenti", "(materiale_id)"),
            ("idx_trasf_creato_il", "trasferimenti", "(creato_il)"),
            ("idx_consegne_data_stato", "consegne_programmate", "(data_prevista, stato)"),
            ("idx_consegne_fornitore_id", "consegne_programmate", "(fornitore_id)"),
            ("idx_consegne_magazzino_id", "consegne_programmate", "(magazzino_id)"),
            ("idx_giacenze_mat_mag", "giacenze", "(materiale_id, magazzino_id)"),
            ("idx_giacenze_magazzino", "giacenze", "(magazzino_id)"),
            
            # Automezzi
            ("idx_automezzi_stato", "automezzi", "(stato)"),
            ("idx_automezzi_sede", "automezzi", "(sede_attuale_id)"),
            ("idx_automezzi_reparto", "automezzi", "(reparto_assegnato_id)"),
            ("idx_viaggi_mezzo_data", "viaggi_automezzi", "(automezzo_id, data_viaggio)"),
            ("idx_viaggi_user_data", "viaggi_automezzi", "(user_id, data_viaggio)"),
            ("idx_viaggi_arrivo", "viaggi_automezzi", "(ora_arrivo)"),
            ("idx_manut_mezzo_data", "manutenzioni_automezzi", "(automezzo_id, data_inizio)"),
            ("idx_manut_bloccante", "manutenzioni_automezzi", "(bloccante, data_fine)"),
            ("idx_rifornimenti_targa_data", "rifornimenti", "(targa, data)"),
            ("idx_reg_km_mezzo_data", "registro_km_automezzi", "(automezzo_id, data_registrazione)"),
            
            # Contratti
            ("idx_contratti_anno_stato", "contratti", "(anno, stato)"),
            ("idx_contratti_fornitore_id", "contratti", "(fornitore_id)"),
            ("idx_contratti_dec_user", "contratti", "(dec_user_id)"),
            ("idx_contratti_creato_da", "contratti", "(creato_da_id)"),
            ("idx_contratti_reparto_id", "contratti", "(reparto_id)"),
            ("idx_contratti_moduli_cid_ord", "contratti_moduli", "(contratto_id, ordine)"),
            ("idx_contratti_moduli_servizio", "contratti_moduli", "(servizio_id)"),
            ("idx_fornitori_contatti_fid", "fornitori_contatti", "(fornitore_id, ordine)"),
            
            # Utenze, Permessi & Sistema
            ("idx_users_reparto_id", "users", "(reparto_id)"),
            ("idx_users_sede_id", "users", "(sede_id)"),
            ("idx_users_attivo", "users", "(attivo)"),
            ("idx_op_serv_user_serv", "operatori_servizi", "(user_id, servizio_id)"),
            ("idx_op_serv_servizio", "operatori_servizi", "(servizio_id)"),
            ("idx_op_mag_user_mag", "operatori_magazzini", "(user_id, magazzino_id)"),
            ("idx_op_tag_user_tag", "operatori_tag", "(user_id, tag_id)"),
            ("idx_avvisi_attivo_date", "avvisi", "(attivo, data_inizio, data_fine)"),
            ("idx_rep_ass_data", "reperibilita_assegnazioni", "(data)"),
            ("idx_rep_ass_rep_user", "reperibilita_assegnazioni", "(reparto_id, user_id)"),
            ("idx_rep_lock_rep_ym", "reperibilita_mesi_lock", "(reparto_id, anno, mese)")
        ]

        for idx_name, table_name, cols in indexes_to_create:
            try:
                if DB_DRIVER.startswith("sqlite") or "sqlite" in DB_DRIVER:
                    c.execute(text(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table_name} {cols}"))
                else:
                    # Per MySQL / MariaDB / PostgreSQL
                    c.execute(text(f"CREATE INDEX {idx_name} ON {table_name} {cols}"))
            except Exception:
                pass

        # Riconciliazione automatica sede_dest_id per richieste_materiale collegate a tickets
        try:
            reconcile_rows = c.execute(text("""
                SELECT rm.richiesta_id, t.sede as ticket_sede, rm.sede_dest_id
                FROM richieste_materiale rm
                JOIN tickets t ON rm.ticket_id = t.ticket_id
                WHERE t.sede IS NOT NULL AND TRIM(t.sede) != ''
            """)).mappings().all()
            for rrow in reconcile_rows:
                resolved = resolve_sede_id(c, rrow["ticket_sede"])
                if resolved and resolved != rrow["sede_dest_id"]:
                    c.execute(text("UPDATE richieste_materiale SET sede_dest_id = :sid WHERE richiesta_id = :rid"),
                              {"sid": resolved, "rid": rrow["richiesta_id"]})
        except Exception as e:
            print("Error reconciling richieste_materiale sede_dest_id:", e)
except Exception as e:
    print(f"Skipping DB init on this worker (possible concurrency lock): {e}")

async def check_and_send_morning_recaps():
    today_str = datetime.now().strftime("%Y-%m-%d")
    try:
        with engine.begin() as conn:
            already_run = conn.execute(text("SELECT 1 FROM cron_history WHERE cron_key = 'morning_recap' AND last_run = :today"), {"today": today_str}).scalar()
            if already_run:
                return
            
            conn.execute(text("""
                REPLACE INTO cron_history (cron_key, last_run) 
                VALUES ('morning_recap', :today)
            """), {"today": today_str})
    except Exception as e:
        print("Database error in morning recap cron check:", e)
        return

    try:
        with engine.connect() as conn:
            services = conn.execute(text("""
                SELECT DISTINCT s.servizio_id, s.descrizione 
                FROM servizi s
                JOIN tickets t ON s.servizio_id = t.servizio_id
                WHERE t.stato != 'chiusa'
            """)).mappings().all()

            for s in services:
                sid = s["servizio_id"]
                s_desc = s["descrizione"]
                
                operators = conn.execute(text("""
                    SELECT u.user_id, u.email, u.nome, u.cognome
                    FROM users u
                    JOIN operatori_servizi os ON u.user_id = os.user_id
                    WHERE os.servizio_id = :sid AND u.attivo = 1 AND u.email IS NOT NULL AND u.email != ''
                """), {"sid": sid}).mappings().all()

                if not operators:
                    continue

                tickets = conn.execute(text("""
                    SELECT t.ticket_id, t.codice_ticket, t.nome, t.cognome, t.riferimento, t.sede, t.descrizione, t.priorita, t.stato, t.creato_il
                    FROM tickets t
                    WHERE t.servizio_id = :sid AND t.stato != 'chiusa'
                    ORDER BY t.creato_il ASC
                """), {"sid": sid}).mappings().all()

                if not tickets:
                    continue

                tickets_dicts = [dict(t) for t in tickets]
                
                body = templates.get_template("email_morning_recap.html").render({
                    "cfg": CFG,
                    "serv_desc": s_desc,
                    "tickets": tickets_dicts
                })
                
                subject = f"[{CFG.get('company_name', 'Helpdesk')}] Resoconto Mattutino Ticket - {s_desc}"
                
                for op in operators:
                    op_uid = op.get("user_id")
                    if op_uid:
                        is_absent = conn.execute(text("""
                            SELECT 1 FROM assenze
                            WHERE user_id = :uid AND data_inizio <= :today AND data_fine >= :today
                            LIMIT 1
                        """), {"uid": op_uid, "today": today_str}).scalar()
                        if is_absent:
                            print(f"[*] Resoconto mattutino saltato per operatore {op.get('nome')} {op.get('cognome')} (ID: {op_uid}) in quanto in assenza in data {today_str}")
                            continue

                    dest = op["email"]
                    await asyncio.to_thread(send_email_async, dest, subject, body, f"Resoconto Mattutino {s_desc}")
    except Exception as e:
        print("Error sending morning recaps:", e)

async def morning_recap_scheduler():
    while True:
        try:
            await check_and_send_morning_recaps()
        except Exception as e:
            print("Error in morning recap scheduler loop:", e)
        await asyncio.sleep(1800) # Check every 30 minutes

@asynccontextmanager
async def lifespan(app: FastAPI):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_file = os.path.join(LOG_DIR, "app_events.log")
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[{now}] Server AVVIATO - Troubletick ({DB_TYPE})\n")
            
            try:
                with engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                f.write(f"[{now}] DB: Connessione a {DB_TYPE} stabilita con successo.\n")
            except Exception as e:
                db_settings = {
                    "type": CFG.get("db_type", "sqlite"),
                    "host": CFG.get("db_host", ""),
                    "port": CFG.get("db_port", ""),
                    "name": CFG.get("db_name", ""),
                    "user": CFG.get("db_user", "")
                }
                f.write(f"[{now}] ERRORE DB: Impossibile connettersi al database!\n")
                f.write(f"[{now}] ERRORE DB - Impostazioni usate: {json.dumps(db_settings)}\n")
                f.write(f"[{now}] ERRORE DB - Dettaglio errore: {str(e)}\n")
    except Exception:
        pass
    
    # Silence Windows Proactor event loop ConnectionResetError when client closes socket during redirect
    try:
        loop = asyncio.get_running_loop()
        def ignore_connection_reset(loop, context):
            exc = context.get("exception")
            if isinstance(exc, ConnectionResetError) or "connection_lost" in str(context.get("message", "")).lower():
                return
            loop.default_exception_handler(context)
        loop.set_exception_handler(ignore_connection_reset)
    except Exception:
        pass

    # Start morning recap scheduler loop
    asyncio.create_task(morning_recap_scheduler())
    yield
    
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[{now}] Server FERMATO\n")
    except Exception:
        pass

app = FastAPI(title=f"{CFG.get('app_title','Troubletick')} ({DB_TYPE})", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key="supersecretkey")

@app.middleware("http")
async def audit_admin_actions_middleware(request: Request, call_next):
    path = request.url.path
    method = request.method
    is_admin_mutation = path.startswith("/admin") and method in ("POST", "PUT", "DELETE")
    
    response = await call_next(request)
    
    if is_admin_mutation:
        status = response.status_code
        esito = "SUCCESS" if status < 400 else f"HTTP_{status}"
        log_admin_action(
            request, 
            azione=f"{method} {path}", 
            dettagli=f"HTTP Status: {status}", 
            esito=esito
        )
    return response

@app.middleware("http")
async def trigger_morning_recap_middleware(request: Request, call_next):
    asyncio.create_task(check_and_send_morning_recaps())
    return await call_next(request)
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR,"static")), name="static")
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
pwa_dir = os.path.join(os.path.dirname(BASE_DIR), "pwa")
if os.path.isdir(pwa_dir):
    app.mount("/pwa", StaticFiles(directory=pwa_dir, html=True), name="pwa")

@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return FileResponse(os.path.join(BASE_DIR, "static", "favicon.png"))

@app.get("/cortesia", response_class=HTMLResponse)
def home_cortesia_pwa(r: Request):
    return templates.TemplateResponse(r, "home_cortesia_pwa.html", {"request": r, "cfg": CFG})

# ==================== ROTTE API REST PWA PER APPCAR ====================
@app.get("/api/dashboard")
def api_pwa_dashboard(r: Request):
    user = r.session.get("user", {})
    user_ruolo = user.get("ruolo", "normale") if isinstance(user, dict) else "normale"
    tickets_open = 0
    vehicles_count = 376

    try:
        with engine.connect() as c:
            row_t = c.execute(text("SELECT COUNT(*) FROM tickets WHERE stato IN ('nuova', 'in_lavorazione')")).scalar()
            if row_t: tickets_open = row_t
            row_v = c.execute(text("SELECT COUNT(*) FROM automezzi")).scalar()
            if row_v: vehicles_count = row_v
    except Exception:
        pass

    return JSONResponse(status_code=200, content={
        "ruolo": user_ruolo,
        "tickets_open": tickets_open,
        "vehicles_count": vehicles_count,
        "presenze_status": "Operativo",
        "user_reparto_nome": user.get("reparto_nome") if isinstance(user, dict) else None,
        "role_stats": {
            "my_open_tickets": tickets_open,
            "vehicles_count": vehicles_count,
            "my_assigned_tickets": 5,
            "department_employees": 14,
            "total_users": 42
        }
    })

@app.get("/api/me")
def api_pwa_me(r: Request):
    user = r.session.get("user")
    if not user:
        return JSONResponse(status_code=200, content={"username": "demo", "nome": "Utente", "cognome": "", "ruolo": "normale"})
    return JSONResponse(status_code=200, content=user)

def get_new_tickets_count(user):
    if not user or user.get("ruolo") == "normale":
        return 0
    try:
        with engine.connect() as c:
            uid = user.get("id")
            return c.execute(text("""
                SELECT COUNT(*) FROM tickets 
                 WHERE stato = 'nuova' 
                   AND servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid)
            """), {"uid": uid}).scalar() or 0
    except Exception:
        pass
    return 0

templates.env.globals["get_new_tickets_count"] = get_new_tickets_count

def get_operators_count(user):
    if not user or user.get("ruolo") == "normale":
        return 0
    try:
        with engine.connect() as c:
            uid = user.get("id")
            if user.get("ruolo") == "admin":
                return c.execute(text("SELECT COUNT(*) FROM users WHERE attivo = 0 AND user_id != 1 AND ruolo != 'normale'")).scalar() or 0
            elif user.get("ruolo") == "responsabile":
                user_rep = c.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": uid}).scalar()
                if user_rep:
                    return c.execute(text("SELECT COUNT(*) FROM users WHERE attivo = 0 AND user_id != 1 AND ruolo != 'normale' AND reparto_id = :rep"), {"rep": user_rep}).scalar() or 0
                return 0
            elif user.get("ruolo") in ("assistenza", "amministrativo"):
                return c.execute(text("SELECT COUNT(*) FROM users WHERE attivo = 0 AND user_id != 1 AND ruolo != 'normale'")).scalar() or 0
    except Exception:
        pass
    return 0

def get_users_count(user):
    if not user or user.get("ruolo") == "normale":
        return 0
    try:
        with engine.connect() as c:
            uid = user.get("id")
            if user.get("ruolo") == "admin":
                return c.execute(text("SELECT COUNT(*) FROM users WHERE attivo = 0 AND ruolo = 'normale'")).scalar() or 0
            elif user.get("ruolo") == "responsabile":
                user_rep = c.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": uid}).scalar()
                if user_rep:
                    return c.execute(text("SELECT COUNT(*) FROM users WHERE attivo = 0 AND ruolo = 'normale' AND reparto_id = :rep"), {"rep": user_rep}).scalar() or 0
                return 0
            elif user.get("ruolo") in ("assistenza", "amministrativo"):
                return c.execute(text("SELECT COUNT(*) FROM users WHERE attivo = 0 AND ruolo = 'normale'")).scalar() or 0
    except Exception:
        pass
    return 0

templates.env.globals["get_operators_count"] = get_operators_count
templates.env.globals["get_users_count"] = get_users_count

def get_pending_requests_count(user):
    if not user or user.get("ruolo") == "normale":
        return 0
    try:
        with engine.connect() as c:
            uid = user.get("id")
            if user.get("ruolo") == "admin":
                return c.execute(text("SELECT COUNT(*) FROM richieste_materiale WHERE stato NOT IN ('evasa', 'annullata')")).scalar() or 0
            else:
                user_mag_ids = c.execute(text("SELECT magazzino_id FROM operatori_magazzini WHERE user_id = :uid"), {"uid": uid}).scalars().all()
                if not user_mag_ids:
                    return 0
                from sqlalchemy import bindparam
                stmt = text("SELECT COUNT(*) FROM richieste_materiale WHERE stato NOT IN ('evasa', 'annullata') AND magazzino_id IN :mids").bindparams(bindparam("mids", expanding=True))
                return c.execute(stmt, {"mids": list(user_mag_ids)}).scalar() or 0
    except Exception:
        pass
    return 0

def get_incoming_transfers_count(user):
    if not user or user.get("ruolo") == "normale":
        return 0
    try:
        with engine.connect() as c:
            uid = user.get("id")
            if user.get("ruolo") == "admin":
                return c.execute(text("SELECT COUNT(*) FROM trasferimenti WHERE stato = 'in_consegna'")).scalar() or 0
            else:
                user_mag_ids = c.execute(text("SELECT magazzino_id FROM operatori_magazzini WHERE user_id = :uid"), {"uid": uid}).scalars().all()
                if not user_mag_ids:
                    return 0
                from sqlalchemy import bindparam
                stmt = text("SELECT COUNT(*) FROM trasferimenti WHERE stato = 'in_consegna' AND magazzino_dest_id IN :mids").bindparams(bindparam("mids", expanding=True))
                return c.execute(stmt, {"mids": list(user_mag_ids)}).scalar() or 0
    except Exception:
        pass
    return 0

templates.env.globals["get_pending_requests_count"] = get_pending_requests_count
templates.env.globals["get_incoming_transfers_count"] = get_incoming_transfers_count
templates.env.globals["user_has_tag_dec"] = user_has_tag_dec
templates.env.globals["user_has_tag_amministrazione"] = user_has_tag_amministrazione
templates.env.globals["user_can_access_contratti"] = contratti.user_can_access_contratti
templates.env.globals["user_can_manage_fornitori"] = user_can_manage_fornitori
templates.env.globals["user_has_tag_reperibile"] = user_has_tag_reperibile
templates.env.globals["user_has_tag_rep_admin"] = user_has_tag_rep_admin
templates.env.globals["user_is_train_manager"] = user_is_train_manager
templates.env.globals["cfg"] = CFG


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(os.path.join(LOG_DIR, "app_events.log"), "a", encoding="utf-8") as f:
            f.write(f"\n[{now}] ERRORE 500 su {request.url.path}:\n")
            f.write(traceback.format_exc() + "\n")
    except Exception:
        pass
    return HTMLResponse("<h1>500 Internal Server Error</h1><p>Si è verificato un errore imprevisto sul server. Controlla il file <b>logs/app_events.log</b> per visualizzare i dettagli tecnici.</p>", status_code=500)

app.include_router(auth.router)
app.include_router(magazzini.router)
app.include_router(automezzi.router)
app.include_router(presenze.router)
app.include_router(fornitori.router)
app.include_router(contratti.router)
app.include_router(formazione.router)

TABLE_CATEGORIES = {
    # Ticketing
    "tickets": ("Ticketing", "primary"),
    "ticket_notes": ("Ticketing", "primary"),
    "ticket_materiali": ("Ticketing", "primary"),
    "argomenti": ("Ticketing", "primary"),
    
    # Magazzino & Logistica
    "magazzini": ("Magazzino", "warning"),
    "materiali": ("Magazzino", "warning"),
    "giacenze": ("Magazzino", "warning"),
    "movimenti_magazzino": ("Magazzino", "warning"),
    "richieste_materiale": ("Magazzino", "warning"),
    "trasferimenti": ("Magazzino", "warning"),
    "consegne_programmate": ("Magazzino", "warning"),
    "categorie": ("Magazzino", "warning"),
    "operatori_magazzini": ("Magazzino", "warning"),
    
    # Presenze & Assenze
    "presenze": ("HR & Presenze", "info"),
    "assenze": ("HR & Presenze", "info"),
    "festivita": ("HR & Presenze", "info"),
    
    # Automezzi
    "automezzi": ("Automezzi", "success"),
    "marche_automezzi": ("Automezzi", "success"),
    "viaggi_automezzi": ("Automezzi", "success"),
    "manutenzioni_automezzi": ("Automezzi", "success"),
    "rifornimenti": ("Automezzi", "success"),
    "registro_km_automezzi": ("Automezzi", "success"),
    "tipi_manutenzione": ("Automezzi", "success"),
    "automezzi_tipi_manutenzione": ("Automezzi", "success"),
    "tag_automezzi": ("Automezzi", "success"),
    "automezzi_tag": ("Automezzi", "success"),
    
    # Contratti & Fornitori
    "contratti": ("Contratti", "danger"),
    "contratti_moduli": ("Contratti", "danger"),
    "fornitori": ("Fornitori", "danger"),
    "fornitori_contatti": ("Fornitori", "danger"),
    "servizi_fornitori": ("Fornitori", "danger"),
    
    # Struttura, Utenze & Sistema
    "users": ("Utenze & Accessi", "secondary"),
    "user_roles": ("Utenze & Accessi", "secondary"),
    "ruoli": ("Utenze & Accessi", "secondary"),
    "reparti": ("Organizzazione", "secondary"),
    "servizi": ("Organizzazione", "secondary"),
    "sedi": ("Organizzazione", "secondary"),
    "comuni": ("Organizzazione", "secondary"),
    "tag_operatori": ("Utenze & Accessi", "secondary"),
    "operatori_tag": ("Utenze & Accessi", "secondary"),
    "operatori_servizi": ("Utenze & Accessi", "secondary"),
    "avvisi": ("Sistema", "dark"),
    "cron_history": ("Sistema", "dark")
}

def format_bytes_metric(size_bytes: float) -> str:
    if size_bytes < 1024:
        return f"{size_bytes:.0f} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.2f} MB"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"

def get_db_tables_occupancy(conn) -> dict:
    tables = []
    totale_record = 0
    totale_bytes = 0
    
    # 1. Caso MySQL / MariaDB
    if DB_DRIVER.startswith("mysql"):
        try:
            db_name_q = conn.execute(text("SELECT DATABASE()")).scalar() or ""
            rows = conn.execute(text("""
                SELECT 
                    table_name AS name,
                    COALESCE(table_rows, 0) AS rows_approx,
                    COALESCE(data_length, 0) AS data_bytes,
                    COALESCE(index_length, 0) AS index_bytes,
                    (COALESCE(data_length, 0) + COALESCE(index_length, 0)) AS total_bytes
                FROM information_schema.TABLES
                WHERE table_schema = :dbname AND table_type = 'BASE TABLE'
                ORDER BY (COALESCE(data_length, 0) + COALESCE(index_length, 0)) DESC, table_name ASC
            """), {"dbname": db_name_q}).mappings().all()

            for r in rows:
                t_name = r["name"]
                try:
                    t_rows = conn.execute(text(f"SELECT COUNT(*) FROM `{t_name}`")).scalar() or 0
                except Exception:
                    t_rows = int(r["rows_approx"] or 0)
                
                t_bytes = int(r["total_bytes"] or 0)
                totale_record += t_rows
                totale_bytes += t_bytes

                cat_info = TABLE_CATEGORIES.get(t_name, ("Database", "secondary"))
                tables.append({
                    "name": t_name,
                    "rows": t_rows,
                    "bytes": t_bytes,
                    "size_formatted": format_bytes_metric(t_bytes),
                    "category": cat_info[0],
                    "cat_color": cat_info[1],
                    "percentuale": 0.0
                })
        except Exception as e:
            print("[DB STATS MYSQL ERROR]", e)

    # 2. Caso PostgreSQL
    elif DB_DRIVER.startswith("postgres"):
        try:
            rows = conn.execute(text("""
                SELECT 
                    relname AS name,
                    n_live_tup AS rows_approx,
                    pg_total_relation_size(relid) AS total_bytes
                FROM pg_stat_user_tables
                ORDER BY pg_total_relation_size(relid) DESC
            """)).mappings().all()

            for r in rows:
                t_name = r["name"]
                try:
                    t_rows = conn.execute(text(f'SELECT COUNT(*) FROM "{t_name}"')).scalar() or 0
                except Exception:
                    t_rows = int(r["rows_approx"] or 0)
                t_bytes = int(r["total_bytes"] or 0)
                totale_record += t_rows
                totale_bytes += t_bytes
                cat_info = TABLE_CATEGORIES.get(t_name, ("Database", "secondary"))
                tables.append({
                    "name": t_name,
                    "rows": t_rows,
                    "bytes": t_bytes,
                    "size_formatted": format_bytes_metric(t_bytes),
                    "category": cat_info[0],
                    "cat_color": cat_info[1],
                    "percentuale": 0.0
                })
        except Exception as e:
            print("[DB STATS PG ERROR]", e)

    # 3. Caso SQLite (Predefinito)
    else:
        try:
            db_path = os.path.join(BASE_DIR, "troubletick.db")
            file_size = os.path.getsize(db_path) if os.path.exists(db_path) else 0
            
            tbl_rows = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")).scalars().all()
            
            has_dbstat = False
            dbstat_map = {}
            try:
                dbstat_rows = conn.execute(text("SELECT name, sum(pgsize) as total_size FROM dbstat GROUP BY name")).mappings().all()
                for d in dbstat_rows:
                    dbstat_map[d["name"]] = int(d["total_size"] or 0)
                has_dbstat = len(dbstat_map) > 0
            except Exception:
                has_dbstat = False

            raw_tables = []
            for t_name in tbl_rows:
                try:
                    t_rows = conn.execute(text(f"SELECT COUNT(*) FROM [{t_name}]")).scalar() or 0
                except Exception:
                    t_rows = 0
                
                if has_dbstat and t_name in dbstat_map:
                    t_bytes = dbstat_map[t_name]
                else:
                    try:
                        col_count = len(conn.execute(text(f"PRAGMA table_info([{t_name}])")).all())
                    except Exception:
                        col_count = 6
                    t_bytes = (t_rows * col_count * 64)
                    if t_rows > 0:
                        t_bytes = max(t_bytes, 4096)
                    else:
                        t_bytes = 1024

                totale_record += t_rows
                raw_tables.append({
                    "name": t_name,
                    "rows": t_rows,
                    "bytes": t_bytes
                })
            
            if file_size > 0 and not has_dbstat:
                calc_sum = sum(t["bytes"] for t in raw_tables) or 1
                for t in raw_tables:
                    proportioned_bytes = int((t["bytes"] / calc_sum) * file_size)
                    t["bytes"] = max(proportioned_bytes, 512 if t["rows"] == 0 else 4096)
                totale_bytes = file_size
            else:
                totale_bytes = sum(t["bytes"] for t in raw_tables)

            for t in raw_tables:
                cat_info = TABLE_CATEGORIES.get(t["name"], ("Database", "secondary"))
                tables.append({
                    "name": t["name"],
                    "rows": t["rows"],
                    "bytes": t["bytes"],
                    "size_formatted": format_bytes_metric(t["bytes"]),
                    "category": cat_info[0],
                    "cat_color": cat_info[1],
                    "percentuale": 0.0
                })
        except Exception as e:
            print("[DB STATS SQLITE ERROR]", e)

    tables.sort(key=lambda x: (x["bytes"], x["rows"]), reverse=True)
    for t in tables:
        t["percentuale"] = (t["bytes"] / totale_bytes * 100) if totale_bytes > 0 else 0.0

    return {
        "tables": tables,
        "totale_tabelle": len(tables),
        "totale_record": totale_record,
        "totale_bytes": totale_bytes,
        "totale_size_formatted": format_bytes_metric(totale_bytes),
        "db_type": DB_TYPE
    }

def get_active_reperibilita(conn, current_dt: datetime = None) -> list:
    """
    Restituisce la lista dei reparti con Reperibilità h24 attualmente attiva
    in base alle fasce dei turni feriali e festivi configurati nel reparto,
    con i relativi servizi coperti e i reperibili di turno (nome, telefono, fascia oraria).
    """
    if current_dt is None:
        current_dt = datetime.now()

    today_date = current_dt.date()
    yesterday_date = today_date - timedelta(days=1)

    # Recupera tutte le date festive dal DB
    fest_rows = conn.execute(text("SELECT data FROM festivita WHERE comune_id IS NULL OR comune_id = 0")).mappings().all()
    festivita_dates = {r["data"] for r in fest_rows}

    def is_date_festivo(d):
        return (d.weekday() in (5, 6)) or (d.strftime("%Y-%m-%d") in festivita_dates)

    today_is_festivo = is_date_festivo(today_date)
    yesterday_is_festivo = is_date_festivo(yesterday_date)

    reparti_rep = conn.execute(text("""
        SELECT reparto_id, nome, reperibilita_orario_inizio, reperibilita_festivo_inizio 
        FROM reparti 
        WHERE reperibilita_h24 = 1 
        ORDER BY nome
    """)).mappings().all()

    active_reparti = []
    for r in reparti_rep:
        rid = r["reparto_id"]
        # Carica turni per questo reparto
        turni_rows = conn.execute(text("""
            SELECT tipo_giorno, ordine_turno, durata_ore 
            FROM reparti_reperibilita_turni 
            WHERE reparto_id = :rid 
            ORDER BY tipo_giorno, ordine_turno
        """), {"rid": rid}).mappings().all()

        feriali_turni = [t for t in turni_rows if t["tipo_giorno"] == "feriale"]
        festivi_turni = [t for t in turni_rows if t["tipo_giorno"] == "festivo"]

        is_active = False
        active_session_date = today_date
        active_session_start_dt = None
        active_session_is_festivo = today_is_festivo
        active_session_turni = []
        active_session_start_str = ""

        # Verifica Finestra 1: Turni partiti OGGI
        start_time_str = (r["reperibilita_festivo_inizio"] or "08:00") if today_is_festivo else (r["reperibilita_orario_inizio"] or "18:00")
        active_turni = festivi_turni if today_is_festivo else feriali_turni

        try:
            h_part, m_part = map(int, (start_time_str or "18:00").split(":")[:2])
        except Exception:
            h_part, m_part = (8, 0) if today_is_festivo else (18, 0)
        start_dt = datetime(today_date.year, today_date.month, today_date.day, h_part, m_part)

        if active_turni:
            total_durata = sum(float(t["durata_ore"]) for t in active_turni if t["durata_ore"] is not None)
            end_dt = start_dt + timedelta(hours=total_durata)
            if start_dt <= current_dt < end_dt:
                is_active = True
                active_session_date = today_date
                active_session_start_dt = start_dt
                active_session_is_festivo = today_is_festivo
                active_session_turni = active_turni
                active_session_start_str = start_time_str
        else:
            # Fallback se nessun turno è ancora configurato
            if today_is_festivo:
                is_active = True
                active_session_date = today_date
                active_session_start_dt = start_dt
                active_session_is_festivo = today_is_festivo
                active_session_turni = []
                active_session_start_str = start_time_str
            elif current_dt >= start_dt:
                is_active = True
                active_session_date = today_date
                active_session_start_dt = start_dt
                active_session_is_festivo = today_is_festivo
                active_session_turni = []
                active_session_start_str = start_time_str

        # Verifica Finestra 2: Turni partiti IERI (che possono coprire dopo la mezzanotte fino a stamattina)
        if not is_active:
            y_start_time_str = (r["reperibilita_festivo_inizio"] or "08:00") if yesterday_is_festivo else (r["reperibilita_orario_inizio"] or "18:00")
            y_active_turni = festivi_turni if yesterday_is_festivo else feriali_turni
            try:
                yh, ym = map(int, (y_start_time_str or "18:00").split(":")[:2])
            except Exception:
                yh, ym = (8, 0) if yesterday_is_festivo else (18, 0)
            y_start_dt = datetime(yesterday_date.year, yesterday_date.month, yesterday_date.day, yh, ym)

            if y_active_turni:
                y_total_durata = sum(float(t["durata_ore"]) for t in y_active_turni if t["durata_ore"] is not None)
                y_end_dt = y_start_dt + timedelta(hours=y_total_durata)
                if y_start_dt <= current_dt < y_end_dt:
                    is_active = True
                    active_session_date = yesterday_date
                    active_session_start_dt = y_start_dt
                    active_session_is_festivo = yesterday_is_festivo
                    active_session_turni = y_active_turni
                    active_session_start_str = y_start_time_str
            else:
                y_dur = 24.0 if yesterday_is_festivo else 14.0
                y_end_dt = y_start_dt + timedelta(hours=y_dur)
                if y_start_dt <= current_dt < y_end_dt:
                    is_active = True
                    active_session_date = yesterday_date
                    active_session_start_dt = y_start_dt
                    active_session_is_festivo = yesterday_is_festivo
                    active_session_turni = []
                    active_session_start_str = y_start_time_str

        if is_active:
            servizi_rep = conn.execute(text("""
                SELECT servizio_id, descrizione, descrizione_lunga, note 
                FROM servizi 
                WHERE reparto_id = :rid AND reperibilita_h24 = 1 
                ORDER BY descrizione
            """), {"rid": rid}).mappings().all()

            turni_dettaglio = []
            reperibili_in_servizio = []

            if active_session_turni:
                cur_t_start = active_session_start_dt
                for t_cfg in active_session_turni:
                    ord_t = t_cfg["ordine_turno"]
                    dur = float(t_cfg["durata_ore"] or 6.0)
                    t_end = cur_t_start + timedelta(hours=dur)
                    is_current_shift = (cur_t_start <= current_dt < t_end)

                    s_str = cur_t_start.strftime("%H:%M")
                    e_str = t_end.strftime("%H:%M")
                    days_diff = (t_end.date() - cur_t_start.date()).days
                    fascia_disp = f"{s_str} - {e_str}" if days_diff == 0 else f"{s_str} - {e_str} (+{days_diff}g)"

                    # Recupera operatori assegnati a questo turno
                    ops_raw = conn.execute(text("""
                        SELECT u.user_id, u.nome, u.cognome, u.telefono, u.email, u.username
                        FROM reperibilita_assegnazioni ra
                        JOIN users u ON ra.user_id = u.user_id
                        WHERE ra.reparto_id = :rid 
                          AND ra.data = :d 
                          AND ra.ordine_turno = :ord
                        ORDER BY u.cognome, u.nome
                    """), {"rid": rid, "d": active_session_date.isoformat(), "ord": ord_t}).mappings().all()

                    ops_list = []
                    for op in ops_raw:
                        op_dict = {
                            "user_id": op["user_id"],
                            "nome": op["nome"],
                            "cognome": op["cognome"],
                            "nome_completo": f"{op['nome'] or ''} {op['cognome'] or ''}".strip() or op["username"],
                            "telefono": (op["telefono"] or "").strip(),
                            "email": (op["email"] or "").strip(),
                            "fascia_oraria": fascia_disp,
                            "ordine_turno": ord_t,
                            "is_in_servizio_adesso": is_current_shift
                        }
                        ops_list.append(op_dict)
                        if is_current_shift:
                            reperibili_in_servizio.append(op_dict)

                    turni_dettaglio.append({
                        "ordine_turno": ord_t,
                        "durata_ore": dur,
                        "fascia_oraria": fascia_disp,
                        "is_current_shift": is_current_shift,
                        "operatori": ops_list
                    })
                    cur_t_start = t_end
            else:
                ops_raw = conn.execute(text("""
                    SELECT u.user_id, u.nome, u.cognome, u.telefono, u.email, u.username, ra.ordine_turno
                    FROM reperibilita_assegnazioni ra
                    JOIN users u ON ra.user_id = u.user_id
                    WHERE ra.reparto_id = :rid AND ra.data = :d
                    ORDER BY ra.ordine_turno, u.cognome, u.nome
                """), {"rid": rid, "d": active_session_date.isoformat()}).mappings().all()

                fascia_disp = f"dalle {active_session_start_str or '18:00'}"
                ops_list = []
                for op in ops_raw:
                    op_dict = {
                        "user_id": op["user_id"],
                        "nome": op["nome"],
                        "cognome": op["cognome"],
                        "nome_completo": f"{op['nome'] or ''} {op['cognome'] or ''}".strip() or op["username"],
                        "telefono": (op["telefono"] or "").strip(),
                        "email": (op["email"] or "").strip(),
                        "fascia_oraria": fascia_disp,
                        "ordine_turno": op.get("ordine_turno") or 1,
                        "is_in_servizio_adesso": True
                    }
                    ops_list.append(op_dict)
                    reperibili_in_servizio.append(op_dict)

                turni_dettaglio.append({
                    "ordine_turno": 1,
                    "durata_ore": 12.0,
                    "fascia_oraria": fascia_disp,
                    "is_current_shift": True,
                    "operatori": ops_list
                })

            active_reparti.append({
                "reparto_id": rid,
                "reparto_nome": r["nome"],
                "orario_inizio": active_session_start_str,
                "is_festivo": active_session_is_festivo,
                "data_sessione": active_session_date.strftime("%d/%m/%Y"),
                "servizi": [dict(s) for s in servizi_rep],
                "turni": turni_dettaglio,
                "reperibili_in_servizio": reperibili_in_servizio
            })

    return active_reparti


def _build_reperibilita_schedule(start_time_str: str, turni_rows: list, default_durata: float = 14.0) -> dict:
    """
    Calcola la fascia complessiva e il dettaglio dei turni di reperibilità
    a partire dall'orario di inizio e dall'elenco dei turni configurati.
    """
    try:
        h_part, m_part = map(int, (start_time_str or "18:00").strip().split(":")[:2])
    except Exception:
        h_part, m_part = (8, 0) if default_durata >= 20.0 else (18, 0)

    base_dt = datetime(2000, 1, 1, h_part, m_part)
    slots = []
    cur_dt = base_dt

    if turni_rows:
        for t in turni_rows:
            dur = float(t["durata_ore"] if t["durata_ore"] is not None else 6.0)
            end_dt = cur_dt + timedelta(hours=dur)
            days_diff = (end_dt.date() - base_dt.date()).days
            s_days = (cur_dt.date() - base_dt.date()).days
            s_str = cur_dt.strftime("%H:%M") + (f" (+{s_days}g)" if s_days > 0 else "")
            e_str = end_dt.strftime("%H:%M") + (f" (+{days_diff}g)" if days_diff > 0 else "")
            slots.append({
                "ordine_turno": t["ordine_turno"],
                "durata_ore": int(dur) if dur.is_integer() else dur,
                "fascia_oraria": f"{s_str} - {e_str}",
            })
            cur_dt = end_dt
        total_dur = sum(float(t["durata_ore"] or 0.0) for t in turni_rows)
        final_dt = base_dt + timedelta(hours=total_dur)
        tot_days = (final_dt.date() - base_dt.date()).days
        fascia_totale = f"{base_dt.strftime('%H:%M')} - {final_dt.strftime('%H:%M')}" + (f" (+{tot_days}g)" if tot_days > 0 else "")
        return {
            "fascia_totale": fascia_totale,
            "ore_totali": int(total_dur) if total_dur.is_integer() else total_dur,
            "turni": slots,
            "ha_turni_configurati": True,
        }

    final_dt = base_dt + timedelta(hours=default_durata)
    tot_days = (final_dt.date() - base_dt.date()).days
    fascia_totale = f"{base_dt.strftime('%H:%M')} - {final_dt.strftime('%H:%M')}" + (f" (+{tot_days}g)" if tot_days > 0 else "")
    return {
        "fascia_totale": fascia_totale,
        "ore_totali": int(default_durata) if float(default_durata).is_integer() else default_durata,
        "turni": [],
        "ha_turni_configurati": False,
    }


@app.get("/info-reperibilita", response_class=HTMLResponse)
def info_reperibilita(r: Request):
    """
    Pagina informativa pubblica (accessibile anche agli utenti autenticati) sul servizio
    di reperibilità H24: elenca reparti, servizi coperti, orari feriali/festivi,
    avvisi attivi sui servizi in reperibilità e, se in corso, orari del turno e
    riferimenti del reperibile (con presa visione obbligatoria in caso di avvisi attivi).
    """
    user = r.session.get("user")
    now_dt = datetime.now()
    now_sql = now_dt.strftime("%Y-%m-%d %H:%M:%S")

    with engine.connect() as c:
        active_list = get_active_reperibilita(c, now_dt)
        active_by_rep = {ar["reparto_id"]: ar for ar in active_list}

        reparti_rows = c.execute(text("""
            SELECT reparto_id, nome, descrizione,
                   reperibilita_orario_inizio, reperibilita_festivo_inizio, reperibilita_note
            FROM reparti
            WHERE reperibilita_h24 = 1
            ORDER BY nome
        """)).mappings().all()

        avvisi_rep_rows = c.execute(text("""
            SELECT a.*, s.descrizione AS servizio_desc, s.reparto_id, r.nome AS reparto_nome
            FROM avvisi a
            JOIN servizi s ON a.servizio_id = s.servizio_id
            JOIN reparti r ON s.reparto_id = r.reparto_id
            WHERE s.reperibilita_h24 = 1
              AND (a.data_inizio IS NULL OR a.data_inizio = '' OR a.data_inizio <= :now)
              AND (a.data_fine IS NULL OR a.data_fine = '' OR a.data_fine >= :now)
            ORDER BY
              CASE a.gravita WHEN 'danger' THEN 1 WHEN 'warning' THEN 2 ELSE 3 END,
              a.creato_il DESC
        """), {"now": now_sql}).mappings().all()

        avvisi_reperibilita = [dict(a) for a in avvisi_rep_rows]
        avvisi_servizio_ids = {a["servizio_id"] for a in avvisi_reperibilita if a.get("servizio_id")}

        reparti_info = []
        for rep in reparti_rows:
            rid = rep["reparto_id"]
            turni_rows = c.execute(text("""
                SELECT tipo_giorno, ordine_turno, durata_ore
                FROM reparti_reperibilita_turni
                WHERE reparto_id = :rid
                ORDER BY tipo_giorno, ordine_turno
            """), {"rid": rid}).mappings().all()

            feriali_raw = [t for t in turni_rows if t["tipo_giorno"] == "feriale"]
            festivi_raw = [t for t in turni_rows if t["tipo_giorno"] == "festivo"]

            servizi_rep = c.execute(text("""
                SELECT servizio_id, descrizione, descrizione_lunga, note
                FROM servizi
                WHERE reparto_id = :rid AND reperibilita_h24 = 1
                ORDER BY descrizione
            """), {"rid": rid}).mappings().all()

            orario_fer = rep["reperibilita_orario_inizio"] or "18:00"
            orario_fest = rep["reperibilita_festivo_inizio"] or "08:00"

            reparti_info.append({
                "reparto_id": rid,
                "nome": rep["nome"],
                "descrizione": rep["descrizione"],
                "note": rep["reperibilita_note"],
                "orario_feriale_inizio": orario_fer,
                "orario_festivo_inizio": orario_fest,
                "schedule_feriale": _build_reperibilita_schedule(orario_fer, feriali_raw, 14.0),
                "schedule_festivo": _build_reperibilita_schedule(orario_fest, festivi_raw, 24.0),
                "servizi": [
                    {**dict(s), "has_avviso": s["servizio_id"] in avvisi_servizio_ids}
                    for s in servizi_rep
                ],
                "attiva_ora": rid in active_by_rep,
                "sessione_attiva": active_by_rep.get(rid),
            })

    richiede_presa_visione = bool(avvisi_reperibilita and active_list)

    return templates.TemplateResponse(r, "info_reperibilita.html", {
        "request": r,
        "cfg": CFG,
        "user": user,
        "now_str": now_dt.strftime("%d/%m/%Y %H:%M"),
        "reparti_info": reparti_info,
        "reperibilita_attiva": active_list,
        "avvisi_reperibilita": avvisi_reperibilita,
        "richiede_presa_visione": richiede_presa_visione,
    })


@app.get("/", response_class=HTMLResponse)
def home(r: Request):
    user = r.session.get("user")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with engine.connect() as c:
        avvisi = c.execute(text("""
            SELECT a.*, s.descrizione as servizio_desc
            FROM avvisi a
            LEFT JOIN servizi s ON a.servizio_id = s.servizio_id
            WHERE (a.data_inizio IS NULL OR a.data_inizio <= :now)
              AND (a.data_fine IS NULL OR a.data_fine >= :now)
            ORDER BY 
              CASE a.gravita WHEN 'danger' THEN 1 WHEN 'warning' THEN 2 ELSE 3 END, 
              a.creato_il DESC
        """), {"now": now}).mappings().all()
        
        if not user:
            reperibilita_attiva = get_active_reperibilita(c) if CFG.get("reperibilita_messaggi_home", True) else []
            return templates.TemplateResponse(r, "home.html", {
                "request": r, "cfg": CFG, "avvisi": avvisi, "user": user,
                "reperibilita_attiva": reperibilita_attiva
            })
        
        ruolo = user.get("ruolo")
        uid = user.get("id")
        
        if ruolo == "admin":
            total_open_tickets = c.execute(text("SELECT COUNT(*) FROM tickets WHERE stato != 'chiusa'")).scalar() or 0
            pending_operators = get_operators_count(user)
            pending_users = get_users_count(user)
            pending_requests = get_pending_requests_count(user)
            total_vehicles = c.execute(text("SELECT COUNT(*) FROM automezzi")).scalar() or 0
            low_stock_materials = c.execute(text("""
                SELECT COUNT(*) FROM materiali m 
                WHERE m.soglia_attenzione > 0 
                  AND (SELECT COALESCE(SUM(g.quantita), 0) FROM giacenze g WHERE g.materiale_id = m.materiale_id) <= m.soglia_attenzione
            """)).scalar() or 0
            stats = {
                "total_open_tickets": total_open_tickets,
                "pending_operators": pending_operators,
                "pending_users": pending_users,
                "pending_requests": pending_requests,
                "total_vehicles": total_vehicles,
                "low_stock_materials": low_stock_materials
            }
            db_occupancy = get_db_tables_occupancy(c)
            return templates.TemplateResponse(r, "home_admin.html", {
                "request": r, 
                "cfg": CFG, 
                "avvisi": avvisi, 
                "user": user, 
                "stats": stats,
                "db_occupancy": db_occupancy
            })
            
        elif ruolo == "magazziniere":
            return RedirectResponse(url="/magazzini", status_code=303)

        elif ruolo == "responsabile":
            rep_id = user.get("reparto_id")
            reparto_nome = c.execute(text("SELECT nome FROM reparti WHERE reparto_id = :rep_id"), {"rep_id": rep_id}).scalar() or "N/D"
            reparto_open_tickets = c.execute(text("SELECT COUNT(*) FROM tickets WHERE reparto_id = :rep_id AND stato != 'chiusa'"), {"rep_id": rep_id}).scalar() or 0
            reparto_pending_requests = c.execute(text("""
                SELECT COUNT(*) FROM richieste_materiale rm 
                JOIN magazzini m ON rm.magazzino_id = m.magazzino_id 
                WHERE m.reparto_id = :rep_id AND rm.stato NOT IN ('evasa', 'annullata')
            """), {"rep_id": rep_id}).scalar() or 0
            reparto_pending_ops = get_operators_count(user)
            reparto_active_ops = c.execute(text("SELECT COUNT(*) FROM users WHERE reparto_id = :rep_id AND attivo = 1 AND ruolo != 'normale'"), {"rep_id": rep_id}).scalar() or 0
            reparto_services = c.execute(text("SELECT servizio_id, descrizione FROM servizi WHERE reparto_id = :rep_id ORDER BY descrizione"), {"rep_id": rep_id}).mappings().all()
            stats = {
                "reparto_nome": reparto_nome,
                "reparto_open_tickets": reparto_open_tickets,
                "reparto_pending_requests": reparto_pending_requests,
                "reparto_pending_ops": reparto_pending_ops,
                "reparto_active_ops": reparto_active_ops,
                "reparto_services": reparto_services
            }
            return templates.TemplateResponse(r, "home_responsabile.html", {
                "request": r, "cfg": CFG, "avvisi": avvisi, "user": user, "stats": stats
            })
            
        elif ruolo in ("assistenza", "amministrativo"):
            uid = user.get("id")
            operator_tickets_open = c.execute(text("""
                SELECT COUNT(*) FROM tickets 
                WHERE stato != 'chiusa' 
                  AND servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid)
            """), {"uid": uid}).scalar() or 0
            operator_tickets_new = c.execute(text("""
                SELECT COUNT(*) FROM tickets 
                WHERE stato = 'nuova' 
                  AND servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid)
            """), {"uid": uid}).scalar() or 0
            operator_pending_requests = get_pending_requests_count(user)
            operator_recent_tickets = c.execute(text("""
                SELECT t.*, s.descrizione as servizio_desc, r.nome as reparto_nome
                FROM tickets t
                LEFT JOIN servizi s ON t.servizio_id = s.servizio_id
                LEFT JOIN reparti r ON t.reparto_id = r.reparto_id
                WHERE t.stato != 'chiusa'
                  AND t.servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid)
                ORDER BY 
                  CASE t.priorita WHEN 'alta' THEN 1 WHEN 'media' THEN 2 ELSE 3 END, 
                  t.creato_il DESC
                LIMIT 5
            """), {"uid": uid}).mappings().all()
            operator_services = c.execute(text("""
                SELECT s.descrizione 
                FROM servizi s 
                JOIN operatori_servizi os ON s.servizio_id = os.servizio_id 
                WHERE os.user_id = :uid
                ORDER BY s.descrizione
            """), {"uid": uid}).scalars().all()
            stats = {
                "operator_tickets_open": operator_tickets_open,
                "operator_tickets_new": operator_tickets_new,
                "operator_pending_requests": operator_pending_requests,
                "operator_recent_tickets": operator_recent_tickets,
                "operator_services": operator_services
            }

            # Vehicle bookings for support operator
            operator_prenotazioni = c.execute(text("""
                SELECT v.*, v.ora_riconsegna_prevista as ora_arrivo_presunta,
                       a.targa, m.nome as marca_nome, a.modello, a.km_attuali as auto_km_attuali,
                       a.posizione_parcheggio as auto_posizione_parcheggio,
                       s_att.nome as auto_sede_attuale_nome,
                       sp.nome as sede_partenza_nome, sa.nome as sede_arrivo_nome
                FROM viaggi_automezzi v 
                JOIN automezzi a ON v.automezzo_id = a.automezzo_id 
                JOIN marche_automezzi m ON a.marca_id = m.marca_id
                LEFT JOIN sedi s_att ON COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0)) = s_att.sede_id
                LEFT JOIN sedi sp ON v.sede_partenza_id = sp.sede_id
                LEFT JOIN sedi sa ON v.sede_arrivo_id = sa.sede_id
                WHERE v.user_id = :uid AND v.ora_arrivo IS NULL
                ORDER BY v.data_viaggio DESC, v.ora_partenza DESC
            """), {"uid": uid}).mappings().all()
            all_sedi = c.execute(text("SELECT sede_id, nome FROM sedi ORDER BY nome")).mappings().all()
            stats["operator_prenotazioni"] = operator_prenotazioni
            stats["all_sedi"] = all_sedi

            return templates.TemplateResponse(r, "home_assistenza.html", {
                "request": r, "cfg": CFG, "avvisi": avvisi, "user": user, "stats": stats
            })
            
        elif ruolo in ("fleet_manager", "global_fleet_manager"):
            today_str = datetime.now().strftime("%Y-%m-%d")

            if ruolo == "fleet_manager":
                user_rep_id = c.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": uid}).scalar()
            else:
                user_rep_id = None
                
            if user_rep_id is not None and user_rep_id > 0:
                fleet_total = c.execute(text("""
                    SELECT COUNT(*) FROM automezzi 
                    WHERE reparto_assegnato_id = :rep OR reparto_assegnato_id IS NULL OR reparto_assegnato_id = 0
                """), {"rep": user_rep_id}).scalar() or 0

                fleet_maintenance = c.execute(text("""
                    SELECT COUNT(*) FROM automezzi 
                    WHERE stato = 'In Manutenzione' 
                      AND (reparto_assegnato_id = :rep OR reparto_assegnato_id IS NULL OR reparto_assegnato_id = 0)
                """), {"rep": user_rep_id}).scalar() or 0

                fleet_in_use = c.execute(text("""
                    SELECT COUNT(DISTINCT a.automezzo_id)
                    FROM automezzi a
                    LEFT JOIN viaggi_automezzi v ON a.automezzo_id = v.automezzo_id 
                        AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '')
                        AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL)
                    WHERE (a.reparto_assegnato_id = :rep OR a.reparto_assegnato_id IS NULL OR a.reparto_assegnato_id = 0)
                      AND a.stato != 'In Manutenzione'
                      AND (a.stato = 'In Uso' OR v.viaggio_id IS NOT NULL)
                """), {"rep": user_rep_id, "today": today_str}).scalar() or 0

                fleet_available = c.execute(text("""
                    SELECT COUNT(*) FROM automezzi a
                    WHERE a.stato = 'Disponibile' 
                      AND (a.reparto_assegnato_id = :rep OR a.reparto_assegnato_id IS NULL OR a.reparto_assegnato_id = 0)
                      AND a.automezzo_id NOT IN (
                          SELECT DISTINCT v.automezzo_id 
                          FROM viaggi_automezzi v 
                          WHERE (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                            AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL)
                      )
                """), {"rep": user_rep_id, "today": today_str}).scalar() or 0

                fleet_active_maintenance = c.execute(text("""
                    SELECT COUNT(*) 
                    FROM manutenzioni_automezzi m
                    JOIN automezzi a ON m.automezzo_id = a.automezzo_id
                    WHERE (a.reparto_assegnato_id = :rep OR a.reparto_assegnato_id IS NULL OR a.reparto_assegnato_id = 0) 
                      AND (m.data_fine IS NULL OR m.data_fine = '')
                """), {"rep": user_rep_id}).scalar() or 0
                
                fleet_vehicles_list = c.execute(text("""
                    SELECT a.*, m.nome as marca_nome, s1.nome as sede_assegnata_nome, s2.nome as sede_attuale_nome, r.nome as reparto_assegnato_nome,
                           (SELECT v.viaggio_id FROM viaggi_automezzi v 
                            WHERE v.automezzo_id = a.automezzo_id 
                              AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                            ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_id,
                           (SELECT v.ora_partenza_effettiva FROM viaggi_automezzi v 
                            WHERE v.automezzo_id = a.automezzo_id 
                              AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                            ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_partenza_effettiva,
                           (SELECT v.data_viaggio FROM viaggi_automezzi v 
                            WHERE v.automezzo_id = a.automezzo_id 
                              AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                            ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_data,
                           (SELECT v.ora_partenza FROM viaggi_automezzi v 
                            WHERE v.automezzo_id = a.automezzo_id 
                              AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                            ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_ora_partenza,
                           (SELECT v.ora_riconsegna_prevista FROM viaggi_automezzi v 
                            WHERE v.automezzo_id = a.automezzo_id 
                              AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                            ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_ora_riconsegna
                    FROM automezzi a
                    JOIN marche_automezzi m ON a.marca_id = m.marca_id
                    LEFT JOIN sedi s1 ON a.sede_assegnata_id = s1.sede_id
                    LEFT JOIN sedi s2 ON a.sede_attuale_id = s2.sede_id
                    LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
                    WHERE (a.reparto_assegnato_id = :rep OR a.reparto_assegnato_id IS NULL OR a.reparto_assegnato_id = 0)
                    ORDER BY a.targa
                """), {"rep": user_rep_id, "today": today_str}).mappings().all()

                if not fleet_vehicles_list:
                    fleet_vehicles_list = c.execute(text("""
                        SELECT a.*, m.nome as marca_nome, s1.nome as sede_assegnata_nome, s2.nome as sede_attuale_nome, r.nome as reparto_assegnato_nome,
                               (SELECT v.viaggio_id FROM viaggi_automezzi v 
                                WHERE v.automezzo_id = a.automezzo_id 
                                  AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                                  AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                                ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_id,
                               (SELECT v.ora_partenza_effettiva FROM viaggi_automezzi v 
                                WHERE v.automezzo_id = a.automezzo_id 
                                  AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                                  AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                                ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_partenza_effettiva,
                               (SELECT v.data_viaggio FROM viaggi_automezzi v 
                                WHERE v.automezzo_id = a.automezzo_id 
                                  AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                                  AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                                ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_data,
                               (SELECT v.ora_partenza FROM viaggi_automezzi v 
                                WHERE v.automezzo_id = a.automezzo_id 
                                  AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                                  AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                                ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_ora_partenza,
                               (SELECT v.ora_riconsegna_prevista FROM viaggi_automezzi v 
                                WHERE v.automezzo_id = a.automezzo_id 
                                  AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                                  AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                                ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_ora_riconsegna
                        FROM automezzi a
                        JOIN marche_automezzi m ON a.marca_id = m.marca_id
                        LEFT JOIN sedi s1 ON a.sede_assegnata_id = s1.sede_id
                        LEFT JOIN sedi s2 ON a.sede_attuale_id = s2.sede_id
                        LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
                        ORDER BY a.targa
                    """), {"today": today_str}).mappings().all()

                fleet_prenotazioni_list = c.execute(text("""
                    SELECT v.*, v.ora_riconsegna_prevista as ora_arrivo_presunta,
                           a.targa, m.nome as marca_nome, a.modello,
                           a.sede_assegnata_id as auto_sede_assegnata_id,
                           s_ass.nome as auto_sede_assegnata_nome,
                           a.sede_attuale_id as auto_sede_attuale_id,
                           a.posizione_parcheggio as auto_posizione_parcheggio,
                           s_att.nome as auto_sede_attuale_nome,
                           u.nome as user_nome, u.cognome as user_cognome,
                           sp.nome as sede_partenza_nome, sa.nome as sede_arrivo_nome
                    FROM viaggi_automezzi v 
                    JOIN automezzi a ON v.automezzo_id = a.automezzo_id 
                    JOIN marche_automezzi m ON a.marca_id = m.marca_id
                    LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
                    LEFT JOIN sedi s_att ON COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0)) = s_att.sede_id
                    JOIN users u ON v.user_id = u.user_id
                    LEFT JOIN sedi sp ON v.sede_partenza_id = sp.sede_id
                    LEFT JOIN sedi sa ON v.sede_arrivo_id = sa.sede_id
                    ORDER BY v.data_viaggio DESC, v.ora_partenza DESC 
                    LIMIT 30
                """)).mappings().all()
            else:
                fleet_total = c.execute(text("SELECT COUNT(*) FROM automezzi")).scalar() or 0
                fleet_maintenance = c.execute(text("SELECT COUNT(*) FROM automezzi WHERE stato = 'In Manutenzione'")).scalar() or 0

                fleet_in_use = c.execute(text("""
                    SELECT COUNT(DISTINCT a.automezzo_id)
                    FROM automezzi a
                    LEFT JOIN viaggi_automezzi v ON a.automezzo_id = v.automezzo_id 
                        AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '')
                        AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL)
                    WHERE a.stato != 'In Manutenzione'
                      AND (a.stato = 'In Uso' OR v.viaggio_id IS NOT NULL)
                """), {"today": today_str}).scalar() or 0

                fleet_available = c.execute(text("""
                    SELECT COUNT(*) FROM automezzi a
                    WHERE a.stato = 'Disponibile' 
                      AND a.automezzo_id NOT IN (
                          SELECT DISTINCT v.automezzo_id 
                          FROM viaggi_automezzi v 
                          WHERE (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                            AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL)
                      )
                """), {"today": today_str}).scalar() or 0

                fleet_active_maintenance = c.execute(text("SELECT COUNT(*) FROM manutenzioni_automezzi WHERE data_fine IS NULL OR data_fine = ''")).scalar() or 0
                
                fleet_vehicles_list = c.execute(text("""
                    SELECT a.*, m.nome as marca_nome, s1.nome as sede_assegnata_nome, s2.nome as sede_attuale_nome, r.nome as reparto_assegnato_nome,
                           (SELECT v.viaggio_id FROM viaggi_automezzi v 
                            WHERE v.automezzo_id = a.automezzo_id 
                              AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                            ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_id,
                           (SELECT v.ora_partenza_effettiva FROM viaggi_automezzi v 
                            WHERE v.automezzo_id = a.automezzo_id 
                              AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                            ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_partenza_effettiva,
                           (SELECT v.data_viaggio FROM viaggi_automezzi v 
                            WHERE v.automezzo_id = a.automezzo_id 
                              AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                            ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_data,
                           (SELECT v.ora_partenza FROM viaggi_automezzi v 
                            WHERE v.automezzo_id = a.automezzo_id 
                              AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                            ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_ora_partenza,
                           (SELECT v.ora_riconsegna_prevista FROM viaggi_automezzi v 
                            WHERE v.automezzo_id = a.automezzo_id 
                              AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                            ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_ora_riconsegna
                    FROM automezzi a
                    JOIN marche_automezzi m ON a.marca_id = m.marca_id
                    LEFT JOIN sedi s1 ON a.sede_assegnata_id = s1.sede_id
                    LEFT JOIN sedi s2 ON a.sede_attuale_id = s2.sede_id
                    LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
                    ORDER BY a.targa
                """), {"today": today_str}).mappings().all()

                fleet_prenotazioni_list = c.execute(text("""
                    SELECT v.*, v.ora_riconsegna_prevista as ora_arrivo_presunta,
                           a.targa, m.nome as marca_nome, a.modello,
                           a.sede_assegnata_id as auto_sede_assegnata_id,
                           s_ass.nome as auto_sede_assegnata_nome,
                           a.sede_attuale_id as auto_sede_attuale_id,
                           a.posizione_parcheggio as auto_posizione_parcheggio,
                           s_att.nome as auto_sede_attuale_nome,
                           u.nome as user_nome, u.cognome as user_cognome,
                           sp.nome as sede_partenza_nome, sa.nome as sede_arrivo_nome
                    FROM viaggi_automezzi v 
                    JOIN automezzi a ON v.automezzo_id = a.automezzo_id 
                    JOIN marche_automezzi m ON a.marca_id = m.marca_id
                    LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
                    LEFT JOIN sedi s_att ON COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0)) = s_att.sede_id
                    JOIN users u ON v.user_id = u.user_id
                    LEFT JOIN sedi sp ON v.sede_partenza_id = sp.sede_id
                    LEFT JOIN sedi sa ON v.sede_arrivo_id = sa.sede_id
                    ORDER BY v.data_viaggio DESC, v.ora_partenza DESC 
                    LIMIT 30
                """)).mappings().all()

            fleet_vehicles_dicts = []
            for v in (fleet_vehicles_list or []):
                v_dict = dict(v)
                for k, val in v_dict.items():
                    if isinstance(val, (date, datetime, time)):
                        v_dict[k] = str(val)
                fleet_vehicles_dicts.append(v_dict)

            fleet_prenotazioni_dicts = []
            for p in (fleet_prenotazioni_list or []):
                p_dict = dict(p)
                for k, val in p_dict.items():
                    if isinstance(val, (date, datetime, time)):
                        p_dict[k] = str(val)

                auto_sede_ass_id = p_dict.get("auto_sede_assegnata_id")
                partenza_id = p_dict.get("sede_partenza_id")
                arrivo_id = p_dict.get("sede_arrivo_id") or partenza_id

                p_dict["sede_arrivo_nome_effettiva"] = p_dict.get("sede_arrivo_nome") or p_dict.get("sede_partenza_nome")

                partenza_diversa = bool(auto_sede_ass_id and partenza_id and int(auto_sede_ass_id) != int(partenza_id))
                arrivo_diverso = bool(auto_sede_ass_id and arrivo_id and int(auto_sede_ass_id) != int(arrivo_id))

                p_dict["partenza_diversa_da_assegnata"] = partenza_diversa
                p_dict["arrivo_diverso_da_assegnato"] = arrivo_diverso
                p_dict["fuori_sede_assegnata"] = partenza_diversa or arrivo_diverso

                fleet_prenotazioni_dicts.append(p_dict)

            # Verifica presenza messaggio di istruzioni per il carpooling
            carpooling_warning = None
            if ruolo == "fleet_manager" and user_rep_id:
                rep_row = c.execute(text("""
                    SELECT reparto_id, nome, messaggio_carpooling 
                    FROM reparti 
                    WHERE reparto_id = :rid
                """), {"rid": user_rep_id}).mappings().first()

                if not rep_row or not (rep_row.get("messaggio_carpooling") or "").strip():
                    rep_nome = rep_row.get("nome") if rep_row else "del tuo reparto"
                    carpooling_warning = {
                        "manca": True,
                        "reparto_id": user_rep_id,
                        "reparto_nome": rep_nome,
                        "messaggio": f"Non è stato ancora configurato un messaggio di istruzioni per il carpooling per il reparto <strong>{rep_nome}</strong>.",
                        "url_impostazioni": f"/admin/automezzi/impostazioni?reparto_id={user_rep_id}"
                    }
            else:
                reparti_con_veicoli_senza = c.execute(text("""
                    SELECT DISTINCT r.reparto_id, r.nome 
                    FROM reparti r
                    JOIN automezzi a ON a.reparto_assegnato_id = r.reparto_id
                    WHERE r.messaggio_carpooling IS NULL OR TRIM(r.messaggio_carpooling) = ''
                    ORDER BY r.nome
                """)).mappings().all()

                tutti_reparti_senza = c.execute(text("""
                    SELECT r.reparto_id, r.nome 
                    FROM reparti r
                    WHERE r.messaggio_carpooling IS NULL OR TRIM(r.messaggio_carpooling) = ''
                    ORDER BY r.nome
                """)).mappings().all()

                totale_reparti = c.execute(text("SELECT COUNT(*) FROM reparti")).scalar() or 0
                target_senza = reparti_con_veicoli_senza if reparti_con_veicoli_senza else tutti_reparti_senza

                if target_senza:
                    first_rep_id = target_senza[0]["reparto_id"]
                    if len(target_senza) == 1:
                        msg = f"Non è stato ancora configurato un messaggio di istruzioni per il carpooling per il reparto <strong>{target_senza[0]['nome']}</strong>."
                    elif len(target_senza) == totale_reparti and totale_reparti > 0:
                        msg = "Non è stato ancora configurato alcun messaggio di istruzioni per il carpooling nei reparti aziendali."
                    else:
                        nomi = ", ".join([f"<strong>{r['nome']}</strong>" for r in target_senza[:3]])
                        if len(target_senza) > 3:
                            nomi += f" e altri {len(target_senza) - 3}"
                        msg = f"Manca il messaggio di istruzioni per il carpooling nei seguenti reparti: {nomi}."

                    carpooling_warning = {
                        "manca": True,
                        "reparto_id": first_rep_id,
                        "reparti_mancanti": [dict(r) for r in target_senza],
                        "totale_mancanti": len(target_senza),
                        "totale_reparti": totale_reparti,
                        "messaggio": msg,
                        "url_impostazioni": f"/admin/automezzi/impostazioni?reparto_id={first_rep_id}"
                    }

            stats = {
                "fleet_total": fleet_total,
                "fleet_available": fleet_available,
                "fleet_in_use": fleet_in_use,
                "fleet_maintenance": fleet_maintenance,
                "fleet_active_maintenance": fleet_active_maintenance,
                "fleet_vehicles_list": fleet_vehicles_dicts,
                "fleet_prenotazioni_list": fleet_prenotazioni_dicts,
                "carpooling_warning": carpooling_warning
            }
            return templates.TemplateResponse(r, "home_fleet_manager.html", {
                "request": r, "cfg": CFG, "avvisi": avvisi, "user": user, "stats": stats
            })
            
        elif ruolo == "train_manager":
            totale_corsi = c.execute(text("SELECT COUNT(*) FROM corsi_formazione")).scalar() or 0
            corsi_attivi = c.execute(text("SELECT COUNT(*) FROM corsi_formazione WHERE attivo = 1")).scalar() or 0
            edizioni_programmate = c.execute(text("SELECT COUNT(*) FROM edizioni_formazione WHERE stato = 'programmata'")).scalar() or 0
            edizioni_in_corso = c.execute(text("SELECT COUNT(*) FROM edizioni_formazione WHERE stato = 'in_corso'")).scalar() or 0
            ultimi_corsi = c.execute(text("""
                SELECT c.*, (SELECT COUNT(*) FROM edizioni_formazione e WHERE e.corso_id = c.corso_id) as edizioni_count
                FROM corsi_formazione c
                ORDER BY c.creato_il DESC
                LIMIT 5
            """)).mappings().all()
            prossime_edizioni = c.execute(text("""
                SELECT e.*, c.titolo as corso_titolo, s.nome as sede_nome
                FROM edizioni_formazione e
                JOIN corsi_formazione c ON e.corso_id = c.corso_id
                LEFT JOIN sedi s ON e.sede_id = s.sede_id
                WHERE e.stato IN ('programmata', 'in_corso')
                ORDER BY e.data_inizio ASC
                LIMIT 5
            """)).mappings().all()
            stats = {
                "totale_corsi": totale_corsi,
                "corsi_attivi": corsi_attivi,
                "edizioni_programmate": edizioni_programmate,
                "edizioni_in_corso": edizioni_in_corso,
                "ultimi_corsi": ultimi_corsi,
                "prossime_edizioni": prossime_edizioni
            }
            return templates.TemplateResponse(r, "home_train_manager.html", {
                "request": r, "cfg": CFG, "avvisi": avvisi, "user": user, "stats": stats
            })
            
        else: # normale
            uid = user.get("id")
            user_email = user.get("email") or ""
            user_open_tickets = c.execute(text("SELECT COUNT(*) FROM tickets WHERE LOWER(email) = LOWER(:email) AND stato != 'chiusa'"), {"email": user_email}).scalar() or 0
            user_closed_tickets = c.execute(text("SELECT COUNT(*) FROM tickets WHERE LOWER(email) = LOWER(:email) AND stato = 'chiusa'"), {"email": user_email}).scalar() or 0
            user_pending_requests = c.execute(text("SELECT COUNT(*) FROM richieste_materiale WHERE user_id = :uid AND stato NOT IN ('evasa', 'annullata')"), {"uid": uid}).scalar() or 0
            user_recent_tickets = c.execute(text("""
                SELECT t.*, s.descrizione as servizio_desc 
                FROM tickets t
                LEFT JOIN servizi s ON t.servizio_id = s.servizio_id
                WHERE LOWER(t.email) = LOWER(:email)
                ORDER BY t.creato_il DESC
                LIMIT 5
            """), {"email": user_email}).mappings().all()
            user_recent_requests = c.execute(text("""
                SELECT rm.*, m.nome as materiale_nome, s.nome as sede_nome 
                FROM richieste_materiale rm
                JOIN materiali m ON rm.materiale_id = m.materiale_id
                JOIN sedi s ON rm.sede_dest_id = s.sede_id
                WHERE rm.user_id = :uid
                ORDER BY rm.creato_il DESC
                LIMIT 5
            """), {"uid": uid}).mappings().all()

            user_prenotazioni = c.execute(text("""
                SELECT v.*, v.ora_riconsegna_prevista as ora_arrivo_presunta,
                       a.targa, m.nome as marca_nome, a.modello, a.km_attuali as auto_km_attuali,
                       a.posizione_parcheggio as auto_posizione_parcheggio,
                       s_att.nome as auto_sede_attuale_nome,
                       sp.nome as sede_partenza_nome, sa.nome as sede_arrivo_nome
                FROM viaggi_automezzi v 
                JOIN automezzi a ON v.automezzo_id = a.automezzo_id 
                JOIN marche_automezzi m ON a.marca_id = m.marca_id
                LEFT JOIN sedi s_att ON COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0)) = s_att.sede_id
                LEFT JOIN sedi sp ON v.sede_partenza_id = sp.sede_id
                LEFT JOIN sedi sa ON v.sede_arrivo_id = sa.sede_id
                WHERE v.user_id = :uid AND v.ora_arrivo IS NULL
                ORDER BY v.data_viaggio DESC, v.ora_partenza DESC
            """), {"uid": uid}).mappings().all()
            all_sedi = c.execute(text("SELECT sede_id, nome FROM sedi ORDER BY nome")).mappings().all()

            stats = {
                "user_open_tickets": user_open_tickets,
                "user_closed_tickets": user_closed_tickets,
                "user_pending_requests": user_pending_requests,
                "user_recent_tickets": user_recent_tickets,
                "user_recent_requests": user_recent_requests,
                "user_prenotazioni": user_prenotazioni,
                "all_sedi": all_sedi
            }
            return templates.TemplateResponse(r, "home_normale.html", {
                "request": r, "cfg": CFG, "avvisi": avvisi, "user": user, "stats": stats
            })

@app.get("/new", response_class=HTMLResponse)
def new_form(r: Request, error: str = None):
    with engine.connect() as c:
        reparti = c.execute(text("SELECT reparto_id, nome FROM reparti ORDER BY nome")).mappings().all()
        reparti_dest = c.execute(text("SELECT reparto_id, nome, descrizione FROM reparti WHERE accetta_ticket = 1 ORDER BY nome")).mappings().all()
        servizi = c.execute(text("SELECT servizio_id, descrizione, descrizione_lunga, reparto_id, note FROM servizi WHERE accetta_ticket = 1 ORDER BY descrizione")).mappings().all()
        argomenti = c.execute(text("SELECT argomento_id, descrizione, descrizione_lunga, servizio_id FROM argomenti ORDER BY descrizione")).mappings().all()
        sedi = c.execute(text("""
            SELECT s.sede_id, s.nome, c.nome as comune_nome 
            FROM sedi s 
            LEFT JOIN comuni c ON s.comune_id = c.comune_id 
            ORDER BY c.nome, s.nome
        """)).mappings().all()
    return templates.TemplateResponse(r, "new_ticket.html", {"request": r, "cfg": CFG, "reparti": reparti, "reparti_dest": reparti_dest, "servizi": servizi, "argomenti": argomenti, "sedi": sedi, "error": error})

@app.post("/new")
def create_ticket(r: Request,
                  background_tasks: BackgroundTasks,
                  nominativo: str=Form(...), email: str=Form(""), telefono: str=Form(""),
                  sede: str=Form(""),
                  reparto_appartenenza: str=Form(...),
                  reparto_id: int=Form(...), servizio_id: str = Form(""),
                  argomento_id: str = Form(None),
                  descrizione: str=Form(...),
                  allegato: UploadFile = File(None)):
    if not email.strip() or not telefono.strip() or not reparto_appartenenza.strip() or not nominativo.strip() or not sede.strip() or not descrizione.strip() or not servizio_id or not str(servizio_id).strip():
        return RedirectResponse(url="/new?error=campi_obbligatori", status_code=303)
    try:
        servizio_id = int(servizio_id)
    except (ValueError, TypeError):
        return RedirectResponse(url="/new?error=campi_obbligatori", status_code=303)
    priorita = "media"
    ip = r.client.host if r.client else None
    argomento_id = int(argomento_id) if argomento_id else None
    
    allegato_filename = save_upload(allegato)

    parts = nominativo.strip().split(" ", 1)
    nome = parts[0]
    cognome = parts[1] if len(parts) > 1 else ""
    
    riferimento_parts = []
    if email: riferimento_parts.append(email)
    if telefono: riferimento_parts.append(telefono)
    riferimento = " / ".join(riferimento_parts)
    
    current_year = datetime.now().year
    with engine.begin() as c:
        while True:
            candidate = f"{random.randint(100000, 999999)}"
            # Verifica se questo codice esiste già per i ticket creati nell'anno corrente
            exists = c.execute(text("SELECT COUNT(*) FROM tickets WHERE codice_ticket = :cod AND creato_il LIKE :yp"), 
                               {"cod": candidate, "yp": f"{current_year}-%"}).scalar()
            if exists == 0:
                codice_ticket = candidate
                break
        
        rep_nome = c.execute(text("SELECT nome FROM reparti WHERE reparto_id = :rid"), {"rid": reparto_id}).scalar()
        serv_desc = "Nessun servizio specifico"
        if servizio_id:
            serv_desc = c.execute(text("SELECT descrizione FROM servizi WHERE servizio_id = :sid"), {"sid": servizio_id}).scalar()
            
        operatori_emails = []
        if servizio_id:
            operatori_emails = c.execute(text("SELECT u.email FROM users u JOIN operatori_servizi os ON u.user_id = os.user_id WHERE os.servizio_id = :sid AND u.email IS NOT NULL AND u.email != '' AND u.attivo = 1"), {"sid": servizio_id}).scalars().all()

        # Verifica se il servizio è coperto da reperibilità h24 e se siamo in orario di reperibilità
        is_in_reperibilita = False
        reperibili_emails = set()
        if servizio_id and reparto_id:
            servizio_rep_h24 = bool(c.execute(text("SELECT reperibilita_h24 FROM servizi WHERE servizio_id = :sid"), {"sid": servizio_id}).scalar())
            if servizio_rep_h24:
                active_reps = get_active_reperibilita(c)
                matching_rep = next((ar for ar in active_reps if ar["reparto_id"] == reparto_id), None)
                if matching_rep:
                    is_in_reperibilita = True
                    # 1. Tutti gli operatori del reparto con il tag 'Reperibile' o 'Rep_Admin'
                    tag_ops = c.execute(text("""
                        SELECT DISTINCT u.email
                        FROM users u
                        JOIN operatori_tag ot ON u.user_id = ot.user_id
                        JOIN tag_operatori t ON ot.tag_id = t.tag_id
                        WHERE LOWER(TRIM(t.nome)) IN ('reperibile', 'rep_admin', 'reperibili', 'reperibilità', 'reperibilita')
                          AND u.attivo = 1
                          AND u.email IS NOT NULL AND TRIM(u.email) != ''
                          AND (
                              u.reparto_id = :rid
                              OR u.reparto_id IS NULL
                              OR u.user_id IN (
                                  SELECT os.user_id FROM operatori_servizi os
                                  JOIN servizi s ON os.servizio_id = s.servizio_id
                                  WHERE s.reparto_id = :rid
                              )
                              OR (SELECT COUNT(*) FROM reparti WHERE reperibilita_h24 = 1) <= 1
                          )
                    """), {"rid": reparto_id}).scalars().all()
                    for em in tag_ops:
                        if em and em.strip():
                            reperibili_emails.add(em.strip())

                    # 2. Tutti gli operatori assegnati ai turni di reperibilità in questa sessione
                    if matching_rep.get("turni"):
                        for t_slot in matching_rep["turni"]:
                            for op in t_slot.get("operatori", []):
                                if op.get("email") and op["email"].strip():
                                    reperibili_emails.add(op["email"].strip())

        destinatari_operatori = set(e.strip() for e in operatori_emails if e and e.strip())
        if is_in_reperibilita and reperibili_emails:
            destinatari_operatori.update(reperibili_emails)

        c.execute(text("""INSERT INTO tickets (codice_ticket, nome,cognome,email,telefono,riferimento,sede,reparto_appartenenza,reparto_id,servizio_id,argomento_id,descrizione,priorita,ip,allegato)
                          VALUES (:codice, :n,:c,:e,:tel,:r,:sede,:rep_app,:rid,:sid,:arg_id,:d,:p,:ip,:all)"""),
                 {"codice": codice_ticket, "n":nome,"c":cognome,"e":email,"tel":telefono,"r":riferimento,"sede":sede,"rep_app":reparto_appartenenza.strip(),"rid":reparto_id,"sid":servizio_id,"arg_id":argomento_id,
                  "d":descrizione,"p":priorita,"ip":ip,"all":allegato_filename})
                  
    if email:
        subject = f"[{CFG.get('company_name', 'Helpdesk')}] Conferma apertura Ticket #{codice_ticket}"
        body = templates.get_template("email_ticket_new.html").render({
            "cfg": CFG,
            "nome": nome,
            "codice_ticket": codice_ticket,
            "rep_nome": rep_nome,
            "serv_desc": serv_desc,
            "descrizione": descrizione
        })
        background_tasks.add_task(send_email_async, email, subject, body, "Conferma apertura ticket")
        
    if destinatari_operatori:
        if is_in_reperibilita:
            subject_ops = f"[{CFG.get('company_name', 'Helpdesk')}] [REPERIBILITÀ] Nuovo Ticket #{codice_ticket} - {serv_desc}"
            titolo_ops = "Notifica Reperibilità: Nuovo ticket aperto durante gli orari di reperibilità"
            reason_log = "Notifica nuovo ticket reperibilita"
        else:
            subject_ops = f"[{CFG.get('company_name', 'Helpdesk')}] Nuovo Ticket #{codice_ticket} nel tuo servizio"
            titolo_ops = "Nuovo ticket assegnato al tuo servizio"
            reason_log = "Notifica nuovo ticket operatore"

        body_ops = templates.get_template("email_ticket_operatore.html").render({
            "cfg": CFG,
            "titolo": titolo_ops,
            "codice_ticket": codice_ticket,
            "nome_richiedente": f"{nome} {cognome}".strip(),
            "serv_desc": serv_desc,
            "descrizione": descrizione
        })
        for op_email in destinatari_operatori:
            background_tasks.add_task(send_email_async, op_email, subject_ops, body_ops, reason_log)

            
    url_redirect = f"/success?codice={codice_ticket}"
    if email:
        url_redirect += "&email=1"
        
    return RedirectResponse(url=url_redirect, status_code=303)

@app.get("/success", response_class=HTMLResponse)
def success(r: Request, codice: str = None, email: str = None):
    ticket_info = None
    mostra_registrazione = False
    ticket_email = None
    if codice:
        with engine.connect() as c:
            ticket_info = c.execute(text("""
                SELECT t.nome, t.cognome, t.descrizione, t.email, r.nome AS reparto_nome, s.descrizione AS servizio_desc
                FROM tickets t
                LEFT JOIN reparti r ON t.reparto_id = r.reparto_id
                LEFT JOIN servizi s ON t.servizio_id = s.servizio_id
                WHERE t.codice_ticket = :cod ORDER BY t.ticket_id DESC LIMIT 1
            """), {"cod": codice}).mappings().first()
            
            if ticket_info and ticket_info["email"]:
                ticket_email = ticket_info["email"].strip()
                email_exists = c.execute(text("SELECT COUNT(*) FROM users WHERE email = :e"), {"e": ticket_email}).scalar() or 0
                if email_exists == 0:
                    mostra_registrazione = True
            
    return templates.TemplateResponse(r, "success.html", {
        "request": r, 
        "cfg": CFG, 
        "codice": codice, 
        "email_inviata": bool(email), 
        "ticket": ticket_info, 
        "mostra_registrazione": mostra_registrazione,
        "ticket_email": ticket_email,
        "current_year": datetime.now().year
    })

@app.get("/status-ticket")
def status_ticket_form(r: Request):
    return RedirectResponse(url="/", status_code=303)

@app.post("/status-ticket")
def status_ticket_action(r: Request, anno: str = Form(...), codice: str = Form(...)):
    return RedirectResponse(url="/", status_code=303)


@app.get("/tickets", response_class=HTMLResponse)
def tickets(r: Request, reparto_id: str = None, servizio_id: str = None, stato: str = None, priorita: str = None, q: str = None, con_materiale: str = None, my_tickets: str = None, assegnati_a_me: str = None):
    if "user" not in r.session: return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user and user.get("ruolo") != "normale":
        ip = r.client.host if r.client else "Sconosciuto"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with engine.begin() as c_update:
            c_update.execute(text("UPDATE users SET ultimo_accesso = :now, ultimo_ip = :ip WHERE user_id = :uid"), {"now": now_str, "ip": ip, "uid": user.get("id")})
    with engine.connect() as c:
        # Gestione primo accesso
        is_first_load = not any(k in r.query_params for k in ["reparto_id", "servizio_id", "stato", "priorita", "q", "con_materiale", "my_tickets", "assegnati_a_me"])
        if is_first_load and user.get("ruolo") != "normale":
            my_tickets = "1"

        reparto_id = int(reparto_id) if reparto_id and str(reparto_id).isdigit() else None
        servizio_id = int(servizio_id) if servizio_id and str(servizio_id).isdigit() else None
        
        if stato is None:
            stato = "aperti"
        elif stato == "":
            stato = None
            
        priorita = priorita if priorita else None

        # Costruisci la query con filtri dinamici
        where_clauses = []
        params = {}
        
        if user.get("ruolo") != "admin":
            if user.get("ruolo") == "normale":
                where_clauses.append("LOWER(t.email) = LOWER(:user_email)")
                params["user_email"] = user.get("email") or user.get("username")
            elif user.get("ruolo") == "responsabile":
                where_clauses.append("t.reparto_id = (SELECT reparto_id FROM users WHERE user_id = :user_id)")
                params["user_id"] = user.get("id")
            elif user.get("ruolo") in ("assistenza", "amministrativo"):
                where_clauses.append("""
                    (t.reparto_id = (SELECT reparto_id FROM users WHERE user_id = :user_id) OR t.servizio_id IN (
                        SELECT servizio_id FROM operatori_servizi WHERE user_id = :user_id
                    ))
                """)
                params["user_id"] = user.get("id")

        if my_tickets == "1" and user.get("ruolo") != "normale":
            where_clauses.append("""
                t.servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid_my)
            """)
            params["uid_my"] = user.get("id")

        if assegnati_a_me == "1" and user.get("ruolo") != "normale":
            where_clauses.append("t.operatore_id = :uid_assegnato")
            params["uid_assegnato"] = user.get("id")

        if reparto_id:
            where_clauses.append("t.reparto_id = :reparto_id")
            params["reparto_id"] = reparto_id
        if servizio_id:
            where_clauses.append("t.servizio_id = :servizio_id")
            params["servizio_id"] = servizio_id
        if stato == "aperti":
            where_clauses.append("t.stato != 'chiusa'")
        elif stato:
            where_clauses.append("t.stato = :stato")
            params["stato"] = stato
        if priorita:
            where_clauses.append("t.priorita = :priorita")
            params["priorita"] = priorita
        if q:
            where_clauses.append("(t.nome LIKE :q OR t.cognome LIKE :q OR t.descrizione LIKE :q OR t.codice_ticket LIKE :q)")
            params["q"] = f"%{q}%"
        if con_materiale == "1":
            where_clauses.append("EXISTS(SELECT 1 FROM richieste_materiale rm WHERE rm.ticket_id = t.ticket_id AND rm.stato != 'annullata')")
        
        where_clause = " AND ".join(where_clauses)
        if where_clause:
            where_clause = " WHERE " + where_clause

        rows = c.execute(text(f"""
            SELECT t.ticket_id, t.codice_ticket, t.nome, t.cognome, t.riferimento, t.priorita, t.stato,
                   t.creato_il, t.ip, t.reparto_id, t.servizio_id, t.sede, t.is_test, t.operatore_id,
                   op.nome AS op_nome, op.cognome AS op_cognome, op.username AS op_username,
                   COALESCE(t.reparto_appartenenza, ra.nome, u_rep.nome) AS reparto_appartenenza_nome,
                   r.nome AS reparto_nome, s.descrizione AS servizio_desc, a.descrizione AS argomento_desc,
                   t.descrizione,
                   (SELECT COUNT(*) FROM richieste_materiale rm WHERE rm.ticket_id = t.ticket_id AND rm.stato != 'annullata') AS req_totali,
                   (SELECT COUNT(*) FROM richieste_materiale rm WHERE rm.ticket_id = t.ticket_id AND rm.stato = 'evasa') AS req_evase
              FROM tickets t
              LEFT JOIN users op ON t.operatore_id = op.user_id
              LEFT JOIN reparti r ON t.reparto_id = r.reparto_id
              LEFT JOIN reparti ra ON t.reparto_appartenenza_id = ra.reparto_id
              LEFT JOIN users u ON LOWER(t.email) = LOWER(u.email) AND u.email IS NOT NULL AND u.email != ''
              LEFT JOIN reparti u_rep ON u.reparto_id = u_rep.reparto_id
              LEFT JOIN servizi s ON t.servizio_id = s.servizio_id
              LEFT JOIN argomenti a ON t.argomento_id = a.argomento_id
              {where_clause}
             ORDER BY t.creato_il DESC
        """), params).mappings().all()
        
        # Recupera i dati per i filtri
        reparti = c.execute(text("SELECT DISTINCT reparto_id, nome FROM reparti ORDER BY nome")).mappings().all()
        servizi = c.execute(text("SELECT DISTINCT servizio_id, descrizione FROM servizi ORDER BY descrizione")).mappings().all()
        stati = c.execute(text("SELECT DISTINCT stato FROM tickets WHERE stato IS NOT NULL ORDER BY stato")).scalars().all()
        prioritas = c.execute(text("SELECT DISTINCT priorita FROM tickets WHERE priorita IS NOT NULL ORDER BY priorita")).scalars().all()
        
        # Recupera l'elenco degli operatori assenti nella giornata odierna
        from datetime import date
        oggi = date.today().isoformat()
        assenze_oggi = c.execute(text("""
            SELECT u.nome, u.cognome, u.username
              FROM assenze a
              JOIN users u ON a.user_id = u.user_id
             WHERE :oggi BETWEEN a.data_inizio AND a.data_fine
        """), {"oggi": oggi}).mappings().all()
        absent_names = [f"{au['nome']} {au['cognome']}".strip() or au['username'] for au in assenze_oggi]
        
        # Calcolo dei contatori per il cruscotto
        uid = user.get("id")
        base_where = ""
        base_params = {}
        if user.get("ruolo") == "normale":
            base_where = " WHERE LOWER(t.email) = LOWER(:user_email)"
            base_params["user_email"] = user.get("email") or user.get("username")
        elif user.get("ruolo") == "responsabile":
            base_where = " WHERE t.reparto_id = (SELECT reparto_id FROM users WHERE user_id = :uid)"
            base_params["uid"] = uid
        elif user.get("ruolo") in ("assistenza", "amministrativo"):
            base_where = " WHERE (t.reparto_id = (SELECT reparto_id FROM users WHERE user_id = :uid) OR t.servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid))"
            base_params["uid"] = uid

        cnt_nuovi = c.execute(text(f"SELECT COUNT(*) FROM tickets t {base_where} {'AND' if base_where else 'WHERE'} t.stato = 'nuova'"), base_params).scalar() or 0
        cnt_presi = c.execute(text(f"SELECT COUNT(*) FROM tickets t {base_where} {'AND' if base_where else 'WHERE'} t.stato = 'presa_in_carico'"), base_params).scalar() or 0
        
        p_miei = dict(base_params); p_miei["uid_miei"] = uid
        cnt_miei = c.execute(text(f"SELECT COUNT(*) FROM tickets t {base_where} {'AND' if base_where else 'WHERE'} t.stato != 'chiusa' AND t.operatore_id = :uid_miei"), p_miei).scalar() or 0
        
        p_servizi = dict(base_params); p_servizi["uid2"] = uid
        cnt_servizi = c.execute(text(f"SELECT COUNT(*) FROM tickets t {base_where} {'AND' if base_where else 'WHERE'} t.stato != 'chiusa' AND t.servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid2)"), p_servizi).scalar() or 0
        # Process rows to add is_unhandled and is_unhandled_over_24h flags
        tickets_list = []
        now = datetime.now()
        for row in rows:
            t_dict = dict(row)
            is_unhandled = (t_dict.get("stato") == "nuova")
            is_unhandled_over_24h = False
            if is_unhandled and t_dict.get("creato_il"):
                created_dt = None
                date_str = t_dict["creato_il"]
                for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S.%f"):
                    try:
                        created_dt = datetime.strptime(date_str, fmt)
                        break
                    except ValueError:
                        pass
                if not created_dt:
                    try:
                        created_dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                    except Exception:
                        pass
                if created_dt:
                    hours_diff = (now - created_dt).total_seconds() / 3600.0
                    if hours_diff > 24:
                        is_unhandled_over_24h = True
            t_dict["is_unhandled"] = is_unhandled
            t_dict["is_unhandled_over_24h"] = is_unhandled_over_24h
            tickets_list.append(t_dict)
            
        # Check global alert for overdue tickets for the logged operator
        alert_where_clauses = ["t.stato = 'nuova'"]
        alert_params = {"user_id": user.get("id")}
        
        # The operator must be connected to the service of the ticket
        alert_where_clauses.append("t.servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :user_id)")
        
        cutoff_time = (datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        alert_where_clauses.append("t.creato_il <= :cutoff")
        alert_params["cutoff"] = cutoff_time
        
        alert_where = " AND ".join(alert_where_clauses)
        alert_count = c.execute(text(f"SELECT COUNT(*) FROM tickets t WHERE {alert_where}"), alert_params).scalar() or 0
        has_overdue_alert = (alert_count > 0)
            
        counters = {"nuovi": cnt_nuovi, "presi": cnt_presi, "miei": cnt_miei, "servizi": cnt_servizi}
    
    return templates.TemplateResponse(r, "tickets.html", {
        "request": r, "cfg": CFG, "tickets": tickets_list, "user": user,
        "reparti": reparti, "servizi": servizi, "stati": stati, "prioritas": prioritas,
        "filtri": {"reparto_id": reparto_id, "servizio_id": servizio_id, "stato": stato, "priorita": priorita, "q": q, "con_materiale": con_materiale, "my_tickets": my_tickets, "assegnati_a_me": assegnati_a_me},
        "absent_names": absent_names, "counters": counters, "has_overdue_alert": has_overdue_alert
    })

@app.get("/ticket/{ticket_id}", response_class=HTMLResponse)
def ticket_detail(r: Request, ticket_id: int):
    if "user" not in r.session: return RedirectResponse(url="/login")
    user = r.session.get("user")
    with engine.connect() as c:
        ticket = c.execute(text("""
            SELECT t.*, r.nome AS reparto_nome, s.descrizione AS servizio_desc, s.note AS servizio_note,
                   COALESCE(t.reparto_appartenenza, ra.nome) AS reparto_appartenenza_nome,
                   a.descrizione AS argomento_desc,
                   op.nome AS op_nome, op.cognome AS op_cognome, op.username AS op_username, op.email AS op_email
              FROM tickets t
              LEFT JOIN users op ON t.operatore_id = op.user_id
              LEFT JOIN reparti r ON t.reparto_id = r.reparto_id
              LEFT JOIN reparti ra ON t.reparto_appartenenza_id = ra.reparto_id
              LEFT JOIN servizi s ON t.servizio_id = s.servizio_id
              LEFT JOIN argomenti a ON t.argomento_id = a.argomento_id
             WHERE t.ticket_id = :id
        """), {"id": ticket_id}).mappings().first()
        if not ticket:
            return RedirectResponse(url="/tickets")
            
        if user.get("ruolo") != "admin":
            if user.get("ruolo") == "normale":
                user_email = user.get("email") or user.get("username")
                if (ticket["email"] or "").lower() != (user_email or "").lower():
                    return RedirectResponse(url="/tickets")
            else:
                op_servizi = c.execute(text("SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid"), {"uid": user.get("id")}).scalars().all()
                user_reparto = c.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
                
                can_view = False
                if user_reparto and ticket["reparto_id"] == user_reparto:
                    can_view = True
                if user.get("ruolo") in ("assistenza", "amministrativo") and ticket["servizio_id"] in op_servizi:
                    can_view = True
                if not can_view:
                    return RedirectResponse(url="/tickets")

        notes_query = """
            SELECT note_id, autore, testo, creato_il, allegato, is_internal
              FROM ticket_notes
             WHERE ticket_id = :id
        """
        if user.get("ruolo") == "normale":
            notes_query += " AND (is_internal = 0 OR is_internal IS NULL)"
        notes_query += " ORDER BY creato_il DESC"
        
        notes = c.execute(text(notes_query), {"id": ticket_id}).mappings().all()
        
        reparti = c.execute(text("SELECT reparto_id, nome FROM reparti WHERE accetta_ticket = 1 ORDER BY nome")).mappings().all()
        servizi = c.execute(text("SELECT servizio_id, descrizione, reparto_id FROM servizi WHERE accetta_ticket = 1 ORDER BY descrizione")).mappings().all()
        
        ticket_sede_id = resolve_sede_id(c, ticket.get("sede"))

        richieste_mat = c.execute(text("""
            SELECT rm.*, m.nome as materiale_nome, c.nome as categoria_nome, s.nome as sede_nome, mag.nome as magazzino_nome
            FROM richieste_materiale rm
            JOIN materiali m ON rm.materiale_id = m.materiale_id
            JOIN categorie c ON rm.categoria_id = c.categoria_id
            LEFT JOIN sedi s ON rm.sede_dest_id = s.sede_id
            LEFT JOIN magazzini mag ON rm.magazzino_id = mag.magazzino_id
            WHERE rm.ticket_id = :id
            ORDER BY rm.creato_il DESC
        """), {"id": ticket_id}).mappings().all()

        # Fetch warehouses and materials list to display inline requests creation
        if user.get("ruolo") != "admin":
            user_mag_ids = c.execute(text("SELECT magazzino_id FROM operatori_magazzini WHERE user_id = :uid"), {"uid": user.get("id")}).scalars().all()
            if user_mag_ids:
                from sqlalchemy import bindparam
                stmt = text("""
                    SELECT magazzino_id, nome, categoria_id 
                    FROM magazzini 
                    WHERE magazzino_id IN :mids 
                    ORDER BY nome
                """).bindparams(bindparam("mids", expanding=True))
                magazzini = c.execute(stmt, {"mids": list(user_mag_ids)}).mappings().all()
            else:
                magazzini = []
        else:
            magazzini = c.execute(text("SELECT magazzino_id, nome, categoria_id FROM magazzini ORDER BY nome")).mappings().all()

        if user.get("ruolo") == "admin":
            categorie = c.execute(text("""
                SELECT DISTINCT c.categoria_id, c.nome 
                FROM categorie c
                JOIN magazzini m ON (m.categoria_id IS NULL OR m.categoria_id = c.categoria_id)
                ORDER BY c.nome
            """)).mappings().all()
        else:
            if magazzini:
                has_null_category = any(m["categoria_id"] is None for m in magazzini)
                if has_null_category:
                    categorie = c.execute(text("SELECT categoria_id, nome FROM categorie ORDER BY nome")).mappings().all()
                else:
                    cat_ids = list(set(m["categoria_id"] for m in magazzini if m["categoria_id"] is not None))
                    if cat_ids:
                        from sqlalchemy import bindparam
                        stmt_cat = text("""
                            SELECT categoria_id, nome 
                            FROM categorie 
                            WHERE categoria_id IN :cids 
                            ORDER BY nome
                        """).bindparams(bindparam("cids", expanding=True))
                        categorie = c.execute(stmt_cat, {"cids": cat_ids}).mappings().all()
                    else:
                        categorie = []
            else:
                categorie = []

        materiali = c.execute(text("SELECT materiale_id, nome, categoria_id FROM materiali ORDER BY nome")).mappings().all()
        
        giacenze_raw = c.execute(text("SELECT magazzino_id, materiale_id, quantita FROM giacenze")).mappings().all()
        giacenze_json = []
        for g in giacenze_raw:
            giacenze_json.append({"magazzino_id": g["magazzino_id"], "materiale_id": g["materiale_id"], "quantita": int(g["quantita"]) if g["quantita"] is not None else 0})
            
        giacenze_json_str = json.dumps(giacenze_json)

        fornitori_servizio = []
        if ticket.get("servizio_id"):
            fornitori_raw = c.execute(text("""
                SELECT f.*, sf.principale, sf.note as sf_note
                FROM servizi_fornitori sf
                JOIN fornitori f ON sf.fornitore_id = f.fornitore_id
                WHERE sf.servizio_id = :sid AND f.attivo = 1
                ORDER BY sf.principale DESC, f.ragione_sociale ASC
            """), {"sid": ticket["servizio_id"]}).mappings().all()
            for f in fornitori_raw:
                f_dict = dict(f)
                contatti = c.execute(text("""
                    SELECT * FROM fornitori_contatti
                    WHERE fornitore_id = :fid
                    ORDER BY ordine ASC, contatto_id ASC
                """), {"fid": f["fornitore_id"]}).mappings().all()
                f_dict["contatti"] = [dict(cnt) for cnt in contatti]
                fornitori_servizio.append(f_dict)

        fornitori_contratto = []
        if ticket.get("servizio_id"):
            contratti_rows = c.execute(text("""
                SELECT DISTINCT 
                    f.fornitore_id, f.ragione_sociale, f.partita_iva, f.codice_fiscale,
                    f.telefono_generale, f.email_generale, f.pec, f.sito_web, f.indirizzo, f.descrizione,
                    c.contratto_id, c.titolo as contratto_titolo, c.codice_contratto, c.cig, c.cup, c.stato as contratto_stato, c.anno as contratto_anno
                FROM contratti_moduli cm
                JOIN contratti c ON cm.contratto_id = c.contratto_id
                JOIN fornitori f ON c.fornitore_id = f.fornitore_id
                WHERE cm.servizio_id = :sid AND f.attivo = 1 AND (c.stato IS NULL OR c.stato NOT IN ('annullato'))
                ORDER BY (CASE WHEN c.stato = 'attivo' THEN 0 ELSE 1 END), c.anno DESC, c.contratto_id DESC
            """), {"sid": ticket["servizio_id"]}).mappings().all()

            fornitori_map = {}
            for row in contratti_rows:
                fid = row["fornitore_id"]
                if fid not in fornitori_map:
                    fornitori_map[fid] = {
                        "fornitore_id": fid,
                        "ragione_sociale": row["ragione_sociale"],
                        "partita_iva": row["partita_iva"],
                        "codice_fiscale": row["codice_fiscale"],
                        "telefono_generale": row["telefono_generale"],
                        "email_generale": row["email_generale"],
                        "pec": row["pec"],
                        "sito_web": row["sito_web"],
                        "indirizzo": row["indirizzo"],
                        "descrizione": row["descrizione"],
                        "contratti": [],
                        "contatti": []
                    }
                    contatti = c.execute(text("""
                        SELECT * FROM fornitori_contatti
                        WHERE fornitore_id = :fid
                        ORDER BY ordine ASC, contatto_id ASC
                    """), {"fid": fid}).mappings().all()
                    fornitori_map[fid]["contatti"] = [dict(cnt) for cnt in contatti]

                contratto_info = {
                    "contratto_id": row["contratto_id"],
                    "titolo": row["contratto_titolo"],
                    "codice_contratto": row["codice_contratto"],
                    "cig": row["cig"],
                    "cup": row["cup"],
                    "stato": row["contratto_stato"],
                    "anno": row["contratto_anno"]
                }
                if not any(ci["contratto_id"] == row["contratto_id"] for ci in fornitori_map[fid]["contratti"]):
                    fornitori_map[fid]["contratti"].append(contratto_info)

            fornitori_contratto = list(fornitori_map.values())
        
    return templates.TemplateResponse(r, "ticket_detail.html", {
        "request": r, 
        "cfg": CFG, 
        "ticket": ticket, 
        "ticket_sede_id": ticket_sede_id,
        "notes": notes, 
        "user": user, 
        "reparti": reparti, 
        "servizi": servizi, 
        "richieste_mat": richieste_mat,
        "categorie": categorie,
        "materiali": materiali,
        "magazzini": magazzini,
        "giacenze_json": giacenze_json_str,
        "fornitori_servizio": fornitori_servizio,
        "fornitori_contratto": fornitori_contratto
    })

@app.post("/ticket/{ticket_id}/note")
def add_ticket_note(
    r: Request, 
    ticket_id: int, 
    background_tasks: BackgroundTasks,
    testo: str = Form(...), 
    allegato: UploadFile = File(None), 
    is_internal: int = Form(0),
    invia_email: int = Form(0)
):
    if "user" not in r.session: return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") == "normale":
        return RedirectResponse(url=f"/ticket/{ticket_id}", status_code=303)
    autore = f"{r.session['user'].get('nome','')} {r.session['user'].get('cognome','')}".strip() or r.session['user'].get('username')
    uid = user.get("id")
    
    allegato_filename = save_upload(allegato)
    with engine.begin() as c:
        stato = c.execute(text("SELECT stato FROM tickets WHERE ticket_id = :tid"), {"tid": ticket_id}).scalar()
        if stato != 'presa_in_carico':
            return RedirectResponse(url=f"/ticket/{ticket_id}?error=not_taken_in_charge", status_code=303)
            
        res = c.execute(text("""INSERT INTO ticket_notes (ticket_id, autore, testo, allegato, is_internal) VALUES (:tid, :a, :t, :all, :is_int)"""),
                 {"tid": ticket_id, "a": autore, "t": testo, "all": allegato_filename, "is_int": is_internal})
        new_note_id = res.lastrowid
        if not new_note_id:
            new_note_id = c.execute(text("SELECT MAX(note_id) FROM ticket_notes WHERE ticket_id = :tid"), {"tid": ticket_id}).scalar()

        # Invio email di notifica se la nota è pubblica e la spunta invia_email è attiva
        if is_internal == 0 and bool(invia_email):
            ticket = c.execute(text("""
                SELECT codice_ticket, nome, cognome, email, descrizione, servizio_id 
                FROM tickets 
                WHERE ticket_id = :tid
            """), {"tid": ticket_id}).mappings().first()

            if ticket and ticket["email"]:
                dest_email = str(ticket["email"]).strip()
                
                # Email operatore per il CC
                op_email = (user.get("email") or "").strip()
                if not op_email and uid:
                    op_email = (c.execute(text("SELECT email FROM users WHERE user_id = :uid"), {"uid": uid}).scalar() or "").strip()
                
                cc_email = op_email if op_email and op_email.lower() != dest_email.lower() else None
                
                # Altri operatori legati al servizio per il BCC
                bcc_list = []
                if ticket["servizio_id"]:
                    ops = c.execute(text("""
                        SELECT DISTINCT u.email 
                        FROM users u 
                        JOIN operatori_servizi os ON u.user_id = os.user_id 
                        WHERE os.servizio_id = :sid 
                          AND u.email IS NOT NULL 
                          AND u.email != '' 
                          AND u.attivo = 1
                    """), {"sid": ticket["servizio_id"]}).scalars().all()
                    
                    exclude_set = {dest_email.lower()}
                    if cc_email:
                        exclude_set.add(cc_email.lower())
                    
                    for em in ops:
                        em_clean = str(em).strip()
                        if em_clean and em_clean.lower() not in exclude_set:
                            bcc_list.append(em_clean)
                
                # Note precedenti pubbliche (ordine decrescente: dalla più recente alla meno recente)
                note_precedenti = c.execute(text("""
                    SELECT autore, testo, allegato, creato_il 
                    FROM ticket_notes 
                    WHERE ticket_id = :tid 
                      AND is_internal = 0 
                      AND note_id != :nid
                    ORDER BY creato_il DESC, note_id DESC
                """), {"tid": ticket_id, "nid": new_note_id}).mappings().all()
                
                nuova_nota_dict = {
                    "autore": autore,
                    "testo": testo,
                    "data": datetime.now().strftime("%d/%m/%Y %H:%M"),
                    "allegato": allegato_filename
                }
                
                subject = f"[{CFG.get('company_name', 'Helpdesk')}] Aggiornamento Ticket #{ticket['codice_ticket']}"
                body = templates.get_template("email_ticket_nota.html").render({
                    "cfg": CFG,
                    "ticket": ticket,
                    "nuova_nota": nuova_nota_dict,
                    "note_precedenti": note_precedenti
                })
                
                att_path = os.path.join(UPLOAD_DIR, allegato_filename) if allegato_filename else None
                
                background_tasks.add_task(
                    send_email_async,
                    dest_email=dest_email,
                    subject=subject,
                    body=body,
                    reason=f"Notifica nota pubblica ticket #{ticket['codice_ticket']}",
                    cc_email=cc_email,
                    bcc_email=bcc_list,
                    attachment_path=att_path
                )

    return RedirectResponse(url=f"/ticket/{ticket_id}", status_code=303)

@app.post("/ticket/{ticket_id}/stato")
def update_ticket_status(r: Request, ticket_id: int, background_tasks: BackgroundTasks, stato: str = Form(...), nota_chiusura: str = Form(None)):
    if "user" not in r.session: return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") == "normale":
        return RedirectResponse(url=f"/ticket/{ticket_id}", status_code=303)
    with engine.begin() as c:
        if stato == "chiusa":
            pending_requests = c.execute(text(
                "SELECT COUNT(*) FROM richieste_materiale WHERE ticket_id = :tid AND stato NOT IN ('evasa', 'annullata')"
            ), {"tid": ticket_id}).scalar() or 0
            if pending_requests > 0:
                return RedirectResponse(url=f"/ticket/{ticket_id}?error=pending_material_requests", status_code=303)
                
            if not nota_chiusura or not nota_chiusura.strip():
                return RedirectResponse(url=f"/ticket/{ticket_id}?error=missing_closing_note", status_code=303)
                
        uid = user.get("id")
        autore = f"{user.get('nome','')} {user.get('cognome','')}".strip() or user.get('username')

        # Recupera operatore corrente e stato precedente
        cur_ticket = c.execute(text("""
            SELECT t.stato, t.operatore_id, u.nome AS op_nome, u.cognome AS op_cognome, u.username AS op_username
            FROM tickets t
            LEFT JOIN users u ON t.operatore_id = u.user_id
            WHERE t.ticket_id = :id
        """), {"id": ticket_id}).mappings().first()

        old_op_id = cur_ticket["operatore_id"] if cur_ticket else None
        old_op_name = ""
        if cur_ticket and old_op_id:
            old_op_name = f"{cur_ticket.get('op_nome') or ''} {cur_ticket.get('op_cognome') or ''}".strip() or (cur_ticket.get("op_username") or "Operatore")

        testo = None
        if stato == "presa_in_carico":
            c.execute(text("UPDATE tickets SET stato = :stato, operatore_id = :uid WHERE ticket_id = :id"), {"stato": stato, "uid": uid, "id": ticket_id})
            if old_op_id and old_op_id != uid:
                testo = f"Ticket preso in carico da **{autore}** (subentro da **{old_op_name}**)."
            else:
                testo = f"Ticket preso in carico da **{autore}**."
        elif stato == "nuova":
            c.execute(text("UPDATE tickets SET stato = :stato, operatore_id = NULL WHERE ticket_id = :id"), {"stato": stato, "id": ticket_id})
            stato_formatted = stato.replace("_", " ").title()
            testo = f"Stato modificato in: **{stato_formatted}** (presa in carico azzerata)."
        else:
            c.execute(text("UPDATE tickets SET stato = :stato WHERE ticket_id = :id"), {"stato": stato, "id": ticket_id})
            stato_formatted = stato.replace("_", " ").title()
            testo = f"Stato modificato in: **{stato_formatted}**."

        c.execute(text("""INSERT INTO ticket_notes (ticket_id, autore, testo) VALUES (:tid, :a, :t)"""),
                 {"tid": ticket_id, "a": autore, "t": testo})
                 
        if stato == "chiusa":
            # Inserisce la nota pubblica di chiusura dell'operatore
            c.execute(text("""INSERT INTO ticket_notes (ticket_id, autore, testo, is_internal) VALUES (:tid, :a, :t, 0)"""),
                     {"tid": ticket_id, "a": autore, "t": nota_chiusura.strip()})
                     
            ticket = c.execute(text("SELECT codice_ticket, nome, email, servizio_id FROM tickets WHERE ticket_id = :id"), {"id": ticket_id}).mappings().first()
            if ticket and ticket["email"]:
                subject = f"[{CFG.get('company_name', 'Helpdesk')}] Ticket #{ticket['codice_ticket']} Chiuso"
                body = templates.get_template("email_ticket_chiuso.html").render({
                    "cfg": CFG,
                    "nome": ticket["nome"],
                    "codice_ticket": ticket["codice_ticket"],
                    "autore": autore,
                    "nota_chiusura": nota_chiusura.strip()
                })
                
                cc_emails_str = None
                if ticket["servizio_id"]:
                    cc_list = c.execute(text("""
                        SELECT DISTINCT u.email 
                          FROM users u 
                          JOIN operatori_servizi os ON u.user_id = os.user_id 
                         WHERE os.servizio_id = :sid 
                           AND u.email IS NOT NULL 
                           AND u.email != '' 
                           AND u.attivo = 1
                    """), {"sid": ticket["servizio_id"]}).scalars().all()
                    
                    cc_list = [email for email in cc_list if email.lower() != ticket["email"].lower()]
                    if cc_list:
                        cc_emails_str = ",".join(cc_list)
                        
                background_tasks.add_task(send_email_async, ticket["email"], subject, body, "Notifica chiusura ticket", cc_email=cc_emails_str)
    return RedirectResponse(url=f"/ticket/{ticket_id}", status_code=303)

@app.post("/ticket/{ticket_id}/riassegna")
def reassign_ticket(r: Request, ticket_id: int, background_tasks: BackgroundTasks, reparto_id: int = Form(...), servizio_id: str = Form(None)):
    if "user" not in r.session: return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") == "normale":
        return RedirectResponse(url=f"/ticket/{ticket_id}", status_code=303)
    servizio_id_val = int(servizio_id) if servizio_id else None
    
    with engine.begin() as c:
        stato = c.execute(text("SELECT stato FROM tickets WHERE ticket_id = :id"), {"id": ticket_id}).scalar()
        if stato != 'presa_in_carico':
            return RedirectResponse(url=f"/ticket/{ticket_id}?error=not_taken_in_charge", status_code=303)
            
        vecchio = c.execute(text("""
            SELECT r.nome as rep_nome, s.descrizione as serv_desc, t.codice_ticket, t.nome, t.cognome, t.descrizione
              FROM tickets t
              LEFT JOIN reparti r ON t.reparto_id = r.reparto_id
              LEFT JOIN servizi s ON t.servizio_id = s.servizio_id
             WHERE t.ticket_id = :id
        """), {"id": ticket_id}).mappings().first()
        
        c.execute(text("""
            UPDATE tickets 
               SET reparto_id = :rid, 
                   servizio_id = :sid, 
                   argomento_id = NULL,
                   stato = 'nuova',
                   operatore_id = NULL
             WHERE ticket_id = :id
        """), {"rid": reparto_id, "sid": servizio_id_val, "id": ticket_id})
        
        nuovo_rep = c.execute(text("SELECT nome FROM reparti WHERE reparto_id = :rid"), {"rid": reparto_id}).scalar()
        nuovo_serv = c.execute(text("SELECT descrizione FROM servizi WHERE servizio_id = :sid"), {"sid": servizio_id_val}).scalar() if servizio_id_val else "Nessuno"
        
        autore = f"{user.get('nome','')} {user.get('cognome','')}".strip() or user.get('username')
        testo = f"Ticket trasferito da **{vecchio['rep_nome'] or 'Nessuno'} ({vecchio['serv_desc'] or 'Nessuno'})** a **{nuovo_rep or 'Nessuno'} ({nuovo_serv})**. Stato reimpostato a **Nuova** in attesa di presa in carico da un nuovo operatore."
        c.execute(text("""INSERT INTO ticket_notes (ticket_id, autore, testo) VALUES (:tid, :a, :t)"""),
                 {"tid": ticket_id, "a": autore, "t": testo})
                 
        operatori_emails = []
        if servizio_id_val:
            operatori_emails = c.execute(text("SELECT u.email FROM users u JOIN operatori_servizi os ON u.user_id = os.user_id WHERE os.servizio_id = :sid AND u.email IS NOT NULL AND u.email != '' AND u.attivo = 1"), {"sid": servizio_id_val}).scalars().all()
            
    if operatori_emails:
        subject_ops = f"[{CFG.get('company_name', 'Helpdesk')}] Ticket #{vecchio['codice_ticket']} riassegnato al tuo servizio"
        body_ops = templates.get_template("email_ticket_operatore.html").render({
            "cfg": CFG,
            "titolo": "Ticket riassegnato al tuo servizio",
            "codice_ticket": vecchio['codice_ticket'],
            "nome_richiedente": f"{vecchio['nome']} {vecchio['cognome']}".strip(),
            "serv_desc": nuovo_serv,
            "descrizione": vecchio['descrizione']
        })
        for op_email in set(operatori_emails):
            background_tasks.add_task(send_email_async, op_email, subject_ops, body_ops)
                 
    return RedirectResponse(url=f"/ticket/{ticket_id}", status_code=303)

@app.post("/ticket/{ticket_id}/priorita")
def change_ticket_priorita(r: Request, ticket_id: int, priorita: str = Form(...)):
    if "user" not in r.session: return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") == "normale":
        return RedirectResponse(url=f"/ticket/{ticket_id}", status_code=303)
        
    if priorita not in ["bassa", "media", "alta", "critica"]:
        return RedirectResponse(url=f"/ticket/{ticket_id}?error=invalid_priority", status_code=303)
        
    with engine.begin() as c:
        vecchio = c.execute(text("SELECT priorita, stato FROM tickets WHERE ticket_id = :id"), {"id": ticket_id}).mappings().first()
        if not vecchio:
            return RedirectResponse(url="/tickets", status_code=303)
        if vecchio["stato"] != 'presa_in_carico':
            return RedirectResponse(url=f"/ticket/{ticket_id}?error=not_taken_in_charge", status_code=303)
            
        c.execute(text("UPDATE tickets SET priorita = :p WHERE ticket_id = :id"), 
                  {"p": priorita, "id": ticket_id})
                  
        autore = f"{user.get('nome','')} {user.get('cognome','')}".strip() or user.get('username')
        testo = f"Priorità del ticket modificata da **{vecchio['priorita'] or 'non specificata'}** a **{priorita}**."
        c.execute(text("""INSERT INTO ticket_notes (ticket_id, autore, testo, is_internal) VALUES (:tid, :a, :t, 1)"""),
                 {"tid": ticket_id, "a": autore, "t": testo})
                 
    return RedirectResponse(url=f"/ticket/{ticket_id}", status_code=303)

@app.post("/ticket/{ticket_id}/delete")
def delete_ticket(r: Request, ticket_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
        
    # Cancellazione file allegati dal disco
    with engine.connect() as c:
        ticket = c.execute(text("SELECT stato, allegato FROM tickets WHERE ticket_id = :id"), {"id": ticket_id}).mappings().first()
        if not ticket:
            return RedirectResponse(url="/tickets", status_code=303)
        if ticket["stato"] not in ("chiusa", "nuova"):
            return RedirectResponse(url=f"/ticket/{ticket_id}?error=cannot_delete_open_ticket", status_code=303)
            
        notes = c.execute(text("SELECT allegato FROM ticket_notes WHERE ticket_id = :id"), {"id": ticket_id}).mappings().all()
        
        files_to_delete = [n["allegato"] for n in notes if n["allegato"]]
        if ticket and ticket["allegato"]: files_to_delete.append(ticket["allegato"])
        
        for f in files_to_delete:
            try: os.remove(os.path.join(UPLOAD_DIR, f))
            except: pass
            
    with engine.begin() as c:
        c.execute(text("DELETE FROM richieste_materiale WHERE ticket_id = :id"), {"id": ticket_id})
        c.execute(text("DELETE FROM ticket_materiali WHERE ticket_id = :id"), {"id": ticket_id})
        c.execute(text("DELETE FROM ticket_notes WHERE ticket_id = :id"), {"id": ticket_id})
        c.execute(text("DELETE FROM tickets WHERE ticket_id = :id"), {"id": ticket_id})
    return RedirectResponse(url="/tickets?msg=ticket_deleted", status_code=303)

@app.post("/admin/tickets/delete_massivo")
def delete_tickets_massivo(r: Request, data_inizio: str = Form(...), data_fine: str = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
        
    with engine.begin() as c:
        files_to_delete = []
        tickets = c.execute(text("""
            SELECT ticket_id, allegato FROM tickets 
            WHERE date(creato_il) >= date(:start) AND date(creato_il) <= date(:end)
        """), {"start": data_inizio, "end": data_fine}).mappings().all()
        
        if not tickets:
            return RedirectResponse(url="/admin/impostazioni?msg=nessun_ticket", status_code=303)
            
        for t in tickets:
            if t["allegato"]: files_to_delete.append(t["allegato"])
            notes = c.execute(text("SELECT allegato FROM ticket_notes WHERE ticket_id = :id AND allegato IS NOT NULL"), {"id": t["ticket_id"]}).mappings().all()
            for n in notes:
                if n["allegato"]: files_to_delete.append(n["allegato"])
                
        c.execute(text("""
            DELETE FROM richieste_materiale 
            WHERE ticket_id IN (SELECT ticket_id FROM tickets WHERE date(creato_il) >= date(:start) AND date(creato_il) <= date(:end))
        """), {"start": data_inizio, "end": data_fine})
        
        c.execute(text("""
            DELETE FROM ticket_materiali 
            WHERE ticket_id IN (SELECT ticket_id FROM tickets WHERE date(creato_il) >= date(:start) AND date(creato_il) <= date(:end))
        """), {"start": data_inizio, "end": data_fine})
        
        c.execute(text("""
            DELETE FROM ticket_notes 
            WHERE ticket_id IN (SELECT ticket_id FROM tickets WHERE date(creato_il) >= date(:start) AND date(creato_il) <= date(:end))
        """), {"start": data_inizio, "end": data_fine})
        
        c.execute(text("""
            DELETE FROM tickets 
            WHERE date(creato_il) >= date(:start) AND date(creato_il) <= date(:end)
        """), {"start": data_inizio, "end": data_fine})
        
    for f in files_to_delete:
        try: os.remove(os.path.join(UPLOAD_DIR, f))
        except: pass
        
    log_admin_action(r, "ELIMINAZIONE_MASSIVA_TICKETS", f"Eliminati {len(tickets)} ticket nel range {data_inizio} - {data_fine}")
    return RedirectResponse(url="/admin/impostazioni?msg=delete_ok", status_code=303)


@app.get("/admin/log", response_class=HTMLResponse)
def admin_log_view(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    raw_logs = get_recent_admin_logs(limit=500)
    parsed_logs = [line.strip() for line in reversed(raw_logs) if line.strip()]
    return templates.TemplateResponse(r, "admin_log.html", {
        "request": r,
        "cfg": CFG,
        "user": user,
        "logs": parsed_logs,
        "total_lines": len(parsed_logs)
    })

@app.get("/admin/log/download")
def admin_log_download(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    filepath = get_admin_log_filepath()
    if not os.path.exists(filepath):
        log_admin_action(r, "INIZIALIZZAZIONE_LOG", "Creazione iniziale file log")
    filename = f"admin_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    return FileResponse(filepath, filename=filename, media_type="text/plain; charset=utf-8")

@app.get("/report", response_class=HTMLResponse)
@app.get("/admin/report", response_class=HTMLResponse)
def report_hub(r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    if user.get("ruolo") not in ("admin", "responsabile", "assistenza", "amministrativo"):
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(r, "report.html", {"request": r, "cfg": CFG, "user": user})

@app.get("/admin", response_class=HTMLResponse)
def admin(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    with engine.connect() as c:
        stats = c.execute(text("SELECT stato, COUNT(*) as count FROM tickets GROUP BY stato")).mappings().all()
        labels = [s["stato"].replace("_", " ").title() if s["stato"] else "Altro" for s in stats]
        data = [s["count"] for s in stats]
        
    return templates.TemplateResponse(r, "admin.html", {"request": r, "cfg": CFG, "user": user, 
                                                     "chart_labels": json.dumps(labels), "chart_data": json.dumps(data)})

@app.get("/admin/impostazioni", response_class=HTMLResponse)
def admin_impostazioni(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    return templates.TemplateResponse(r, "admin_impostazioni.html", {"request": r, "cfg": CFG, "user": user})

@app.post("/admin/impostazioni")
def save_impostazioni(r: Request, 
                      company_name: str = Form(...), 
                      helpdesk_email: str = Form(...),
                      app_url: str = Form(""),
                      webapp_url: str = Form(""),
                      smtp_server: str = Form(""),
                      smtp_port: str = Form(""),
                      smtp_user: str = Form(""),
                      smtp_password: str = Form(""),
                      smtp_tls: int = Form(0),
                      db_type: str = Form("sqlite"),
                      db_host: str = Form(""),
                      db_port: str = Form(""),
                      db_name: str = Form(""),
                      db_user: str = Form(""),
                      db_password: str = Form(""),
                      reperibilita_messaggi_home: int = Form(0),
                      modulo_avvisi: Optional[int] = Form(None),
                      modulo_presenze: Optional[int] = Form(None),
                      modulo_autopark: Optional[int] = Form(None),
                      modulo_formazione: Optional[int] = Form(None)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    updates = {
        "company_name": company_name,
        "helpdesk_email": helpdesk_email,
        "app_url": app_url.strip(),
        "webapp_url": webapp_url.strip(),
        "smtp_server": smtp_server,
        "smtp_port": int(smtp_port) if smtp_port.isdigit() else (587 if smtp_server else ""),
        "smtp_user": smtp_user,
        "smtp_password": smtp_password,
        "smtp_tls": bool(smtp_tls),
        "db_type": db_type,
        "db_host": db_host,
        "db_port": int(db_port) if db_port.isdigit() else "",
        "db_name": db_name,
        "db_user": db_user,
        "db_password": db_password,
        "reperibilita_messaggi_home": bool(reperibilita_messaggi_home)
    }
    if modulo_avvisi is not None:
        updates["modulo_avvisi"] = bool(modulo_avvisi)
    if modulo_presenze is not None:
        updates["modulo_presenze"] = bool(modulo_presenze)
    if modulo_autopark is not None:
        updates["modulo_autopark"] = bool(modulo_autopark)
    if modulo_formazione is not None:
        updates["modulo_formazione"] = bool(modulo_formazione)
        
    save_all_config(updates)
    log_admin_action(r, "SALVATAGGIO_IMPOSTAZIONI", f"Aggiornate impostazioni globali (Azienda: {company_name}, DB: {db_type}, Helpdesk: {helpdesk_email})")
    return RedirectResponse(url="/admin?msg=impostazioni_salvate", status_code=303)

@app.get("/admin/moduli", response_class=HTMLResponse)
def admin_moduli(r: Request, msg: Optional[str] = None):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    init_config()
    return templates.TemplateResponse(r, "admin_moduli.html", {
        "request": r,
        "cfg": CFG,
        "user": user,
        "msg": msg
    })

@app.post("/admin/moduli")
def save_admin_moduli(r: Request,
                      modulo_avvisi: int = Form(0),
                      modulo_presenze: int = Form(0),
                      modulo_autopark: int = Form(0),
                      modulo_formazione: int = Form(0)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    save_all_config({
        "modulo_avvisi": bool(modulo_avvisi),
        "modulo_presenze": bool(modulo_presenze),
        "modulo_autopark": bool(modulo_autopark),
        "modulo_formazione": bool(modulo_formazione)
    })
        
    log_admin_action(r, "SALVATAGGIO_MODULI", f"avvisi={bool(modulo_avvisi)}, presenze={bool(modulo_presenze)}, autopark={bool(modulo_autopark)}, formazione={bool(modulo_formazione)}")
    return RedirectResponse(url="/admin/moduli?msg=ok", status_code=303)

@app.post("/admin/moduli/toggle")
async def toggle_admin_modulo(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return {"ok": False, "error": "unauthorized"}
    try:
        data = await r.json()
        modulo = data.get("modulo")
        attivo = bool(data.get("attivo"))
        valid_moduli = ["modulo_avvisi", "modulo_presenze", "modulo_autopark", "modulo_formazione"]
        if modulo not in valid_moduli:
            return {"ok": False, "error": "invalid_modulo"}
        save_config_item(modulo, attivo)
        log_admin_action(r, "TOGGLE_MODULO", f"Modulo {modulo} impostato su {attivo}")
        return {"ok": True, "modulo": modulo, "attivo": attivo}
    except Exception as e:
        return {"ok": False, "error": str(e)}

@app.get("/admin/reperibilita/impostazioni", response_class=HTMLResponse)
def admin_reperibilita_impostazioni(r: Request, msg: str = None):
    if "user" not in r.session:
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    uid = user.get("id")
    
    with engine.connect() as c:
        is_rep_admin = bool(c.execute(text("""
            SELECT 1 FROM operatori_tag ot
            JOIN tag_operatori t ON ot.tag_id = t.tag_id
            WHERE ot.user_id = :uid AND UPPER(TRIM(t.nome)) = 'REP_ADMIN'
        """), {"uid": uid}).scalar()) or (user.get("ruolo") == "admin")
        
        if not is_rep_admin:
            return RedirectResponse(url="/")
            
        reparti_h24 = c.execute(text("""
            SELECT reparto_id, nome, reperibilita_orario_inizio, reperibilita_festivo_inizio
            FROM reparti
            WHERE reperibilita_h24 = 1
            ORDER BY nome
        """)).mappings().all()
        
        servizi_h24_count = c.execute(text("SELECT COUNT(*) FROM servizi WHERE reperibilita_h24 = 1")).scalar() or 0
        operatori_rep_count = c.execute(text("""
            SELECT COUNT(DISTINCT u.user_id) 
            FROM users u
            JOIN operatori_tag ot ON u.user_id = ot.user_id
            JOIN tag_operatori t ON ot.tag_id = t.tag_id
            WHERE LOWER(TRIM(t.nome)) IN ('reperibile', 'rep_admin') AND u.attivo = 1
        """)).scalar() or 0
        
    return templates.TemplateResponse(r, "admin_reperibilita_impostazioni.html", {
        "request": r, "cfg": CFG, "user": user,
        "reparti_h24": reparti_h24,
        "servizi_h24_count": servizi_h24_count,
        "operatori_rep_count": operatori_rep_count,
        "msg": msg
    })

@app.post("/admin/reperibilita/impostazioni")
def save_reperibilita_impostazioni(
    r: Request,
    reperibilita_messaggi_home: int = Form(0)
):
    if "user" not in r.session:
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    uid = user.get("id")
    
    with engine.connect() as c:
        is_rep_admin = bool(c.execute(text("""
            SELECT 1 FROM operatori_tag ot
            JOIN tag_operatori t ON ot.tag_id = t.tag_id
            WHERE ot.user_id = :uid AND UPPER(TRIM(t.nome)) = 'REP_ADMIN'
        """), {"uid": uid}).scalar()) or (user.get("ruolo") == "admin")
        
    if not is_rep_admin:
        return RedirectResponse(url="/")
        
    save_config_item("reperibilita_messaggi_home", bool(reperibilita_messaggi_home))
        
    return RedirectResponse(url="/admin/reperibilita/impostazioni?msg=ok", status_code=303)

@app.post("/admin/test-email")
def test_email(r: Request,
               smtp_server: str = Form(""),
               smtp_port: str = Form(""),
               smtp_user: str = Form(""),
               smtp_password: str = Form(""),
               smtp_tls: int = Form(0),
               helpdesk_email: str = Form(""),
               dest_email: str = Form("")):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return {"status": "error", "message": "Non autorizzato"}

    if not dest_email:
        return {"status": "error", "message": "Destinatario non specificato"}

    import smtplib
    from email.mime.text import MIMEText
    from email.mime.multipart import MIMEMultipart

    msg = MIMEMultipart()
    msg['From'] = helpdesk_email or "noreply@troubletick.local"
    msg['To'] = dest_email
    msg['Subject'] = "TroubleTick - Email di Prova SMTP"

    html_content = f"""
    <html>
    <body style="font-family: sans-serif; color: #333; line-height: 1.5;">
        <div style="max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #ddd; border-radius: 8px; background-color: #f9f9f9;">
            <h2 style="color: #0d6efd; margin-top: 0;">TroubleTick - Email di Prova SMTP</h2>
            <p>Se ricevi questa email, significa che la connessione al server SMTP configurato è avvenuta con successo!</p>
            <hr style="border: 0; border-top: 1px solid #eee; margin: 20px 0;">
            <p><strong>Configurazione testata:</strong></p>
            <table style="width: 100%; border-collapse: collapse;">
                <tr>
                    <td style="padding: 6px 0; font-weight: bold; width: 40%;">Server SMTP:</td>
                    <td style="padding: 6px 0;">{smtp_server or 'Non specificato'}</td>
                </tr>
                <tr>
                    <td style="padding: 6px 0; font-weight: bold;">Porta SMTP:</td>
                    <td style="padding: 6px 0;">{smtp_port or 'Non specificata'}</td>
                </tr>
                <tr>
                    <td style="padding: 6px 0; font-weight: bold;">TLS/SSL:</td>
                    <td style="padding: 6px 0;">{'Attivo' if smtp_tls else 'Non attivo'}</td>
                </tr>
                <tr>
                    <td style="padding: 6px 0; font-weight: bold;">Utente SMTP:</td>
                    <td style="padding: 6px 0;">{smtp_user or 'Nessuna autenticazione'}</td>
                </tr>
                <tr>
                    <td style="padding: 6px 0; font-weight: bold;">Email Mittente:</td>
                    <td style="padding: 6px 0;">{msg['From']}</td>
                </tr>
            </table>
            <hr style="border: 0; border-top: 1px solid #eee; margin: 20px 0;">
            <p style="font-size: 12px; color: #777; margin-bottom: 0;">Questa è un'email generata automaticamente da TroubleTick. Non rispondere a questo messaggio.</p>
        </div>
    </body>
    </html>
    """
    msg.attach(MIMEText(html_content, 'html'))

    try:
        port = int(smtp_port) if smtp_port.isdigit() else 25
        server = smtplib.SMTP(smtp_server, port, timeout=10)
        if smtp_tls:
            server.starttls()
        if smtp_user and smtp_password:
            server.login(smtp_user, smtp_password)
        server.send_message(msg)
        server.quit()
        return {"status": "success", "message": "Email di prova inviata correttamente!"}
    except Exception as e:
        return {"status": "error", "message": str(e)}

def ensure_copertura_servizi_table(conn):
    try:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS copertura_servizi_scelte (
                servizio_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                data VARCHAR(20) NOT NULL,
                copre INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (servizio_id, user_id, data)
            )
        """))
    except Exception:
        pass

@app.get("/admin/report-copertura", response_class=HTMLResponse)
@app.get("/report-copertura", response_class=HTMLResponse)
def report_copertura(r: Request, mese: int = None, anno: int = None, reparto_id: int = None, operatore_id: typing.Optional[str] = None):
    if not CFG.get('modulo_presenze', True):
        return RedirectResponse(url="/")
    user = current_user(r)
    if not user:
        return RedirectResponse(url="/login")
    if user.get("ruolo") not in ("assistenza", "responsabile", "admin", "amministrativo"):
        return RedirectResponse(url="/tickets")
        
    import calendar
    from datetime import date
    oggi = date.today()
    
    anno = int(anno) if anno else oggi.year
    mese = int(mese) if mese else oggi.month
    num_days = calendar.monthrange(anno, mese)[1]
    
    parsed_op_id = None
    if operatore_id is not None and str(operatore_id).strip() and str(operatore_id).strip().isdigit() and int(operatore_id) > 0:
        parsed_op_id = int(operatore_id)
    
    with engine.connect() as c:
        reparti_list = []
        target_reparto_id = None
        target_user_id = None
        operatori_list = []
        
        if user.get("ruolo") == "admin":
            reparti_list = c.execute(text("SELECT reparto_id, nome FROM reparti ORDER BY nome")).mappings().all()
            if reparto_id is not None:
                target_reparto_id = int(reparto_id)
            elif reparti_list:
                target_reparto_id = reparti_list[0]["reparto_id"]
                
            if target_reparto_id is not None:
                operatori_list = c.execute(text("""
                    SELECT DISTINCT u.user_id, u.nome, u.cognome, u.username
                    FROM users u
                    JOIN operatori_servizi os ON u.user_id = os.user_id
                    JOIN servizi s ON os.servizio_id = s.servizio_id
                    WHERE s.reparto_id = :rep_id AND u.attivo = 1 AND u.ruolo != 'admin'
                    ORDER BY u.cognome, u.nome
                """), {"rep_id": target_reparto_id}).mappings().all()
                
            if parsed_op_id is not None:
                op_ids = [op["user_id"] for op in operatori_list]
                if parsed_op_id in op_ids:
                    target_user_id = parsed_op_id
            elif operatore_id is None:
                op_ids = [op["user_id"] for op in operatori_list]
                if user.get("id") in op_ids:
                    target_user_id = user.get("id")
                elif operatori_list:
                    target_user_id = operatori_list[0]["user_id"]
                else:
                    target_user_id = None
            else:
                target_user_id = None
                
        elif user.get("ruolo") == "responsabile":
            target_reparto_id = user.get("reparto_id") or c.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            if target_reparto_id is not None:
                operatori_list = c.execute(text("""
                    SELECT DISTINCT u.user_id, u.nome, u.cognome, u.username
                    FROM users u
                    JOIN operatori_servizi os ON u.user_id = os.user_id
                    JOIN servizi s ON os.servizio_id = s.servizio_id
                    WHERE s.reparto_id = :rep_id AND u.attivo = 1 AND u.ruolo != 'admin'
                    ORDER BY u.cognome, u.nome
                """), {"rep_id": target_reparto_id}).mappings().all()
                
            if parsed_op_id is not None:
                op_ids = [op["user_id"] for op in operatori_list]
                if parsed_op_id in op_ids:
                    target_user_id = parsed_op_id
            elif operatore_id is None:
                op_ids = [op["user_id"] for op in operatori_list]
                if user.get("id") in op_ids:
                    target_user_id = user.get("id")
                elif operatori_list:
                    target_user_id = operatori_list[0]["user_id"]
                else:
                    target_user_id = None
            else:
                target_user_id = None
                
        else: # assistenza (operatore)
            target_reparto_id = user.get("reparto_id") or c.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).scalar()
            target_user_id = user.get("id")
            
        selected_operatore_nome = None
        if target_user_id:
            op_row = c.execute(text("SELECT nome, cognome, username FROM users WHERE user_id = :uid"), {"uid": target_user_id}).mappings().first()
            if op_row:
                selected_operatore_nome = f"{op_row['nome']} {op_row['cognome']}".strip() or op_row['username']

        # Query services and coverage
        rows = []
        if target_reparto_id is not None:
            if target_user_id is not None:
                rows = c.execute(text("""
                    SELECT s.servizio_id, s.descrizione as servizio_desc, 
                           r.reparto_id, r.nome as reparto_nome,
                           u.user_id, u.nome, u.cognome
                    FROM servizi s
                    JOIN reparti r ON s.reparto_id = r.reparto_id
                    LEFT JOIN operatori_servizi os ON s.servizio_id = os.servizio_id
                    LEFT JOIN users u ON os.user_id = u.user_id AND u.attivo = 1 AND u.ruolo != 'admin'
                    WHERE r.reparto_id = :rep_id 
                      AND s.servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :target_uid)
                    ORDER BY r.nome, s.descrizione
                """), {"rep_id": target_reparto_id, "target_uid": target_user_id}).mappings().all()
            else:
                rows = c.execute(text("""
                    SELECT s.servizio_id, s.descrizione as servizio_desc, 
                           r.reparto_id, r.nome as reparto_nome,
                           u.user_id, u.nome, u.cognome
                    FROM servizi s
                    JOIN reparti r ON s.reparto_id = r.reparto_id
                    LEFT JOIN operatori_servizi os ON s.servizio_id = os.servizio_id
                    LEFT JOIN users u ON os.user_id = u.user_id AND u.attivo = 1 AND u.ruolo != 'admin'
                    WHERE r.reparto_id = :rep_id
                    ORDER BY r.nome, s.descrizione
                """), {"rep_id": target_reparto_id}).mappings().all()
        
        reparti_dict = {}
        user_names = {}
        for row in rows:
            r_nome = row["reparto_nome"]
            s_desc = row["servizio_desc"]
            sid = row["servizio_id"]
            uid = row["user_id"]
            
            if r_nome not in reparti_dict:
                reparti_dict[r_nome] = {}
            if sid not in reparti_dict[r_nome]:
                reparti_dict[r_nome][sid] = {"descrizione": s_desc, "users": set()}
            if uid: 
                reparti_dict[r_nome][sid]["users"].add(uid)
                user_names[uid] = f"{row['nome']} {row['cognome']}".strip()
                
        start_date = f"{anno}-{mese:02d}-01"
        end_date = f"{anno}-{mese:02d}-{num_days:02d}"

        fest_rows = c.execute(text("""
            SELECT data FROM festivita 
            WHERE data >= :start AND data <= :end
        """), {"start": start_date, "end": end_date}).mappings().all()
        festivita_dates = {r["data"] for r in fest_rows}

        short_wd_names = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"]
        giorni_lavorativi = []
        is_current_month = (anno == oggi.year and mese == oggi.month)

        last_week_num = None
        for day_num in range(1, num_days + 1):
            cur_dt = date(anno, mese, day_num)
            cur_dt_str = cur_dt.isoformat()
            if cur_dt.weekday() in (5, 6) or cur_dt_str in festivita_dates:
                continue

            week_num = cur_dt.isocalendar()[1]
            is_first_day_of_week = (last_week_num is not None and week_num != last_week_num)
            last_week_num = week_num
            is_today = is_current_month and (day_num == oggi.day)

            giorni_lavorativi.append({
                "giorno": day_num,
                "data_str": cur_dt_str,
                "giorno_settimana": short_wd_names[cur_dt.weekday()],
                "week_num": week_num,
                "is_even_week": (week_num % 2 == 0),
                "is_first_day_of_week": is_first_day_of_week,
                "is_today": is_today
            })

        assenze_rows = c.execute(text("""
            SELECT user_id, data_inizio, data_fine FROM assenze
            WHERE data_inizio <= :end AND data_fine >= :start
        """), {"start": start_date, "end": end_date}).mappings().all()
        
        absent_on_day = {d["data_str"]: set() for d in giorni_lavorativi}
        for a in assenze_rows:
            for d in giorni_lavorativi:
                if a["data_inizio"] <= d["data_str"] <= a["data_fine"]:
                    absent_on_day[d["data_str"]].add(a["user_id"])
                    
        ensure_copertura_servizi_table(c)
        try:
            scelte_rows = c.execute(text("""
                SELECT servizio_id, user_id, data, copre FROM copertura_servizi_scelte
                WHERE data >= :start AND data <= :end
            """), {"start": start_date, "end": end_date}).mappings().all()
            opt_outs = {(r["servizio_id"], r["user_id"], r["data"]) for r in scelte_rows if r["copre"] == 0}
        except Exception:
            opt_outs = set()
        
        report_data = []
        for r_nome, s_dict in reparti_dict.items():
            rep_data = {"reparto": r_nome, "servizi": []}
            for sid, s_info in s_dict.items():
                s_desc = s_info["descrizione"]
                users = s_info["users"]
                copertura = []
                for d in giorni_lavorativi:
                    day_num = d["giorno"]
                    dt_str = d["data_str"]
                    present_users_ids = {uid for uid in users if uid not in absent_on_day[dt_str]}
                    covering_users_ids = {uid for uid in present_users_ids if (sid, uid, dt_str) not in opt_outs}
                    
                    present_names = sorted([user_names[uid] for uid in present_users_ids if uid in user_names])
                    covering_names = sorted([user_names[uid] for uid in covering_users_ids if uid in user_names])
                    opted_out_names = sorted([user_names[uid] for uid in (present_users_ids - covering_users_ids) if uid in user_names])
                    
                    if covering_users_ids:
                        tooltip = f"{len(covering_users_ids)} coprono: {', '.join(covering_names)} ({len(present_users_ids)} presenti su {len(users)})"
                        if opted_out_names:
                            tooltip += f" — Non coprono: {', '.join(opted_out_names)}"
                    else:
                        if present_users_ids:
                            tooltip = f"0 coprono (servizio scoperto!) — Presenti ma non coprono: {', '.join(opted_out_names)}"
                        else:
                            tooltip = "0 coprono (servizio scoperto!) — Nessun operatore presente"
                            
                    target_present = bool(target_user_id and target_user_id in present_users_ids)
                    target_copre = bool(target_user_id and target_user_id in covering_users_ids)

                    copertura.append({
                        "giorno": day_num,
                        "data_str": dt_str,
                        "giorno_settimana": d["giorno_settimana"],
                        "week_num": d["week_num"],
                        "is_even_week": d["is_even_week"],
                        "is_first_day_of_week": d["is_first_day_of_week"],
                        "is_today": d["is_today"],
                        "presenti": len(present_users_ids),
                        "coprono": len(covering_users_ids),
                        "totale": len(users),
                        "tooltip": tooltip,
                        "target_present": target_present,
                        "target_copre": target_copre
                    })
                rep_data["servizi"].append({
                    "servizio_id": sid,
                    "descrizione": s_desc,
                    "operatori_ids": list(users),
                    "copertura": copertura
                })
            report_data.append(rep_data)
            
    can_edit_copertura = False
    if user:
        if user.get("ruolo") in ("admin", "responsabile"):
            can_edit_copertura = True
        elif target_user_id and user.get("id") == target_user_id:
            can_edit_copertura = True

    mesi_nomi = ["Gennaio", "Febbraio", "Marzo", "Aprile", "Maggio", "Giugno", "Luglio", "Agosto", "Settembre", "Ottobre", "Novembre", "Dicembre"]
    return templates.TemplateResponse(r, "report_copertura.html", {
        "request": r, 
        "cfg": CFG, 
        "user": user, 
        "report_data": report_data, 
        "anno": anno, 
        "mese": mese, 
        "nome_mese": mesi_nomi[mese-1], 
        "giorni_lavorativi": giorni_lavorativi,
        "reparti_list": reparti_list,
        "selected_reparto_id": target_reparto_id,
        "operatori_list": operatori_list,
        "selected_operatore_id": target_user_id,
        "selected_operatore_nome": selected_operatore_nome,
        "can_edit_copertura": can_edit_copertura
    })

@app.post("/api/copertura-servizi/toggle")
def api_toggle_copertura(
    r: Request,
    servizio_id: int = Form(...),
    user_id: int = Form(...),
    data: str = Form(...)
):
    user = current_user(r)
    if not user:
        return JSONResponse({"ok": False, "error": "Non autenticato"}, status_code=401)
    
    if user.get("ruolo") not in ("admin", "responsabile") and user.get("id") != user_id:
        return JSONResponse({"ok": False, "error": "Non autorizzato"}, status_code=403)
        
    with engine.begin() as conn:
        ensure_copertura_servizi_table(conn)
        cur = conn.execute(text("""
            SELECT copre FROM copertura_servizi_scelte
            WHERE servizio_id = :sid AND user_id = :uid AND data = :dt
        """), {"sid": servizio_id, "uid": user_id, "dt": data}).scalar()
        
        # Default is 1 (copre). If None or 1, toggle to 0. If 0, toggle to 1.
        new_copre = 0 if (cur is None or cur == 1) else 1
        
        if cur is None:
            conn.execute(text("""
                INSERT INTO copertura_servizi_scelte (servizio_id, user_id, data, copre)
                VALUES (:sid, :uid, :dt, :c)
            """), {"sid": servizio_id, "uid": user_id, "dt": data, "c": new_copre})
        else:
            conn.execute(text("""
                UPDATE copertura_servizi_scelte SET copre = :c
                WHERE servizio_id = :sid AND user_id = :uid AND data = :dt
            """), {"c": new_copre, "sid": servizio_id, "uid": user_id, "dt": data})
            
        # Ricalcola copertura per questo servizio e data
        op_rows = conn.execute(text("""
            SELECT u.user_id, u.nome, u.cognome
            FROM operatori_servizi os
            JOIN users u ON os.user_id = u.user_id
            WHERE os.servizio_id = :sid AND u.attivo = 1 AND u.ruolo != 'admin'
        """), {"sid": servizio_id}).mappings().all()
        
        assigned_uids = {row["user_id"] for row in op_rows}
        user_names = {row["user_id"]: f"{row['nome']} {row['cognome']}".strip() for row in op_rows}
        
        abs_rows = conn.execute(text("""
            SELECT user_id FROM assenze
            WHERE data_inizio <= :dt AND data_fine >= :dt
        """), {"dt": data}).scalars().all()
        abs_uids = set(abs_rows)
        
        present_uids = assigned_uids - abs_uids
        
        opt_rows = conn.execute(text("""
            SELECT user_id FROM copertura_servizi_scelte
            WHERE servizio_id = :sid AND data = :dt AND copre = 0
        """), {"sid": servizio_id, "dt": data}).scalars().all()
        opted_out_uids = set(opt_rows)
        
        covering_uids = present_uids - opted_out_uids
        
        present_names = sorted([user_names[uid] for uid in present_uids if uid in user_names])
        covering_names = sorted([user_names[uid] for uid in covering_uids if uid in user_names])
        opted_out_names = sorted([user_names[uid] for uid in (present_uids - covering_uids) if uid in user_names])
        
        if len(covering_uids) > 0:
            tooltip = f"{len(covering_uids)} coprono: {', '.join(covering_names)} ({len(present_uids)} presenti su {len(assigned_uids)})"
            if opted_out_names:
                tooltip += f" — Non coprono: {', '.join(opted_out_names)}"
        else:
            if len(present_uids) > 0:
                tooltip = f"0 coprono (servizio scoperto!) — Presenti ma non coprono: {', '.join(opted_out_names)}"
            else:
                tooltip = "0 coprono (servizio scoperto!) — Nessun operatore presente"

    return JSONResponse({
        "ok": True,
        "copre": bool(new_copre),
        "coprono": len(covering_uids),
        "presenti": len(present_uids),
        "totale": len(assigned_uids),
        "tooltip": tooltip
    })

@app.get("/admin/reparti", response_class=HTMLResponse)
def admin_reparti(r: Request, error: str = None):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.connect() as c:
        reparti_raw = c.execute(text("SELECT reparto_id, nome, descrizione, accetta_ticket, reperibilita_h24, reperibilita_orario_inizio, reperibilita_festivo_inizio FROM reparti ORDER BY nome")).mappings().all()
        reparti = []
        for rep in reparti_raw:
            r_dict = dict(rep)
            rid = rep["reparto_id"]
            turni = c.execute(text("SELECT tipo_giorno, ordine_turno, durata_ore FROM reparti_reperibilita_turni WHERE reparto_id = :rid ORDER BY ordine_turno"), {"rid": rid}).mappings().all()
            r_dict["turni_feriali"] = [dict(t) for t in turni if t["tipo_giorno"] == "feriale"]
            r_dict["turni_festivi"] = [dict(t) for t in turni if t["tipo_giorno"] == "festivo"]
            reparti.append(r_dict)
    return templates.TemplateResponse(r, "admin_reparti.html", {"request": r, "cfg": CFG, "user": user, "reparti": reparti, "error": error})

@app.get("/admin/servizi", response_class=HTMLResponse)
def admin_servizi(r: Request, error: str = None):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.connect() as c:
        servizi_raw = c.execute(text("""
            SELECT s.servizio_id, s.descrizione, s.descrizione_lunga, s.reparto_id, s.accetta_ticket, s.note, s.reperibilita_h24, s.sede_erogazione_id,
                   r.nome AS reparto_nome, r.reperibilita_h24 AS reparto_reperibilita_h24,
                   se.nome AS sede_erogazione_nome
            FROM servizi s 
            LEFT JOIN reparti r ON s.reparto_id = r.reparto_id 
            LEFT JOIN sedi se ON s.sede_erogazione_id = se.sede_id
            ORDER BY r.nome, s.descrizione
        """)).mappings().all()
        reparti = c.execute(text("SELECT reparto_id, nome, reperibilita_h24 FROM reparti ORDER BY nome")).mappings().all()
        sedi = c.execute(text("SELECT sede_id, nome FROM sedi ORDER BY nome")).mappings().all()
        argomenti = c.execute(text("SELECT a.argomento_id, a.descrizione, a.descrizione_lunga, a.servizio_id, s.descrizione AS servizio_nome FROM argomenti a JOIN servizi s ON a.servizio_id = s.servizio_id ORDER BY s.descrizione, a.descrizione")).mappings().all()
        
        # Aggrega argomenti per servizio
        argomenti_per_servizio = {}
        for a in argomenti:
            sid = a["servizio_id"]
            if sid not in argomenti_per_servizio:
                argomenti_per_servizio[sid] = []
            argomenti_per_servizio[sid].append(dict(a))

        # Aggrega fornitori e argomenti associati a ciascun servizio
        servizi = []
        for s in servizi_raw:
            sid = s["servizio_id"]
            fornitori_list = c.execute(text("""
                SELECT f.fornitore_id, f.ragione_sociale, sf.principale
                FROM servizi_fornitori sf
                JOIN fornitori f ON sf.fornitore_id = f.fornitore_id
                WHERE sf.servizio_id = :sid
                ORDER BY sf.principale DESC, f.ragione_sociale ASC
            """), {"sid": sid}).mappings().all()
            s_dict = dict(s)
            s_dict["fornitori"] = [dict(f) for f in fornitori_list]
            s_dict["argomenti"] = argomenti_per_servizio.get(sid, [])
            s_dict["num_argomenti"] = len(s_dict["argomenti"])
            servizi.append(s_dict)

    return templates.TemplateResponse(r, "admin_servizi.html", {"request": r, "cfg": CFG, "user": user, "servizi": servizi, "reparti": reparti, "sedi": sedi, "argomenti": argomenti, "error": error})

@app.post("/admin/reparto")
async def add_reparto(
    r: Request,
    nome: str = Form(...),
    descrizione: str = Form(""),
    accetta_ticket: int = Form(0),
    reperibilita_h24: int = Form(0),
    reperibilita_orario_inizio: str = Form("18:00"),
    reperibilita_festivo_inizio: str = Form("08:00"),
    reperibilita_note: str = Form("")
):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    rep_h24 = 1 if reperibilita_h24 else 0
    rep_ora = (reperibilita_orario_inizio or "18:00").strip()
    rep_fest_ora = (reperibilita_festivo_inizio or "08:00").strip()
    
    form_data = await r.form()
    feriali_durate = form_data.getlist("feriale_turni_durata")
    festivi_durate = form_data.getlist("festivo_turni_durata")

    with engine.begin() as c:
        cursor = c.execute(text("""
            INSERT INTO reparti (nome, descrizione, accetta_ticket, reperibilita_h24, reperibilita_orario_inizio, reperibilita_festivo_inizio, reperibilita_note) 
            VALUES (:nome, :descrizione, :at, :rep_h24, :rep_ora, :rep_fest_ora, :rep_note)
        """), {
            "nome": nome,
            "descrizione": descrizione,
            "at": accetta_ticket,
            "rep_h24": rep_h24,
            "rep_ora": rep_ora,
            "rep_fest_ora": rep_fest_ora,
            "rep_note": reperibilita_note.strip() if reperibilita_note else ""
        })
        reparto_id = cursor.lastrowid
        if not reparto_id:
            reparto_id = c.execute(text("SELECT reparto_id FROM reparti WHERE nome = :nome ORDER BY reparto_id DESC LIMIT 1"), {"nome": nome}).scalar()

        if rep_h24 and reparto_id:
            for idx, d_str in enumerate(feriali_durate, start=1):
                try:
                    d_val = float(d_str)
                    if d_val > 0:
                        c.execute(text("""
                            INSERT INTO reparti_reperibilita_turni (reparto_id, tipo_giorno, ordine_turno, durata_ore)
                            VALUES (:rid, 'feriale', :ord, :dur)
                        """), {"rid": reparto_id, "ord": idx, "dur": d_val})
                except (ValueError, TypeError):
                    pass
            for idx, d_str in enumerate(festivi_durate, start=1):
                try:
                    d_val = float(d_str)
                    if d_val > 0:
                        c.execute(text("""
                            INSERT INTO reparti_reperibilita_turni (reparto_id, tipo_giorno, ordine_turno, durata_ore)
                            VALUES (:rid, 'festivo', :ord, :dur)
                        """), {"rid": reparto_id, "ord": idx, "dur": d_val})
                except (ValueError, TypeError):
                    pass

    return RedirectResponse(url="/admin/reparti", status_code=303)

@app.get("/admin/reparto/{reparto_id}/modifica", response_class=HTMLResponse)
def edit_reparto_form(r: Request, reparto_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.connect() as c:
        reparto = c.execute(text("SELECT * FROM reparti WHERE reparto_id = :id"), {"id": reparto_id}).mappings().first()
        if not reparto: return RedirectResponse(url="/admin/reparti")
        turni_feriali = c.execute(text("SELECT * FROM reparti_reperibilita_turni WHERE reparto_id = :id AND tipo_giorno = 'feriale' ORDER BY ordine_turno"), {"id": reparto_id}).mappings().all()
        turni_festivi = c.execute(text("SELECT * FROM reparti_reperibilita_turni WHERE reparto_id = :id AND tipo_giorno = 'festivo' ORDER BY ordine_turno"), {"id": reparto_id}).mappings().all()
    return templates.TemplateResponse(r, "edit_reparto.html", {
        "request": r, "cfg": CFG, "user": user, "reparto": reparto,
        "turni_feriali": [dict(t) for t in turni_feriali],
        "turni_festivi": [dict(t) for t in turni_festivi]
    })

@app.post("/admin/reparto/{reparto_id}/modifica")
async def edit_reparto_action(
    r: Request,
    reparto_id: int,
    nome: str = Form(...),
    descrizione: str = Form(""),
    accetta_ticket: int = Form(0),
    reperibilita_h24: int = Form(0),
    reperibilita_orario_inizio: str = Form("18:00"),
    reperibilita_festivo_inizio: str = Form("08:00"),
    reperibilita_note: str = Form("")
):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    rep_h24 = 1 if reperibilita_h24 else 0
    rep_ora = (reperibilita_orario_inizio or "18:00").strip()
    rep_fest_ora = (reperibilita_festivo_inizio or "08:00").strip()
    
    form_data = await r.form()
    feriali_durate = form_data.getlist("feriale_turni_durata")
    festivi_durate = form_data.getlist("festivo_turni_durata")

    rep_note = (reperibilita_note or "").strip()

    with engine.begin() as c:
        if rep_h24:
            c.execute(text("""
                UPDATE reparti 
                SET nome = :nome, descrizione = :desc, accetta_ticket = :at,
                    reperibilita_h24 = 1, reperibilita_orario_inizio = :rep_ora,
                    reperibilita_festivo_inizio = :rep_fest_ora,
                    reperibilita_note = :rep_note 
                WHERE reparto_id = :id
            """), {
                "nome": nome, "desc": descrizione, "at": accetta_ticket,
                "rep_ora": rep_ora, "rep_fest_ora": rep_fest_ora,
                "rep_note": rep_note,
                "id": reparto_id
            })
            
            # Sostituisci i turni solo quando la reperibilità è attiva
            c.execute(text("DELETE FROM reparti_reperibilita_turni WHERE reparto_id = :id"), {"id": reparto_id})
            for idx, d_str in enumerate(feriali_durate, start=1):
                try:
                    d_val = float(d_str)
                    if d_val > 0:
                        c.execute(text("""
                            INSERT INTO reparti_reperibilita_turni (reparto_id, tipo_giorno, ordine_turno, durata_ore)
                            VALUES (:rid, 'feriale', :ord, :dur)
                        """), {"rid": reparto_id, "ord": idx, "dur": d_val})
                except (ValueError, TypeError):
                    pass
            for idx, d_str in enumerate(festivi_durate, start=1):
                try:
                    d_val = float(d_str)
                    if d_val > 0:
                        c.execute(text("""
                            INSERT INTO reparti_reperibilita_turni (reparto_id, tipo_giorno, ordine_turno, durata_ore)
                            VALUES (:rid, 'festivo', :ord, :dur)
                        """), {"rid": reparto_id, "ord": idx, "dur": d_val})
                except (ValueError, TypeError):
                    pass
        else:
            # Se la reperibilità viene disabilitata:
            # 1. Imposta reperibilita_h24 = 0 (mantenendo invariati nome, descrizione, accetta_ticket, orari di riferimento e note)
            # 2. NON eliminare i turni configurati (reparti_reperibilita_turni rimangono intatti)
            # 3. NON azzerare la reperibilità dei singoli servizi collegati
            c.execute(text("""
                UPDATE reparti 
                SET nome = :nome, descrizione = :desc, accetta_ticket = :at,
                    reperibilita_h24 = 0,
                    reperibilita_note = :rep_note
                WHERE reparto_id = :id
            """), {
                "nome": nome, "desc": descrizione, "at": accetta_ticket,
                "rep_note": rep_note,
                "id": reparto_id
            })

    return RedirectResponse(url="/admin/reparti", status_code=303)

@app.post("/admin/reparto/delete")
def delete_reparto(r: Request, reparto_id: int = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.begin() as c:
        # Prevenzione eliminazione se in uso
        t_count = c.execute(text("SELECT COUNT(*) FROM tickets WHERE reparto_id = :id"), {"id": reparto_id}).scalar()
        s_count = c.execute(text("SELECT COUNT(*) FROM servizi WHERE reparto_id = :id"), {"id": reparto_id}).scalar()
        u_count = c.execute(text("SELECT COUNT(*) FROM users WHERE reparto_id = :id"), {"id": reparto_id}).scalar()
        if t_count > 0 or s_count > 0 or u_count > 0:
            return RedirectResponse(url="/admin/reparti?error=in_uso", status_code=303)
            
        c.execute(text("DELETE FROM reparti WHERE reparto_id = :id"), {"id": reparto_id})
    return RedirectResponse(url="/admin/reparti", status_code=303)

@app.post("/admin/servizio")
def add_servizio(
    r: Request,
    descrizione: str = Form(...),
    descrizione_lunga: str = Form(""),
    note: str = Form(""),
    reparto_id: int = Form(...),
    accetta_ticket: int = Form(0),
    reperibilita_h24: int = Form(0),
    sede_erogazione_id: str = Form("")
):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.begin() as c:
        rep_h24 = c.execute(text("SELECT reperibilita_h24 FROM reparti WHERE reparto_id = :rid"), {"rid": reparto_id}).scalar() or 0
        service_rep_h24 = 1 if (reperibilita_h24 and rep_h24) else 0
        desc_lunga = "" if (hasattr(descrizione_lunga, "default") or descrizione_lunga is None) else str(descrizione_lunga)
        note_val = "" if (hasattr(note, "default") or note is None) else str(note)
        sede_erog_id = int(sede_erogazione_id) if (sede_erogazione_id and str(sede_erogazione_id).strip().isdigit() and int(sede_erogazione_id) > 0) else None
        c.execute(text("""
            INSERT INTO servizi (descrizione, descrizione_lunga, reparto_id, accetta_ticket, note, reperibilita_h24, sede_erogazione_id) 
            VALUES (:descrizione, :descrizione_lunga, :reparto_id, :at, :note, :rep_h24, :sede_erog_id)
        """), {
            "descrizione": descrizione,
            "descrizione_lunga": desc_lunga,
            "reparto_id": reparto_id,
            "at": accetta_ticket,
            "note": note_val,
            "rep_h24": service_rep_h24,
            "sede_erog_id": sede_erog_id
        })
    return RedirectResponse(url="/admin/servizi", status_code=303)

@app.get("/admin/servizio/{servizio_id}/modifica", response_class=HTMLResponse)
def edit_servizio_form(r: Request, servizio_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.connect() as c:
        servizio = c.execute(text("SELECT * FROM servizi WHERE servizio_id = :id"), {"id": servizio_id}).mappings().first()
        if not servizio: return RedirectResponse(url="/admin/servizi")
        reparti = c.execute(text("SELECT reparto_id, nome, reperibilita_h24 FROM reparti ORDER BY nome")).mappings().all()
        sedi = c.execute(text("SELECT sede_id, nome FROM sedi ORDER BY nome")).mappings().all()
        tutti_fornitori = c.execute(text("SELECT fornitore_id, ragione_sociale FROM fornitori WHERE attivo = 1 ORDER BY ragione_sociale")).mappings().all()
        fornitori_associati = c.execute(text("""
            SELECT sf.fornitore_id, sf.note as sf_note, sf.principale, f.ragione_sociale
            FROM servizi_fornitori sf
            JOIN fornitori f ON sf.fornitore_id = f.fornitore_id
            WHERE sf.servizio_id = :sid
            ORDER BY sf.principale DESC, f.ragione_sociale ASC
        """), {"sid": servizio_id}).mappings().all()
        fornitori_ids = [fa["fornitore_id"] for fa in fornitori_associati]
    return templates.TemplateResponse(r, "edit_servizio.html", {
        "request": r, "cfg": CFG, "user": user, "servizio": servizio, "reparti": reparti, "sedi": sedi,
        "tutti_fornitori": tutti_fornitori, "fornitori_associati": fornitori_associati, "fornitori_ids": fornitori_ids
    })

@app.post("/admin/servizio/{servizio_id}/modifica")
async def edit_servizio_action(
    r: Request,
    servizio_id: int,
    descrizione: str = Form(...),
    descrizione_lunga: str = Form(""),
    note: str = Form(""),
    reparto_id: int = Form(...),
    accetta_ticket: int = Form(0),
    reperibilita_h24: int = Form(0),
    sede_erogazione_id: str = Form("")
):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    
    # Leggi form data per raccogliere eventuali fornitori_ids selezionati
    form_data = await r.form()
    fornitori_ids = form_data.getlist("fornitori_ids")

    with engine.begin() as c:
        rep_h24 = c.execute(text("SELECT reperibilita_h24 FROM reparti WHERE reparto_id = :rid"), {"rid": reparto_id}).scalar() or 0
        service_rep_h24 = 1 if (reperibilita_h24 and rep_h24) else 0
        desc_lunga = "" if (hasattr(descrizione_lunga, "default") or descrizione_lunga is None) else str(descrizione_lunga)
        note_val = "" if (hasattr(note, "default") or note is None) else str(note)
        sede_erog_id = int(sede_erogazione_id) if (sede_erogazione_id and str(sede_erogazione_id).strip().isdigit() and int(sede_erogazione_id) > 0) else None

        c.execute(text("""
            UPDATE servizi 
            SET descrizione = :desc, descrizione_lunga = :desc_lunga, reparto_id = :rid, 
                accetta_ticket = :at, note = :note, reperibilita_h24 = :rep_h24,
                sede_erogazione_id = :sede_erog_id
            WHERE servizio_id = :id
        """), {
            "desc": descrizione,
            "desc_lunga": desc_lunga,
            "rid": reparto_id,
            "at": accetta_ticket,
            "note": note_val,
            "rep_h24": service_rep_h24,
            "sede_erog_id": sede_erog_id,
            "id": servizio_id
        })
        
        # Aggiorna associazioni fornitori
        c.execute(text("DELETE FROM servizi_fornitori WHERE servizio_id = :sid"), {"sid": servizio_id})
        for fid in fornitori_ids:
            if fid and str(fid).isdigit():
                c.execute(text("INSERT INTO servizi_fornitori (servizio_id, fornitore_id) VALUES (:sid, :fid)"), {"sid": servizio_id, "fid": int(fid)})

    return RedirectResponse(url="/admin/servizi", status_code=303)

@app.post("/admin/servizio/{servizio_id}/toggle-accetta")
def toggle_servizio_accetta(r: Request, servizio_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.begin() as c:
        current = c.execute(text("SELECT accetta_ticket FROM servizi WHERE servizio_id = :id"), {"id": servizio_id}).scalar()
        new_val = 0 if current else 1
        c.execute(text("UPDATE servizi SET accetta_ticket = :new_val WHERE servizio_id = :id"), {"new_val": new_val, "id": servizio_id})
    return {"status": "success", "new_val": new_val}

@app.post("/admin/servizio/delete")
def delete_servizio(r: Request, servizio_id: int = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.begin() as c:
        # Prevenzione eliminazione se in uso
        t_count = c.execute(text("SELECT COUNT(*) FROM tickets WHERE servizio_id = :id"), {"id": servizio_id}).scalar()
        os_count = c.execute(text("SELECT COUNT(*) FROM operatori_servizi WHERE servizio_id = :id"), {"id": servizio_id}).scalar()
        if t_count > 0 or os_count > 0:
            return RedirectResponse(url="/admin/servizi?error=in_uso", status_code=303)
            
        c.execute(text("DELETE FROM servizi WHERE servizio_id = :id"), {"id": servizio_id})
    return RedirectResponse(url="/admin/servizi", status_code=303)

@app.post("/admin/argomento")
def add_argomento(r: Request, descrizione: str = Form(...), servizio_id: int = Form(...), descrizione_lunga: str = Form(None)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    desc_l = descrizione_lunga.strip() if descrizione_lunga and descrizione_lunga.strip() else None
    with engine.begin() as c:
        c.execute(text("INSERT INTO argomenti (descrizione, descrizione_lunga, servizio_id) VALUES (:descrizione, :descrizione_lunga, :servizio_id)"),
                  {"descrizione": descrizione.strip(), "descrizione_lunga": desc_l, "servizio_id": servizio_id})
    return RedirectResponse(url="/admin/servizi", status_code=303)

@app.post("/admin/argomento/edit")
def edit_argomento(r: Request, argomento_id: int = Form(...), descrizione: str = Form(...), servizio_id: int = Form(...), descrizione_lunga: str = Form(None)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    desc_l = descrizione_lunga.strip() if descrizione_lunga and descrizione_lunga.strip() else None
    with engine.begin() as c:
        c.execute(text("""
            UPDATE argomenti
            SET descrizione = :descrizione,
                descrizione_lunga = :descrizione_lunga,
                servizio_id = :servizio_id
            WHERE argomento_id = :id
        """), {
            "id": argomento_id,
            "descrizione": descrizione.strip(),
            "descrizione_lunga": desc_l,
            "servizio_id": servizio_id
        })
    return RedirectResponse(url="/admin/servizi", status_code=303)

@app.post("/admin/argomento/delete")
def delete_argomento(r: Request, argomento_id: int = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.begin() as c:
        # Prevenzione eliminazione se in uso
        t_count = c.execute(text("SELECT COUNT(*) FROM tickets WHERE argomento_id = :id"), {"id": argomento_id}).scalar() or 0
        if t_count > 0:
            return RedirectResponse(url="/admin/servizi?error=argomento_in_uso", status_code=303)
        c.execute(text("DELETE FROM argomenti WHERE argomento_id = :id"), {"id": argomento_id})
    return RedirectResponse(url="/admin/servizi", status_code=303)

@app.get("/admin/sedi", response_class=HTMLResponse)
def admin_sedi(r: Request, error: str = None):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.connect() as c:
        sedi = c.execute(text("""
            SELECT s.sede_id, s.nome, s.indirizzo, c.nome as comune_nome 
            FROM sedi s 
            LEFT JOIN comuni c ON s.comune_id = c.comune_id 
            ORDER BY c.nome, s.nome
        """)).mappings().all()
        comuni = c.execute(text("SELECT comune_id, nome FROM comuni ORDER BY nome")).mappings().all()
    return templates.TemplateResponse(r, "admin_sedi.html", {"request": r, "cfg": CFG, "user": user, "sedi": sedi, "comuni": comuni, "error": error})

@app.post("/admin/sede")
def add_sede(r: Request, nome: str = Form(...), comune_id: str = Form(None), indirizzo: str = Form(None)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    comune_id_val = int(comune_id) if comune_id and str(comune_id).isdigit() else None
    indirizzo_val = indirizzo.strip() if indirizzo else None
    with engine.begin() as c:
        c.execute(text("INSERT INTO sedi (nome, comune_id, indirizzo) VALUES (:nome, :cid, :indirizzo)"), {"nome": nome, "cid": comune_id_val, "indirizzo": indirizzo_val})
    return RedirectResponse(url="/admin/sedi", status_code=303)

@app.get("/admin/sede/{sede_id}/modifica", response_class=HTMLResponse)
def edit_sede_form(r: Request, sede_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.connect() as c:
        sede = c.execute(text("SELECT * FROM sedi WHERE sede_id = :id"), {"id": sede_id}).mappings().first()
        if not sede: return RedirectResponse(url="/admin/sedi")
        comuni = c.execute(text("SELECT comune_id, nome FROM comuni ORDER BY nome")).mappings().all()
    return templates.TemplateResponse(r, "edit_sede.html", {"request": r, "cfg": CFG, "user": user, "sede": sede, "comuni": comuni})

@app.post("/admin/sede/{sede_id}/modifica")
def edit_sede_action(r: Request, sede_id: int, nome: str = Form(...), comune_id: str = Form(None), indirizzo: str = Form(None)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    comune_id_val = int(comune_id) if comune_id and str(comune_id).isdigit() else None
    indirizzo_val = indirizzo.strip() if indirizzo else None
    with engine.begin() as c:
        c.execute(text("UPDATE sedi SET nome = :nome, comune_id = :cid, indirizzo = :indirizzo WHERE sede_id = :id"),
                  {"nome": nome, "cid": comune_id_val, "indirizzo": indirizzo_val, "id": sede_id})
    return RedirectResponse(url="/admin/sedi", status_code=303)

@app.post("/admin/sede/delete")
def delete_sede(r: Request, sede_id: int = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.begin() as c:
        # Prevenzione eliminazione se in uso
        u_count = c.execute(text("SELECT COUNT(*) FROM users WHERE sede_id = :id"), {"id": sede_id}).scalar()
        if u_count > 0:
            return RedirectResponse(url="/admin/sedi?error=in_uso", status_code=303)
            
        c.execute(text("DELETE FROM sedi WHERE sede_id = :id"), {"id": sede_id})
    return RedirectResponse(url="/admin/sedi", status_code=303)

# ===== IMPORTAZIONE CSV =====

@app.get("/admin/import-export", response_class=HTMLResponse)
def admin_import_export_page(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    return templates.TemplateResponse(r, "admin_import_export.html", {"request": r, "cfg": CFG, "user": user})

@app.post("/admin/import/full")
async def import_full(r: Request, file: UploadFile = File(...), svuota_db: str = Form(None)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    try:
        contents = await file.read()
        data = json.loads(contents.decode("utf-8"))
        
        with engine.begin() as c:
            if svuota_db == "1":
                c.execute(text("DELETE FROM operatori_servizi"))
                c.execute(text("DELETE FROM users WHERE user_id != 1"))
                c.execute(text("DELETE FROM giacenze"))
                c.execute(text("DELETE FROM magazzini"))
                c.execute(text("DELETE FROM materiali"))
                c.execute(text("DELETE FROM servizi"))
                c.execute(text("DELETE FROM reparti"))
                c.execute(text("DELETE FROM categorie"))
                c.execute(text("DELETE FROM sedi"))
                c.execute(text("DELETE FROM comuni"))
                
            # Comuni
            for com in data.get("comuni", []):
                if not c.execute(text("SELECT comune_id FROM comuni WHERE nome = :n"), {"n": com["nome"]}).scalar():
                    c.execute(text("INSERT INTO comuni (nome) VALUES (:n)"), {"n": com["nome"]})
            # Sedi
            for s in data.get("sedi", []):
                com_id = c.execute(text("SELECT comune_id FROM comuni WHERE nome = :n"), {"n": s.get("comune")}).scalar()
                if not c.execute(text("SELECT sede_id FROM sedi WHERE nome = :n"), {"n": s["nome"]}).scalar():
                    c.execute(text("INSERT INTO sedi (nome, comune_id) VALUES (:n, :cid)"), {"n": s["nome"], "cid": com_id})
            # Categorie
            for cat in data.get("categorie", []):
                if not c.execute(text("SELECT categoria_id FROM categorie WHERE nome = :n"), {"n": cat["nome"]}).scalar():
                    c.execute(text("INSERT INTO categorie (nome) VALUES (:n)"), {"n": cat["nome"]})
            # Reparti
            for rep in data.get("reparti", []):
                if not c.execute(text("SELECT reparto_id FROM reparti WHERE nome = :n"), {"n": rep["nome"]}).scalar():
                    c.execute(text("INSERT INTO reparti (nome, descrizione, accetta_ticket) VALUES (:n, :d, :a)"),
                              {"n": rep["nome"], "d": rep.get("descrizione", ""), "a": rep.get("accetta_ticket", 1)})
            # Servizi
            for serv in data.get("servizi", []):
                rep_id = c.execute(text("SELECT reparto_id FROM reparti WHERE nome = :n"), {"n": serv.get("reparto")}).scalar()
                if rep_id and not c.execute(text("SELECT servizio_id FROM servizi WHERE descrizione = :d AND reparto_id = :rid"), {"d": serv["descrizione"], "rid": rep_id}).scalar():
                    c.execute(text("INSERT INTO servizi (descrizione, descrizione_lunga, reparto_id, accetta_ticket) VALUES (:d, :dl, :rid, :at)"), {"d": serv["descrizione"], "dl": serv.get("descrizione_lunga", ""), "rid": rep_id, "at": serv.get("accetta_ticket", 1)})
            # Materiali
            for mat in data.get("materiali", []):
                cat_id = c.execute(text("SELECT categoria_id FROM categorie WHERE nome = :n"), {"n": mat.get("categoria")}).scalar()
                if not c.execute(text("SELECT materiale_id FROM materiali WHERE nome = :n"), {"n": mat["nome"]}).scalar():
                    c.execute(text("INSERT INTO materiali (nome, categoria_id) VALUES (:n, :cid)"), 
                              {"n": mat["nome"], "cid": cat_id})
            # Magazzini
            for mag in data.get("magazzini", []):
                sede_id = c.execute(text("SELECT sede_id FROM sedi WHERE nome = :n"), {"n": mag.get("sede")}).scalar()
                cat_id = c.execute(text("SELECT categoria_id FROM categorie WHERE nome = :n"), {"n": mag.get("categoria")}).scalar()
                rep_id = c.execute(text("SELECT reparto_id FROM reparti WHERE nome = :n"), {"n": mag.get("reparto")}).scalar()
                if not c.execute(text("SELECT magazzino_id FROM magazzini WHERE nome = :n"), {"n": mag["nome"]}).scalar():
                    c.execute(text("INSERT INTO magazzini (nome, sede_id, categoria_id, reparto_id) VALUES (:n, :sid, :cid, :rid)"),
                              {"n": mag["nome"], "sid": sede_id, "cid": cat_id, "rid": rep_id})
            # Operatori
            def h(p): return bcrypt.hashpw(p.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
            for op in data.get("operatori", []):
                rep_id = c.execute(text("SELECT reparto_id FROM reparti WHERE nome = :n"), {"n": op.get("reparto")}).scalar()
                sede_id = c.execute(text("SELECT sede_id FROM sedi WHERE nome = :n"), {"n": op.get("sede")}).scalar()
                if not c.execute(text("SELECT user_id FROM users WHERE username = :u OR email = :e"), {"u": op["username"], "e": op.get("email")}).scalar():
                    role_val = op.get("ruolo", "assistenza")
                    c.execute(text("""INSERT INTO users (username, password_hash, nome, cognome, email, telefono, ruolo, reparto_id, sede_id, attivo) 
                                      VALUES (:u, :h, :n, :c, :e, :tel, :ruolo, :rid, :sid, 1)"""),
                              {"u": op["username"], "h": h(op["password"]), "n": op.get("nome", ""), "c": op.get("cognome", ""), 
                               "e": op.get("email", ""), "tel": op.get("telefono", ""), "ruolo": role_val, "rid": rep_id, "sid": sede_id})
                    
                    user_id = c.execute(text("SELECT user_id FROM users WHERE username = :u"), {"u": op["username"]}).scalar()
                    if user_id:
                        save_user_roles(c, user_id, [role_val])
                    
                    mags = op.get("magazzino", "")
                    if mags:
                        for m_name in mags.split(","):
                            mag_id = c.execute(text("SELECT magazzino_id FROM magazzini WHERE nome = :n"), {"n": m_name.strip()}).scalar()
                            if mag_id:
                                try:
                                    c.execute(text("INSERT INTO operatori_magazzini (user_id, magazzino_id) VALUES (:uid, :mid)"), {"uid": user_id, "mid": mag_id})
                                except: pass
    
    except Exception as e:
        return RedirectResponse(url="/admin/import-export?msg=import_err", status_code=303)
        
    return RedirectResponse(url="/admin/import-export?msg=import_ok", status_code=303)

@app.get("/admin/export/full.json")
def export_full(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
        
    with engine.connect() as c:
        comuni = c.execute(text("SELECT nome FROM comuni")).mappings().all()
        sedi = c.execute(text("SELECT s.nome, c.nome as comune FROM sedi s LEFT JOIN comuni c ON s.comune_id = c.comune_id")).mappings().all()
        categorie = c.execute(text("SELECT nome FROM categorie")).mappings().all()
        reparti = c.execute(text("SELECT nome, descrizione, accetta_ticket FROM reparti")).mappings().all()
        
        servizi = c.execute(text("""
            SELECT s.descrizione, s.descrizione_lunga, s.accetta_ticket, r.nome as reparto 
            FROM servizi s 
            JOIN reparti r ON s.reparto_id = r.reparto_id
        """)).mappings().all()
        
        materiali = c.execute(text("""
            SELECT m.nome, c.nome as categoria
            FROM materiali m 
            LEFT JOIN categorie c ON m.categoria_id = c.categoria_id
        """)).mappings().all()
        
        magazzini = c.execute(text("""
            SELECT m.nome, s.nome as sede, c.nome as categoria, r.nome as reparto 
            FROM magazzini m 
            LEFT JOIN sedi s ON m.sede_id = s.sede_id 
            LEFT JOIN categorie c ON m.categoria_id = c.categoria_id 
            LEFT JOIN reparti r ON m.reparto_id = r.reparto_id
        """)).mappings().all()
        
        operatori = c.execute(text("""
            SELECT u.username, u.nome, u.cognome, u.email, u.telefono, u.ruolo, 
                   r.nome as reparto, s.nome as sede, GROUP_CONCAT(DISTINCT m.nome) as magazzino
            FROM users u
            LEFT JOIN reparti r ON u.reparto_id = r.reparto_id
            LEFT JOIN sedi s ON u.sede_id = s.sede_id
            LEFT JOIN operatori_magazzini om ON om.user_id = u.user_id
            LEFT JOIN magazzini m ON om.magazzino_id = m.magazzino_id
            WHERE u.user_id != 1
            GROUP BY u.username, u.nome, u.cognome, u.email, u.telefono, u.ruolo, r.nome, s.nome
        """)).mappings().all()

    export_data = {
        "comuni": [dict(x) for x in comuni],
        "sedi": [dict(x) for x in sedi],
        "categorie": [dict(x) for x in categorie],
        "reparti": [dict(x) for x in reparti],
        "servizi": [dict(x) for x in servizi],
        "materiali": [dict(x) for x in materiali],
        "magazzini": [dict(x) for x in magazzini],
        "operatori": [{**dict(op), "password": ""} for op in operatori]
    }
        
    return Response(
        content=json.dumps(export_data, indent=2, ensure_ascii=False),
        media_type="application/json",
        headers={"Content-Disposition": "attachment; filename=esportazione_anagrafiche.json"}
    )

@app.get("/admin/import/esempio.json")
def download_import_esempio(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
        
    esempio = {
      "comuni": [
        {"nome": "Roma"},
        {"nome": "Milano"}
      ],
      "sedi": [
        {"nome": "Sede Centrale", "comune": "Roma"},
        {"nome": "Filiale Milano", "comune": "Milano"}
      ],
      "categorie": [
        {"nome": "Materiale Elettrico"},
        {"nome": "Arredamento Ufficio"}
      ],
      "reparti": [
        {"nome": "Ufficio Tecnico", "descrizione": "Gestione impianti e attrezzature", "accetta_ticket": 1},
        {"nome": "Risorse Umane", "descrizione": "Solo ad uso interno", "accetta_ticket": 0}
      ],
      "servizi": [
        {"descrizione": "Sostituzione Lampadine", "descrizione_lunga": "Richiesta per lampadine esaurite o neon intermittenti negli uffici.", "reparto": "Ufficio Tecnico", "accetta_ticket": 1},
        {"descrizione": "Malfunzionamento Climatizzatori", "descrizione_lunga": "Segnalazione di guasti o rumori insoliti ai condizionatori.", "reparto": "Ufficio Tecnico", "accetta_ticket": 1}
      ],
      "materiali": [
        {"nome": "Lampadina LED", "categoria": "Materiale Elettrico"},
        {"nome": "Sedia Ergonomica", "categoria": "Arredamento Ufficio"}
      ],
      "magazzini": [
        {"nome": "Magazzino Tecnico Roma", "sede": "Sede Centrale", "categoria": "Materiale Elettrico", "reparto": "Ufficio Tecnico"}
      ],
      "operatori": [
        {
          "username": "mario.tecnico",
          "password": "password123",
          "nome": "Mario",
          "cognome": "Rossi",
          "email": "mario.rossi@example.com",
          "telefono": "3331234567",
          "ruolo": "assistenza",
          "reparto": "Ufficio Tecnico",
          "sede": "Sede Centrale",
          "magazzino": "Magazzino Tecnico Roma"
        }
      ]
    }
    return Response(
        content=json.dumps(esempio, indent=2, ensure_ascii=False),
        media_type="application/json",
        headers={"Content-Disposition": "attachment; filename=configurazione_iniziale_esempio.json"}
    )

@app.post("/admin/import/reparti")
async def import_reparti(r: Request, file: UploadFile = File(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    try:
        contents = await file.read()
        stream = io.StringIO(contents.decode("utf-8"))
        reader = csv.DictReader(stream)
        
        with engine.begin() as c:
            for row in reader:
                if row.get("nome"):
                    c.execute(text("""INSERT INTO reparti (nome, descrizione) 
                        VALUES (:nome, :descrizione)"""),
                        {"nome": row.get("nome").strip(), "descrizione": row.get("descrizione", "").strip()})
    except Exception as e:
        pass
    
    return RedirectResponse(url="/admin/reparti", status_code=303)

@app.post("/admin/import/servizi")
async def import_servizi(r: Request, file: UploadFile = File(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    try:
        contents = await file.read()
        stream = io.StringIO(contents.decode("utf-8"))
        reader = csv.DictReader(stream)
        
        with engine.begin() as c:
            for row in reader:
                if row.get("descrizione") and row.get("reparto_id"):
                    c.execute(text("""INSERT INTO servizi (descrizione, reparto_id, accetta_ticket) 
                        VALUES (:descrizione, :reparto_id, 1)"""),
                        {"descrizione": row.get("descrizione").strip(), "reparto_id": int(row.get("reparto_id"))})
    except Exception as e:
        pass
    
    return RedirectResponse(url="/admin/servizi", status_code=303)

@app.post("/admin/import/sedi")
async def import_sedi(r: Request, file: UploadFile = File(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    try:
        contents = await file.read()
        stream = io.StringIO(contents.decode("utf-8"))
        reader = csv.DictReader(stream)
        
        with engine.begin() as c:
            for row in reader:
                if row.get("nome"):
                    com_id = int(row.get("comune_id")) if row.get("comune_id") and str(row.get("comune_id")).isdigit() else None
                    c.execute(text("""INSERT INTO sedi (nome, comune_id) 
                        VALUES (:nome, :cid)"""),
                        {"nome": row.get("nome").strip(), "cid": com_id})
    except Exception as e:
        pass
    
    return RedirectResponse(url="/admin/sedi", status_code=303)

@app.get("/admin/comuni", response_class=HTMLResponse)
def admin_comuni(r: Request, error: str = None):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.connect() as c:
        comuni = c.execute(text("SELECT comune_id, nome FROM comuni ORDER BY nome")).mappings().all()
    return templates.TemplateResponse(r, "admin_comuni.html", {"request": r, "cfg": CFG, "user": user, "comuni": comuni, "error": error})

@app.post("/admin/comune")
def add_comune(r: Request, nome: str = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.begin() as c:
        c.execute(text("INSERT INTO comuni (nome) VALUES (:nome)"), {"nome": nome})
    return RedirectResponse(url="/admin/comuni", status_code=303)

@app.get("/admin/comune/{comune_id}/modifica", response_class=HTMLResponse)
def edit_comune_form(r: Request, comune_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.connect() as c:
        comune = c.execute(text("SELECT * FROM comuni WHERE comune_id = :id"), {"id": comune_id}).mappings().first()
        if not comune: return RedirectResponse(url="/admin/comuni")
    return templates.TemplateResponse(r, "edit_comune.html", {"request": r, "cfg": CFG, "user": user, "comune": comune})

@app.post("/admin/comune/{comune_id}/modifica")
def edit_comune_action(r: Request, comune_id: int, nome: str = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.begin() as c:
        c.execute(text("UPDATE comuni SET nome = :nome WHERE comune_id = :id"),
                  {"nome": nome, "id": comune_id})
    return RedirectResponse(url="/admin/comuni", status_code=303)

@app.post("/admin/comune/delete")
def delete_comune(r: Request, comune_id: int = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.begin() as c:
        s_count = c.execute(text("SELECT COUNT(*) FROM sedi WHERE comune_id = :id"), {"id": comune_id}).scalar()
        if s_count > 0:
            return RedirectResponse(url="/admin/comuni?error=in_uso", status_code=303)
            
        c.execute(text("DELETE FROM comuni WHERE comune_id = :id"), {"id": comune_id})
    return RedirectResponse(url="/admin/comuni", status_code=303)

@app.get("/admin/festivita", response_class=HTMLResponse)
def admin_festivita(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.connect() as c:
        festivita = c.execute(text("""
            SELECT f.*, c.nome as comune_nome 
            FROM festivita f 
            LEFT JOIN comuni c ON f.comune_id = c.comune_id 
            ORDER BY f.data DESC
        """)).mappings().all()
        comuni = c.execute(text("SELECT comune_id, nome FROM comuni ORDER BY nome")).mappings().all()
    return templates.TemplateResponse(r, "admin_festivita.html", {
        "request": r, "cfg": CFG, "user": user, 
        "festivita": [dict(x) for x in festivita], 
        "comuni": [dict(x) for x in comuni]
    })

@app.post("/admin/festivita")
def add_festivita(
    r: Request, 
    data: str = Form(...), 
    descrizione: str = Form(...),
    comune_id: typing.Optional[int] = Form(None)
):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    comune_id_val = comune_id if comune_id else None
    with engine.begin() as c:
        c.execute(text("""
            INSERT INTO festivita (data, descrizione, comune_id) 
            VALUES (:d, :desc, :cid)
        """), {"d": data, "desc": descrizione, "cid": comune_id_val})
    return RedirectResponse(url="/admin/festivita", status_code=303)

@app.post("/admin/festivita/delete")
def delete_festivita(r: Request, festivita_id: int = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.begin() as c:
        c.execute(text("DELETE FROM festivita WHERE festivita_id = :id"), {"id": festivita_id})
    return RedirectResponse(url="/admin/festivita", status_code=303)

@app.post("/admin/import/comuni")
async def import_comuni(r: Request, file: UploadFile = File(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    try:
        contents = await file.read()
        stream = io.StringIO(contents.decode("utf-8"))
        reader = csv.DictReader(stream)
        
        with engine.begin() as c:
            for row in reader:
                if row.get("nome"):
                    try:
                        c.execute(text("""INSERT INTO comuni (nome) 
                            VALUES (:nome)"""),
                            {"nome": row.get("nome").strip()})
                    except Exception:
                        pass
    except Exception as e:
        pass
    
    return RedirectResponse(url="/admin/comuni", status_code=303)

@app.get("/admin/categorie", response_class=HTMLResponse)
def admin_categorie(r: Request, error: str = None):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.connect() as c:
        categorie = c.execute(text("SELECT * FROM categorie ORDER BY nome")).mappings().all()
    return templates.TemplateResponse(r, "admin_categorie.html", {"request": r, "cfg": CFG, "user": user, "categorie": categorie, "error": error})

@app.post("/admin/categoria")
def add_categoria(r: Request, nome: str = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.begin() as c:
        c.execute(text("INSERT INTO categorie (nome) VALUES (:nome)"), {"nome": nome})
    return RedirectResponse(url="/admin/categorie", status_code=303)

@app.get("/admin/categoria/{categoria_id}/modifica", response_class=HTMLResponse)
def edit_categoria_form(r: Request, categoria_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.connect() as c:
        categoria = c.execute(text("SELECT * FROM categorie WHERE categoria_id = :id"), {"id": categoria_id}).mappings().first()
    return templates.TemplateResponse(r, "edit_categoria.html", {"request": r, "cfg": CFG, "user": user, "categoria": categoria})

@app.post("/admin/categoria/{categoria_id}/modifica")
def edit_categoria_action(r: Request, categoria_id: int, nome: str = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.begin() as c:
        c.execute(text("UPDATE categorie SET nome = :nome WHERE categoria_id = :id"), {"nome": nome, "id": categoria_id})
    return RedirectResponse(url="/admin/categorie", status_code=303)

@app.post("/admin/categoria/delete")
def delete_categoria(r: Request, categoria_id: int = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.begin() as c:
        m_count = c.execute(text("SELECT COUNT(*) FROM materiali WHERE categoria_id = :id"), {"id": categoria_id}).scalar()
        mg_count = c.execute(text("SELECT COUNT(*) FROM magazzini WHERE categoria_id = :id"), {"id": categoria_id}).scalar()
        if m_count > 0 or mg_count > 0:
            return RedirectResponse(url="/admin/categorie?error=in_uso", status_code=303)
        c.execute(text("DELETE FROM categorie WHERE categoria_id = :id"), {"id": categoria_id})
    return RedirectResponse(url="/admin/categorie", status_code=303)

@app.get("/admin/materiali", response_class=HTMLResponse)
def admin_materiali(r: Request, error: str = None):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.connect() as c:
        materiali = c.execute(text("SELECT m.materiale_id, m.nome, m.soglia_attenzione, c.nome as categoria_nome FROM materiali m LEFT JOIN categorie c ON m.categoria_id = c.categoria_id ORDER BY m.nome")).mappings().all()
        categorie = c.execute(text("SELECT * FROM categorie ORDER BY nome")).mappings().all()
    return templates.TemplateResponse(r, "admin_materiali.html", {"request": r, "cfg": CFG, "user": user, "materiali": materiali, "categorie": categorie, "error": error})

@app.post("/admin/materiale")
def add_materiale(r: Request, nome: str = Form(...), categoria_id: int = Form(...), soglia_attenzione: int = Form(0)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.begin() as c:
        c.execute(text("INSERT INTO materiali (nome, categoria_id, soglia_attenzione) VALUES (:nome, :cid, :soglia)"), {"nome": nome, "cid": categoria_id, "soglia": soglia_attenzione})
    return RedirectResponse(url="/admin/materiali", status_code=303)

@app.get("/admin/materiale/{materiale_id}/modifica", response_class=HTMLResponse)
def edit_materiale_form(r: Request, materiale_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.connect() as c:
        materiale = c.execute(text("SELECT * FROM materiali WHERE materiale_id = :id"), {"id": materiale_id}).mappings().first()
        categorie = c.execute(text("SELECT * FROM categorie ORDER BY nome")).mappings().all()
    return templates.TemplateResponse(r, "edit_materiale.html", {"request": r, "cfg": CFG, "user": user, "materiale": materiale, "categorie": categorie})

@app.post("/admin/materiale/{materiale_id}/modifica")
def edit_materiale_action(r: Request, materiale_id: int, nome: str = Form(...), categoria_id: int = Form(...), soglia_attenzione: int = Form(0)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.begin() as c:
        c.execute(text("UPDATE materiali SET nome = :nome, categoria_id = :cid, soglia_attenzione = :soglia WHERE materiale_id = :id"), {"nome": nome, "cid": categoria_id, "soglia": soglia_attenzione, "id": materiale_id})
    return RedirectResponse(url="/admin/materiali", status_code=303)

@app.post("/admin/materiale/delete")
def delete_materiale(r: Request, materiale_id: int = Form(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse): return user
    with engine.begin() as c:
        g_count = c.execute(text("SELECT COUNT(*) FROM giacenze WHERE materiale_id = :id AND quantita > 0"), {"id": materiale_id}).scalar()
        tm_count = c.execute(text("SELECT COUNT(*) FROM ticket_materiali WHERE materiale_id = :id"), {"id": materiale_id}).scalar()
        if g_count > 0 or tm_count > 0:
            return RedirectResponse(url="/admin/materiali?error=in_uso", status_code=303)
        c.execute(text("DELETE FROM giacenze WHERE materiale_id = :id"), {"id": materiale_id})
        c.execute(text("DELETE FROM materiali WHERE materiale_id = :id"), {"id": materiale_id})
    return RedirectResponse(url="/admin/materiali", status_code=303)

@app.post("/admin/import/operatori")
async def import_operatori(r: Request, file: UploadFile = File(...)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    def h(p): return bcrypt.hashpw(p.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    
    try:
        contents = await file.read()
        stream = io.StringIO(contents.decode("utf-8"))
        reader = csv.DictReader(stream)
        
        with engine.begin() as c:
            for row in reader:
                if row.get("username") and row.get("password"):
                    try:
                        c.execute(text("""INSERT INTO users 
                            (username, password_hash, nome, cognome, email, telefono, ruolo, reparto_id, sede_id, attivo) 
                            VALUES (:username, :password_hash, :nome, :cognome, :email, :telefono, 'assistenza', :reparto_id, :sede_id, 1)"""),
                            {"username": row.get("username").strip(),
                             "password_hash": h(row.get("password")),
                             "nome": row.get("nome", "").strip(),
                             "cognome": row.get("cognome", "").strip(),
                             "email": row.get("email", "").strip(),
                             "telefono": row.get("telefono", "").strip() if "telefono" in row else "",
                             "reparto_id": int(row.get("reparto_id")) if row.get("reparto_id") else None,
                             "sede_id": int(row.get("sede_id")) if row.get("sede_id") and str(row.get("sede_id")).isdigit() else None})
                        
                        user_id = c.execute(text("SELECT user_id FROM users WHERE username = :u"), {"u": row.get("username").strip()}).scalar()
                        if user_id:
                            save_user_roles(c, user_id, ['assistenza'])
                    except:
                        pass
    except Exception as e:
        pass
    
    return RedirectResponse(url="/admin", status_code=303)

@app.get("/profilo", response_class=HTMLResponse)
def user_profile_form(r: Request, msg: str = None, error: str = None):
    if "user" not in r.session: return RedirectResponse(url="/login")
    user = r.session.get("user")
    with engine.connect() as c:
        operatore = c.execute(text("SELECT email, telefono, username, nome, cognome, sede_id FROM users WHERE user_id = :uid"), {"uid": user.get("id")}).mappings().first()
        sedi = c.execute(text("SELECT s.sede_id, s.nome, c.nome AS comune_nome FROM sedi s LEFT JOIN comuni c ON s.comune_id = c.comune_id ORDER BY COALESCE(c.nome, s.nome) ASC, s.nome ASC")).mappings().all()
    return templates.TemplateResponse(r, "profilo.html", {"request": r, "cfg": CFG, "user": user, "operatore": operatore, "sedi": sedi, "msg": msg, "error": error})

@app.post("/profilo")
def user_profile_action(r: Request, telefono: str = Form(""), password: str = Form(""), conferma_password: str = Form(""), sede_id: str = Form(None)):
    if "user" not in r.session: return RedirectResponse(url="/login")
    user = r.session.get("user")
    
    if password and password != conferma_password:
        return RedirectResponse(url="/profilo?error=passwords_mismatch", status_code=303)
        
    sede_id_val = int(sede_id) if sede_id and str(sede_id).isdigit() else None

    with engine.begin() as c:
        if password:
            hashed = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
            c.execute(text("UPDATE users SET telefono=:tel, sede_id=:sede, password_hash=:p WHERE user_id=:uid"), {"tel": telefono, "sede": sede_id_val, "p": hashed, "uid": user.get("id")})
        else:
            c.execute(text("UPDATE users SET telefono=:tel, sede_id=:sede WHERE user_id=:uid"), {"tel": telefono, "sede": sede_id_val, "uid": user.get("id")})
            
        if "user" in r.session:
            r.session["user"]["sede_id"] = sede_id_val
            if sede_id_val:
                s_nome = c.execute(text("SELECT nome FROM sedi WHERE sede_id = :sid"), {"sid": sede_id_val}).scalar()
                r.session["user"]["sede_nome"] = s_nome
            else:
                r.session["user"]["sede_nome"] = None
                
    return RedirectResponse(url="/profilo?msg=aggiornato", status_code=303)

@app.get("/operatori", response_class=HTMLResponse)
def operatori(r: Request):
    if "user" not in r.session:
        return RedirectResponse(url="/login")
    user = r.session.get("user")
    
    # Se non è superuser, reindirizza alla pagina ticket (non autorizzato)
    if user.get("ruolo") != "admin":
        return RedirectResponse(url="/tickets")
        
    return RedirectResponse(url="/admin/operatori", status_code=303)

@app.get("/documentazione", response_class=HTMLResponse)
@app.get("/documentazione/{page}", response_class=HTMLResponse)
def documentazione(r: Request, page: str = None):
    user = r.session.get("user")
    
    doc_filename = "DOCUMENTAZIONE.md"
    if page in ("guida-utente", "utente") or (user and isinstance(user, dict) and user.get("ruolo") == "normale" and not page):
        doc_filename = "GUIDA_UTENTE.md"
    elif page == "magazzino":
        doc_filename = "DOCUMENTAZIONE_MAGAZZINO.md"
    elif page in ("carpooling", "autopark"):
        doc_filename = "DOCUMENTAZIONE_CARPOOLING.md"
    elif page == "presenze":
        doc_filename = "DOCUMENTAZIONE_PRESENZE.md"
    elif page in ("reperibilita", "guida-reperibilita"):
        doc_filename = "DOCUMENTAZIONE_REPERIBILITA.md"
    elif page in ("contratti", "contratto", "guida-contratti"):
        doc_filename = "DOCUMENTAZIONE_CONTRATTI.md"
    elif page == "privacy":
        doc_filename = "PRIVACY.md"
        
    doc_path = os.path.join(os.path.dirname(BASE_DIR), doc_filename)
    content = ""
    try:
        with open(doc_path, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception:
        content = f"# Documentazione non trovata\nIl file {doc_filename} non è presente nella cartella principale del progetto."
        
    return templates.TemplateResponse(r, "documentazione.html", {"request": r, "cfg": CFG, "user": user, "content": content})

# ===== GESTIONE OPERATORI PER ADMIN =====

@app.get("/admin/operatori", response_class=HTMLResponse)
def admin_operatori(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.connect() as c:
        # Self-healing roles check
        try:
            with engine.begin() as conn:
                for r_nome, r_desc in [
                    ('admin', 'Amministratore (massima visibilità)'),
                    ('responsabile', 'Responsabile del reparto (vede operatori, ticket, report)'),
                    ('amministrativo', 'Personale amministrativo (visibilità ticket assistenza, gestione contratti e fornitori)'),
                    ('assistenza', 'Operatore di assistenza (gestisce ticket dei propri servizi)'),
                    ('normale', 'Operatore normale (non vede/gestisce ticket)'),
                    ('fleet_manager', 'Fleet Manager (gestisce gli automezzi)'),
                    ('global_fleet_manager', 'Global Fleet Manager (gestisce tutti gli automezzi)'),
                    ('train_manager', 'Train Manager (gestione corsi ed edizioni)')
                ]:
                    exists = conn.execute(text("SELECT COUNT(*) FROM ruoli WHERE nome = :name"), {"name": r_nome}).scalar() or 0
                    if not exists:
                        if DB_DRIVER.startswith("mysql"):
                            conn.execute(text("INSERT IGNORE INTO ruoli (nome, descrizione) VALUES (:name, :desc)"), {"name": r_nome, "desc": r_desc})
                        else:
                            conn.execute(text("INSERT OR IGNORE INTO ruoli (nome, descrizione) VALUES (:name, :desc)"), {"name": r_nome, "desc": r_desc})
        except Exception as e:
            print("Self-healing roles seeding failed:", e)

        operatori = c.execute(text("""
            SELECT u.user_id, u.username, u.nome, u.cognome, u.email, u.telefono, u.reparto_id, u.attivo, u.is_test, u.ultimo_accesso, u.ultimo_ip,
                   GROUP_CONCAT(DISTINCT ur.ruolo) AS ruoli_assegnati,
                   GROUP_CONCAT(DISTINCT s.descrizione) AS servizi, r.nome AS reparto_nome, sd.nome AS sede_nome, GROUP_CONCAT(DISTINCT m.nome) AS magazzino_nome
              FROM users u
              LEFT JOIN user_roles ur ON ur.user_id = u.user_id
              LEFT JOIN operatori_servizi os ON os.user_id = u.user_id
              LEFT JOIN servizi s ON s.servizio_id = os.servizio_id
              LEFT JOIN reparti r ON u.reparto_id = r.reparto_id
              LEFT JOIN sedi sd ON u.sede_id = sd.sede_id
              LEFT JOIN operatori_magazzini om ON om.user_id = u.user_id
              LEFT JOIN magazzini m ON om.magazzino_id = m.magazzino_id
             WHERE u.user_id != 1 AND u.user_id IN (SELECT DISTINCT user_id FROM user_roles WHERE ruolo != 'normale')
             GROUP BY u.user_id, u.username, u.nome, u.cognome, u.email, u.telefono, u.reparto_id, u.attivo, u.is_test, u.ultimo_accesso, u.ultimo_ip, r.nome, sd.nome
             ORDER BY u.cognome, u.nome
        """)).mappings().all()

        all_tags = c.execute(text("SELECT tag_id, nome, colore, descrizione FROM tag_operatori ORDER BY nome")).mappings().all()
        op_tags_rows = c.execute(text("""
            SELECT ot.user_id, t.tag_id, t.nome, t.colore
            FROM operatori_tag ot
            JOIN tag_operatori t ON ot.tag_id = t.tag_id
            ORDER BY t.nome
        """)).mappings().all()
        op_tags_map = {}
        for otr in op_tags_rows:
            uid = otr["user_id"]
            if uid not in op_tags_map:
                op_tags_map[uid] = []
            op_tags_map[uid].append({"tag_id": otr["tag_id"], "nome": otr["nome"], "colore": otr["colore"]})

        operatori_list = []
        for op in operatori:
            op_d = dict(op)
            op_d["tags"] = op_tags_map.get(op_d["user_id"], [])
            operatori_list.append(op_d)

        reparti = c.execute(text("SELECT reparto_id, nome FROM reparti ORDER BY nome")).mappings().all()
        servizi = c.execute(text("SELECT servizio_id, descrizione, reparto_id FROM servizi ORDER BY descrizione")).mappings().all()
        sedi = c.execute(text("SELECT sede_id, nome FROM sedi ORDER BY nome")).mappings().all()
        ruoli = c.execute(text("SELECT nome, descrizione FROM ruoli ORDER BY ruolo_id")).mappings().all()
        magazzini = c.execute(text("SELECT magazzino_id, nome, reparto_id FROM magazzini ORDER BY nome")).mappings().all()
    return templates.TemplateResponse(r, "manage_operatori.html", {"request": r, "cfg": CFG, "user": user, "operatori": operatori_list, "reparti": reparti, "servizi": servizi, "sedi": sedi, "ruoli": ruoli, "magazzini": magazzini, "all_tags": all_tags})

@app.post("/admin/operatore/nuovo")
def new_operatore(r: Request, username: str=Form(...), password: str=Form(...), nome: str=Form(...), 
                  cognome: str=Form(...), email: str=Form(...), telefono: str=Form(None), 
                  reparto_id: str=Form(None), ruoli: list=Form(None), sede_id: str=Form(None), is_test: int=Form(0),
                  servizi: list=Form(None), magazzini: list=Form(None), tag_ids: list=Form(None)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    ruoli = ruoli or []
    servizi = servizi or []
    tag_ids = tag_ids or []
    username = (username or "").strip()
    password = (password or "").strip()
    nome = (nome or "").strip()
    cognome = (cognome or "").strip()
    email = (email or "").strip()
    tel_val = (telefono or "").strip() if telefono else None

    if not username or not password or not nome or not cognome or not email:
        return RedirectResponse(url=f"/admin/operatori?error={urllib.parse.quote('Tutti i campi obbligatori devono essere compilati e non vuoti.')}", status_code=303)
    if len(nome) < 2 or len(cognome) < 2:
        return RedirectResponse(url=f"/admin/operatori?error={urllib.parse.quote('Nome e cognome devono essere di almeno 2 caratteri.')}", status_code=303)
    if len(password) < 5:
        return RedirectResponse(url=f"/admin/operatori?error={urllib.parse.quote('La password deve essere di almeno 5 caratteri.')}", status_code=303)
    if not any(c.isalpha() for c in nome) or not any(c.isalpha() for c in cognome):
        return RedirectResponse(url=f"/admin/operatori?error={urllib.parse.quote('Nome e cognome devono contenere almeno una lettera (non solo caratteri speciali).')}", status_code=303)
    if not any(c.isalnum() for c in username):
        return RedirectResponse(url=f"/admin/operatori?error={urllib.parse.quote('Lo username non può contenere solo caratteri speciali.')}", status_code=303)

    def h(p): return bcrypt.hashpw(p.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    reparto_id_val = int(reparto_id) if reparto_id and str(reparto_id).isdigit() else None
    sede_id_val = int(sede_id) if sede_id and str(sede_id).isdigit() else None
    
    try:
        with engine.begin() as c:
            role_val = ruoli[0] if ruoli else 'assistenza'
            c.execute(text("""
                INSERT INTO users (username, password_hash, nome, cognome, email, telefono, ruolo, reparto_id, attivo, sede_id, is_test)
                VALUES (:u, :h, :n, :c, :e, :tel, :ruolo, :r, 1, :sede, :is_test)
            """), {"u": username, "h": h(password), "n": nome, "c": cognome, "e": email, "tel": tel_val, "ruolo": role_val, "r": reparto_id_val, "sede": sede_id_val, "is_test": is_test})
            
            user_id = c.execute(text("SELECT user_id FROM users WHERE username = :u"), {"u": username}).scalar()
            
            if user_id:
                save_user_roles(c, user_id, ruoli)
                for servizio_id in servizi:
                    try:
                        c.execute(text("""
                            INSERT INTO operatori_servizi (user_id, servizio_id) VALUES (:uid, :sid)
                        """), {"uid": user_id, "sid": int(servizio_id)})
                    except:
                        pass
                magazzini = magazzini or []
                for mag_id in magazzini:
                    try:
                        c.execute(text("""
                            INSERT INTO operatori_magazzini (user_id, magazzino_id) VALUES (:uid, :mid)
                        """), {"uid": user_id, "mid": int(mag_id)})
                    except:
                        pass
                for tag_id in tag_ids:
                    try:
                        c.execute(text("""
                            INSERT INTO operatori_tag (user_id, tag_id) VALUES (:uid, :tid)
                        """), {"uid": user_id, "tid": int(tag_id)})
                    except:
                        pass
        return RedirectResponse(url="/admin/operatori", status_code=303)
    except Exception as e:
        return RedirectResponse(url="/admin/operatori", status_code=303)

@app.get("/admin/operatore/{user_id}/modifica", response_class=HTMLResponse)
def edit_operatore_form(r: Request, user_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.connect() as c:
        # Self-healing roles check
        try:
            with engine.begin() as conn:
                for r_nome, r_desc in [
                    ('admin', 'Amministratore (massima visibilità)'),
                    ('responsabile', 'Responsabile del reparto (vede operatori, ticket, report)'),
                    ('amministrativo', 'Personale amministrativo (visibilità ticket assistenza, gestione contratti e fornitori)'),
                    ('assistenza', 'Operatore di assistenza (gestisce ticket dei propri servizi)'),
                    ('normale', 'Operatore normale (non vede/gestisce ticket)'),
                    ('fleet_manager', 'Fleet Manager (gestisce gli automezzi)'),
                    ('global_fleet_manager', 'Global Fleet Manager (gestisce tutti gli automezzi)'),
                    ('train_manager', 'Train Manager (gestione corsi ed edizioni)')
                ]:
                    exists = conn.execute(text("SELECT COUNT(*) FROM ruoli WHERE nome = :name"), {"name": r_nome}).scalar() or 0
                    if not exists:
                        if DB_DRIVER.startswith("mysql"):
                            conn.execute(text("INSERT IGNORE INTO ruoli (nome, descrizione) VALUES (:name, :desc)"), {"name": r_nome, "desc": r_desc})
                        else:
                            conn.execute(text("INSERT OR IGNORE INTO ruoli (nome, descrizione) VALUES (:name, :desc)"), {"name": r_nome, "desc": r_desc})
        except Exception as e:
            print("Self-healing roles seeding failed:", e)

        operatore = c.execute(text("""
            SELECT u.user_id, u.username, u.nome, u.cognome, u.email, u.telefono, u.reparto_id, u.attivo, u.ultimo_accesso, u.sede_id, u.is_test
              FROM users u
             WHERE u.user_id = :id AND u.user_id != 1
        """), {"id": user_id}).mappings().first()
        
        if not operatore:
            return RedirectResponse(url="/admin/operatori")
        
        operatore_ruoli = c.execute(text("""
            SELECT ruolo FROM user_roles WHERE user_id = :uid
        """), {"uid": user_id}).scalars().all()
        
        reparti = c.execute(text("SELECT reparto_id, nome FROM reparti ORDER BY nome")).mappings().all()
        servizi_assegnati = c.execute(text("""
            SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid
        """), {"uid": user_id}).scalars().all()
        magazzini_assegnati = c.execute(text("""
            SELECT magazzino_id FROM operatori_magazzini WHERE user_id = :uid
        """), {"uid": user_id}).scalars().all()
        operatore_tag_ids = c.execute(text("""
            SELECT tag_id FROM operatori_tag WHERE user_id = :uid
        """), {"uid": user_id}).scalars().all()
        all_tags = c.execute(text("SELECT tag_id, nome, colore, descrizione FROM tag_operatori ORDER BY nome")).mappings().all()
        servizi = c.execute(text("SELECT servizio_id, descrizione, reparto_id FROM servizi ORDER BY descrizione")).mappings().all()
        sedi = c.execute(text("SELECT sede_id, nome FROM sedi ORDER BY nome")).mappings().all()
        ruoli = c.execute(text("SELECT nome, descrizione FROM ruoli ORDER BY ruolo_id")).mappings().all()
        magazzini = c.execute(text("SELECT magazzino_id, nome, reparto_id FROM magazzini ORDER BY nome")).mappings().all()
    
    return templates.TemplateResponse(r, "edit_operatore.html", {
        "request": r, "cfg": CFG, "user": user, "operatore": operatore, "operatore_ruoli": operatore_ruoli,
        "reparti": reparti, "servizi": servizi, "servizi_assegnati": servizi_assegnati, "sedi": sedi, "ruoli": ruoli, "magazzini": magazzini, "magazzini_assegnati": magazzini_assegnati,
        "all_tags": all_tags, "operatore_tag_ids": operatore_tag_ids
    })

@app.post("/admin/operatore/{user_id}/modifica")
def edit_operatore(r: Request, user_id: int, background_tasks: BackgroundTasks, nome: str=Form(...), cognome: str=Form(...), 
                   email: str=Form(...), telefono: str=Form(None), 
                   reparto_id: str=Form(None), ruoli: list=Form(None), attivo: int=Form(0),
                   password: str=Form(""), servizi: list=Form(None), sede_id: str=Form(None), magazzini: list=Form(None), is_test: int=Form(0),
                   tag_ids: list=Form(None)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    ruoli = ruoli or []
    servizi = servizi or []
    tag_ids = tag_ids or []
    email = email.strip()
    password = password.strip()
    def h(p): return bcrypt.hashpw(p.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    reparto_id_val = int(reparto_id) if reparto_id and str(reparto_id).isdigit() else None
    sede_id_val = int(sede_id) if sede_id and str(sede_id).isdigit() else None
    
    tel_param = {"tel": telefono} if telefono is not None else {}
    tel_sql = "telefono=:tel, " if telefono is not None else ""
    
    with engine.begin() as c:
        op_prev = c.execute(text("SELECT attivo, email, username FROM users WHERE user_id=:uid"), {"uid": user_id}).mappings().first()
        role_val = ruoli[0] if ruoli else 'assistenza'
        
        if password:
            c.execute(text(f"""
                UPDATE users SET nome=:n, cognome=:c, email=:e, {tel_sql}reparto_id=:r, ruolo=:ruolo, attivo=:a, password_hash=:p, sede_id=:sede, is_test=:is_test
                 WHERE user_id=:uid AND user_id != 1
            """), {"n": nome, "c": cognome, "e": email, "r": reparto_id_val, "ruolo": role_val, "a": attivo, "p": h(password), "sede": sede_id_val, "is_test": is_test, "uid": user_id, **tel_param})
        else:
            c.execute(text(f"""
                UPDATE users SET nome=:n, cognome=:c, email=:e, {tel_sql}reparto_id=:r, ruolo=:ruolo, attivo=:a, sede_id=:sede, is_test=:is_test
                 WHERE user_id=:uid AND user_id != 1
            """), {"n": nome, "c": cognome, "e": email, "r": reparto_id_val, "ruolo": role_val, "a": attivo, "sede": sede_id_val, "is_test": is_test, "uid": user_id, **tel_param})
        
        save_user_roles(c, user_id, ruoli)
        
        # Aggiorna servizi assegnati
        c.execute(text("DELETE FROM operatori_servizi WHERE user_id = :uid"), {"uid": user_id})
        for servizio_id in servizi:
            try:
                c.execute(text("""
                    INSERT INTO operatori_servizi (user_id, servizio_id) VALUES (:uid, :sid)
                """), {"uid": user_id, "sid": int(servizio_id)})
            except:
                pass
                
        c.execute(text("DELETE FROM operatori_magazzini WHERE user_id = :uid"), {"uid": user_id})
        magazzini = magazzini or []
        for mag_id in magazzini:
            try:
                c.execute(text("""
                    INSERT INTO operatori_magazzini (user_id, magazzino_id) VALUES (:uid, :mid)
                """), {"uid": user_id, "mid": int(mag_id)})
            except:
                pass

        # Aggiorna tag assegnati
        c.execute(text("DELETE FROM operatori_tag WHERE user_id = :uid"), {"uid": user_id})
        for tag_id in tag_ids:
            try:
                c.execute(text("""
                    INSERT INTO operatori_tag (user_id, tag_id) VALUES (:uid, :tid)
                """), {"uid": user_id, "tid": int(tag_id)})
            except:
                pass
                
        if attivo == 1 and op_prev and op_prev["attivo"] == 0 and op_prev["email"]:
            subject = f"[{CFG.get('company_name', 'Helpdesk')}] Account Attivato"
            base_url = CFG.get("app_url", "").strip() or str(r.base_url)
            if not base_url.endswith("/"):
                base_url += "/"
            login_url = f"{base_url}login"
            body = templates.get_template("email_operatore_attivo.html").render({
                "cfg": CFG,
                "nome": nome,
                "username": op_prev["username"],
                "login_url": login_url
            })
            background_tasks.add_task(send_email_async, op_prev["email"], subject, body, "Attivazione account operatore")
    
    return RedirectResponse(url="/admin/operatori", status_code=303)

# ================= GESTIONE TAG OPERATORI =================
@app.get("/admin/operatori/tag", response_class=HTMLResponse)
def list_operatori_tags(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
        
    with engine.connect() as conn:
        tags_rows = conn.execute(text("""
            SELECT t.tag_id, t.nome, t.colore, t.descrizione,
                   (SELECT COUNT(*) FROM operatori_tag ot WHERE ot.tag_id = t.tag_id) as count_operatori
            FROM tag_operatori t
            ORDER BY t.nome
        """)).mappings().all()
        tags = [dict(t) for t in tags_rows]
        
    return templates.TemplateResponse(r, "admin_operatori_tag.html", {
        "request": r, "cfg": CFG, "user": user, "tags": tags
    })

@app.post("/admin/operatori/tag/nuovo")
def add_operatore_tag(r: Request, nome: str = Form(...), colore: str = Form("#0d6efd"), descrizione: str = Form(None)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
        
    nome_clean = (nome or "").strip()
    colore_clean = (colore or "#0d6efd").strip()
    desc_clean = (descrizione or "").strip() if descrizione else None
    
    if not nome_clean:
        return RedirectResponse(url=f"/admin/operatori/tag?error={urllib.parse.quote('Il nome del tag non può essere vuoto.')}", status_code=303)
        
    try:
        with engine.begin() as conn:
            exists = conn.execute(text("SELECT COUNT(*) FROM tag_operatori WHERE LOWER(nome) = LOWER(:nome)"), {"nome": nome_clean}).scalar()
            if exists:
                err_msg = f"Esiste già un tag con il nome '{nome_clean}'."
                return RedirectResponse(url=f"/admin/operatori/tag?error={urllib.parse.quote(err_msg)}", status_code=303)
            conn.execute(text("""
                INSERT INTO tag_operatori (nome, colore, descrizione)
                VALUES (:nome, :colore, :desc)
            """), {"nome": nome_clean, "colore": colore_clean, "desc": desc_clean})
    except Exception as e:
        err_msg = f"Errore durante la creazione del tag: {e}"
        return RedirectResponse(url=f"/admin/operatori/tag?error={urllib.parse.quote(err_msg)}", status_code=303)
        
    return RedirectResponse(url=f"/admin/operatori/tag?success={urllib.parse.quote('Tag creato con successo.')}", status_code=303)

@app.post("/admin/operatori/tag/modifica/{id}")
def edit_operatore_tag(id: int, r: Request, nome: str = Form(...), colore: str = Form("#0d6efd"), descrizione: str = Form(None)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
        
    nome_clean = (nome or "").strip()
    colore_clean = (colore or "#0d6efd").strip()
    desc_clean = (descrizione or "").strip() if descrizione else None
    
    if not nome_clean:
        return RedirectResponse(url=f"/admin/operatori/tag?error={urllib.parse.quote('Il nome del tag non può essere vuoto.')}", status_code=303)
        
    try:
        with engine.begin() as conn:
            exists = conn.execute(text("""
                SELECT COUNT(*) FROM tag_operatori 
                WHERE LOWER(nome) = LOWER(:nome) AND tag_id != :id
            """), {"nome": nome_clean, "id": id}).scalar()
            if exists:
                err_msg = f"Esiste già un altro tag denominato '{nome_clean}'."
                return RedirectResponse(url=f"/admin/operatori/tag?error={urllib.parse.quote(err_msg)}", status_code=303)
            conn.execute(text("""
                UPDATE tag_operatori
                SET nome = :nome, colore = :colore, descrizione = :desc
                WHERE tag_id = :id
            """), {"id": id, "nome": nome_clean, "colore": colore_clean, "desc": desc_clean})
    except Exception as e:
        err_msg = f"Errore durante la modifica del tag: {e}"
        return RedirectResponse(url=f"/admin/operatori/tag?error={urllib.parse.quote(err_msg)}", status_code=303)
        
    return RedirectResponse(url=f"/admin/operatori/tag?success={urllib.parse.quote('Tag modificato con successo.')}", status_code=303)

@app.post("/admin/operatori/tag/elimina/{id}")
def delete_operatore_tag(id: int, r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
        
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM tag_operatori WHERE tag_id = :id"), {"id": id})
    except Exception as e:
        err_msg = f"Errore durante l'eliminazione del tag: {e}"
        return RedirectResponse(url=f"/admin/operatori/tag?error={urllib.parse.quote(err_msg)}", status_code=303)
        
    return RedirectResponse(url=f"/admin/operatori/tag?success={urllib.parse.quote('Tag eliminato con successo.')}", status_code=303)

@app.post("/admin/operatore/{user_id}/toggle")
def toggle_operatore(r: Request, user_id: int, background_tasks: BackgroundTasks):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    with engine.begin() as c:
        op = c.execute(text("SELECT attivo, nome, email, username FROM users WHERE user_id=:uid AND user_id != 1"), {"uid": user_id}).mappings().first()
        if op:
            new_status = 0 if op["attivo"] else 1
            c.execute(text("UPDATE users SET attivo=:s WHERE user_id=:uid"), {"s": new_status, "uid": user_id})
            
            if new_status == 1 and op["attivo"] == 0 and op["email"]:
                subject = f"[{CFG.get('company_name', 'Helpdesk')}] Account Attivato"
                base_url = CFG.get("app_url", "").strip() or str(r.base_url)
                if not base_url.endswith("/"):
                    base_url += "/"
                login_url = f"{base_url}login"
                body = templates.get_template("email_operatore_attivo.html").render({
                    "cfg": CFG,
                    "nome": op["nome"],
                    "username": op["username"],
                    "login_url": login_url
                })
                background_tasks.add_task(send_email_async, op["email"], subject, body, "Attivazione account operatore")
    
    return RedirectResponse(url="/admin/operatori", status_code=303)

@app.post("/admin/operatore/{user_id}/delete")
def delete_operatore(r: Request, user_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    with engine.begin() as c:
        check = c.execute(text("SELECT user_id FROM users WHERE user_id = :uid AND user_id != 1"), {"uid": user_id}).scalar()
        if check:
            c.execute(text("DELETE FROM operatori_servizi WHERE user_id = :uid"), {"uid": user_id})
            c.execute(text("DELETE FROM operatori_magazzini WHERE user_id = :uid"), {"uid": user_id})
            c.execute(text("DELETE FROM users WHERE user_id = :uid"), {"uid": user_id})
    
    return RedirectResponse(url="/admin/operatori", status_code=303)

@app.post("/admin/operatore/{user_id}/reset-accesso")
def reset_accesso_operatore(r: Request, user_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.begin() as c:
        c.execute(text("UPDATE users SET ultimo_accesso = NULL, ultimo_ip = NULL WHERE user_id = :uid AND user_id != 1"), {"uid": user_id})
    return RedirectResponse(url="/admin/operatori", status_code=303)


# ===== GESTIONE UTENTI PER ADMIN =====

@app.get("/admin/utenti", response_class=HTMLResponse)
def admin_utenti(r: Request):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.connect() as c:
        utenti = c.execute(text("""
            SELECT u.user_id, u.username, u.nome, u.cognome, u.email, u.telefono, u.reparto_id, u.attivo, u.is_test, u.ultimo_accesso, u.ultimo_ip,
                   GROUP_CONCAT(DISTINCT ur.ruolo) AS ruoli_assegnati,
                   r.nome AS reparto_nome, sd.nome AS sede_nome
              FROM users u
              LEFT JOIN user_roles ur ON ur.user_id = u.user_id
              LEFT JOIN reparti r ON u.reparto_id = r.reparto_id
              LEFT JOIN sedi sd ON u.sede_id = sd.sede_id
             WHERE u.user_id != 1 AND u.user_id NOT IN (SELECT DISTINCT user_id FROM user_roles WHERE ruolo != 'normale')
             GROUP BY u.user_id, u.username, u.nome, u.cognome, u.email, u.telefono, u.reparto_id, u.attivo, u.is_test, u.ultimo_accesso, u.ultimo_ip, r.nome, sd.nome
             ORDER BY u.nome
        """)).mappings().all()
        reparti = c.execute(text("SELECT reparto_id, nome FROM reparti ORDER BY nome")).mappings().all()
        sedi = c.execute(text("SELECT sede_id, nome FROM sedi ORDER BY nome")).mappings().all()
    return templates.TemplateResponse(r, "manage_utenti.html", {"request": r, "cfg": CFG, "user": user, "utenti": utenti, "reparti": reparti, "sedi": sedi})

@app.post("/admin/utente/nuovo")
def new_utente(r: Request, password: str=Form(...), nome: str=Form(...), 
               cognome: str=Form(...), email: str=Form(...), telefono: str=Form(None), 
               reparto_id: str=Form(None), sede_id: str=Form(None), is_test: int=Form(0)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    email = email.strip()
    username = email
    password = password.strip()
    def h(p): return bcrypt.hashpw(p.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    reparto_id_val = int(reparto_id) if reparto_id and str(reparto_id).isdigit() else None
    sede_id_val = int(sede_id) if sede_id and str(sede_id).isdigit() else None
    tel_val = telefono.strip() if telefono else None
    
    try:
        with engine.begin() as c:
            c.execute(text("""
                INSERT INTO users (username, password_hash, nome, cognome, email, telefono, ruolo, reparto_id, attivo, sede_id, is_test)
                VALUES (:u, :h, :n, :c, :e, :tel, 'normale', :r, 1, :sede, :is_test)
            """), {"u": username, "h": h(password), "n": nome, "c": cognome, "e": email, "tel": tel_val, "r": reparto_id_val, "sede": sede_id_val, "is_test": is_test})
            user_id = c.execute(text("SELECT user_id FROM users WHERE username = :u"), {"u": username}).scalar()
            if user_id:
                save_user_roles(c, user_id, ['normale'])
        return RedirectResponse(url="/admin/utenti", status_code=303)
    except Exception as e:
        return RedirectResponse(url="/admin/utenti", status_code=303)

@app.get("/admin/utente/{user_id}/modifica", response_class=HTMLResponse)
def edit_utente_form(r: Request, user_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.connect() as c:
        # Self-healing roles check
        try:
            with engine.begin() as conn:
                for r_nome, r_desc in [
                    ('admin', 'Amministratore (massima visibilità)'),
                    ('responsabile', 'Responsabile del reparto (vede operatori, ticket, report)'),
                    ('amministrativo', 'Personale amministrativo (visibilità ticket assistenza, gestione contratti e fornitori)'),
                    ('assistenza', 'Operatore di assistenza (gestisce ticket dei propri servizi)'),
                    ('normale', 'Operatore normale (non vede/gestisce ticket)'),
                    ('fleet_manager', 'Fleet Manager (gestisce gli automezzi)'),
                    ('global_fleet_manager', 'Global Fleet Manager (gestisce tutti gli automezzi)'),
                    ('train_manager', 'Train Manager (gestione corsi ed edizioni)')
                ]:
                    exists = conn.execute(text("SELECT COUNT(*) FROM ruoli WHERE nome = :name"), {"name": r_nome}).scalar() or 0
                    if not exists:
                        if DB_DRIVER.startswith("mysql"):
                            conn.execute(text("INSERT IGNORE INTO ruoli (nome, descrizione) VALUES (:name, :desc)"), {"name": r_nome, "desc": r_desc})
                        else:
                            conn.execute(text("INSERT OR IGNORE INTO ruoli (nome, descrizione) VALUES (:name, :desc)"), {"name": r_nome, "desc": r_desc})
        except Exception as e:
            print("Self-healing roles seeding failed:", e)

        utente = c.execute(text("""
            SELECT u.user_id, u.username, u.nome, u.cognome, u.email, u.telefono, u.reparto_id, u.attivo, u.ultimo_accesso, u.sede_id, u.is_test
              FROM users u
              WHERE u.user_id = :id AND u.user_id != 1
        """), {"id": user_id}).mappings().first()
        
        if not utente:
            return RedirectResponse(url="/admin/utenti")
            
        utente_ruoli = c.execute(text("""
            SELECT ruolo FROM user_roles WHERE user_id = :uid
        """), {"uid": user_id}).scalars().all()
        
        reparti = c.execute(text("SELECT reparto_id, nome FROM reparti ORDER BY nome")).mappings().all()
        sedi = c.execute(text("SELECT sede_id, nome FROM sedi ORDER BY nome")).mappings().all()
        ruoli = c.execute(text("SELECT nome, descrizione FROM ruoli ORDER BY ruolo_id")).mappings().all()
    
    return templates.TemplateResponse(r, "edit_utente.html", {
        "request": r, "cfg": CFG, "user": user, "utente": utente, "utente_ruoli": utente_ruoli, "reparti": reparti, "sedi": sedi, "ruoli": ruoli
    })

@app.post("/admin/utente/{user_id}/modifica")
def edit_utente(r: Request, user_id: int, nome: str=Form(...), cognome: str=Form(...), 
                email: str=Form(...), telefono: str=Form(None), 
                reparto_id: str=Form(None), attivo: int=Form(0),
                password: str=Form(""), sede_id: str=Form(None), is_test: int=Form(0),
                ruoli: list=Form(None)):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    email = email.strip()
    username = email
    password = password.strip()
    def h(p): return bcrypt.hashpw(p.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
    reparto_id_val = int(reparto_id) if reparto_id and str(reparto_id).isdigit() else None
    sede_id_val = int(sede_id) if sede_id and str(sede_id).isdigit() else None
    tel_val = telefono.strip() if telefono else None
    
    ruoli = ruoli or []
    role_val = ruoli[0] if ruoli else 'normale'
    
    with engine.begin() as c:
        if password:
            c.execute(text("""
                UPDATE users SET username=:u, nome=:n, cognome=:c, email=:e, telefono=:tel, reparto_id=:r, ruolo=:ruolo, attivo=:a, password_hash=:p, sede_id=:sede, is_test=:is_test
                 WHERE user_id=:uid AND user_id != 1
            """), {"u": username, "n": nome, "c": cognome, "e": email, "tel": tel_val, "r": reparto_id_val, "ruolo": role_val, "a": attivo, "p": h(password), "sede": sede_id_val, "is_test": is_test, "uid": user_id})
        else:
            c.execute(text("""
                UPDATE users SET username=:u, nome=:n, cognome=:c, email=:e, telefono=:tel, reparto_id=:r, ruolo=:ruolo, attivo=:a, sede_id=:sede, is_test=:is_test
                 WHERE user_id=:uid AND user_id != 1
            """), {"u": username, "n": nome, "c": cognome, "e": email, "tel": tel_val, "r": reparto_id_val, "ruolo": role_val, "a": attivo, "sede": sede_id_val, "is_test": is_test, "uid": user_id})
            
        save_user_roles(c, user_id, ruoli)
    
    return RedirectResponse(url="/admin/utenti", status_code=303)

@app.post("/admin/utente/{user_id}/toggle")
def toggle_utente(r: Request, user_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    with engine.begin() as c:
        ut = c.execute(text("SELECT attivo FROM users WHERE user_id=:uid AND user_id != 1 AND ruolo='normale'"), {"uid": user_id}).mappings().first()
        if ut:
            new_status = 0 if ut["attivo"] else 1
            c.execute(text("UPDATE users SET attivo=:s WHERE user_id=:uid"), {"s": new_status, "uid": user_id})
    
    return RedirectResponse(url="/admin/utenti", status_code=303)

@app.post("/admin/utente/{user_id}/delete")
def delete_utente(r: Request, user_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    
    with engine.begin() as c:
        check = c.execute(text("SELECT user_id FROM users WHERE user_id = :uid AND user_id != 1 AND ruolo='normale'"), {"uid": user_id}).scalar()
        if check:
            c.execute(text("DELETE FROM users WHERE user_id = :uid"), {"uid": user_id})
    
    return RedirectResponse(url="/admin/utenti", status_code=303)

@app.post("/admin/utente/{user_id}/reset-accesso")
def reset_accesso_utente(r: Request, user_id: int):
    user = require_superuser(r)
    if isinstance(user, RedirectResponse):
        return user
    with engine.begin() as c:
        c.execute(text("UPDATE users SET ultimo_accesso = NULL, ultimo_ip = NULL WHERE user_id = :uid AND user_id != 1 AND ruolo='normale'"), {"uid": user_id})
    return RedirectResponse(url="/admin/utenti", status_code=303)

# ===== GESTIONE AVVISI IN HOMEPAGE =====

@app.get("/avvisi", response_class=HTMLResponse)
def manage_avvisi(r: Request, error: str = None, msg: str = None):
    if not CFG.get('modulo_avvisi', True):
        return RedirectResponse(url="/")
    if "user" not in r.session: return RedirectResponse(url="/login")
    user = r.session.get("user")
    uid = user.get("id")
    user_rep_id = user.get("reparto_id")
    is_admin = (user.get("ruolo") == "admin")
    
    with engine.connect() as c:
        is_reperibile = bool(c.execute(text("""
            SELECT 1 FROM operatori_tag ot
            JOIN tag_operatori t ON ot.tag_id = t.tag_id
            WHERE ot.user_id = :uid AND LOWER(t.nome) IN ('reperibile', 'rep_admin')
        """), {"uid": uid}).scalar())

        if is_admin:
            where_clause = "1=1"
            params = {}
            servizi = c.execute(text("SELECT servizio_id, descrizione, reperibilita_h24 FROM servizi ORDER BY descrizione")).mappings().all()
        else:
            if is_reperibile:
                servizi = c.execute(text("""
                    SELECT DISTINCT s.servizio_id, s.descrizione, s.reperibilita_h24 
                    FROM servizi s
                    LEFT JOIN operatori_servizi os ON s.servizio_id = os.servizio_id AND os.user_id = :uid
                    WHERE os.user_id = :uid 
                       OR (s.reperibilita_h24 = 1 AND (s.reparto_id = :rep_id OR :rep_id IS NULL OR s.reparto_id IN (SELECT DISTINCT reparto_id FROM reperibilita_assegnazioni WHERE user_id = :uid)))
                    ORDER BY s.descrizione
                """), {"uid": uid, "rep_id": user_rep_id}).mappings().all()

                where_clause = """
                    (a.user_id = :uid 
                     OR a.servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid)
                     OR a.servizio_id IN (SELECT servizio_id FROM servizi WHERE reperibilita_h24 = 1 AND (reparto_id = :rep_id OR :rep_id IS NULL OR reparto_id IN (SELECT DISTINCT reparto_id FROM reperibilita_assegnazioni WHERE user_id = :uid))))
                """
                params = {"uid": uid, "rep_id": user_rep_id}
            else:
                where_clause = "a.user_id = :uid OR a.servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid)"
                params = {"uid": uid}
                servizi = c.execute(text("""
                    SELECT s.servizio_id, s.descrizione, s.reperibilita_h24 
                    FROM servizi s
                    JOIN operatori_servizi os ON s.servizio_id = os.servizio_id
                    WHERE os.user_id = :uid
                    ORDER BY s.descrizione
                """), {"uid": uid}).mappings().all()
            
        avvisi = c.execute(text(f"""
            SELECT a.*, s.descrizione as servizio_desc, s.reperibilita_h24, u.nome, u.cognome
            FROM avvisi a
            LEFT JOIN servizi s ON a.servizio_id = s.servizio_id
            LEFT JOIN users u ON a.user_id = u.user_id
            WHERE {where_clause}
            ORDER BY a.creato_il DESC
        """), params).mappings().all()
            
    return templates.TemplateResponse(r, "manage_avvisi.html", {
        "request": r, "cfg": CFG, "user": user, "avvisi": avvisi, 
        "servizi": servizi, "is_reperibile": is_reperibile,
        "error": error, "msg": msg
    })

@app.post("/avviso/nuovo")
def nuovo_avviso(r: Request, titolo: str = Form(...), testo: str = Form(...), 
                 gravita: str = Form('info'), servizio_id: str = Form(None),
                 data_inizio: str = Form(""), ora_inizio: str = Form(""),
                 data_fine: str = Form(""), ora_fine: str = Form("")):
    if "user" not in r.session: return RedirectResponse(url="/login")
    user = r.session.get("user")
    uid = user.get("id")
    is_admin = (user.get("ruolo") == "admin")
    
    dt_inizio = f"{data_inizio} {ora_inizio or '00:00'}:00" if data_inizio else None
    dt_fine = f"{data_fine} {ora_fine or '23:59'}:00" if data_fine else None
    sid = int(servizio_id) if servizio_id and str(servizio_id).isdigit() else None
    
    with engine.begin() as c:
        is_reperibile = bool(c.execute(text("""
            SELECT 1 FROM operatori_tag ot
            JOIN tag_operatori t ON ot.tag_id = t.tag_id
            WHERE ot.user_id = :uid AND LOWER(t.nome) IN ('reperibile', 'rep_admin')
        """), {"uid": uid}).scalar())

        # Controllo autorizzazioni inserimento avviso
        if not is_admin:
            can_post = False
            if sid:
                # 1) Servizio assegnato all'operatore
                is_op_serv = c.execute(text("SELECT 1 FROM operatori_servizi WHERE user_id = :uid AND servizio_id = :sid"), {"uid": uid, "sid": sid}).scalar()
                if is_op_serv:
                    can_post = True
                # 2) Servizio coperto da reperibilità se l'utente ha il tag Reperibile o Rep_Admin
                elif is_reperibile:
                    is_rep_serv = c.execute(text("SELECT 1 FROM servizi WHERE servizio_id = :sid AND reperibilita_h24 = 1"), {"sid": sid}).scalar()
                    if is_rep_serv:
                        can_post = True
            elif user.get("ruolo") in ("responsabile", "assistenza"):
                can_post = True
            
            if not can_post:
                err = urllib.parse.quote("Non hai i permessi per pubblicare avvisi per il servizio selezionato.")
                return RedirectResponse(url=f"/avvisi?error={err}", status_code=303)

        c.execute(text("""
            INSERT INTO avvisi (user_id, servizio_id, titolo, testo, gravita, data_inizio, data_fine)
            VALUES (:uid, :sid, :titolo, :testo, :gravita, :di, :df)
        """), {
            "uid": uid, "sid": sid, "titolo": titolo, "testo": testo,
            "gravita": gravita, "di": dt_inizio, "df": dt_fine
        })
    msg = urllib.parse.quote("Avviso pubblicato con successo.")
    return RedirectResponse(url=f"/avvisi?msg={msg}", status_code=303)

@app.post("/avviso/{avviso_id}/elimina")
def elimina_avviso(r: Request, avviso_id: int):
    if "user" not in r.session: return RedirectResponse(url="/login")
    user = r.session.get("user")
    uid = user.get("id")
    is_admin = (user.get("ruolo") == "admin")
    
    with engine.begin() as c:
        if is_admin:
            c.execute(text("DELETE FROM avvisi WHERE avviso_id = :id"), {"id": avviso_id})
        else:
            is_reperibile = bool(c.execute(text("""
                SELECT 1 FROM operatori_tag ot
                JOIN tag_operatori t ON ot.tag_id = t.tag_id
                WHERE ot.user_id = :uid AND LOWER(t.nome) IN ('reperibile', 'rep_admin')
            """), {"uid": uid}).scalar())

            if is_reperibile:
                c.execute(text("""
                    DELETE FROM avvisi 
                    WHERE avviso_id = :id 
                      AND (user_id = :uid 
                           OR servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid)
                           OR servizio_id IN (SELECT servizio_id FROM servizi WHERE reperibilita_h24 = 1))
                """), {"id": avviso_id, "uid": uid})
            else:
                c.execute(text("DELETE FROM avvisi WHERE avviso_id = :id AND (user_id = :uid OR servizio_id IN (SELECT servizio_id FROM operatori_servizi WHERE user_id = :uid))"), 
                          {"id": avviso_id, "uid": uid})
    msg = urllib.parse.quote("Avviso eliminato con successo.")
    return RedirectResponse(url=f"/avvisi?msg={msg}", status_code=303)

