import os
import sys
import time
import hashlib
import secrets
import logging
import threading
from logging.handlers import RotatingFileHandler
from typing import Optional, Dict, Any, List
from datetime import datetime, timedelta
from fastapi import FastAPI, HTTPException, Header, Depends, status, Request, Query, BackgroundTasks, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text
from fleet_notifications import notifica_fleet_managers_prenotazione
from automezzi import get_veicolo_sede_prevista

# Importazione del modulo di autenticazione centralizzato auth.py e engine da core.py
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(CURRENT_DIR)

for d in [ROOT_DIR, CURRENT_DIR]:
    if d and d not in sys.path:
        sys.path.insert(0, d)

# Configurazione del Logger Centralizzato per le API PWA (con rotazione dei file per evitare sovraccarichi)
LOG_DIR = os.path.join(ROOT_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
API_LOG_FILE = os.path.join(LOG_DIR, "pwa_api.log")

api_logger = logging.getLogger("pwa_api")
api_logger.setLevel(logging.INFO)
if not api_logger.handlers:
    rfh = RotatingFileHandler(API_LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    rfh.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s - %(message)s"))
    api_logger.addHandler(rfh)
    sh = logging.StreamHandler()
    sh.setFormatter(logging.Formatter("[%(asctime)s] [PWA-API] %(levelname)s - %(message)s"))
    api_logger.addHandler(sh)

try:
    from core import engine, CFG, DB_TYPE, DB_DRIVER
except ImportError:
    try:
        from app.core import engine, CFG, DB_TYPE, DB_DRIVER
    except ImportError:
        from sqlalchemy import create_engine
        engine = create_engine("sqlite:///troubletick.db", connect_args={"check_same_thread": False})
        CFG = {"db_type": "sqlite"}
        DB_TYPE = "SQLite"
        DB_DRIVER = "sqlite"

try:
    from auth import authenticate_user, log_auth_error
except ImportError:
    try:
        from app.auth import authenticate_user, log_auth_error
    except ImportError:
        def log_auth_error(reason: str, username: str = "", client_ip: str = "127.0.0.1"):
            api_logger.warning("[AUTH ERROR] %s (User: %s, IP: %s)", reason, username, client_ip)
        def authenticate_user(username: str, password: str, client_ip: str = "127.0.0.1"):
            return None
import bcrypt

# Inizializzazione FastAPI Backend per la PWA Ionic SPA
# Disabilita /docs, /redoc e /openapi.json in produzione per evitare fingerprinting degli endpoint
ENABLE_API_DOCS = os.getenv("ENABLE_API_DOCS", "0") == "1"
app = FastAPI(
    title="Troubletick PWA Backend API",
    description="API REST Python per la Single Page Application PWA (Ionic Framework) con supporto ruoli multipli",
    version="1.2.0",
    docs_url="/docs" if ENABLE_API_DOCS else None,
    redoc_url="/redoc" if ENABLE_API_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_API_DOCS else None,
)

# Abilitazione CORS ristretto ai soli domini autorizzati (configurabile da config.json)
DEFAULT_CORS_ORIGINS = [
    "https://webapp.aslal.it",
    "http://webapp.aslal.it",
    "http://srvwebintra02.aslal.local",
    "https://srvwebintra02.aslal.local",
    "http://localhost:5002",
    "http://localhost:8000",
    "http://127.0.0.1:5002",
    "http://127.0.0.1:8000",
]
ALLOWED_CORS_ORIGINS = CFG.get("pwa_cors_origins") if isinstance(CFG.get("pwa_cors_origins"), list) and CFG.get("pwa_cors_origins") else DEFAULT_CORS_ORIGINS

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


@app.middleware("http")
async def add_security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


def _get_client_ip(request: Optional[Request]) -> str:
    if not request:
        return "127.0.0.1"
    xff = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if xff:
        first_ip = xff.split(",")[0].strip()
        if first_ip:
            return first_ip[:64]
    return (request.client.host if request.client else "127.0.0.1")[:64]


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# Rate limiting anti brute-force su /api/login (sliding window in memoria)
LOGIN_WINDOW_SECONDS = 300
LOGIN_MAX_ATTEMPTS_PER_USER_IP = 5
LOGIN_MAX_ATTEMPTS_PER_IP = 15
_FAILED_LOGINS_USER_IP: Dict[str, List[float]] = {}
_FAILED_LOGINS_IP: Dict[str, List[float]] = {}


def _prune_attempts(store: Dict[str, List[float]], key: str, now_ts: float) -> List[float]:
    cutoff = now_ts - LOGIN_WINDOW_SECONDS
    arr = [t for t in store.get(key, []) if t > cutoff]
    if arr:
        store[key] = arr
    else:
        store.pop(key, None)
    return arr


def _check_login_rate_limit(client_ip: str, username: str) -> None:
    now_ts = time.time()
    user_key = f"{client_ip}|{(username or '').strip().lower()}"
    ip_attempts = _prune_attempts(_FAILED_LOGINS_IP, client_ip, now_ts)
    user_attempts = _prune_attempts(_FAILED_LOGINS_USER_IP, user_key, now_ts)
    if len(user_attempts) >= LOGIN_MAX_ATTEMPTS_PER_USER_IP or len(ip_attempts) >= LOGIN_MAX_ATTEMPTS_PER_IP:
        api_logger.warning("[RATE LIMIT] Bloccato tentativo login per '%s' da IP %s (ip=%d, user_ip=%d)", username, client_ip, len(ip_attempts), len(user_attempts))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Troppi tentativi di accesso falliti. Riprova tra qualche minuto.",
        )


def _record_failed_login(client_ip: str, username: str) -> None:
    now_ts = time.time()
    user_key = f"{client_ip}|{(username or '').strip().lower()}"
    _FAILED_LOGINS_IP.setdefault(client_ip, []).append(now_ts)
    _FAILED_LOGINS_USER_IP.setdefault(user_key, []).append(now_ts)


def _clear_failed_logins(client_ip: str, username: str) -> None:
    user_key = f"{client_ip}|{(username or '').strip().lower()}"
    _FAILED_LOGINS_USER_IP.pop(user_key, None)


# Gestione sessioni API persistenti su DB (compatibile MySQL e SQLite, multi-worker safe)
_API_SESSIONS_TABLE_READY = False
TOKEN_TTL_HOURS = int(CFG.get("pwa_token_ttl_hours", 24) or 24)


def _ensure_api_sessions_table() -> None:
    global _API_SESSIONS_TABLE_READY
    if _API_SESSIONS_TABLE_READY:
        return
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS pwa_api_sessions (
                    token_hash VARCHAR(64) PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    created_at VARCHAR(32) NOT NULL,
                    expires_at VARCHAR(32) NOT NULL,
                    client_ip VARCHAR(64)
                )
            """))
        _API_SESSIONS_TABLE_READY = True
    except Exception as ex:
        api_logger.error("[AUTH DB] Errore creazione tabella pwa_api_sessions: %s", ex)


def _create_persistent_session(user_id: int, client_ip: str) -> str:
    _ensure_api_sessions_table()
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    now_dt = datetime.now()
    exp_dt = now_dt + timedelta(hours=TOKEN_TTL_HOURS)
    now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    exp_str = exp_dt.strftime("%Y-%m-%d %H:%M:%S")

    with engine.begin() as conn:
        # Pulizia sessioni scadute
        conn.execute(text("DELETE FROM pwa_api_sessions WHERE expires_at <= :now"), {"now": now_str})
        conn.execute(text("""
            INSERT INTO pwa_api_sessions (token_hash, user_id, created_at, expires_at, client_ip)
            VALUES (:th, :uid, :ca, :ea, :ip)
        """), {"th": token_hash, "uid": user_id, "ca": now_str, "ea": exp_str, "ip": client_ip})

    return raw_token


def _revoke_persistent_session(raw_token: str) -> None:
    if not raw_token:
        return
    _ensure_api_sessions_table()
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM pwa_api_sessions WHERE token_hash = :th"), {"th": _hash_token(raw_token)})
    except Exception as ex:
        api_logger.warning("[LOGOUT] Errore revoca sessione DB: %s", ex)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if not hashed_password:
        return False
    try:
        if hashed_password.startswith("$2b$") or hashed_password.startswith("$2a$"):
            return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))
        return plain_password == hashed_password
    except Exception:
        return False

# Modelli Pydantic per le richieste ed i dati
class LoginRequest(BaseModel):
    username: str
    password: str

class UserResponse(BaseModel):
    user_id: int
    username: str
    nome: Optional[str] = ""
    cognome: Optional[str] = ""
    email: Optional[str] = ""
    ruolo: Optional[str] = "normale"
    reparto_id: Optional[int] = None
    roles: Optional[List[str]] = ["normale"]

class LoginResponse(BaseModel):
    token: str
    user: UserResponse

class DashboardResponse(BaseModel):
    ruolo: Optional[str] = "normale"
    tickets_open: int = 0
    tickets_in_progress: Optional[int] = 0
    tickets_closed: Optional[int] = 0
    vehicles_count: int = 0
    presenze_status: Optional[str] = "Operativo"
    user_reparto_nome: Optional[str] = None
    role_stats: Optional[Dict[str, Any]] = None

class TagInfo(BaseModel):
    tag_id: int
    nome: str
    colore: Optional[str] = "#0d6efd"
    descrizione: Optional[str] = ""

class SedeItem(BaseModel):
    sede_id: int
    nome: str
    comune_nome: Optional[str] = ""
    indirizzo: Optional[str] = ""
    auto_disponibili: Optional[int] = 0

class SediListResponse(BaseModel):
    totale: int
    sedi: List[SedeItem]

class PrenotazioneResponse(BaseModel):
    viaggio_id: int
    automezzo_id: Optional[int] = None
    targa: str
    modello: Optional[str] = ""
    marca_nome: Optional[str] = ""
    data_viaggio: str
    ora_partenza: Optional[str] = ""
    ora_riconsegna_prevista: Optional[str] = ""
    note: Optional[str] = ""
    destinazione: Optional[str] = ""
    ora_partenza_effettiva: Optional[str] = ""
    ora_arrivo: Optional[str] = ""
    km_iniziali: Optional[int] = 0
    km_finali: Optional[int] = None
    sede_partenza_id: Optional[int] = None
    sede_partenza_nome: Optional[str] = ""
    sede_arrivo_id: Optional[int] = None
    sede_arrivo_nome: Optional[str] = ""
    user_id: Optional[int] = None
    driver_nome: Optional[str] = ""
    driver_cognome: Optional[str] = ""
    driver_email: Optional[str] = ""
    auto_posizione_parcheggio: Optional[str] = ""
    auto_sede_attuale_nome: Optional[str] = ""
    is_in_corso: Optional[bool] = False
    in_pausa: Optional[bool] = False
    can_start: Optional[bool] = False
    can_complete: Optional[bool] = False
    can_cancel: Optional[bool] = False
    stato: Optional[str] = "confermata"

class PrenotazioniListResponse(BaseModel):
    totale: int
    prenotazioni: List[PrenotazioneResponse]

class PrenotazioneCreateRequest(BaseModel):
    automezzo_id: int
    data_viaggio: str
    ora_partenza: str
    ora_riconsegna_prevista: str
    sede_partenza_id: int
    sede_arrivo_id: Optional[int] = None
    conferma_impegno_trasferimento: Optional[bool] = False
    destinazione: Optional[str] = None
    email_conducente: Optional[str] = None
    numero_passeggeri: Optional[int] = 1
    note: Optional[str] = None


class CollegaItem(BaseModel):
    user_id: int
    nome: Optional[str] = ""
    cognome: Optional[str] = ""
    email: str
    username: Optional[str] = ""
    reparto_id: Optional[int] = None
    sede_id: Optional[int] = None


class ColleghiListResponse(BaseModel):
    totale: int
    colleghi: List[CollegaItem]

class PrenotazioneCompletaRequest(BaseModel):
    km_finali: int
    sede_arrivo_id: Optional[int] = None
    note: Optional[str] = None
    posizione_parcheggio: Optional[str] = None

class PrenotazioneModificaRequest(BaseModel):
    ora_partenza: Optional[str] = None
    ora_arrivo: Optional[str] = None
    km_finali: Optional[int] = None
    note: Optional[str] = None
    posizione_parcheggio: Optional[str] = None

class PrenotazioneActionResponse(BaseModel):
    success: bool
    message: str
    viaggio_id: Optional[int] = None

class AutomezzoResponse(BaseModel):
    automezzo_id: int
    targa: str
    marca_id: Optional[int] = None
    marca_nome: Optional[str] = ""
    modello: str
    tipo: str
    note: Optional[str] = ""
    alimentazione: Optional[str] = ""
    data_immatricolazione: Optional[str] = ""
    proprieta: Optional[str] = ""
    canone_noleggio: Optional[float] = 0.0
    km_attuali: Optional[int] = 0
    stato: Optional[str] = "Disponibile"
    sede_assegnata_id: Optional[int] = None
    sede_assegnata_nome: Optional[str] = ""
    sede_attuale_id: Optional[int] = None
    sede_attuale_nome: Optional[str] = ""
    reparto_assegnato_id: Optional[int] = None
    reparto_assegnato_nome: Optional[str] = ""
    fornitore: Optional[str] = ""
    classe_euro: Optional[str] = ""
    escluso_prenotazione: Optional[int] = 0
    posizione_parcheggio: Optional[str] = ""
    istruzioni: Optional[str] = ""
    tags: Optional[List[TagInfo]] = []
    # Campi per visualizzazione scheda mezzo live
    active_viaggio_id: Optional[int] = None
    active_viaggio_data: Optional[str] = None
    active_viaggio_ora_partenza: Optional[str] = None
    active_viaggio_ora_riconsegna: Optional[str] = None
    active_viaggio_partenza_effettiva: Optional[str] = None
    active_viaggio_conducente: Optional[str] = None
    active_viaggio_note: Optional[str] = None
    active_manutenzione_servizio: Optional[str] = None
    active_manutenzione_luogo: Optional[str] = None
    active_manutenzione_data_inizio: Optional[str] = None

class AutomezziListResponse(BaseModel):
    totale: int
    totale_disponibili: int
    totale_in_uso: int
    totale_in_manutenzione: int
    automezzi: List[AutomezzoResponse]



# Helper dipendenza per estrarre l'utente autenticato dal Bearer Token (verifica rigorosa su DB)
def get_current_user(request: Request, authorization: Optional[str] = Header(None)) -> dict:
    client_ip = _get_client_ip(request)
    if not authorization or not authorization.startswith("Bearer "):
        log_auth_error("Header di autorizzazione Bearer mancante o non valido", "", client_ip)
        api_logger.warning("[AUTH] Richiesta non autorizzata da IP: %s (Header Bearer mancante)", client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Header di autorizzazione mancante o non valido",
            headers={"WWW-Authenticate": "Bearer"},
        )

    parts = authorization.split(" ", 1)
    token = parts[1].strip() if len(parts) == 2 else ""
    if not token or len(token) < 20:
        log_auth_error("Formato token Bearer non valido", "", client_ip)
        api_logger.warning("[AUTH] Token malformato rifiutato da IP: %s", client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token di sessione non valido o scaduto",
            headers={"WWW-Authenticate": "Bearer"},
        )

    _ensure_api_sessions_table()
    token_hash = _hash_token(token)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    user = None
    try:
        with engine.connect() as conn:
            row = conn.execute(text("""
                SELECT u.user_id, u.username, u.nome, u.cognome, u.email, u.ruolo, u.reparto_id
                FROM pwa_api_sessions s
                JOIN users u ON s.user_id = u.user_id
                WHERE s.token_hash = :th
                  AND s.expires_at > :now
                  AND u.attivo = 1
            """), {"th": token_hash, "now": now_str}).mappings().first()

            if row:
                all_roles = set()
                if row["ruolo"]:
                    all_roles.add(row["ruolo"])
                try:
                    r_rows = conn.execute(text("SELECT ruolo FROM user_roles WHERE user_id = :uid"), {"uid": row["user_id"]}).mappings().all()
                    for rr in r_rows:
                        if rr.get("ruolo"):
                            all_roles.add(rr["ruolo"])
                except Exception:
                    pass
                if not all_roles:
                    all_roles.add("normale")

                user = {
                    "user_id": row["user_id"],
                    "username": row["username"],
                    "nome": row["nome"] or "",
                    "cognome": row["cognome"] or "",
                    "email": row["email"] or "",
                    "ruolo": row["ruolo"] or "normale",
                    "reparto_id": row["reparto_id"],
                    "roles": list(all_roles)
                }
    except Exception as ex:
        api_logger.error("[AUTH] Errore verifica token su DB da IP %s: %s", client_ip, ex)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Errore interno di verifica autenticazione",
        )

    if not user:
        log_auth_error("Token di sessione Bearer non valido o scaduto", "", client_ip)
        api_logger.warning("[AUTH] Sessione non trovata o scaduta per token %s... da IP: %s", token[:8], client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token di sessione non valido o scaduto",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


@app.get("/health")
@app.get("/api/health")
def health_check():
    return {"status": "online"}


@app.post("/api/login", response_model=LoginResponse)
@app.post("/login", response_model=LoginResponse)
def login(req: LoginRequest, request: Request):
    client_ip = _get_client_ip(request)
    _check_login_rate_limit(client_ip, req.username)

    user_info = authenticate_user(req.username, req.password, client_ip)

    if not user_info:
        _record_failed_login(client_ip, req.username)
        api_logger.warning("[LOGIN FAILED] Tentativo di login non valido per username '%s' da IP: %s", req.username, client_ip)
        raise HTTPException(status_code=401, detail="Credenziali non valide o utente non attivo.")

    _clear_failed_logins(client_ip, req.username)
    token = _create_persistent_session(user_info["user_id"], client_ip)
    user_res = UserResponse(
        user_id=user_info["user_id"],
        username=user_info["username"],
        nome=user_info.get("nome") or "",
        cognome=user_info.get("cognome") or "",
        email=user_info.get("email") or "",
        ruolo=user_info.get("ruolo") or "normale",
        reparto_id=user_info.get("reparto_id"),
        roles=user_info.get("roles") or ["normale"]
    )

    api_logger.info("[LOGIN SUCCESS] Login riuscito per '%s' (ID: %s, Ruolo: %s) da IP: %s", user_res.username, user_res.user_id, user_res.ruolo, client_ip)
    return LoginResponse(token=token, user=user_res)


@app.get("/api/me", response_model=UserResponse)
@app.get("/me", response_model=UserResponse)
def get_me(user: dict = Depends(get_current_user)):
    api_logger.info("[ME] Profilo richiesto per utente '%s' (ID: %s)", user.get("username"), user.get("user_id"))
    return UserResponse(**user)


@app.get("/api/dashboard", response_model=DashboardResponse)
@app.get("/dashboard", response_model=DashboardResponse)
def get_dashboard_metrics(user: dict = Depends(get_current_user)):
    user_ruolo = user.get("ruolo", "normale")
    user_roles = user.get("roles") or [user_ruolo]
    reparto_id = user.get("reparto_id")
    today_str = datetime.now().strftime("%Y-%m-%d")

    is_global_fleet = any(r in ("admin", "global_fleet_manager") for r in user_roles) or user_ruolo in ("admin", "global_fleet_manager")
    is_fleet_mgr = "fleet_manager" in user_roles or user_ruolo == "fleet_manager"

    tickets_open = 0
    tickets_in_progress = 0
    tickets_closed = 0
    vehicles_count = 0

    role_stats = {}

    try:
        with engine.connect() as conn:
            # Conteggi generali Tickets
            try:
                row_open = conn.execute(text("SELECT COUNT(*) FROM tickets WHERE stato = 'nuova'")).scalar()
                row_in_prog = conn.execute(text("SELECT COUNT(*) FROM tickets WHERE stato = 'in_lavorazione'")).scalar()
                row_closed = conn.execute(text("SELECT COUNT(*) FROM tickets WHERE stato IN ('chiusa', 'risolta')")).scalar()
                tickets_open = row_open or 0
                tickets_in_progress = row_in_prog or 0
                tickets_closed = row_closed or 0
            except Exception as e:
                api_logger.warning("[DASHBOARD] Avviso conteggio tickets: %s", e)

            # Conteggio Automezzi
            try:
                if is_fleet_mgr and not is_global_fleet and reparto_id:
                    row_v = conn.execute(text("SELECT COUNT(*) FROM automezzi WHERE reparto_assegnato_id = :rep"), {"rep": reparto_id}).scalar()
                else:
                    row_v = conn.execute(text("SELECT COUNT(*) FROM automezzi")).scalar()
                vehicles_count = row_v or 0
            except Exception as e:
                api_logger.warning("[DASHBOARD] Avviso conteggio automezzi: %s", e)

            # Statistiche specifiche per ruolo
            if user_ruolo == "admin":
                row_u = conn.execute(text("SELECT COUNT(*) FROM users")).scalar() or 0
                row_rep = conn.execute(text("SELECT COUNT(*) FROM reparti")).scalar() or 0
                role_stats = {
                    "total_users": row_u,
                    "total_reparti": row_rep,
                    "system_status": "Ottimale"
                }
            elif user_ruolo in ("fleet_manager", "global_fleet_manager"):
                row_trips = 0
                row_maint = 0
                try:
                    if is_fleet_mgr and not is_global_fleet and reparto_id:
                        row_trips = conn.execute(text("""
                            SELECT COUNT(DISTINCT a.automezzo_id) 
                            FROM automezzi a
                            JOIN viaggi_automezzi v ON a.automezzo_id = v.automezzo_id
                            WHERE a.reparto_assegnato_id = :rep
                              AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '')
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL)
                        """), {"rep": reparto_id, "today": today_str}).scalar() or 0
                        row_maint = conn.execute(text("""
                            SELECT COUNT(*) 
                            FROM manutenzioni_automezzi m
                            JOIN automezzi a ON m.automezzo_id = a.automezzo_id
                            WHERE a.reparto_assegnato_id = :rep AND (m.data_fine IS NULL OR m.data_fine = '')
                        """), {"rep": reparto_id}).scalar() or 0
                    else:
                        row_trips = conn.execute(text("""
                            SELECT COUNT(DISTINCT a.automezzo_id) 
                            FROM automezzi a
                            JOIN viaggi_automezzi v ON a.automezzo_id = v.automezzo_id
                            WHERE (v.ora_arrivo IS NULL OR v.ora_arrivo = '')
                              AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL)
                        """), {"today": today_str}).scalar() or 0
                        row_maint = conn.execute(text("SELECT COUNT(*) FROM manutenzioni_automezzi WHERE data_fine IS NULL OR data_fine = ''")).scalar() or 0
                except Exception as ex:
                    api_logger.warning("[DASHBOARD] Avviso recupero metriche flotta: %s", ex)

                role_stats = {
                    "active_trips": row_trips or 0,
                    "pending_maintenances": row_maint or 0,
                    "fleet_availability": "94%"
                }
            elif user_ruolo in ("assistenza", "amministrativo"):
                rep_id = user.get("reparto_id")
                row_my_t = 0
                try:
                    if rep_id:
                        row_my_t = conn.execute(text("SELECT COUNT(*) FROM tickets WHERE reparto_id = :rep AND stato IN ('nuova', 'in_lavorazione')"), {"rep": rep_id}).scalar() or 0
                    else:
                        row_my_t = conn.execute(text("SELECT COUNT(*) FROM tickets WHERE stato IN ('nuova', 'in_lavorazione')")).scalar() or 0
                except Exception as ex_a:
                    api_logger.warning("[DASHBOARD] Avviso conteggio ticket assistenza: %s", ex_a)
                role_stats = {
                    "my_assigned_tickets": row_my_t,
                    "unassigned_tickets": tickets_open,
                    "response_time": "< 30 min"
                }
            elif user_ruolo == "responsabile":
                rep_id = user.get("reparto_id", 0)
                row_emp = 0
                try:
                    row_emp = conn.execute(text("SELECT COUNT(*) FROM users WHERE reparto_id = :repid"), {"repid": rep_id}).scalar() or 0
                except Exception as ex_r:
                    api_logger.warning("[DASHBOARD] Avviso conteggio dipendenti responsabile: %s", ex_r)
                role_stats = {
                    "department_employees": row_emp,
                    "absent_today": 0,
                    "pending_approvals": 0
                }
            else: # normale
                u_email = (user.get("email") or "").strip()
                row_user_t = 0
                try:
                    if u_email:
                        row_user_t = conn.execute(text("SELECT COUNT(*) FROM tickets WHERE LOWER(email) = LOWER(:email) AND stato IN ('nuova', 'in_lavorazione')"), {"email": u_email}).scalar() or 0
                except Exception as ex_n:
                    api_logger.warning("[DASHBOARD] Avviso conteggio ticket utente normale: %s", ex_n)
                role_stats = {
                    "my_open_tickets": row_user_t,
                    "my_active_trips": 0,
                    "pending_requests": 0
                }

    except Exception as e:
        api_logger.error("[DASHBOARD ERROR] Errore recupero statistiche per utente ID %s: %s", user.get("user_id"), e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore caricamento statistiche dashboard: {str(e)}")

    api_logger.info("[DASHBOARD] Metriche caricate per utente '%s' (ID: %s, Ruolo: %s) - Tickets: %d, Veicoli: %d", user.get("username"), user.get("user_id"), user_ruolo, (tickets_open + tickets_in_progress), vehicles_count)

    return DashboardResponse(
        ruolo=user_ruolo,
        presenze_status="Operativo",
        tickets_open=tickets_open,
        tickets_in_progress=tickets_in_progress,
        tickets_closed=tickets_closed,
        vehicles_count=vehicles_count,
        role_stats=role_stats
    )


@app.get("/api/automezzi", response_model=AutomezziListResponse)
@app.get("/automezzi", response_model=AutomezziListResponse)
def get_automezzi(
    stato: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    user: dict = Depends(get_current_user)
):
    user_ruolo = user.get("ruolo", "normale")
    user_roles = user.get("roles") or [user_ruolo]
    reparto_id = user.get("reparto_id")
    is_global = any(r in ("admin", "global_fleet_manager") for r in user_roles) or user_ruolo in ("admin", "global_fleet_manager")
    is_fleet_mgr = "fleet_manager" in user_roles or user_ruolo == "fleet_manager"
    today_str = datetime.now().strftime("%Y-%m-%d")

    automezzi_list = []
    tot_disponibili = 0
    tot_in_uso = 0
    tot_in_manutenzione = 0

    try:
        is_sqlite = (str(DB_TYPE or "").lower() == "sqlite" or str(DB_DRIVER or "").lower() == "sqlite")
        cond_expr = (
            "COALESCE(NULLIF(TRIM(COALESCE(u.nome, '') || ' ' || COALESCE(u.cognome, '')), ''), v.email_conducente, '')"
            if is_sqlite else
            "COALESCE(NULLIF(TRIM(CONCAT(COALESCE(u.nome, ''), ' ', COALESCE(u.cognome, ''))), ''), v.email_conducente, '')"
        )
        maint_dt_expr = (
            "TRIM(COALESCE(m.data_inizio, '') || ' ' || COALESCE(m.ora_inizio, ''))"
            if is_sqlite else
            "TRIM(CONCAT(COALESCE(m.data_inizio, ''), ' ', COALESCE(m.ora_inizio, '')))"
        )

        with engine.connect() as conn:
            query = f"""
                SELECT a.automezzo_id, a.targa, a.marca_id, COALESCE(m.nome, '') as marca_nome,
                       a.modello, a.tipo, a.note, a.alimentazione, a.data_immatricolazione,
                       a.proprieta, a.canone_noleggio, a.km_attuali, a.stato,
                       a.sede_assegnata_id, COALESCE(s_ass.nome, '') as sede_assegnata_nome,
                       a.sede_attuale_id, COALESCE(s_att.nome, '') as sede_attuale_nome,
                       a.reparto_assegnato_id, COALESCE(r.nome, '') as reparto_assegnato_nome,
                       a.fornitore, a.classe_euro, COALESCE(a.escluso_prenotazione, 0) as escluso_prenotazione,
                       COALESCE(a.posizione_parcheggio, '') as posizione_parcheggio,
                       COALESCE(r.messaggio_carpooling, '') as istruzioni,
                       (SELECT v.viaggio_id FROM viaggi_automezzi v 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_id,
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
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_ora_riconsegna,
                       (SELECT v.ora_partenza_effettiva FROM viaggi_automezzi v 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_partenza_effettiva,
                       (SELECT {cond_expr}
                        FROM viaggi_automezzi v 
                        LEFT JOIN users u ON v.user_id = u.user_id 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_conducente,
                       (SELECT v.note FROM viaggi_automezzi v 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_note,
                       (SELECT m.tipo_servizio FROM manutenzioni_automezzi m 
                        WHERE m.automezzo_id = a.automezzo_id 
                          AND (m.data_fine IS NULL OR m.data_fine = '') 
                        ORDER BY m.data_inizio DESC, m.ora_inizio DESC LIMIT 1) as active_manutenzione_servizio,
                       (SELECT m.luogo FROM manutenzioni_automezzi m 
                        WHERE m.automezzo_id = a.automezzo_id 
                          AND (m.data_fine IS NULL OR m.data_fine = '') 
                        ORDER BY m.data_inizio DESC, m.ora_inizio DESC LIMIT 1) as active_manutenzione_luogo,
                       (SELECT {maint_dt_expr} FROM manutenzioni_automezzi m 
                        WHERE m.automezzo_id = a.automezzo_id 
                          AND (m.data_fine IS NULL OR m.data_fine = '') 
                        ORDER BY m.data_inizio DESC, m.ora_inizio DESC LIMIT 1) as active_manutenzione_data_inizio
                FROM automezzi a
                LEFT JOIN marche_automezzi m ON a.marca_id = m.marca_id
                LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
                LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
                LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
                WHERE 1=1
            """
            params = {"today": today_str}

            if is_fleet_mgr and not is_global and reparto_id:
                query += " AND a.reparto_assegnato_id = :reparto_id"
                params["reparto_id"] = reparto_id

            if isinstance(search, str) and search.strip():
                query += " AND (a.targa LIKE :search OR a.modello LIKE :search OR m.nome LIKE :search OR r.nome LIKE :search)"
                params["search"] = f"%{search.strip()}%"

            query += " ORDER BY COALESCE(s_ass.nome, ''), COALESCE(r.nome, ''), a.targa"

            rows = conn.execute(text(query), params).mappings().all()

            tags_map = {}
            try:
                tag_rows = conn.execute(text("""
                    SELECT at.automezzo_id, t.tag_id, t.nome, t.colore, t.descrizione
                    FROM automezzi_tag at
                    JOIN tag_automezzi t ON at.tag_id = t.tag_id
                    ORDER BY t.nome
                """)).mappings().all()
                for tr in tag_rows:
                    aid = tr["automezzo_id"]
                    if aid not in tags_map:
                        tags_map[aid] = []
                    tags_map[aid].append(TagInfo(
                        tag_id=tr["tag_id"],
                        nome=tr["nome"],
                        colore=tr["colore"] or "#0d6efd",
                        descrizione=tr["descrizione"] or ""
                    ))
            except Exception as te:
                api_logger.warning("[FLEET] Avviso recupero tag automezzi API: %s", te)

            filter_st = stato.strip().lower() if isinstance(stato, str) else ""

            for r in rows:
                st = (r["stato"] or "").strip()
                st_lower = st.lower()
                has_active_trip = bool(r.get("active_viaggio_id"))
                is_trip_started = bool(r.get("active_viaggio_partenza_effettiva"))

                if st_lower == "in manutenzione":
                    tot_in_manutenzione += 1
                    stato_effettivo = "In Manutenzione"
                elif st_lower == "in uso" or is_trip_started:
                    tot_in_uso += 1
                    stato_effettivo = "In Uso"
                elif has_active_trip:
                    tot_in_uso += 1
                    stato_effettivo = "Prenotata"
                else:
                    tot_disponibili += 1
                    stato_effettivo = st or "Disponibile"

                if filter_st:
                    if filter_st in ("in uso", "in_uso", "prenotata", "prenotate"):
                        if stato_effettivo not in ("In Uso", "Prenotata"):
                            continue
                    elif filter_st in ("disponibile", "disponibili"):
                        if stato_effettivo != "Disponibile":
                            continue
                    elif filter_st in ("in manutenzione", "in_manutenzione", "manutenzione"):
                        if stato_effettivo != "In Manutenzione":
                            continue
                    elif filter_st != stato_effettivo.lower() and filter_st != st_lower:
                        continue

                item = AutomezzoResponse(
                    automezzo_id=r["automezzo_id"],
                    targa=r["targa"],
                    marca_id=r["marca_id"],
                    marca_nome=r["marca_nome"],
                    modello=r["modello"],
                    tipo=r["tipo"],
                    note=r["note"] or "",
                    alimentazione=r["alimentazione"] or "",
                    data_immatricolazione=r["data_immatricolazione"] or "",
                    proprieta=r["proprieta"] or "",
                    canone_noleggio=float(r["canone_noleggio"] or 0),
                    km_attuali=r["km_attuali"] or 0,
                    stato=stato_effettivo,
                    sede_assegnata_id=r["sede_assegnata_id"],
                    sede_assegnata_nome=r["sede_assegnata_nome"],
                    sede_attuale_id=r["sede_attuale_id"],
                    sede_attuale_nome=r["sede_attuale_nome"],
                    reparto_assegnato_id=r["reparto_assegnato_id"],
                    reparto_assegnato_nome=r["reparto_assegnato_nome"],
                    fornitore=r["fornitore"] or "",
                    classe_euro=r["classe_euro"] or "",
                    escluso_prenotazione=r["escluso_prenotazione"] or 0,
                    posizione_parcheggio=(r.get("posizione_parcheggio") or "").strip(),
                    istruzioni=(r.get("istruzioni") or "").strip(),
                    tags=tags_map.get(r["automezzo_id"], []),
                    active_viaggio_id=r.get("active_viaggio_id"),
                    active_viaggio_data=r.get("active_viaggio_data"),
                    active_viaggio_ora_partenza=r.get("active_viaggio_ora_partenza"),
                    active_viaggio_ora_riconsegna=r.get("active_viaggio_ora_riconsegna"),
                    active_viaggio_partenza_effettiva=r.get("active_viaggio_partenza_effettiva"),
                    active_viaggio_conducente=r.get("active_viaggio_conducente"),
                    active_viaggio_note=r.get("active_viaggio_note"),
                    active_manutenzione_servizio=r.get("active_manutenzione_servizio"),
                    active_manutenzione_luogo=r.get("active_manutenzione_luogo"),
                    active_manutenzione_data_inizio=r.get("active_manutenzione_data_inizio")
                )
                automezzi_list.append(item)

    except Exception as e:
        api_logger.error("[FLEET ERROR] Errore recupero automezzi per utente ID %s (stato='%s', search='%s'): %s", user.get("user_id"), stato, search, e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore recupero automezzi: {str(e)}")

    api_logger.info("[FLEET] Elenco automezzi per utente '%s' (ID: %s) [Filtri: stato='%s', search='%s'] -> Trovati: %d (Disp: %d, In uso: %d, Manut: %d)", user.get("username"), user.get("user_id"), stato or 'tutti', search or '', len(automezzi_list), tot_disponibili, tot_in_uso, tot_in_manutenzione)

    return AutomezziListResponse(
        totale=len(automezzi_list),
        totale_disponibili=tot_disponibili,
        totale_in_uso=tot_in_uso,
        totale_in_manutenzione=tot_in_manutenzione,
        automezzi=automezzi_list
    )


def _normalize_plate_text(raw: str) -> str:
    """Pulisce una targa lasciando solo lettere maiuscole e cifre."""
    if not raw:
        return ""
    return "".join(ch for ch in str(raw).upper() if ch.isalnum())


def _normalize_italian_plate(raw: str) -> str:
    """
    Applica la disambiguazione posizionale per targhe italiane standard (LLDDDLL):
    posizioni 0,1,5,6 = lettere; posizioni 2,3,4 = cifre.
    """
    clean = _normalize_plate_text(raw)
    if len(clean) != 7:
        return clean
    to_letter = {"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "8": "B"}
    to_digit = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "G": "6", "B": "8"}
    chars = list(clean)
    for idx in (0, 1, 5, 6):
        chars[idx] = to_letter.get(chars[idx], chars[idx])
    for idx in (2, 3, 4):
        chars[idx] = to_digit.get(chars[idx], chars[idx])
    return "".join(chars)


def _levenshtein_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


@app.get("/api/automezzi/cerca-targa")
@app.get("/automezzi/cerca-targa")
def cerca_automezzo_per_targa(q: str = "", user: dict = Depends(get_current_user)):
    """
    Ricerca un automezzo nel DB a partire da una targa letta via fotocamera/OCR,
    applicando normalizzazione formato targa italiana e fuzzy matching (Levenshtein <= 2).
    """
    q_clean = _normalize_plate_text(q)
    if len(q_clean) < 3:
        return {"query": q_clean, "normalized": q_clean, "totale": 0, "risultati": []}

    q_it = _normalize_italian_plate(q_clean)
    fleet_resp = get_automezzi(stato=None, search=None, user=user)

    matches = []
    for v in fleet_resp.automezzi:
        t_clean = _normalize_plate_text(v.targa)
        if not t_clean:
            continue

        if t_clean == q_clean or t_clean == q_it:
            matches.append({"match_type": "esatto", "distance": 0, "score": 100, "veicolo": v})
            continue

        if len(q_clean) >= 4 and (q_clean in t_clean or q_it in t_clean):
            matches.append({"match_type": "parziale", "distance": 0, "score": 90, "veicolo": v})
            continue

        if len(q_clean) >= 5 and len(t_clean) >= 5:
            d_raw = _levenshtein_distance(t_clean, q_clean)
            d_it = _levenshtein_distance(t_clean, q_it)
            dist = min(d_raw, d_it)
            if dist <= 2:
                matches.append({
                    "match_type": "simile",
                    "distance": dist,
                    "score": max(50, 85 - dist * 15),
                    "veicolo": v
                })

    matches.sort(key=lambda x: (-x["score"], x["distance"], x["veicolo"].targa))
    top = matches[:5]

    api_logger.info(
        "[PLATE-SCAN] Utente '%s' (ID: %s) ricerca targa '%s' (norm='%s') -> %d corrispondenze",
        user.get("username"), user.get("user_id"), q_clean, q_it, len(top)
    )

    return {
        "query": q_clean,
        "normalized": q_it,
        "totale": len(top),
        "risultati": [
            {
                "match_type": m["match_type"],
                "distance": m["distance"],
                "score": m["score"],
                "veicolo": m["veicolo"].model_dump() if hasattr(m["veicolo"], "model_dump") else m["veicolo"].dict()
            }
            for m in top
        ]
    }


# ============================================================================
# ALPR NEURALE ON-PREMISE (fast-alpr ONNX + OpenCV, lazy-loaded)
# ============================================================================
_ALPR_ENGINE = None
_ALPR_INIT_ERROR = None
_ALPR_LOCK = threading.Lock()
MAX_PLATE_UPLOAD_BYTES = 8 * 1024 * 1024  # 8 MB


def _get_alpr_engine():
    global _ALPR_ENGINE, _ALPR_INIT_ERROR
    if _ALPR_ENGINE is not None:
        return _ALPR_ENGINE
    if _ALPR_INIT_ERROR is not None:
        return None
    with _ALPR_LOCK:
        if _ALPR_ENGINE is not None:
            return _ALPR_ENGINE
        if _ALPR_INIT_ERROR is not None:
            return None
        try:
            from fast_alpr import ALPR
            api_logger.info("[ALPR] Inizializzazione modello neurale fast-alpr (ONNX CPU, targhe europee)...")
            _ALPR_ENGINE = ALPR(
                detector_model="yolo-v9-t-384-license-plate-end2end",
                ocr_model="european-plates-mobile-vit-v2-model"
            )
            api_logger.info("[ALPR] Modello fast-alpr caricato con successo.")
        except Exception as ex:
            _ALPR_INIT_ERROR = str(ex)
            api_logger.warning("[ALPR] fast-alpr non disponibile sul server: %s", ex)
            return None
    return _ALPR_ENGINE


def _rotate_image_bound(cv2_mod, image, angle_deg: float):
    if angle_deg == 0:
        return image
    if angle_deg == 90:
        return cv2_mod.rotate(image, cv2_mod.ROTATE_90_CLOCKWISE)
    if angle_deg == 180:
        return cv2_mod.rotate(image, cv2_mod.ROTATE_180)
    if angle_deg == 270:
        return cv2_mod.rotate(image, cv2_mod.ROTATE_90_COUNTERCLOCKWISE)
    h, w = image.shape[:2]
    center = (w / 2.0, h / 2.0)
    mat = cv2_mod.getRotationMatrix2D(center, angle_deg, 1.0)
    cos_a = abs(mat[0, 0])
    sin_a = abs(mat[0, 1])
    new_w = int((h * sin_a) + (w * cos_a))
    new_h = int((h * cos_a) + (w * sin_a))
    mat[0, 2] += (new_w / 2.0) - center[0]
    mat[1, 2] += (new_h / 2.0) - center[1]
    return cv2_mod.warpAffine(image, mat, (new_w, new_h), borderValue=(255, 255, 255))


@app.post("/api/automezzi/leggi-targa")
@app.post("/automezzi/leggi-targa")
async def leggi_targa_alpr(
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
):
    """
    Riconoscimento neurale targa da immagine (supporta angolazioni prospettiche e rotazioni)
    tramite fast-alpr (ONNX on-premise) + ricerca fuzzy immediata sul DB automezzi.
    """
    alpr = _get_alpr_engine()
    if alpr is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Motore ALPR non installato sul server (installare: pip install 'fast-alpr[onnx]' opencv-python-headless)."
        )

    try:
        import cv2
        import numpy as np
    except Exception as ex:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Dipendenze OpenCV/NumPy non disponibili sul server: {ex}"
        )

    img_bytes = await file.read()
    if not img_bytes:
        raise HTTPException(status_code=400, detail="Immagine vuota.")
    if len(img_bytes) > MAX_PLATE_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Immagine troppo grande (massimo 8 MB).")

    np_buf = np.frombuffer(img_bytes, dtype=np.uint8)
    img_bgr = cv2.imdecode(np_buf, cv2.IMREAD_COLOR)
    if img_bgr is None:
        raise HTTPException(status_code=400, detail="Formato immagine non valido o corrotto.")

    # Ridimensiona se molto grande per mantenere l'inferenza rapida su CPU
    h, w = img_bgr.shape[:2]
    max_side = max(h, w)
    if max_side > 1600:
        scale = 1600.0 / max_side
        img_bgr = cv2.resize(img_bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)

    # Prova 0° prima; se non trova una targa ad alta confidenza, prova rotazioni inclinate e orientamenti 90°/270°/180°
    angles_to_try = [0, -15, 15, 90, 270, 180]
    detections = []
    best_det = None

    for ang in angles_to_try:
        try:
            test_img = _rotate_image_bound(cv2, img_bgr, ang)
            res_list = alpr.predict(test_img) or []
            for r_item in res_list:
                ocr_obj = getattr(r_item, "ocr", None)
                if not ocr_obj:
                    continue
                raw_txt = _normalize_plate_text(getattr(ocr_obj, "text", "") or "")
                conf_val = float(getattr(ocr_obj, "confidence", 0.0) or 0.0)
                if len(raw_txt) < 4:
                    continue
                norm_txt = _normalize_italian_plate(raw_txt)
                det = {
                    "raw": raw_txt,
                    "normalized": norm_txt,
                    "confidence": round(conf_val, 4),
                    "angle": ang,
                }
                detections.append(det)
                if best_det is None or det["confidence"] > best_det["confidence"]:
                    best_det = det

            # Uscita anticipata se troviamo subito una targa italiana valida con buona confidenza
            if best_det and len(best_det["normalized"]) == 7 and best_det["confidence"] >= 0.65:
                break
        except Exception as ex:
            api_logger.warning("[ALPR] Errore inferenza angolo %s°: %s", ang, ex)

    if not best_det:
        api_logger.info("[ALPR] Utente '%s' (ID: %s): nessuna targa rilevata nell'immagine.", user.get("username"), user.get("user_id"))
        return {
            "engine": "fast-alpr",
            "plate_raw": "",
            "plate_normalized": "",
            "confidence": 0.0,
            "detections": [],
            "totale": 0,
            "risultati": [],
        }

    # Esegue la ricerca fuzzy nel DB automezzi con il miglior risultato ALPR
    db_search = cerca_automezzo_per_targa(q=best_det["normalized"], user=user)

    api_logger.info(
        "[ALPR] Utente '%s' (ID: %s) -> targa '%s' (raw='%s', conf=%.2f, ang=%d°) -> %d match DB",
        user.get("username"), user.get("user_id"),
        best_det["normalized"], best_det["raw"], best_det["confidence"], best_det["angle"],
        db_search["totale"]
    )

    return {
        "engine": "fast-alpr",
        "plate_raw": best_det["raw"],
        "plate_normalized": best_det["normalized"],
        "confidence": best_det["confidence"],
        "angle": best_det["angle"],
        "detections": detections[:5],
        "totale": db_search["totale"],
        "risultati": db_search["risultati"],
    }


@app.get("/api/automezzi/{automezzo_id}", response_model=AutomezzoResponse)
@app.get("/automezzi/{automezzo_id}", response_model=AutomezzoResponse)
def get_automezzo_detail(automezzo_id: int, user: dict = Depends(get_current_user)):
    user_ruolo = user.get("ruolo", "normale")
    user_roles = user.get("roles") or [user_ruolo]
    reparto_id = user.get("reparto_id")
    is_global = any(r in ("admin", "global_fleet_manager") for r in user_roles) or user_ruolo in ("admin", "global_fleet_manager")
    is_fleet_mgr = "fleet_manager" in user_roles or user_ruolo == "fleet_manager"
    today_str = datetime.now().strftime("%Y-%m-%d")

    try:
        is_sqlite = (str(DB_TYPE or "").lower() == "sqlite" or str(DB_DRIVER or "").lower() == "sqlite")
        cond_expr = (
            "COALESCE(NULLIF(TRIM(COALESCE(u.nome, '') || ' ' || COALESCE(u.cognome, '')), ''), v.email_conducente, '')"
            if is_sqlite else
            "COALESCE(NULLIF(TRIM(CONCAT(COALESCE(u.nome, ''), ' ', COALESCE(u.cognome, ''))), ''), v.email_conducente, '')"
        )
        maint_dt_expr = (
            "TRIM(COALESCE(m.data_inizio, '') || ' ' || COALESCE(m.ora_inizio, ''))"
            if is_sqlite else
            "TRIM(CONCAT(COALESCE(m.data_inizio, ''), ' ', COALESCE(m.ora_inizio, '')))"
        )

        with engine.connect() as conn:
            query = f"""
                SELECT a.automezzo_id, a.targa, a.marca_id, COALESCE(m.nome, '') as marca_nome,
                       a.modello, a.tipo, a.note, a.alimentazione, a.data_immatricolazione,
                       a.proprieta, a.canone_noleggio, a.km_attuali, a.stato,
                       a.sede_assegnata_id, COALESCE(s_ass.nome, '') as sede_assegnata_nome,
                       a.sede_attuale_id, COALESCE(s_att.nome, '') as sede_attuale_nome,
                       a.reparto_assegnato_id, COALESCE(r.nome, '') as reparto_assegnato_nome,
                       a.fornitore, a.classe_euro, COALESCE(a.escluso_prenotazione, 0) as escluso_prenotazione,
                       COALESCE(a.posizione_parcheggio, '') as posizione_parcheggio,
                       COALESCE(r.messaggio_carpooling, '') as istruzioni,
                       (SELECT v.viaggio_id FROM viaggi_automezzi v 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_id,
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
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_ora_riconsegna,
                       (SELECT v.ora_partenza_effettiva FROM viaggi_automezzi v 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_partenza_effettiva,
                       (SELECT {cond_expr}
                        FROM viaggi_automezzi v 
                        LEFT JOIN users u ON v.user_id = u.user_id 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_conducente,
                       (SELECT v.note FROM viaggi_automezzi v 
                        WHERE v.automezzo_id = a.automezzo_id 
                          AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') 
                          AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL) 
                        ORDER BY v.data_viaggio ASC, v.ora_partenza ASC LIMIT 1) as active_viaggio_note,
                       (SELECT m.tipo_servizio FROM manutenzioni_automezzi m 
                        WHERE m.automezzo_id = a.automezzo_id 
                          AND (m.data_fine IS NULL OR m.data_fine = '') 
                        ORDER BY m.data_inizio DESC, m.ora_inizio DESC LIMIT 1) as active_manutenzione_servizio,
                       (SELECT m.luogo FROM manutenzioni_automezzi m 
                        WHERE m.automezzo_id = a.automezzo_id 
                          AND (m.data_fine IS NULL OR m.data_fine = '') 
                        ORDER BY m.data_inizio DESC, m.ora_inizio DESC LIMIT 1) as active_manutenzione_luogo,
                       (SELECT {maint_dt_expr} FROM manutenzioni_automezzi m 
                        WHERE m.automezzo_id = a.automezzo_id 
                          AND (m.data_fine IS NULL OR m.data_fine = '') 
                        ORDER BY m.data_inizio DESC, m.ora_inizio DESC LIMIT 1) as active_manutenzione_data_inizio
                FROM automezzi a
                LEFT JOIN marche_automezzi m ON a.marca_id = m.marca_id
                LEFT JOIN sedi s_ass ON a.sede_assegnata_id = s_ass.sede_id
                LEFT JOIN sedi s_att ON a.sede_attuale_id = s_att.sede_id
                LEFT JOIN reparti r ON a.reparto_assegnato_id = r.reparto_id
                WHERE a.automezzo_id = :aid
            """
            params = {"aid": automezzo_id, "today": today_str}
            if is_fleet_mgr and not is_global and reparto_id:
                query += " AND a.reparto_assegnato_id = :reparto_id"
                params["reparto_id"] = reparto_id

            r = conn.execute(text(query), params).mappings().first()
            if not r:
                api_logger.warning("[FLEET] Scheda automezzo ID %s non trovata o non autorizzato per utente ID %s", automezzo_id, user.get("user_id"))
                raise HTTPException(status_code=404, detail="Automezzo non trovato o accesso non autorizzato.")

            tags = []
            try:
                tag_rows = conn.execute(text("""
                    SELECT t.tag_id, t.nome, t.colore, t.descrizione
                    FROM automezzi_tag at
                    JOIN tag_automezzi t ON at.tag_id = t.tag_id
                    WHERE at.automezzo_id = :aid
                    ORDER BY t.nome
                """), {"aid": automezzo_id}).mappings().all()
                for tr in tag_rows:
                    tags.append(TagInfo(
                        tag_id=tr["tag_id"],
                        nome=tr["nome"],
                        colore=tr["colore"] or "#0d6efd",
                        descrizione=tr["descrizione"] or ""
                    ))
            except Exception as te:
                api_logger.warning("[FLEET] Avviso recupero tag singolo automezzo ID %s: %s", automezzo_id, te)

            st = (r["stato"] or "").strip()
            st_lower = st.lower()
            has_active_trip = bool(r.get("active_viaggio_id"))
            is_trip_started = bool(r.get("active_viaggio_partenza_effettiva"))

            if st_lower == "in manutenzione":
                stato_effettivo = "In Manutenzione"
            elif st_lower == "in uso" or is_trip_started:
                stato_effettivo = "In Uso"
            elif has_active_trip:
                stato_effettivo = "Prenotata"
            else:
                stato_effettivo = st or "Disponibile"

            api_logger.info("[FLEET] Scheda automezzo ID %s (%s) aperta da '%s' (ID: %s)", automezzo_id, r["targa"], user.get("username"), user.get("user_id"))

            return AutomezzoResponse(
                automezzo_id=r["automezzo_id"],
                targa=r["targa"],
                marca_id=r["marca_id"],
                marca_nome=r["marca_nome"],
                modello=r["modello"],
                tipo=r["tipo"],
                note=r["note"] or "",
                alimentazione=r["alimentazione"] or "",
                data_immatricolazione=r["data_immatricolazione"] or "",
                proprieta=r["proprieta"] or "",
                canone_noleggio=float(r["canone_noleggio"] or 0),
                km_attuali=r["km_attuali"] or 0,
                stato=stato_effettivo,
                sede_assegnata_id=r["sede_assegnata_id"],
                sede_assegnata_nome=r["sede_assegnata_nome"],
                sede_attuale_id=r["sede_attuale_id"],
                sede_attuale_nome=r["sede_attuale_nome"],
                reparto_assegnato_id=r["reparto_assegnato_id"],
                reparto_assegnato_nome=r["reparto_assegnato_nome"],
                fornitore=r["fornitore"] or "",
                classe_euro=r["classe_euro"] or "",
                escluso_prenotazione=r["escluso_prenotazione"] or 0,
                tags=tags,
                active_viaggio_id=r.get("active_viaggio_id"),
                active_viaggio_data=r.get("active_viaggio_data"),
                active_viaggio_ora_partenza=r.get("active_viaggio_ora_partenza"),
                active_viaggio_ora_riconsegna=r.get("active_viaggio_ora_riconsegna"),
                active_viaggio_partenza_effettiva=r.get("active_viaggio_partenza_effettiva"),
                active_viaggio_conducente=r.get("active_viaggio_conducente"),
                active_viaggio_note=r.get("active_viaggio_note"),
                active_manutenzione_servizio=r.get("active_manutenzione_servizio"),
                active_manutenzione_luogo=r.get("active_manutenzione_luogo"),
                active_manutenzione_data_inizio=r.get("active_manutenzione_data_inizio")
            )

    except HTTPException:
        raise
    except Exception as e:
        api_logger.error("[FLEET ERROR] Errore recupero scheda automezzo ID %s: %s", automezzo_id, e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore recupero scheda automezzo: {str(e)}")


@app.get("/api/sedi", response_model=SediListResponse)
@app.get("/sedi", response_model=SediListResponse)
def get_sedi(user: dict = Depends(get_current_user)):
    sedi = []
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT s.sede_id, s.nome, COALESCE(c.nome, '') AS comune_nome, COALESCE(s.indirizzo, '') AS indirizzo,
                       (SELECT COUNT(DISTINCT a.automezzo_id) FROM automezzi a 
                        WHERE (a.sede_assegnata_id = s.sede_id OR a.sede_attuale_id = s.sede_id)
                          AND a.stato = 'Disponibile' 
                          AND a.escluso_prenotazione = 0) AS auto_disponibili
                FROM sedi s
                LEFT JOIN comuni c ON s.comune_id = c.comune_id
                ORDER BY COALESCE(c.nome, s.nome) ASC, s.nome ASC
            """)).mappings().all()
            for r in rows:
                sedi.append(SedeItem(
                    sede_id=r["sede_id"],
                    nome=r["nome"],
                    comune_nome=r["comune_nome"] or "",
                    indirizzo=r["indirizzo"] or "",
                    auto_disponibili=r["auto_disponibili"] or 0
                ))
    except Exception as e:
        api_logger.error("[SEDI ERROR] Errore recupero sedi per utente ID %s: %s", user.get("user_id"), e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore recupero sedi: {str(e)}")

    api_logger.info("[SEDI] Elenco sedi per utente '%s' (ID: %s) -> %d sedi caricate", user.get("username"), user.get("user_id"), len(sedi))
    return SediListResponse(totale=len(sedi), sedi=sedi)


@app.get("/api/colleghi", response_model=ColleghiListResponse)
@app.get("/colleghi", response_model=ColleghiListResponse)
def get_colleghi(user: dict = Depends(get_current_user)):
    uid = user.get("user_id", 0)
    role = user.get("ruolo", "normale")
    user_roles = user.get("roles") or [role]
    is_admin_or_global = any(r in ("admin", "global_fleet_manager") for r in user_roles) or role in ("admin", "global_fleet_manager")

    colleghi = []
    try:
        with engine.connect() as conn:
            user_rep_row = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": uid}).first()
            user_reparto_id = user_rep_row.reparto_id if user_rep_row else None

            if is_admin_or_global:
                rows = conn.execute(text("""
                    SELECT user_id, nome, cognome, email, username, reparto_id, sede_id
                    FROM users
                    WHERE attivo = 1 AND email IS NOT NULL AND TRIM(email) != ''
                    ORDER BY cognome ASC, nome ASC, username ASC
                """)).mappings().all()
            elif user_reparto_id is not None:
                rows = conn.execute(text("""
                    SELECT user_id, nome, cognome, email, username, reparto_id, sede_id
                    FROM users
                    WHERE attivo = 1 AND reparto_id = :rep_id AND email IS NOT NULL AND TRIM(email) != ''
                    ORDER BY cognome ASC, nome ASC, username ASC
                """), {"rep_id": user_reparto_id}).mappings().all()
            else:
                rows = conn.execute(text("""
                    SELECT user_id, nome, cognome, email, username, reparto_id, sede_id
                    FROM users
                    WHERE user_id = :uid AND attivo = 1
                """), {"uid": uid}).mappings().all()

            colleghi_raw = [dict(r) for r in rows]
            if not any(c.get("user_id") == uid for c in colleghi_raw):
                curr_u = conn.execute(text("""
                    SELECT user_id, nome, cognome, email, username, reparto_id, sede_id
                    FROM users WHERE user_id = :uid
                """), {"uid": uid}).mappings().first()
                if curr_u and (curr_u.get("email") or "").strip():
                    colleghi_raw.insert(0, dict(curr_u))

            for c_row in colleghi_raw:
                colleghi.append(CollegaItem(
                    user_id=c_row["user_id"],
                    nome=c_row.get("nome") or "",
                    cognome=c_row.get("cognome") or "",
                    email=(c_row.get("email") or "").strip(),
                    username=c_row.get("username") or "",
                    reparto_id=c_row.get("reparto_id"),
                    sede_id=c_row.get("sede_id")
                ))
    except Exception as e:
        api_logger.error("[COLLEGHI ERROR] Errore recupero colleghi per utente ID %s: %s", uid, e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore recupero colleghi: {str(e)}")

    return ColleghiListResponse(totale=len(colleghi), colleghi=colleghi)


@app.get("/api/prenotazioni", response_model=PrenotazioniListResponse)
@app.get("/prenotazioni", response_model=PrenotazioniListResponse)
@app.get("/api/viaggi/miei", response_model=PrenotazioniListResponse)
def get_user_prenotazioni(
    all_trips: Optional[bool] = Query(False, alias="all"),
    active_only: Optional[bool] = Query(False, alias="active_only"),
    for_overlap: Optional[bool] = Query(False, alias="for_overlap"),
    user: dict = Depends(get_current_user)
):
    uid = user.get("user_id", 0)
    email = (user.get("email") or "").strip().lower()
    user_ruolo = user.get("ruolo", "normale")
    user_roles = user.get("roles") or [user_ruolo]
    reparto_id = user.get("reparto_id")
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")

    is_global = any(r in ("admin", "global_fleet_manager") for r in user_roles) or user_ruolo in ("admin", "global_fleet_manager")
    is_fleet_mgr = "fleet_manager" in user_roles or user_ruolo == "fleet_manager"

    prenotazioni = []
    try:
        with engine.connect() as conn:
            query = """
                SELECT v.viaggio_id, v.automezzo_id,
                       COALESCE(a.targa, '') AS targa,
                       COALESCE(a.modello, '') AS modello,
                       COALESCE(m.nome, '') AS marca_nome,
                       v.data_viaggio,
                       COALESCE(v.ora_partenza, '') AS ora_partenza,
                       COALESCE(v.ora_riconsegna_prevista, '') AS ora_riconsegna_prevista,
                       COALESCE(v.note, '') AS note,
                       COALESCE(v.destinazione, '') AS destinazione,
                       COALESCE(v.ora_partenza_effettiva, '') AS ora_partenza_effettiva,
                       COALESCE(v.ora_arrivo, '') AS ora_arrivo,
                       COALESCE(v.km_iniziali, 0) AS km_iniziali,
                       v.km_finali,
                       v.sede_partenza_id,
                       COALESCE(s_part.nome, '') AS sede_partenza_nome,
                       v.sede_arrivo_id,
                       COALESCE(s_arr.nome, '') AS sede_arrivo_nome,
                       v.user_id,
                       COALESCE(u.nome, '') AS driver_nome,
                       COALESCE(u.cognome, '') AS driver_cognome,
                       COALESCE(u.email, v.email_conducente, '') AS driver_email,
                       COALESCE(a.posizione_parcheggio, '') AS auto_posizione_parcheggio,
                       COALESCE(s_att.nome, '') AS auto_sede_attuale_nome,
                       COALESCE(v.in_pausa, 0) AS in_pausa
                FROM viaggi_automezzi v
                LEFT JOIN automezzi a ON v.automezzo_id = a.automezzo_id
                LEFT JOIN marche_automezzi m ON a.marca_id = m.marca_id
                LEFT JOIN sedi s_part ON v.sede_partenza_id = s_part.sede_id
                LEFT JOIN sedi s_arr ON v.sede_arrivo_id = s_arr.sede_id
                LEFT JOIN users u ON v.user_id = u.user_id
                LEFT JOIN sedi s_att ON COALESCE(NULLIF(a.sede_attuale_id, 0), NULLIF(a.sede_assegnata_id, 0)) = s_att.sede_id
                WHERE 1=1
            """
            params = {}

            if active_only:
                query += " AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') AND (v.data_viaggio >= :today OR v.ora_partenza_effettiva IS NOT NULL)"
                params["today"] = today_str

            if for_overlap:
                # Per il controllo overlap restituiamo TUTTE le prenotazioni attive
                # (non completate) a partire da oggi, senza filtro utente/reparto
                query += " AND (v.ora_arrivo IS NULL OR v.ora_arrivo = '') AND v.data_viaggio >= :today_overlap"
                params["today_overlap"] = today_str
            elif all_trips:
                if is_fleet_mgr and not is_global and reparto_id:
                    query += " AND (u.reparto_id = :reparto_id OR a.reparto_assegnato_id = :reparto_id OR a.reparto_assegnato_id IS NULL OR a.reparto_assegnato_id = 0)"
                    params["reparto_id"] = reparto_id
                elif not is_global and not is_fleet_mgr:
                    query += " AND (v.user_id = :uid OR (LOWER(v.email_conducente) = :email AND :email != ''))"
                    params["uid"] = uid
                    params["email"] = email
            else:
                query += " AND (v.user_id = :uid OR (LOWER(v.email_conducente) = :email AND :email != ''))"
                params["uid"] = uid
                params["email"] = email

            query += " ORDER BY v.data_viaggio ASC, v.ora_partenza ASC" if active_only else " ORDER BY v.data_viaggio DESC, v.ora_partenza DESC"

            rows = conn.execute(text(query), params).mappings().all()

            for r in rows:
                p_dict = dict(r)
                has_started = bool(p_dict.get("ora_partenza_effettiva"))
                has_ended = bool(p_dict.get("ora_arrivo"))
                is_in_pausa = bool(p_dict.get("in_pausa"))

                st = "confermata"
                if has_ended:
                    st = "completato"
                elif is_in_pausa:
                    st = "in pausa"
                elif has_started:
                    st = "in corso"
                elif p_dict.get("data_viaggio") == today_str:
                    st = "oggi"

                p_dict["is_in_corso"] = has_started and not has_ended
                p_dict["in_pausa"] = is_in_pausa
                p_dict["can_start"] = not has_started and not has_ended and (p_dict.get("data_viaggio") <= today_str)
                p_dict["can_complete"] = has_started and not has_ended
                p_dict["can_cancel"] = not has_started and not has_ended and (p_dict.get("data_viaggio") >= today_str)
                p_dict["stato"] = st

                prenotazioni.append(PrenotazioneResponse(**p_dict))
    except Exception as e:
        api_logger.error("[BOOKINGS ERROR] Errore recupero prenotazioni utente ID %s: %s", uid, e, exc_info=True)

    api_logger.info("[BOOKINGS] Prenotazioni caricate per utente '%s' (ID: %s, all=%s) -> %d trovate", user.get("username"), uid, all_trips, len(prenotazioni))

    return PrenotazioniListResponse(
        totale=len(prenotazioni),
        prenotazioni=prenotazioni
    )


@app.post("/api/prenotazioni", response_model=PrenotazioneActionResponse, status_code=status.HTTP_201_CREATED)
@app.post("/prenotazioni", response_model=PrenotazioneActionResponse, status_code=status.HTTP_201_CREATED)
@app.post("/api/autopark/prenota", response_model=PrenotazioneActionResponse, status_code=status.HTTP_201_CREATED)
def create_prenotazione(req: PrenotazioneCreateRequest, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    uid = user.get("user_id", 0)
    role = user.get("ruolo", "normale")
    user_roles = user.get("roles") or [role]
    current_email = (user.get("email") or "").strip().lower()

    data_viaggio = req.data_viaggio.strip()
    ora_partenza = req.ora_partenza.strip()
    ora_riconsegna = req.ora_riconsegna_prevista.strip()
    sede_partenza_id = int(req.sede_partenza_id)
    sede_arrivo_id = int(req.sede_arrivo_id) if req.sede_arrivo_id else sede_partenza_id
    automezzo_id = int(req.automezzo_id)
    destinazione = (req.destinazione or "").strip()
    note = (req.note or "").strip()
    try:
        num_passeggeri = int(req.numero_passeggeri if req.numero_passeggeri is not None else 1)
    except (ValueError, TypeError):
        num_passeggeri = 1
    if num_passeggeri < 1 or num_passeggeri > 5:
        raise HTTPException(status_code=400, detail="Il numero di passeggeri deve essere compreso tra 1 e 5.")

    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    current_hour_str = now.strftime("%H:00")

    try:
        travel_dt = datetime.strptime(f"{data_viaggio} {ora_partenza}", "%Y-%m-%d %H:%M")
        current_hour_dt = datetime.strptime(f"{today_str} {current_hour_str}", "%Y-%m-%d %H:%M")

        if data_viaggio < today_str:
            api_logger.warning("[BOOKING REJECTED] Utente '%s' (ID: %s) ha richiesto una data passata: %s", user.get("username"), uid, data_viaggio)
            raise HTTPException(status_code=400, detail="Non è possibile effettuare prenotazioni per date antecedenti ad oggi.")

        if travel_dt < current_hour_dt:
            api_logger.warning("[BOOKING REJECTED] Utente '%s' (ID: %s) ha richiesto un orario già trascorso per oggi: %s %s", user.get("username"), uid, data_viaggio, ora_partenza)
            raise HTTPException(status_code=400, detail="Per la giornata odierna è possibile prenotare solo a partire dall'ora attuale.")
    except ValueError:
        api_logger.warning("[BOOKING REJECTED] Formato data/ora non valido da utente ID %s (data: '%s', ora: '%s')", uid, data_viaggio, ora_partenza)
        raise HTTPException(status_code=400, detail="Formato data o ora non valido (atteso YYYY-MM-DD e HH:MM).")

    if ora_riconsegna <= ora_partenza:
        api_logger.warning("[BOOKING REJECTED] Ora riconsegna non valida (%s <= %s) da utente ID %s", ora_riconsegna, ora_partenza, uid)
        raise HTTPException(status_code=400, detail="L'ora di riconsegna deve essere successiva all'ora di partenza.")

    # Risoluzione email conducente (allineato a /autopark: anche utenti standard possono prenotare per colleghi dello stesso reparto)
    is_admin_or_global = any(r in ("admin", "global_fleet_manager") for r in user_roles) or role in ("admin", "global_fleet_manager")
    if req.email_conducente and req.email_conducente.strip():
        final_email = req.email_conducente.strip().lower()
    else:
        final_email = current_email

    if not final_email:
        api_logger.warning("[BOOKING REJECTED] Email conducente mancante da utente ID %s", uid)
        raise HTTPException(status_code=400, detail="Email del conducente mancante.")

    try:
        with engine.connect() as conn:
            driver = conn.execute(text("""
                SELECT user_id, reparto_id, email, nome, cognome
                FROM users
                WHERE LOWER(email) = LOWER(:email) AND attivo = 1
            """), {"email": final_email}).mappings().first()

            if not driver:
                api_logger.warning("[BOOKING REJECTED] Nessun utente attivo trovato per email conducente '%s'", final_email)
                raise HTTPException(status_code=404, detail="Nessun utente attivo trovato con l'email del conducente indicata.")

            # Controllo reparto: utenti standard e fleet_manager possono prenotare solo per colleghi dello stesso reparto
            if not is_admin_or_global and driver["user_id"] != uid:
                user_reparto_id = conn.execute(text("SELECT reparto_id FROM users WHERE user_id = :uid"), {"uid": uid}).scalar()
                if user_reparto_id is None or driver["reparto_id"] != user_reparto_id:
                    api_logger.warning("[BOOKING REJECTED] Utente ID %s ha tentato prenotazione per conducente di altro reparto (Driver Reparto: %s, User Reparto: %s)", uid, driver["reparto_id"], user_reparto_id)
                    raise HTTPException(status_code=403, detail="Puoi selezionare solo colleghi appartenenti al tuo stesso reparto.")

            # Controllo veicolo
            car = conn.execute(text("""
                SELECT stato, km_attuali, escluso_prenotazione, sede_attuale_id, sede_assegnata_id
                FROM automezzi WHERE automezzo_id = :id
            """), {"id": automezzo_id}).mappings().first()

            if not car:
                api_logger.warning("[BOOKING REJECTED] Automezzo ID %s non trovato", automezzo_id)
                raise HTTPException(status_code=404, detail="Automezzo non trovato nel sistema.")

            if car["escluso_prenotazione"] == 1:
                api_logger.warning("[BOOKING REJECTED] Automezzo ID %s escluso dalle prenotazioni", automezzo_id)
                raise HTTPException(status_code=400, detail="Il veicolo selezionato è attualmente escluso dalle prenotazioni.")

            # Verifica sede prevista per il veicolo alla data/ora richiesta
            sede_info = get_veicolo_sede_prevista(conn, automezzo_id, data_viaggio, ora_partenza)
            exp_sede_id = sede_info["sede_prevista_id"]
            exp_sede_nome = sede_info["sede_prevista_nome"]
            next_b = sede_info.get("prossima_prenotazione")
            next_sede_id = next_b.get("sede_partenza_id") if next_b else None
            next_sede_nome = next_b.get("sede_partenza_nome") if next_b else None
            car_ass_id = car["sede_assegnata_id"] or 0
            
            if exp_sede_id != 0 and exp_sede_id != sede_partenza_id and car_ass_id != sede_partenza_id:
                api_logger.warning("[BOOKING REJECTED] Automezzo ID %s non si troverà nella sede di partenza %s (Sede prevista: %s - %s)", automezzo_id, sede_partenza_id, exp_sede_id, exp_sede_nome)
                raise HTTPException(status_code=400, detail=f"Il veicolo selezionato si troverà presso '{exp_sede_nome}' e non presso la sede di partenza selezionata.")

            avviso_discrepanza_logistica = None
            if next_b and next_sede_id and sede_arrivo_id != next_sede_id:
                s_arr_row = conn.execute(text("SELECT nome FROM sedi WHERE sede_id = :sid"), {"sid": sede_arrivo_id}).mappings().first()
                s_arr_nome = s_arr_row["nome"] if s_arr_row else f"Sede ID {sede_arrivo_id}"
                if not req.conferma_impegno_trasferimento:
                    api_logger.warning("[BOOKING REJECTED] Conflitto sede successiva non approvato per automezzo ID %s (Sede successiva: %s, Riconsegna: %s)", automezzo_id, next_sede_nome, s_arr_nome)
                    raise HTTPException(
                        status_code=400,
                        detail=f"Per procedere con la prenotazione è obbligatorio approvare l'impegno a far trovare il veicolo presso la sede '{next_sede_nome}' per la prenotazione successiva."
                    )
                avviso_discrepanza_logistica = (
                    f"Impegno formalmente confermato dall'utente: l'utente si è impegnato a garantire la presenza del mezzo "
                    f"presso la sede '{next_sede_nome}' per la successiva prenotazione già programmata."
                )
                impegno_tag = f"[Impegno formale: trasferimento a '{next_sede_nome}']"
                note = f"{note}\n{impegno_tag}".strip() if note else impegno_tag

            km_iniziali = car["km_attuali"] or 0

            # Controllo overlap veicolo
            overlap = conn.execute(text("""
                SELECT viaggio_id FROM viaggi_automezzi
                WHERE automezzo_id = :automezzo_id
                  AND data_viaggio = :data_viaggio
                  AND (ora_arrivo IS NULL OR ora_arrivo = '')
                  AND ora_partenza < :ora_riconsegna
                  AND ora_riconsegna_prevista > :ora_partenza
            """), {
                "automezzo_id": automezzo_id,
                "data_viaggio": data_viaggio,
                "ora_partenza": ora_partenza,
                "ora_riconsegna": ora_riconsegna
            }).first()

            if overlap:
                api_logger.warning("[BOOKING CONFLICT] Collisione oraria per veicolo ID %s il %s (%s-%s) con viaggio esistente ID %s", automezzo_id, data_viaggio, ora_partenza, ora_riconsegna, overlap[0])
                raise HTTPException(status_code=409, detail="Il veicolo selezionato è già prenotato in questa fascia oraria.")

            # Controllo overlap guidatore
            driver_overlap = conn.execute(text("""
                SELECT viaggio_id FROM viaggi_automezzi
                WHERE user_id = :driver_id
                  AND data_viaggio = :data_viaggio
                  AND (ora_arrivo IS NULL OR ora_arrivo = '')
                  AND ora_partenza < :ora_riconsegna
                  AND ora_riconsegna_prevista > :ora_partenza
            """), {
                "driver_id": driver["user_id"],
                "data_viaggio": data_viaggio,
                "ora_partenza": ora_partenza,
                "ora_riconsegna": ora_riconsegna
            }).first()

            if driver_overlap:
                api_logger.warning("[BOOKING CONFLICT] Collisione oraria per guidatore ID %s il %s (%s-%s) con viaggio esistente ID %s", driver["user_id"], data_viaggio, ora_partenza, ora_riconsegna, driver_overlap[0])
                raise HTTPException(status_code=409, detail="Il guidatore selezionato ha già un'altra prenotazione attiva in questa fascia oraria.")

        # Inserimento transazionale
        with engine.begin() as conn:
            if not destinazione:
                s_dest = conn.execute(text("SELECT nome FROM sedi WHERE sede_id = :sid"), {"sid": sede_arrivo_id}).first()
                destinazione = s_dest.nome if s_dest and s_dest.nome else "Sede aziendale"

            prenotato_da_id = uid if driver["user_id"] != uid else None
            res = conn.execute(text("""
                INSERT INTO viaggi_automezzi (
                    automezzo_id, data_viaggio, ora_partenza, ora_riconsegna_prevista, ora_arrivo,
                    km_iniziali, km_finali, sede_partenza_id, sede_arrivo_id, destinazione, user_id, email_conducente,
                    ora_partenza_effettiva, note, prenotato_da_id, numero_passeggeri
                ) VALUES (
                    :automezzo_id, :data_viaggio, :ora_partenza, :ora_riconsegna_prevista, NULL,
                    :km_iniziali, NULL, :sede_partenza_id, :sede_arrivo_id, :destinazione, :user_id, :email_conducente,
                    NULL, :note, :prenotato_da_id, :numero_passeggeri
                )
            """), {
                "automezzo_id": automezzo_id,
                "data_viaggio": data_viaggio,
                "ora_partenza": ora_partenza,
                "ora_riconsegna_prevista": ora_riconsegna,
                "km_iniziali": km_iniziali,
                "sede_partenza_id": sede_partenza_id,
                "sede_arrivo_id": sede_arrivo_id,
                "destinazione": destinazione,
                "user_id": driver["user_id"],
                "email_conducente": driver["email"],
                "note": note,
                "prenotato_da_id": prenotato_da_id,
                "numero_passeggeri": num_passeggeri
            })
            new_id = res.lastrowid

    except HTTPException:
        raise
    except Exception as e:
        api_logger.error("[BOOKING ERROR] Errore imprevisto creazione prenotazione per utente ID %s: %s", uid, e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore interno registrazione prenotazione: {str(e)}")

    api_logger.info("[BOOKING CREATED] Prenotazione ID %s creata da '%s' (ID: %s) -> Veicolo ID %s, Conducente '%s', Data %s (%s-%s, Sede: %s)", new_id, user.get("username"), uid, automezzo_id, driver["email"], data_viaggio, ora_partenza, ora_riconsegna, sede_partenza_id)

    # Notifica ai Fleet Manager del reparto assegnato all'automezzo
    autore_display = f"{user.get('nome', '')} {user.get('cognome', '')}".strip() or user.get("username", "Utente PWA/API")
    driver_nome = f"{driver.get('nome', '')} {driver.get('cognome', '')}".strip()
    background_tasks.add_task(
        notifica_fleet_managers_prenotazione,
        azione="nuova",
        automezzo_id=automezzo_id,
        data_viaggio=data_viaggio,
        ora_partenza=ora_partenza,
        ora_riconsegna_prevista=ora_riconsegna,
        sede_partenza_id=sede_partenza_id,
        sede_arrivo_id=sede_arrivo_id,
        conducente_id=driver.get("user_id"),
        conducente_email=driver.get("email"),
        conducente_nome=driver_nome,
        note=note,
        autore_nome=autore_display,
        autore_email=current_email,
        avviso_discrepanza_logistica=avviso_discrepanza_logistica
    )

    return PrenotazioneActionResponse(
        success=True,
        message="Prenotazione veicolo confermata con successo!",
        viaggio_id=new_id
    )


@app.post("/api/prenotazioni/{viaggio_id}/parti", response_model=PrenotazioneActionResponse)
@app.post("/prenotazioni/{viaggio_id}/parti", response_model=PrenotazioneActionResponse)
@app.post("/api/autopark/parti/{viaggio_id}", response_model=PrenotazioneActionResponse)
@app.post("/autopark/parti/{viaggio_id}", response_model=PrenotazioneActionResponse)
def start_prenotazione(viaggio_id: int, user: dict = Depends(get_current_user)):
    uid = user.get("user_id", 0)
    role = user.get("ruolo", "normale")
    user_roles = user.get("roles") or [role]
    email = (user.get("email") or "").strip().lower()
    is_admin_or_mgr = any(r in ("admin", "fleet_manager", "global_fleet_manager") for r in user_roles)

    now_str = datetime.now().strftime("%H:%M")
    today_str = datetime.now().strftime("%Y-%m-%d")

    try:
        with engine.begin() as conn:
            query = "SELECT viaggio_id, user_id, email_conducente, automezzo_id, data_viaggio, ora_partenza_effettiva, ora_arrivo FROM viaggi_automezzi WHERE viaggio_id = :id"
            params = {"id": viaggio_id}
            if not is_admin_or_mgr:
                query += " AND (user_id = :uid OR (LOWER(email_conducente) = :email AND :email != ''))"
                params["uid"] = uid
                params["email"] = email

            v = conn.execute(text(query), params).mappings().first()
            if not v:
                api_logger.warning("[TRIP START REJECTED] Viaggio ID %s non trovato o utente ID %s non autorizzato", viaggio_id, uid)
                raise HTTPException(status_code=404, detail="Prenotazione non trovata o non autorizzato.")

            if v["ora_arrivo"]:
                api_logger.warning("[TRIP START REJECTED] Viaggio ID %s già completato (Utente ID: %s)", viaggio_id, uid)
                raise HTTPException(status_code=400, detail="Il viaggio è già stato completato.")

            if v["ora_partenza_effettiva"]:
                api_logger.warning("[TRIP START REJECTED] Viaggio ID %s già avviato alle %s (Utente ID: %s)", viaggio_id, v["ora_partenza_effettiva"], uid)
                raise HTTPException(status_code=400, detail="Il viaggio è già stato avviato.")

            if v["data_viaggio"] > today_str:
                api_logger.warning("[TRIP START REJECTED] Viaggio ID %s per data futura %s tentato oggi %s (Utente ID: %s)", viaggio_id, v["data_viaggio"], today_str, uid)
                raise HTTPException(status_code=400, detail=f"Il viaggio potrà essere avviato solo a partire dal giorno di prenotazione ({v['data_viaggio']}).")

            conn.execute(text("""
                UPDATE viaggi_automezzi
                SET ora_partenza_effettiva = :now
                WHERE viaggio_id = :id
            """), {"now": now_str, "id": viaggio_id})

            # Aggiorna stato automezzo a 'In Uso'
            if v["automezzo_id"]:
                conn.execute(text("""
                    UPDATE automezzi SET stato = 'In Uso' WHERE automezzo_id = :aid
                """), {"aid": v["automezzo_id"]})

    except HTTPException:
        raise
    except Exception as e:
        api_logger.error("[TRIP START ERROR] Errore imprevisto avvio viaggio ID %s per utente ID %s: %s", viaggio_id, uid, e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore interno avvio viaggio: {str(e)}")

    api_logger.info("[TRIP STARTED] Viaggio ID %s avviato da '%s' (ID: %s) alle %s (Veicolo ID: %s)", viaggio_id, user.get("username"), uid, now_str, v["automezzo_id"])

    return PrenotazioneActionResponse(
        success=True,
        message=f"Viaggio avviato con successo alle {now_str}!",
        viaggio_id=viaggio_id
    )


@app.post("/api/prenotazioni/{viaggio_id}/completa", response_model=PrenotazioneActionResponse)
@app.post("/prenotazioni/{viaggio_id}/completa", response_model=PrenotazioneActionResponse)
@app.post("/api/autopark/completa/{viaggio_id}", response_model=PrenotazioneActionResponse)
@app.post("/autopark/completa/{viaggio_id}", response_model=PrenotazioneActionResponse)
def complete_prenotazione(viaggio_id: int, req: PrenotazioneCompletaRequest, user: dict = Depends(get_current_user)):
    uid = user.get("user_id", 0)
    role = user.get("ruolo", "normale")
    user_roles = user.get("roles") or [role]
    email = (user.get("email") or "").strip().lower()
    is_admin_or_mgr = any(r in ("admin", "fleet_manager", "global_fleet_manager") for r in user_roles)

    now_str = datetime.now().strftime("%H:%M")

    try:
        with engine.begin() as conn:
            query = "SELECT viaggio_id, user_id, email_conducente, automezzo_id, km_iniziali, ora_partenza_effettiva, ora_arrivo, sede_partenza_id FROM viaggi_automezzi WHERE viaggio_id = :id"
            params = {"id": viaggio_id}
            if not is_admin_or_mgr:
                query += " AND (user_id = :uid OR (LOWER(email_conducente) = :email AND :email != ''))"
                params["uid"] = uid
                params["email"] = email

            v = conn.execute(text(query), params).mappings().first()
            if not v:
                api_logger.warning("[TRIP COMPLETE REJECTED] Viaggio ID %s non trovato o utente ID %s non autorizzato", viaggio_id, uid)
                raise HTTPException(status_code=404, detail="Prenotazione non trovata o non autorizzato.")

            if v["ora_arrivo"]:
                api_logger.warning("[TRIP COMPLETE REJECTED] Viaggio ID %s già completato (Utente ID: %s)", viaggio_id, uid)
                raise HTTPException(status_code=400, detail="Il viaggio è già stato completato.")

            if not v["ora_partenza_effettiva"]:
                api_logger.warning("[TRIP COMPLETE REJECTED] Viaggio ID %s non è ancora stato avviato (Utente ID: %s)", viaggio_id, uid)
                raise HTTPException(status_code=400, detail="Devi prima avviare il viaggio prima di poter registrare il rientro.")

            if req.km_finali < (v["km_iniziali"] or 0):
                api_logger.warning("[TRIP COMPLETE REJECTED] Km finali (%d) inferiori a km iniziali (%d) per viaggio ID %s", req.km_finali, v["km_iniziali"], viaggio_id)
                raise HTTPException(status_code=400, detail=f"I km finali ({req.km_finali}) non possono essere inferiori a quelli iniziali ({v['km_iniziali']}).")

            sede_arrivo_id = req.sede_arrivo_id or v["sede_partenza_id"]
            pos_parch_clean = req.posizione_parcheggio.strip() if req.posizione_parcheggio and req.posizione_parcheggio.strip() else None

            conn.execute(text("""
                UPDATE viaggi_automezzi
                SET ora_arrivo = :now,
                    km_finali = :km_finali,
                    sede_arrivo_id = :sede_arrivo_id,
                    posizione_parcheggio = :pos_parch,
                    in_pausa = 0
                WHERE viaggio_id = :id
            """), {
                "now": now_str,
                "km_finali": req.km_finali,
                "sede_arrivo_id": sede_arrivo_id,
                "pos_parch": pos_parch_clean,
                "id": viaggio_id
            })

            if v["automezzo_id"]:
                conn.execute(text("""
                    UPDATE automezzi
                    SET stato = 'Disponibile',
                        km_attuali = :km_finali,
                        sede_attuale_id = :sede_arrivo_id,
                        posizione_parcheggio = COALESCE(:pos_parch, posizione_parcheggio)
                    WHERE automezzo_id = :aid
                """), {
                    "km_finali": req.km_finali,
                    "sede_arrivo_id": sede_arrivo_id,
                    "pos_parch": pos_parch_clean,
                    "aid": v["automezzo_id"]
                })

    except HTTPException:
        raise
    except Exception as e:
        api_logger.error("[TRIP COMPLETE ERROR] Errore imprevisto completamento viaggio ID %s per utente ID %s: %s", viaggio_id, uid, e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore interno registrazione rientro: {str(e)}")

    api_logger.info("[TRIP COMPLETED] Viaggio ID %s concluso da '%s' (ID: %s) alle %s (Km finali: %d, Sede arrivo: %s)", viaggio_id, user.get("username"), uid, now_str, req.km_finali, sede_arrivo_id)

    return PrenotazioneActionResponse(
        success=True,
        message=f"Viaggio concluso con successo alle {now_str}! Km aggiornati a {req.km_finali}.",
        viaggio_id=viaggio_id
    )


@app.post("/api/prenotazioni/{viaggio_id}/annulla", response_model=PrenotazioneActionResponse)
@app.post("/prenotazioni/{viaggio_id}/annulla", response_model=PrenotazioneActionResponse)
@app.post("/api/autopark/elimina/{viaggio_id}", response_model=PrenotazioneActionResponse)
@app.post("/autopark/elimina/{viaggio_id}", response_model=PrenotazioneActionResponse)
@app.delete("/api/prenotazioni/{viaggio_id}", response_model=PrenotazioneActionResponse)
@app.delete("/prenotazioni/{viaggio_id}", response_model=PrenotazioneActionResponse)
def cancel_prenotazione(viaggio_id: int, background_tasks: BackgroundTasks, user: dict = Depends(get_current_user)):
    uid = user.get("user_id", 0)
    role = user.get("ruolo", "normale")
    user_roles = user.get("roles") or [role]
    email = (user.get("email") or "").strip().lower()
    reparto_id = user.get("reparto_id")
    is_global = any(r in ("admin", "global_fleet_manager") for r in user_roles) or role in ("admin", "global_fleet_manager")
    is_fleet_mgr = "fleet_manager" in user_roles or role == "fleet_manager"

    fields = "viaggio_id, user_id, email_conducente, automezzo_id, data_viaggio, ora_partenza, ora_riconsegna_prevista, sede_partenza_id, sede_arrivo_id, note, ora_partenza_effettiva, ora_arrivo"

    avviso_discrepanza_logistica = None
    try:
        with engine.begin() as conn:
            if is_global:
                v = conn.execute(text(f"""
                    SELECT {fields}
                    FROM viaggi_automezzi WHERE viaggio_id = :id
                """), {"id": viaggio_id}).mappings().first()
            elif is_fleet_mgr and reparto_id:
                v = conn.execute(text(f"""
                    SELECT v.viaggio_id, v.user_id, v.email_conducente, v.automezzo_id, v.data_viaggio,
                           v.ora_partenza, v.ora_riconsegna_prevista, v.sede_partenza_id, v.sede_arrivo_id, v.note,
                           v.ora_partenza_effettiva, v.ora_arrivo
                    FROM viaggi_automezzi v
                    JOIN users u ON v.user_id = u.user_id
                    WHERE v.viaggio_id = :id AND (u.reparto_id = :repid OR v.user_id = :uid OR LOWER(v.email_conducente) = :email)
                """), {"id": viaggio_id, "repid": reparto_id, "uid": uid, "email": email}).mappings().first()
            else:
                v = conn.execute(text(f"""
                    SELECT {fields}
                    FROM viaggi_automezzi
                    WHERE viaggio_id = :id AND (user_id = :uid OR (LOWER(email_conducente) = :email AND :email != ''))
                """), {"id": viaggio_id, "uid": uid, "email": email}).mappings().first()

            if not v:
                api_logger.warning("[BOOKING CANCEL REJECTED] Prenotazione ID %s non trovata o utente ID %s non autorizzato", viaggio_id, uid)
                raise HTTPException(status_code=404, detail="Prenotazione non trovata o non sei autorizzato ad annullarla.")

            if not is_global and not is_fleet_mgr and (v["ora_arrivo"] or v["ora_partenza_effettiva"]):
                api_logger.warning("[BOOKING CANCEL REJECTED] Viaggio ID %s già iniziato/completato, annullamento respinto per utente ID %s", viaggio_id, uid)
                raise HTTPException(status_code=400, detail="Non puoi eliminare un viaggio che è già iniziato o completato.")

            # Verifica se la prenotazione cancellata trasferiva l'auto e c'erano prenotazioni successive
            if v.get("sede_arrivo_id") and v.get("sede_partenza_id") and v["sede_arrivo_id"] != v["sede_partenza_id"]:
                subseq = conn.execute(text("""
                    SELECT v2.viaggio_id, v2.data_viaggio, v2.ora_partenza, s.nome as sede_partenza_nome
                    FROM viaggi_automezzi v2
                    LEFT JOIN sedi s ON v2.sede_partenza_id = s.sede_id
                    WHERE v2.automezzo_id = :aid
                      AND v2.viaggio_id != :vid
                      AND (v2.ora_arrivo IS NULL OR v2.ora_arrivo = '')
                      AND (v2.data_viaggio > :data_v OR (v2.data_viaggio = :data_v AND v2.ora_partenza >= :ora_r))
                    ORDER BY v2.data_viaggio ASC, v2.ora_partenza ASC
                    LIMIT 1
                """), {
                    "aid": v["automezzo_id"],
                    "vid": viaggio_id,
                    "data_v": v["data_viaggio"],
                    "ora_r": v.get("ora_riconsegna_prevista") or v.get("ora_partenza") or "00:00"
                }).mappings().first()
                if subseq:
                    s_arr_nome = conn.execute(text("SELECT nome FROM sedi WHERE sede_id = :sid"), {"sid": v["sede_arrivo_id"]}).scalar() or f"Sede ID {v['sede_arrivo_id']}"
                    avviso_discrepanza_logistica = (
                        f"Attenzione: la prenotazione annullata prevedeva il trasferimento del veicolo presso '{s_arr_nome}'. "
                        f"Tuttavia esiste una successiva prenotazione per lo stesso veicolo in data {subseq['data_viaggio']} alle {subseq['ora_partenza']} "
                        f"a partire dalla sede '{subseq['sede_partenza_nome']}'."
                    )

            conn.execute(text("DELETE FROM viaggi_automezzi WHERE viaggio_id = :id"), {"id": viaggio_id})

    except HTTPException:
        raise
    except Exception as e:
        api_logger.error("[BOOKING CANCEL ERROR] Errore imprevisto annullamento prenotazione ID %s per utente ID %s: %s", viaggio_id, uid, e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore interno annullamento prenotazione: {str(e)}")

    api_logger.info("[BOOKING CANCELLED] Prenotazione ID %s annullata da '%s' (ID: %s) - Veicolo ID %s liberato", viaggio_id, user.get("username"), uid, v["automezzo_id"])

    # Se era una prenotazione (non ancora avviata e non completata), invia notifica ai Fleet Manager del reparto
    if not v.get("ora_partenza_effettiva") and not v.get("ora_arrivo"):
        autore_display = f"{user.get('nome', '')} {user.get('cognome', '')}".strip() or user.get("username", "Utente PWA/API")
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
            autore_email=email,
            avviso_discrepanza_logistica=avviso_discrepanza_logistica
        )

    return PrenotazioneActionResponse(
        success=True,
        message="Prenotazione annullata con successo.",
        viaggio_id=viaggio_id
    )


@app.post("/api/prenotazioni/{viaggio_id}/modifica", response_model=PrenotazioneActionResponse)
@app.put("/api/prenotazioni/{viaggio_id}", response_model=PrenotazioneActionResponse)
@app.post("/api/autopark/modifica/{viaggio_id}", response_model=PrenotazioneActionResponse)
@app.post("/autopark/modifica/{viaggio_id}", response_model=PrenotazioneActionResponse)
def edit_prenotazione_api(viaggio_id: int, req: PrenotazioneModificaRequest, user: dict = Depends(get_current_user)):
    uid = user.get("user_id", 0)
    role = user.get("ruolo", "normale")
    user_roles = user.get("roles") or [role]
    email = (user.get("email") or "").strip().lower()
    reparto_id = user.get("reparto_id")
    is_global = any(r in ("admin", "global_fleet_manager") for r in user_roles) or role in ("admin", "global_fleet_manager")
    is_fleet_mgr = "fleet_manager" in user_roles or role == "fleet_manager"

    try:
        with engine.begin() as conn:
            if is_global:
                v = conn.execute(text("SELECT automezzo_id, user_id, email_conducente, data_viaggio, km_iniziali, ora_partenza, ora_arrivo, km_finali, note FROM viaggi_automezzi WHERE viaggio_id = :id"), {"id": viaggio_id}).mappings().first()
            elif is_fleet_mgr and reparto_id:
                v = conn.execute(text("""
                    SELECT v.automezzo_id, v.user_id, v.email_conducente, v.data_viaggio, v.km_iniziali, v.ora_partenza, v.ora_arrivo, v.km_finali, v.note
                    FROM viaggi_automezzi v
                    JOIN automezzi a ON v.automezzo_id = a.automezzo_id
                    WHERE v.viaggio_id = :id AND (a.reparto_assegnato_id = :rep OR v.user_id = :uid)
                """), {"id": viaggio_id, "rep": reparto_id, "uid": uid}).mappings().first()
            else:
                v = conn.execute(text("""
                    SELECT automezzo_id, user_id, email_conducente, data_viaggio, km_iniziali, ora_partenza, ora_arrivo, km_finali, note
                    FROM viaggi_automezzi
                    WHERE viaggio_id = :id AND (user_id = :uid OR (email_conducente IS NOT NULL AND LOWER(email_conducente) = :email AND :email != ''))
                """), {"id": viaggio_id, "uid": uid, "email": email}).mappings().first()

            if not v:
                raise HTTPException(status_code=404, detail="Viaggio non trovato o non sei autorizzato a modificarlo.")

            aid = v["automezzo_id"]
            km_iniziali_orig = v["km_iniziali"] or 0

            new_ora_partenza = req.ora_partenza.strip() if req.ora_partenza is not None and req.ora_partenza.strip() else v["ora_partenza"]
            new_ora_arrivo = req.ora_arrivo.strip() if req.ora_arrivo is not None and req.ora_arrivo.strip() else v["ora_arrivo"]
            new_km_finali = req.km_finali if req.km_finali is not None else v["km_finali"]
            new_note = req.note if req.note is not None else v["note"]
            pos_parch_clean = req.posizione_parcheggio.strip() if req.posizione_parcheggio and req.posizione_parcheggio.strip() else None

            if new_km_finali is not None and new_km_finali < km_iniziali_orig:
                raise HTTPException(status_code=400, detail=f"I km di arrivo ({new_km_finali}) non possono essere inferiori ai km di partenza ({km_iniziali_orig}).")

            if new_ora_arrivo and new_ora_partenza and new_ora_arrivo <= new_ora_partenza:
                raise HTTPException(status_code=400, detail="L'orario di arrivo deve essere successivo all'orario di partenza.")

            conn.execute(text("""
                UPDATE viaggi_automezzi
                SET ora_partenza = :ora_p,
                    ora_partenza_effettiva = COALESCE(ora_partenza_effettiva, :ora_p),
                    ora_arrivo = :ora_a,
                    ora_riconsegna_prevista = COALESCE(:ora_a, ora_riconsegna_prevista),
                    km_finali = :km_f,
                    note = :note,
                    posizione_parcheggio = COALESCE(:pos_parch, posizione_parcheggio)
                WHERE viaggio_id = :id
            """), {
                "id": viaggio_id,
                "ora_p": new_ora_partenza,
                "ora_a": new_ora_arrivo,
                "km_f": new_km_finali,
                "note": new_note,
                "pos_parch": pos_parch_clean
            })

            if pos_parch_clean:
                conn.execute(text("UPDATE automezzi SET posizione_parcheggio = :pos_parch WHERE automezzo_id = :aid"), {"pos_parch": pos_parch_clean, "aid": aid})

            if new_km_finali is not None:
                max_km = conn.execute(text("SELECT MAX(COALESCE(km_finali, km_iniziali)) FROM viaggi_automezzi WHERE automezzo_id = :aid"), {"aid": aid}).scalar()
                if max_km is not None:
                    conn.execute(text("UPDATE automezzi SET km_attuali = :km WHERE automezzo_id = :aid"), {"km": max_km, "aid": aid})

    except HTTPException:
        raise
    except Exception as e:
        api_logger.error("[TRIP EDIT ERROR] Errore modifica viaggio ID %s: %s", viaggio_id, e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Errore interno modifica viaggio: {str(e)}")

    api_logger.info("[TRIP EDITED] Viaggio ID %s modificato con successo da '%s' (ID: %s)", viaggio_id, user.get("username"), uid)
    return PrenotazioneActionResponse(
        success=True,
        message="Viaggio modificato con successo!",
        viaggio_id=viaggio_id
    )


@app.post("/api/logout")
@app.post("/logout")
def logout(authorization: Optional[str] = Header(None)):
    token = None
    if authorization and authorization.startswith("Bearer "):
        parts = authorization.split(" ", 1)
        token = parts[1].strip() if len(parts) == 2 else None
        if token:
            _revoke_persistent_session(token)
    api_logger.info("[LOGOUT] Sessione revocata per token %s...", token[:8] if token else "anonimo")
    return {"message": "Logout completato con successo."}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=True)
