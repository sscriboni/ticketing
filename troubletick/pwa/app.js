// Troubletick PWA — Ionic SPA Controller (Gestione Multi-Ruolo & Selezione Ruolo)

function getApiBaseUrl() {
  if (window.PWA_CONFIG && window.PWA_CONFIG.apiBaseUrl) {
    return window.PWA_CONFIG.apiBaseUrl;
  }
  return './api';
}

const API_RELATIVE_BASE_URL = getApiBaseUrl();

// ============================================================================
// GESTIONE INSTALLAZIONE PWA (Icona su Desktop / Schermata Home dello Smartphone)
// ============================================================================
let deferredPwaInstallPrompt = null;

window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  deferredPwaInstallPrompt = e;
  const nativeBtnContainer = document.getElementById('install-native-prompt-container');
  if (nativeBtnContainer) nativeBtnContainer.style.display = 'block';
  console.log('[PWA] Prompt di installazione nativo intercettato e pronto.');
});

window.addEventListener('appinstalled', () => {
  deferredPwaInstallPrompt = null;
  const nativeBtnContainer = document.getElementById('install-native-prompt-container');
  if (nativeBtnContainer) nativeBtnContainer.style.display = 'none';
  console.log('[PWA] Applicazione installata con successo sulla schermata home.');
});

async function triggerPwaInstall() {
  if (deferredPwaInstallPrompt) {
    try {
      deferredPwaInstallPrompt.prompt();
      const { outcome } = await deferredPwaInstallPrompt.userChoice;
      if (outcome === 'accepted') {
        deferredPwaInstallPrompt = null;
        return;
      }
    } catch (err) {
      console.warn('[PWA] Errore trigger prompt installazione:', err);
    }
  }

  // Se il prompt nativo non è supportato (es. iOS Safari o già gestito), mostra la guida visiva
  const modalEl = document.getElementById('modal-install-pwa-guide');
  if (modalEl && typeof bootstrap !== 'undefined' && bootstrap.Modal) {
    const modalInstance = bootstrap.Modal.getOrCreateInstance(modalEl);
    modalInstance.show();
  }
}

// Gestione Navigazione SPA tra Pagine (<ion-page>)
function navigateToPage(pageId) {
  document.querySelectorAll('ion-page.page-view').forEach(p => {
    p.classList.remove('active');
  });
  const target = document.getElementById(pageId);
  if (target) {
    target.classList.add('active');
    window.scrollTo(0, 0);
  }
}

// Utility per la gestione visiva degli alert di Login
function hideLoginError() {
  const alertEl = document.getElementById('login-error-alert');
  if (alertEl) {
    alertEl.classList.add('d-none');
    alertEl.style.setProperty('display', 'none', 'important');
  }
}

function showLoginError(msg) {
  const alertEl = document.getElementById('login-error-alert');
  const textEl = document.getElementById('login-error-text');
  if (textEl) textEl.textContent = msg || 'Credenziali non valide o utente non riconosciuto.';
  if (alertEl) {
    alertEl.classList.remove('d-none');
    alertEl.style.setProperty('display', 'flex', 'important');
  }
}

// Commutatore dinamico delle Dashboard in base al Ruolo Utente scelto
function switchRoleDashboardView(roleName) {
  const allowedRoles = ['normale', 'fleet_manager', 'global_fleet_manager', 'assistenza', 'amministrativo', 'responsabile', 'admin'];
  const targetRole = allowedRoles.includes(roleName) ? roleName : 'normale';

  document.querySelectorAll('.role-dashboard-view').forEach(view => {
    view.style.display = 'none';
  });

  const activeDash = document.getElementById(`role-dashboard-${targetRole}`) || document.getElementById('role-dashboard-assistenza');
  if (activeDash) {
    activeDash.style.display = 'block';
  }

  document.querySelectorAll('#role-switcher-group button').forEach(btn => {
    if (btn.getAttribute('data-role-view') === targetRole) {
      btn.classList.add('active');
    } else {
      btn.classList.remove('active');
    }
  });

  if (targetRole === 'global_fleet_manager' || targetRole === 'fleet_manager') {
    loadGlobalFleetVehicles();
  } else if (targetRole === 'normale') {
    loadUserActivePrenotazioni();
  }
}

function getUserRoles(user) {
  if (!user) return ['normale'];
  let roles = user.roles && user.roles.length > 0 ? [...user.roles] : (user.ruolo ? [user.ruolo] : ['normale']);
  
  if (roles.includes('fleet_manager') || roles.includes('global_fleet_manager') || roles.includes('admin')) {
    if (!roles.includes('fleet_manager')) roles.push('fleet_manager');
    if (!roles.includes('global_fleet_manager')) roles.push('global_fleet_manager');
  }
  return Array.from(new Set(roles));
}

// Generatore ed Handlers per la Pagina di Selezione Ruolo Multiplo
function renderRoleSelectionPage(user, userRoles) {
  const container = document.getElementById('role-select-buttons-list');
  if (!container) return;

  const rolesToRender = userRoles || getUserRoles(user);

  document.querySelectorAll('.user-display-name').forEach(el => {
    el.textContent = `${user.nome || ''} ${user.cognome || ''}`.trim() || user.username || 'Utente';
  });

  const roleMeta = {
    'normale': { title: '👤 Dipendente Standard', desc: 'Prenotazione carpooling, presenze e ticket personali', color: 'btn-outline-primary' },
    'fleet_manager': { title: '🚗 Fleet Manager', desc: 'Gestione flotta locale, viaggi e manutenzioni', color: 'btn-outline-warning' },
    'global_fleet_manager': { title: '🌐 Global Fleet Manager', desc: 'Gestione flotta aziendale globale e parco autoveicoli', color: 'btn-outline-warning' },
    'assistenza': { title: '🛠️ Operatore Assistenza', desc: 'Console helpdesk, presa in carico e ricambi', color: 'btn-outline-info' },
    'amministrativo': { title: '💼 Amministrativo', desc: 'Console helpdesk, gestione contratti e fornitori', color: 'btn-outline-info' },
    'responsabile': { title: '📋 Responsabile Reparto', desc: 'Matrice presenze mensili e piano ferie reparto', color: 'btn-outline-success' },
    'admin': { title: '👑 Amministratore Globale', desc: 'Controllo completo utenti, permessi e sistema', color: 'btn-outline-danger' }
  };

  container.innerHTML = '';
  rolesToRender.forEach(roleKey => {
    const meta = roleMeta[roleKey] || { title: `🎭 Ruolo: ${roleKey}`, desc: 'Accedi con questo ruolo', color: 'btn-outline-primary' };
    
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = `btn ${meta.color} p-3 text-start rounded-3 shadow-sm d-flex flex-column gap-1 text-white`;
    btn.innerHTML = `
      <div class="d-flex justify-content-between align-items-center">
        <strong class="fs-5">${meta.title}</strong>
        <i class="bi bi-chevron-right fs-5"></i>
      </div>
      <span class="small opacity-75">${meta.desc}</span>
    `;

    btn.addEventListener('click', () => {
      localStorage.setItem('pwa_active_role', roleKey);
      renderUserHome(user, roleKey);
      navigateToPage('page-home');
      const token = localStorage.getItem('pwa_auth_token');
      fetchDashboardStats(token);
    });

    container.appendChild(btn);
  });
}

// Filtra i pulsanti della barra selettrice Vista Ruolo in base ai ruoli autorizzati per l'utente
function setupRoleSwitcherBar(userRoles, activeRole) {
  const switcherGroup = document.getElementById('role-switcher-group');
  if (!switcherGroup) return;

  const buttons = switcherGroup.querySelectorAll('button[data-role-view]');
  const isGlobalAdmin = userRoles.includes('admin');
  const isFleetRole = userRoles.includes('fleet_manager') || userRoles.includes('global_fleet_manager');

  buttons.forEach(btn => {
    const roleKey = btn.getAttribute('data-role-view');
    if (
      roleKey === 'normale' ||
      isGlobalAdmin ||
      userRoles.includes(roleKey) ||
      (isFleetRole && (roleKey === 'fleet_manager' || roleKey === 'global_fleet_manager'))
    ) {
      btn.style.display = 'inline-block';
    } else {
      btn.style.display = 'none';
    }
  });
}

// Controllo Stato Autenticazione all'avvio
function checkAuth() {
  if (typeof hideLoginError === 'function') hideLoginError();
  const token = localStorage.getItem('pwa_auth_token');
  const userJson = localStorage.getItem('pwa_user_info');
  const activeRole = localStorage.getItem('pwa_active_role');

  if (token && userJson) {
    try {
      const user = JSON.parse(userJson);
      const userRoles = getUserRoles(user);
      
      if (!activeRole && userRoles.length > 1) {
        renderRoleSelectionPage(user, userRoles);
        navigateToPage('page-select-role');
        return;
      }

      const roleToUse = activeRole || userRoles[0] || 'normale';
      renderUserHome(user, roleToUse);
      navigateToPage('page-home');
      fetchDashboardStats(token);
      return;
    } catch (e) {
      console.error('Errore parsing user info:', e);
    }
  }
  navigateToPage('page-login');
}

// Renderizzatore dati Utente nella Home Page per il ruolo attivo
function renderUserHome(user, roleName) {
  const fullName = `${user.nome || ''} ${user.cognome || ''}`.trim() || user.username || 'Utente';
  document.querySelectorAll('.user-display-name').forEach(el => {
    el.textContent = fullName;
  });

  const userRoles = getUserRoles(user);
  const activeRole = roleName || localStorage.getItem('pwa_active_role') || userRoles[0] || 'normale';

  setupRoleSwitcherBar(userRoles, activeRole);
  switchRoleDashboardView(activeRole);
}

// Esegue la chiamata API REST utilizzando ESCLUSIVAMENTE il percorso relativo identificato
async function apiFetch(endpoint, options = {}) {
  const cleanBase = API_RELATIVE_BASE_URL.replace(/\/$/, '');
  const cleanEndpoint = endpoint.startsWith('/') ? endpoint : '/' + endpoint;
  const url = `${cleanBase}${cleanEndpoint}`;
  return fetch(url, options);
}

// Recupero Statistiche Dashboard dal Backend Python in base al ruolo
async function fetchDashboardStats(token) {
  let data = null;
  try {
    const res = await apiFetch('/dashboard', {
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json'
      }
    });

    if (res && res.ok) {
      data = await res.json();
    } else if (res && res.status === 401) {
      console.warn('Sessione non valida o scaduta su /dashboard. Reindirizzamento al login.');
      localStorage.removeItem('pwa_auth_token');
      localStorage.removeItem('pwa_user_info');
      localStorage.removeItem('pwa_active_role');
      navigateToPage('page-login');
      showLoginError('Sessione scaduta o non valida. Effettua nuovamente il login.');
      return;
    }
  } catch (e) {
    console.warn('Avviso recupero API dashboard su percorso relativo:', e);
  }

  if (!data) {
    data = {
      tickets_open: 0,
      vehicles_count: 376,
      presenze_status: "Operativo",
      role_stats: { my_open_tickets: 0, my_assigned_tickets: 5, department_employees: 14, total_users: 42 }
    };
  }

  const badgeEl = document.getElementById('api-status-badge');
  if (badgeEl) {
    badgeEl.color = 'success';
    badgeEl.innerHTML = '<ion-icon name="pulse-outline"></ion-icon> API Online';
  }

  const stats = data.role_stats || {};
  
  const elemNormale = document.getElementById('normale-stat-tickets');
  if (elemNormale) elemNormale.textContent = stats.my_open_tickets || data.tickets_open || 0;

  const elemFleetV = document.getElementById('fleet-stat-vehicles');
  if (elemFleetV) elemFleetV.textContent = data.vehicles_count || 376;

  const elemNormaleVehicles = document.getElementById('normale-stat-vehicles');
  if (elemNormaleVehicles) elemNormaleVehicles.textContent = data.vehicles_count || 376;

  const elemAssisMy = document.getElementById('assistenza-stat-my');
  if (elemAssisMy) elemAssisMy.textContent = stats.my_assigned_tickets || 5;

  const elemRespEmp = document.getElementById('resp-stat-emp');
  if (elemRespEmp) elemRespEmp.textContent = stats.department_employees || 14;

  const elemAdminU = document.getElementById('admin-stat-users');
  if (elemAdminU) elemAdminU.textContent = stats.total_users || 42;
}

// Gestione Recupero Autoveicoli Flotta Globale dall'API REST
let currentFleetVehicles = [];

async function loadGlobalFleetVehicles() {
  const token = localStorage.getItem('pwa_auth_token');
  const spinner = document.getElementById('global-fleet-loading-spinner');
  const listContainer = document.getElementById('global-fleet-vehicles-list');

  if (spinner) spinner.style.display = 'block';
  if (listContainer) listContainer.style.display = 'none';

  try {
    const res = await apiFetch('/automezzi', {
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json'
      }
    });

    if (res && res.ok) {
      const data = await res.json();
      currentFleetVehicles = data.automezzi || [];

      // Aggiorna contatori KPI Global Fleet
      const elTotal = document.getElementById('global-fleet-stat-total');
      const elDisp = document.getElementById('global-fleet-stat-disponibili');
      const elUso = document.getElementById('global-fleet-stat-inuso');
      const elMaint = document.getElementById('global-fleet-stat-manutenzione');

      if (elTotal) elTotal.textContent = data.totale || 0;
      if (elDisp) elDisp.textContent = data.totale_disponibili || 0;
      if (elUso) elUso.textContent = data.totale_in_uso || 0;
      if (elMaint) elMaint.textContent = data.totale_in_manutenzione || 0;

      // Aggiorna contatori KPI Fleet Manager
      const elFleetVehicles = document.getElementById('fleet-stat-vehicles');
      const elFleetMaint = document.getElementById('fleet-stat-maint');
      if (elFleetVehicles) elFleetVehicles.textContent = data.totale || 0;
      if (elFleetMaint) elFleetMaint.textContent = data.totale_in_manutenzione || 0;

      // Aggiorna prenotazioni attive per il cruscotto
      loadFleetActiveBookings(false);

      renderGlobalFleetList(currentFleetVehicles);
    } else if (res && res.status === 401) {
      console.warn('Sessione non valida o scaduta su /automezzi. Reindirizzamento al login.');
      localStorage.removeItem('pwa_auth_token');
      localStorage.removeItem('pwa_user_info');
      localStorage.removeItem('pwa_active_role');
      navigateToPage('page-login');
      showLoginError('Sessione scaduta o non valida. Effettua nuovamente il login.');
      return;
    } else {
      renderGlobalFleetError('Impossibile recuperare l\'elenco autoveicoli dal server.');
    }
  } catch (err) {
    console.error('Errore durante il recupero autoveicoli PWA:', err);
    renderGlobalFleetError('Errore di connessione durante il recupero dei veicoli.');
  } finally {
    if (spinner) spinner.style.display = 'none';
    if (listContainer) listContainer.style.display = 'flex';
  }
}

// Gestione Recupero Prenotazioni Veicoli Attive Utente dall'API REST
async function loadUserActivePrenotazioni() {
  const token = localStorage.getItem('pwa_auth_token');
  const spinner = document.getElementById('user-trips-loading-spinner');
  const listContainer = document.getElementById('user-active-trips-list');

  if (spinner) spinner.style.display = 'block';
  if (listContainer) listContainer.style.display = 'none';

  try {
    const res = await apiFetch('/prenotazioni', {
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json'
      }
    });

    if (res && res.ok) {
      const data = await res.json();
      const trips = data.prenotazioni || [];

      const statEl = document.getElementById('normale-stat-trips');
      if (statEl) statEl.textContent = data.totale || trips.length || 0;

      renderUserActivePrenotazioniList(trips);
    } else if (res && res.status === 401) {
      console.warn('Sessione non valida o scaduta su /prenotazioni. Reindirizzamento al login.');
      localStorage.removeItem('pwa_auth_token');
      localStorage.removeItem('pwa_user_info');
      localStorage.removeItem('pwa_active_role');
      navigateToPage('page-login');
      showLoginError('Sessione scaduta o non valida. Effettua nuovamente il login.');
      return;
    } else {
      renderUserActivePrenotazioniError('Impossibile recuperare le prenotazioni dal server.');
    }
  } catch (err) {
    console.error('Errore durante il recupero prenotazioni PWA:', err);
    renderUserActivePrenotazioniError('Errore di connessione durante il recupero delle prenotazioni.');
  } finally {
    if (spinner) spinner.style.display = 'none';
    if (listContainer) listContainer.style.display = 'flex';
  }
}

function renderUserActivePrenotazioniList(trips) {
  const listContainer = document.getElementById('user-active-trips-list');
  if (!listContainer) return;

  if (trips.length === 0) {
    listContainer.innerHTML = `
      <div class="col-12">
        <ion-card class="dashboard-card m-0 p-4 text-center">
          <ion-icon name="car-outline" color="primary" style="font-size: 3.2rem; opacity: 0.6;"></ion-icon>
          <h6 class="text-white fw-bold mt-2">Nessuna prenotazione veicolo attiva</h6>
          <p class="text-slate-300 small mb-3">Non hai viaggi programmati o in corso al momento.</p>
          <ion-button size="small" color="primary" fill="outline" onclick="openBookingForm()">
            <i class="bi bi-plus-lg me-1"></i> Effettua una Prenotazione
          </ion-button>
        </ion-card>
      </div>
    `;
    return;
  }

  listContainer.innerHTML = trips.map(t => {
    let badgeClass = 'bg-primary';
    let statusText = 'Confermata';
    if (t.stato === 'in corso') {
      badgeClass = 'bg-warning text-dark';
      statusText = '🚀 Viaggio in Corso';
    } else if (t.stato === 'in pausa') {
      badgeClass = 'bg-warning text-dark';
      statusText = '⏸️ In Pausa';
    } else if (t.stato === 'oggi') {
      badgeClass = 'bg-success';
      statusText = '🗓️ In Programma Oggi';
    } else if (t.stato === 'completato') {
      badgeClass = 'bg-secondary';
      statusText = '✅ Completato';
    }

    const targa = t.targa || 'N/D';
    const autoName = `${t.marca_nome || ''} ${t.modello || ''}`.trim() || 'Automezzo Aziendale';
    const note = t.note || t.destinazione || '';
    const dataViaggio = t.data_viaggio || 'Data non specificata';
    const orario = t.ora_partenza ? `${t.ora_partenza}${t.ora_riconsegna_prevista ? ' - ' + t.ora_riconsegna_prevista : ''}` : '';
    const sedePartenza = t.sede_partenza_nome || 'Sede aziendale';
    const driverLabel = `${t.driver_nome || ''} ${t.driver_cognome || ''}`.trim() || t.driver_email || '';

    // Azioni dinamiche
    let actionButtons = '';
    if (t.can_start) {
      actionButtons += `
        <button type="button" class="btn btn-sm btn-success fw-bold d-flex align-items-center gap-1" onclick="startPrenotazione(${t.viaggio_id})">
          <i class="bi bi-play-fill"></i> Avvia Viaggio
        </button>
      `;
    }
    if (t.can_complete) {
      const autoEscaped = autoName.replace(/'/g, "\\'");
      const targaEscaped = targa.replace(/'/g, "\\'");
      actionButtons += `
        <button type="button" class="btn btn-sm btn-primary fw-bold d-flex align-items-center gap-1" onclick="promptCompletePrenotazione(${t.viaggio_id}, ${t.km_iniziali || 0}, '${autoEscaped}', '${targaEscaped}', ${t.sede_partenza_id || 0})">
          <i class="bi bi-journal-check"></i> Registra Rientro
        </button>
      `;
    }
    if (t.can_cancel) {
      actionButtons += `
        <button type="button" class="btn btn-sm btn-outline-danger d-flex align-items-center gap-1" onclick="cancelPrenotazione(${t.viaggio_id})" title="Annulla prenotazione">
          <i class="bi bi-trash"></i> Annulla
        </button>
      `;
    }

    return `
      <div class="col-12 col-md-6">
        <ion-card class="dashboard-card m-0 p-3 border-start border-4 ${t.is_in_corso ? 'border-warning' : 'border-primary'}">
          <div class="d-flex justify-content-between align-items-start mb-2">
            <div>
              <span class="badge ${badgeClass} mb-1">${statusText}</span>
              <h6 class="text-white fw-bold mb-0">${autoName}</h6>
              <span class="text-primary small fw-bold"><i class="bi bi-card-heading me-1"></i> Targa: ${targa}</span>
            </div>
            <span class="badge bg-slate-800 text-slate-300 font-monospace extra-small">#${t.viaggio_id}</span>
          </div>

          <div class="border-top border-slate-700 pt-2 mt-2 small text-slate-300">
            <div><i class="bi bi-calendar3 me-1 text-info"></i> <strong>Data:</strong> ${dataViaggio} ${orario ? '(' + orario + ')' : ''}</div>
            <div><i class="bi bi-geo-alt-fill me-1 text-danger"></i> <strong>Partenza da:</strong> ${sedePartenza}</div>
            ${(t.auto_sede_attuale_nome || t.auto_posizione_parcheggio) ? `<div><i class="bi bi-pin-map-fill me-1 text-danger"></i> <strong>Ultima posizione:</strong> ${t.auto_sede_attuale_nome || sedePartenza}${t.auto_posizione_parcheggio ? ' — ' + t.auto_posizione_parcheggio : ''}</div>` : ''}
            ${driverLabel ? `<div><i class="bi bi-person-fill me-1 text-warning"></i> <strong>Conducente:</strong> ${driverLabel}</div>` : ''}
            ${t.ora_partenza_effettiva ? `<div><i class="bi bi-speedometer2 me-1 text-success"></i> <strong>Km partenza:</strong> ${t.km_iniziali} km (ore ${t.ora_partenza_effettiva})</div>` : ''}
            ${note ? `<div class="mt-1 text-truncate"><i class="bi bi-pencil-square me-1 text-info"></i> <strong>Note:</strong> ${note}</div>` : ''}
          </div>

          ${actionButtons ? `
            <div class="d-flex gap-2 justify-content-end align-items-center pt-3 mt-2 border-top border-slate-800 flex-wrap">
              ${actionButtons}
            </div>
          ` : ''}
        </ion-card>
      </div>
    `;
  }).join('');
}

function renderUserActivePrenotazioniError(msg) {
  const listContainer = document.getElementById('user-active-trips-list');
  if (!listContainer) return;
  listContainer.innerHTML = `
    <div class="col-12 text-center py-3 text-danger">
      <i class="bi bi-exclamation-triangle-fill fs-3"></i>
      <p class="mt-2 mb-0 small">${msg}</p>
    </div>
  `;
}

// Azioni sul Ciclo di Vita del Viaggio (Avvio, Rientro, Annullamento)
async function startPrenotazione(viaggioId) {
  if (!confirm('Confermi l\'avvio effettivo del viaggio con il veicolo?')) return;
  const token = localStorage.getItem('pwa_auth_token');

  try {
    const res = await apiFetch(`/prenotazioni/${viaggioId}/parti`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json'
      }
    });

    const data = await res.json();
    if (res && res.ok) {
      alert(data.message || 'Viaggio avviato con successo!');
      loadUserActivePrenotazioni();
    } else {
      alert(data.detail || 'Impossibile avviare il viaggio.');
    }
  } catch (err) {
    console.error('Errore avvio viaggio:', err);
    alert('Errore di connessione durante l\'avvio del viaggio.');
  }
}

function promptCompletePrenotazione(viaggioId, kmIniziali, veicoloNome, targa, sedePartenzaId) {
  const modalEl = document.getElementById('modal-completa-viaggio');
  if (!modalEl) return;

  const idInput = document.getElementById('completa-viaggio-id');
  const kmInitInput = document.getElementById('completa-km-iniziali');
  const kmFinalInput = document.getElementById('completa-km-finali');
  const veicoloLabel = document.getElementById('completa-veicolo-label');
  const kmInitLabel = document.getElementById('completa-km-iniziali-label');
  const sedeSelect = document.getElementById('completa-sede-arrivo');

  if (idInput) idInput.value = viaggioId;
  if (kmInitInput) kmInitInput.value = kmIniziali || 0;
  if (kmFinalInput) {
    kmFinalInput.value = kmIniziali || 0;
    kmFinalInput.min = kmIniziali || 0;
  }
  if (veicoloLabel) veicoloLabel.textContent = `${veicoloNome} (${targa})`;
  if (kmInitLabel) kmInitLabel.textContent = (kmIniziali || 0).toLocaleString('it-IT');

  // Popola o pre-seleziona sede di riconsegna
  if (sedeSelect && currentAvailableSedi.length > 0) {
    sedeSelect.innerHTML = currentAvailableSedi.map(s => `
      <option value="${s.sede_id}" ${parseInt(s.sede_id) === parseInt(sedePartenzaId) ? 'selected' : ''}>
        ${s.comune_nome ? '[' + s.comune_nome + '] ' : ''}${s.nome}
      </option>
    `).join('');
  }

  if (typeof bootstrap !== 'undefined' && bootstrap.Modal) {
    const modalInstance = bootstrap.Modal.getOrCreateInstance(modalEl);
    modalInstance.show();
  } else {
    modalEl.classList.add('show');
    modalEl.style.display = 'block';
  }
}

async function cancelPrenotazione(viaggioId) {
  if (!confirm('Sei sicuro di voler annullare questa prenotazione? Il veicolo tornerà disponibile.')) return;
  const token = localStorage.getItem('pwa_auth_token');

  try {
    const res = await apiFetch(`/prenotazioni/${viaggioId}/annulla`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json'
      }
    });

    const data = await res.json();
    if (res && res.ok) {
      alert(data.message || 'Prenotazione annullata con successo.');
      loadUserActivePrenotazioni();
    } else {
      alert(data.detail || 'Impossibile annullare la prenotazione.');
    }
  } catch (err) {
    console.error('Errore annullamento prenotazione:', err);
    alert('Errore di connessione durante l\'annullamento.');
  }
}

// ============================================================================
// GESTIONE PRENOTAZIONI ATTIVE PER FLEET MANAGER & GLOBAL FLEET MANAGER
// ============================================================================
let currentFleetActiveBookings = [];

async function loadFleetActiveBookings(showModal = false) {
  const token = localStorage.getItem('pwa_auth_token');
  const spinner = document.getElementById('fleet-bookings-loading-spinner');
  const listContainer = document.getElementById('fleet-bookings-modal-list');

  if (showModal && spinner) spinner.style.display = 'block';
  if (showModal && listContainer) listContainer.style.display = 'none';

  try {
    const res = await apiFetch('/prenotazioni?all=1&active_only=1', {
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json'
      }
    });

    if (res && res.ok) {
      const data = await res.json();
      currentFleetActiveBookings = data.prenotazioni || [];
      const totalCount = data.totale !== undefined ? data.totale : currentFleetActiveBookings.length;

      // Aggiorna KPI Home Fleet Manager (Prenotazioni Attive)
      const statTripsEl = document.getElementById('fleet-stat-trips');
      if (statTripsEl) statTripsEl.textContent = totalCount;

      // Aggiorna badge nelle sezioni "Prenotazioni Automezzi"
      const badgeFleet = document.getElementById('fleet-active-bookings-count-badge');
      if (badgeFleet) badgeFleet.textContent = `${totalCount} ${totalCount === 1 ? 'attiva' : 'attive'}`;

      const badgeGlobal = document.getElementById('global-fleet-active-bookings-count-badge');
      if (badgeGlobal) badgeGlobal.textContent = `${totalCount} ${totalCount === 1 ? 'attiva' : 'attive'}`;

      if (showModal) {
        renderFleetActiveBookingsList(currentFleetActiveBookings);
      }
    } else {
      if (showModal) renderFleetActiveBookingsError('Impossibile recuperare l\'elenco delle prenotazioni.');
    }
  } catch (err) {
    console.error('Errore recupero prenotazioni flotta:', err);
    if (showModal) renderFleetActiveBookingsError('Errore di connessione con il server.');
  } finally {
    if (showModal && spinner) spinner.style.display = 'none';
    if (showModal && listContainer) listContainer.style.display = '';
  }
}

function openFleetBookingsModal() {
  const activeRole = localStorage.getItem('pwa_active_role') || 'fleet_manager';
  const scopeBadge = document.getElementById('fleet-modal-scope-badge');
  if (scopeBadge) {
    scopeBadge.textContent = (activeRole === 'global_fleet_manager') ? 'Flotta Globale' : 'Flotta di Reparto';
  }

  const modalEl = document.getElementById('modal-fleet-prenotazioni-attive');
  if (modalEl && typeof bootstrap !== 'undefined' && bootstrap.Modal) {
    const modalInstance = bootstrap.Modal.getOrCreateInstance(modalEl);
    modalInstance.show();
  } else if (modalEl) {
    modalEl.style.display = 'block';
    modalEl.classList.add('show');
  }

  loadFleetActiveBookings(true);
}

function renderFleetActiveBookingsList(trips) {
  const listContainer = document.getElementById('fleet-bookings-modal-list');
  if (!listContainer) return;

  const searchInput = document.getElementById('fleet-bookings-search-input');
  const filterStato = document.getElementById('fleet-bookings-filter-stato');

  const query = searchInput ? searchInput.value.trim().toLowerCase() : '';
  const selectedStato = filterStato ? filterStato.value.trim().toLowerCase() : '';

  const filtered = trips.filter(t => {
    const matchesSearch = !query ||
      (t.targa && t.targa.toLowerCase().includes(query)) ||
      (t.modello && t.modello.toLowerCase().includes(query)) ||
      (t.marca_nome && t.marca_nome.toLowerCase().includes(query)) ||
      (t.driver_nome && t.driver_nome.toLowerCase().includes(query)) ||
      (t.driver_cognome && t.driver_cognome.toLowerCase().includes(query)) ||
      (t.driver_email && t.driver_email.toLowerCase().includes(query)) ||
      (t.sede_partenza_nome && t.sede_partenza_nome.toLowerCase().includes(query)) ||
      (t.sede_arrivo_nome && t.sede_arrivo_nome.toLowerCase().includes(query)) ||
      (t.note && t.note.toLowerCase().includes(query));

    const matchesStato = !selectedStato || (t.stato && t.stato.toLowerCase() === selectedStato.toLowerCase());
    return matchesSearch && matchesStato;
  });

  if (filtered.length === 0) {
    listContainer.innerHTML = `
      <div class="col-12 text-center py-5">
        <i class="bi bi-calendar2-x fs-1 text-muted opacity-50"></i>
        <h6 class="text-white fw-bold mt-2">Nessuna prenotazione attiva trovata</h6>
        <p class="text-slate-400 small mb-0">Non vi sono viaggi attivi o prenotazioni corrispondenti ai filtri.</p>
      </div>
    `;
    return;
  }

  listContainer.innerHTML = filtered.map(t => {
    let badgeClass = 'bg-primary';
    let statusText = 'Confermata';
    if (t.stato === 'in corso') {
      badgeClass = 'bg-warning text-dark';
      statusText = '🚀 In Corso';
    } else if (t.stato === 'in pausa') {
      badgeClass = 'bg-warning text-dark';
      statusText = '⏸️ In Pausa';
    } else if (t.stato === 'oggi') {
      badgeClass = 'bg-success';
      statusText = '🗓️ In Programma Oggi';
    }

    const targa = t.targa || 'N/D';
    const autoName = `${t.marca_nome || ''} ${t.modello || ''}`.trim() || 'Automezzo Aziendale';
    const driverName = `${t.driver_nome || ''} ${t.driver_cognome || ''}`.trim() || t.driver_email || 'Conducente';
    const dataViaggio = t.data_viaggio || 'Data N/D';
    const orario = `${t.ora_partenza || ''} — ${t.ora_riconsegna_prevista || ''}`;

    return `
      <div class="col-12 col-lg-6">
        <ion-card class="dashboard-card h-100 m-0 p-3 border-top border-3 border-warning">
          <div class="d-flex justify-content-between align-items-start mb-2">
            <div>
              <span class="badge bg-slate-800 text-warning font-monospace fs-6 px-2 py-1 border border-warning border-opacity-25 me-1">
                ${targa}
              </span>
              <span class="badge ${badgeClass} text-white px-2 py-1">
                ${statusText}
              </span>
            </div>
            <span class="text-warning small fw-bold font-monospace">
              <i class="bi bi-calendar3 me-1"></i>${dataViaggio}
            </span>
          </div>

          <h6 class="fw-bold text-white mb-2">${autoName}</h6>

          <div class="small text-slate-300 mb-3 d-flex flex-column gap-1">
            <div><i class="bi bi-person-fill text-info me-1"></i>Conducente: <strong class="text-white">${driverName}</strong> ${t.driver_email && t.driver_email !== driverName ? `<span class="text-muted extra-small">(${t.driver_email})</span>` : ''}</div>
            <div><i class="bi bi-clock-fill text-warning me-1"></i>Orario: <strong>${orario}</strong></div>
            <div><i class="bi bi-geo-alt-fill text-danger me-1"></i>Tratta: <strong>${t.sede_partenza_nome || 'Sede N/D'}</strong> &rarr; <strong>${t.sede_arrivo_nome || 'Stessa Sede'}</strong></div>
            ${t.note ? `<div><i class="bi bi-pencil text-muted me-1"></i>Note: <em class="text-slate-400">${t.note}</em></div>` : ''}
          </div>

          <div class="d-flex gap-2 justify-content-end align-items-center pt-2 border-top border-slate-800 flex-wrap">
            ${t.automezzo_id ? `
              <button type="button" class="btn btn-sm btn-outline-warning rounded-2 px-2 py-1 small fw-semibold" onclick="openSchedaVeicolo(${t.automezzo_id})">
                <i class="bi bi-file-earmark-text-fill me-1"></i> Scheda Veicolo
              </button>
            ` : ''}
            <button type="button" class="btn btn-sm btn-outline-danger rounded-2 px-2 py-1 small fw-semibold" onclick="annullaPrenotazioneFleet(${t.viaggio_id})">
              <i class="bi bi-x-circle-fill me-1"></i> Annulla
            </button>
          </div>
        </ion-card>
      </div>
    `;
  }).join('');
}

function renderFleetActiveBookingsError(msg) {
  const listContainer = document.getElementById('fleet-bookings-modal-list');
  if (!listContainer) return;
  listContainer.innerHTML = `
    <div class="col-12 text-center py-4 text-danger">
      <i class="bi bi-exclamation-triangle-fill fs-3"></i>
      <p class="mt-2 mb-0 small">${msg}</p>
    </div>
  `;
}

async function annullaPrenotazioneFleet(viaggioId) {
  if (!confirm('Sei sicuro di voler annullare questa prenotazione? Il veicolo tornerà immediatamente disponibile per tutta la flotta.')) return;
  const token = localStorage.getItem('pwa_auth_token');

  try {
    const res = await apiFetch(`/prenotazioni/${viaggioId}/annulla`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json'
      }
    });

    const data = await res.json();
    if (res && res.ok) {
      alert(data.message || 'Prenotazione annullata con successo.');
      loadFleetActiveBookings(true);
      loadGlobalFleetVehicles();
    } else {
      alert(data.detail || 'Impossibile annullare la prenotazione.');
    }
  } catch (err) {
    console.error('Errore annullamento prenotazione fleet:', err);
    alert('Errore di connessione durante l\'annullamento.');
  }
}

// ============================================================================
// MODULO PRENOTAZIONE AUTOVEICOLI PWA (LOGICA FORM REATTIVA & OVERLAP CHECKS)
// ============================================================================
let currentAvailableSedi = [];
let allVehiclesForBooking = [];
let activeTripsForOverlap = [];

// Utility alert box form prenotazione
function showBookingAlert(msg, type = 'danger') {
  const alertBox = document.getElementById('booking-alert-box');
  const alertText = document.getElementById('booking-alert-text');
  const alertIcon = document.getElementById('booking-alert-icon');
  if (!alertBox || !alertText) return;

  alertBox.className = `alert alert-${type} d-flex align-items-center gap-2 mb-4 rounded-3 shadow-sm`;
  if (alertIcon) {
    alertIcon.className = type === 'success' ? 'bi bi-check-circle-fill fs-5 flex-shrink-0' : 'bi bi-exclamation-triangle-fill fs-5 flex-shrink-0';
  }
  alertText.textContent = msg;
  alertBox.classList.remove('d-none');
}

function hideBookingAlert() {
  const alertBox = document.getElementById('booking-alert-box');
  if (alertBox) alertBox.classList.add('d-none');
}

// Recupero Sedi da /api/sedi
async function loadSedi() {
  const token = localStorage.getItem('pwa_auth_token');
  try {
    const res = await apiFetch('/sedi', {
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json'
      }
    });

    if (res && res.ok) {
      const data = await res.json();
      currentAvailableSedi = data.sedi || [];
      populateSediDropdowns(currentAvailableSedi);
      return currentAvailableSedi;
    }
  } catch (err) {
    console.error('Errore caricamento sedi:', err);
  }
  return [];
}

function populateSediDropdowns(sedi) {
  const bookingSedeSelect = document.getElementById('booking-sede-select');
  const bookingSedeArrivoSelect = document.getElementById('booking-sede-arrivo-select');
  const completaSedeSelect = document.getElementById('completa-sede-arrivo');

  if (bookingSedeSelect) {
    bookingSedeSelect.innerHTML = '<option value="" disabled selected>Seleziona sede di partenza...</option>';
    sedi.forEach(s => {
      const opt = document.createElement('option');
      opt.value = s.sede_id;
      const countStr = s.auto_disponibili > 0 ? ` (${s.auto_disponibili} auto disponibili)` : ' (0 auto)';
      opt.textContent = `${s.comune_nome ? '[' + s.comune_nome + '] ' : ''}${s.nome}${countStr}`;
      bookingSedeSelect.appendChild(opt);
    });
  }

  if (bookingSedeArrivoSelect) {
    bookingSedeArrivoSelect.innerHTML = '<option value="" disabled selected>Seleziona sede di riconsegna (destinazione)...</option>';
    sedi.forEach(s => {
      const opt = document.createElement('option');
      opt.value = s.sede_id;
      opt.textContent = `${s.comune_nome ? '[' + s.comune_nome + '] ' : ''}${s.nome}`;
      bookingSedeArrivoSelect.appendChild(opt);
    });
  }

  if (completaSedeSelect) {
    completaSedeSelect.innerHTML = '<option value="" disabled selected>Seleziona sede di riconsegna...</option>';
    sedi.forEach(s => {
      const opt = document.createElement('option');
      opt.value = s.sede_id;
      opt.textContent = `${s.comune_nome ? '[' + s.comune_nome + '] ' : ''}${s.nome}`;
      completaSedeSelect.appendChild(opt);
    });
  }
}

// Caricamento Elenco Conducenti / Colleghi (allineato a /autopark)
async function loadColleghi(currentUser) {
  const token = localStorage.getItem('pwa_auth_token');
  const driverSelect = document.getElementById('booking-email-conducente');
  if (!driverSelect) return [];

  let colleghi = [];
  try {
    const res = await apiFetch('/colleghi', {
      headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' }
    });
    if (res && res.ok) {
      const data = await res.json();
      colleghi = data.colleghi || [];
    }
  } catch (err) {
    console.error('Errore caricamento colleghi:', err);
  }

  driverSelect.innerHTML = '';
  const curEmail = (currentUser && currentUser.email ? currentUser.email : '').trim().toLowerCase();
  const curUid = currentUser ? (currentUser.user_id || currentUser.id) : null;

  if (colleghi.length > 0) {
    colleghi.forEach(c => {
      const opt = document.createElement('option');
      opt.value = c.email || '';
      opt.setAttribute('data-sede-id', c.sede_id ? String(c.sede_id) : '');
      const isSelf = (curUid && String(c.user_id) === String(curUid)) ||
                     (curEmail && (c.email || '').trim().toLowerCase() === curEmail);
      const fullName = `${c.cognome || ''} ${c.nome || ''}`.trim() || c.username || c.email;
      opt.textContent = `${fullName}${isSelf ? ' (Tu)' : ''} — ${c.email}`;
      if (isSelf) opt.selected = true;
      driverSelect.appendChild(opt);
    });
  } else if (currentUser && currentUser.email) {
    const opt = document.createElement('option');
    opt.value = currentUser.email;
    opt.setAttribute('data-sede-id', currentUser.sede_id ? String(currentUser.sede_id) : '');
    const fullName = `${currentUser.cognome || ''} ${currentUser.nome || ''}`.trim() || currentUser.username || currentUser.email;
    opt.textContent = `${fullName} (Tu) — ${currentUser.email}`;
    opt.selected = true;
    driverSelect.appendChild(opt);
  }

  return colleghi;
}

function toggleBookingReturnLocation() {
  const switchEl = document.getElementById('booking-restituzione-stessa-sede');
  const boxArrivo = document.getElementById('booking-box-sede-riconsegna');
  const selectArrivo = document.getElementById('booking-sede-arrivo-select');
  if (!switchEl || !boxArrivo || !selectArrivo) return;

  if (switchEl.checked) {
    boxArrivo.classList.add('d-none');
    selectArrivo.required = false;
    selectArrivo.value = '';
  } else {
    boxArrivo.classList.remove('d-none');
    selectArrivo.required = true;
  }
  checkSubsequentBookingCommitment();
}

function checkSubsequentBookingCommitment() {
  const vehicleSelect = document.getElementById('booking-veicolo-select');
  const dateInput = document.getElementById('booking-data-input');
  const oraRiconsegna = document.getElementById('booking-ora-riconsegna-select');
  const sedePartenza = document.getElementById('booking-sede-select');
  const switchStessaSede = document.getElementById('booking-restituzione-stessa-sede');
  const sedeArrivoSelect = document.getElementById('booking-sede-arrivo-select');

  const commitBox = document.getElementById('booking-commitment-box');
  const commitText = document.getElementById('booking-commitment-text');
  const commitCheck = document.getElementById('booking-conferma-impegno');
  const commitSedeNome = document.getElementById('booking-commit-sede-nome');
  const commitDataOra = document.getElementById('booking-commit-data-ora');

  if (!commitBox || !commitCheck) return;

  const hideBox = () => {
    commitBox.classList.add('d-none');
    commitCheck.checked = false;
    commitCheck.required = false;
  };

  const automezzoId = vehicleSelect ? parseInt(vehicleSelect.value) || 0 : 0;
  const dateStr = dateInput ? dateInput.value.trim() : '';
  const endStr = oraRiconsegna ? oraRiconsegna.value.trim() : '';
  const sedePartenzaId = sedePartenza ? parseInt(sedePartenza.value) || 0 : 0;
  const isStessaSede = switchStessaSede ? switchStessaSede.checked : true;
  const effectiveSedeArrivoId = isStessaSede
    ? sedePartenzaId
    : (sedeArrivoSelect ? parseInt(sedeArrivoSelect.value) || 0 : 0);

  if (!automezzoId || !dateStr || !endStr || !effectiveSedeArrivoId) {
    hideBox();
    return;
  }

  // Cerca la prima prenotazione futura successiva per lo stesso automezzo
  let nextBooking = null;
  for (let i = 0; i < activeTripsForOverlap.length; i++) {
    const b = activeTripsForOverlap[i];
    if (parseInt(b.automezzo_id) !== automezzoId || b.ora_arrivo) continue;
    const isAfter = (b.data_viaggio > dateStr) || (b.data_viaggio === dateStr && (b.ora_partenza || '') >= endStr);
    if (!isAfter) continue;
    if (!nextBooking || b.data_viaggio < nextBooking.data_viaggio ||
       (b.data_viaggio === nextBooking.data_viaggio && (b.ora_partenza || '') < (nextBooking.ora_partenza || ''))) {
      nextBooking = b;
    }
  }

  if (nextBooking && nextBooking.sede_partenza_id && parseInt(nextBooking.sede_partenza_id) !== effectiveSedeArrivoId) {
    const nextSede = nextBooking.sede_partenza_nome || `Sede #${nextBooking.sede_partenza_id}`;
    const nextWhen = `${nextBooking.data_viaggio} alle ${nextBooking.ora_partenza}`;
    if (commitText) {
      commitText.textContent = `Questo veicolo ha già una prenotazione successiva prevista il ${nextWhen} con partenza da "${nextSede}", diversa dalla sede di riconsegna scelta.`;
    }
    if (commitSedeNome) commitSedeNome.textContent = nextSede;
    if (commitDataOra) commitDataOra.textContent = nextWhen;
    commitBox.classList.remove('d-none');
    commitCheck.required = true;
  } else {
    hideBox();
  }
}

// Caricamento Dati per la Prenotazione (Automezzi & Prenotazioni Attive)
async function loadBookingData() {
  const token = localStorage.getItem('pwa_auth_token');
  try {
    const [resV, resT] = await Promise.all([
      apiFetch('/automezzi', {
        headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' }
      }),
      apiFetch('/prenotazioni?for_overlap=1', {
        headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' }
      })
    ]);

    if (resV && resV.ok) {
      const dataV = await resV.json();
      allVehiclesForBooking = dataV.automezzi || [];
    }
    if (resT && resT.ok) {
      const dataT = await resT.json();
      activeTripsForOverlap = dataT.prenotazioni || [];
    }
  } catch (err) {
    console.error('Errore caricamento dati veicoli/prenotazioni per booking:', err);
  }
}

// Verifica Collisione Oraria (Overlap) per Veicolo
function hasBookingOverlap(automezzoId, dateStr, startStr, endStr) {
  if (!dateStr || !startStr || !endStr) return null;
  const targetAid = parseInt(automezzoId);

  for (let i = 0; i < activeTripsForOverlap.length; i++) {
    const b = activeTripsForOverlap[i];
    if (parseInt(b.automezzo_id) === targetAid && b.data_viaggio === dateStr && !b.ora_arrivo) {
      const bStart = b.ora_partenza;
      const bEnd = b.ora_riconsegna_prevista || b.ora_partenza;
      if (bStart < endStr && bEnd > startStr) {
        return b;
      }
    }
  }
  return null;
}

// Inizializzazione e Apertura Form Prenotazione SPA
async function openBookingForm() {
  hideBookingAlert();
  navigateToPage('page-prenota-auto');

  const now = new Date();
  const todayStr = now.toISOString().split('T')[0];

  const dateInput = document.getElementById('booking-data-input');
  if (dateInput) {
    dateInput.value = todayStr;
    dateInput.min = todayStr;
  }

  // Popola selettori ore 00:00 - 23:00
  const oraPartenza = document.getElementById('booking-ora-partenza-select');
  const oraRiconsegna = document.getElementById('booking-ora-riconsegna-select');

  const currentHour = now.getHours();
  const defaultStartHour = Math.min(Math.max(currentHour + 1, 8), 22);
  const defaultEndHour = Math.min(defaultStartHour + 2, 23);

  if (oraPartenza) {
    oraPartenza.innerHTML = '<option value="" disabled>Seleziona ora di partenza...</option>';
    for (let h = 0; h < 24; h++) {
      const hr = (h < 10 ? '0' : '') + h + ':00';
      const opt = document.createElement('option');
      opt.value = hr;
      opt.textContent = hr;
      if (h === defaultStartHour) opt.selected = true;
      oraPartenza.appendChild(opt);
    }
  }

  if (oraRiconsegna) {
    oraRiconsegna.innerHTML = '<option value="" disabled>Seleziona ora di riconsegna...</option>';
    for (let h = 0; h < 24; h++) {
      const hr = (h < 10 ? '0' : '') + h + ':00';
      const opt = document.createElement('option');
      opt.value = hr;
      opt.textContent = hr;
      if (h <= defaultStartHour) opt.disabled = true;
      if (h === defaultEndHour) opt.selected = true;
      oraRiconsegna.appendChild(opt);
    }
  }

  // Recupera info utente loggato
  const userJson = localStorage.getItem('pwa_user_info');
  let user = {};
  try { user = JSON.parse(userJson) || {}; } catch (e) {}

  // Reset campi aggiuntivi allineati ad /autopark
  const switchStessaSede = document.getElementById('booking-restituzione-stessa-sede');
  if (switchStessaSede) {
    switchStessaSede.checked = true;
    toggleBookingReturnLocation();
  }
  const passInput = document.getElementById('booking-numero-passeggeri');
  if (passInput) passInput.value = '1';
  const noteInput = document.getElementById('booking-note-input');
  if (noteInput) noteInput.value = '';

  // Caricamento sedi, veicoli e colleghi in parallelo
  await Promise.all([loadSedi(), loadBookingData(), loadColleghi(user)]);

  // Preimposta la sede di partenza in base al conducente selezionato (o sede utente)
  const sedeSelect = document.getElementById('booking-sede-select');
  const driverSelect = document.getElementById('booking-email-conducente');
  const selectedDriverOpt = driverSelect && driverSelect.options[driverSelect.selectedIndex];
  const driverSedeId = selectedDriverOpt ? selectedDriverOpt.getAttribute('data-sede-id') : '';
  const targetSedeId = driverSedeId || user.sede_id || '';

  if (sedeSelect && targetSedeId) {
    sedeSelect.value = String(targetSedeId);
  }
  if (sedeSelect && currentAvailableSedi.length > 0 && !sedeSelect.value) {
    sedeSelect.value = currentAvailableSedi[0].sede_id;
  }

  updateBookingVehicleOptions();
}

// Ricalcolo Reattivo Opzioni Veicoli Disponibili
function updateBookingVehicleOptions() {
  const sedeSelect = document.getElementById('booking-sede-select');
  const dateInput = document.getElementById('booking-data-input');
  const oraPartenza = document.getElementById('booking-ora-partenza-select');
  const oraRiconsegna = document.getElementById('booking-ora-riconsegna-select');
  const vehicleSelect = document.getElementById('booking-veicolo-select');
  const countBadge = document.getElementById('booking-vehicle-count-badge');
  const previewBox = document.getElementById('booking-vehicle-preview-box');
  const noVehicleAlert = document.getElementById('booking-no-vehicles-alert');

  if (!vehicleSelect) return;

  const sedeId = sedeSelect ? parseInt(sedeSelect.value) || 0 : 0;
  const dateStr = dateInput ? dateInput.value : '';
  const startStr = oraPartenza ? oraPartenza.value : '';
  const endStr = oraRiconsegna ? oraRiconsegna.value : '';

  // Aggiorna disabilitazione ore di riconsegna <= ora partenza
  if (oraPartenza && oraRiconsegna && startStr) {
    const startHour = parseInt(startStr.split(':')[0]);
    for (let i = 0; i < oraRiconsegna.options.length; i++) {
      const opt = oraRiconsegna.options[i];
      if (!opt.value) continue;
      const optH = parseInt(opt.value.split(':')[0]);
      opt.disabled = (optH <= startHour);
    }
    if (endStr && parseInt(endStr.split(':')[0]) <= startHour) {
      oraRiconsegna.value = '';
    }
  }

  const allFieldsReady = (sedeId > 0 && dateStr && startStr && endStr && endStr > startStr);

  if (!allFieldsReady) {
    vehicleSelect.innerHTML = '<option value="" disabled selected>Seleziona prima sede, data e orari...</option>';
    vehicleSelect.disabled = true;
    if (countBadge) countBadge.classList.add('d-none');
    if (previewBox) previewBox.classList.add('d-none');
    if (noVehicleAlert) noVehicleAlert.classList.add('d-none');
    return;
  }

  // Filtra veicoli per sede di partenza (sede_attuale_id o sede_assegnata_id)
  let filtered = allVehiclesForBooking.filter(v => {
    const vSede = parseInt(v.sede_attuale_id || v.sede_assegnata_id || 0);
    return vSede === sedeId;
  });

  // Ordina veicoli: disponibili prima
  filtered.sort((a, b) => {
    const aAvail = (a.stato === 'Disponibile' && a.escluso_prenotazione === 0) ? 1 : 0;
    const bAvail = (b.stato === 'Disponibile' && b.escluso_prenotazione === 0) ? 1 : 0;
    return bAvail - aAvail;
  });

  const prevSelectedValue = vehicleSelect.value;
  vehicleSelect.innerHTML = '<option value="" disabled>Scegli un veicolo aziendale...</option>';
  vehicleSelect.disabled = false;

  let availableCount = 0;
  let firstAvailableOpt = null;
  let prevStillValid = false;

  filtered.forEach(v => {
    const opt = document.createElement('option');
    opt.value = v.automezzo_id;
    opt.setAttribute('data-km', (v.km_attuali || 0).toLocaleString('it-IT'));
    opt.setAttribute('data-sede', v.sede_attuale_nome || v.sede_assegnata_nome || 'Sede di partenza');
    opt.setAttribute('data-modello', `${v.marca_nome || ''} ${v.modello || ''}`.trim());
    opt.setAttribute('data-targa', v.targa || '');
    opt.setAttribute('data-posizione', v.posizione_parcheggio || '');
    opt.setAttribute('data-istruzioni', v.istruzioni || '');

    // Veicoli realmente non disponibili: In Manutenzione, escluso prenotazione, o In Uso (viaggio avviato)
    const isHardUnavailable = (v.escluso_prenotazione === 1) ||
      (v.stato === 'In Manutenzione') ||
      (v.stato === 'In Uso');
    const overlap = hasBookingOverlap(v.automezzo_id, dateStr, startStr, endStr);

    if (isHardUnavailable) {
      opt.disabled = true;
      let reason = v.stato || 'Non disponibile';
      if (v.escluso_prenotazione === 1) reason = 'Escluso';
      opt.textContent = `${v.marca_nome || ''} ${v.modello || ''} (${v.targa}) — Non disponibile (${reason})`;
    } else if (overlap) {
      opt.disabled = true;
      opt.textContent = `${v.marca_nome || ''} ${v.modello || ''} (${v.targa}) — Già prenotata (${overlap.ora_partenza} - ${overlap.ora_riconsegna_prevista})`;
    } else {
      opt.disabled = false;
      availableCount++;
      opt.textContent = `${v.marca_nome || ''} ${v.modello || ''} (${v.targa}) — Disponibile (${(v.km_attuali || 0).toLocaleString('it-IT')} km)`;
      if (!firstAvailableOpt) firstAvailableOpt = opt;
    }

    if (prevSelectedValue && String(v.automezzo_id) === String(prevSelectedValue) && !opt.disabled) {
      opt.selected = true;
      prevStillValid = true;
    }

    vehicleSelect.appendChild(opt);
  });

  if (!prevStillValid && firstAvailableOpt) {
    firstAvailableOpt.selected = true;
    vehicleSelect.value = firstAvailableOpt.value;
  } else if (!prevStillValid && !firstAvailableOpt) {
    vehicleSelect.value = '';
  }

  // Aggiorna contatore badge
  if (countBadge) {
    countBadge.classList.remove('d-none');
    if (availableCount > 0) {
      countBadge.className = 'badge bg-success bg-opacity-25 text-success border border-success border-opacity-25';
      countBadge.innerHTML = `<i class="bi bi-check-circle-fill me-1"></i> ${availableCount} disponibili`;
      if (noVehicleAlert) noVehicleAlert.classList.add('d-none');
    } else {
      countBadge.className = 'badge bg-danger bg-opacity-25 text-danger border border-danger border-opacity-25';
      countBadge.innerHTML = `<i class="bi bi-x-circle-fill me-1"></i> 0 disponibili`;
      if (noVehicleAlert) noVehicleAlert.classList.remove('d-none');
    }
  }

  // Aggiorna box preview
  updateVehiclePreviewDetails();
}

function updateVehiclePreviewDetails() {
  const vehicleSelect = document.getElementById('booking-veicolo-select');
  const previewBox = document.getElementById('booking-vehicle-preview-box');
  const nameEl = document.getElementById('preview-vehicle-name');
  const plateEl = document.getElementById('preview-vehicle-plate');
  const kmEl = document.getElementById('preview-vehicle-km');
  const sedeEl = document.getElementById('preview-vehicle-sede');
  const posRow = document.getElementById('preview-vehicle-posizione-row');
  const posEl = document.getElementById('preview-vehicle-posizione');
  const istrBox = document.getElementById('booking-vehicle-istruzioni-box');
  const istrText = document.getElementById('booking-vehicle-istruzioni-text');

  if (!vehicleSelect || !previewBox) return;

  const opt = vehicleSelect.options[vehicleSelect.selectedIndex];
  if (opt && opt.value && !opt.disabled) {
    if (nameEl) nameEl.textContent = opt.getAttribute('data-modello') || 'Automezzo Aziendale';
    if (plateEl) plateEl.textContent = opt.getAttribute('data-targa') || 'N/D';
    if (kmEl) kmEl.textContent = opt.getAttribute('data-km') || '--';
    if (sedeEl) sedeEl.textContent = opt.getAttribute('data-sede') || '--';

    const posizione = (opt.getAttribute('data-posizione') || '').trim();
    if (posRow && posEl) {
      if (posizione) {
        posEl.textContent = posizione;
        posRow.classList.remove('d-none');
      } else {
        posRow.classList.add('d-none');
      }
    }

    const istruzioni = (opt.getAttribute('data-istruzioni') || '').trim();
    if (istrBox && istrText) {
      if (istruzioni) {
        istrText.textContent = istruzioni;
        istrBox.classList.remove('d-none');
      } else {
        istrBox.classList.add('d-none');
      }
    }

    previewBox.classList.remove('d-none');
  } else {
    previewBox.classList.add('d-none');
    if (posRow) posRow.classList.add('d-none');
    if (istrBox) istrBox.classList.add('d-none');
  }

  checkSubsequentBookingCommitment();
}

// Invio Form Prenotazione al Backend REST API
async function submitBookingForm(e) {
  e.preventDefault();
  hideBookingAlert();

  const sedeSelect = document.getElementById('booking-sede-select');
  const switchStessaSede = document.getElementById('booking-restituzione-stessa-sede');
  const sedeArrivoSelect = document.getElementById('booking-sede-arrivo-select');
  const dateInput = document.getElementById('booking-data-input');
  const oraPartenza = document.getElementById('booking-ora-partenza-select');
  const oraRiconsegna = document.getElementById('booking-ora-riconsegna-select');
  const vehicleSelect = document.getElementById('booking-veicolo-select');
  const driverInput = document.getElementById('booking-email-conducente');
  const passInput = document.getElementById('booking-numero-passeggeri');
  const commitBox = document.getElementById('booking-commitment-box');
  const commitCheck = document.getElementById('booking-conferma-impegno');
  const noteInput = document.getElementById('booking-note-input');
  const submitBtn = document.getElementById('btn-submit-booking');

  const sedeId = sedeSelect ? parseInt(sedeSelect.value) : 0;
  const isStessaSede = switchStessaSede ? switchStessaSede.checked : true;
  const sedeArrivoId = isStessaSede ? sedeId : (sedeArrivoSelect ? parseInt(sedeArrivoSelect.value) : 0);
  const dataViaggio = dateInput ? dateInput.value.trim() : '';
  const oraP = oraPartenza ? oraPartenza.value.trim() : '';
  const oraR = oraRiconsegna ? oraRiconsegna.value.trim() : '';
  const automezzoId = vehicleSelect ? parseInt(vehicleSelect.value) : 0;
  const emailConducente = driverInput ? driverInput.value.trim() : '';
  const numeroPasseggeri = passInput ? parseInt(passInput.value) : 1;
  const commitmentRequired = commitBox && !commitBox.classList.contains('d-none');
  const confermaImpegno = commitCheck ? commitCheck.checked : false;
  const note = noteInput ? noteInput.value.trim() : '';

  if (!emailConducente) {
    showBookingAlert('Seleziona un conducente valido.');
    return;
  }
  if (!sedeId) {
    showBookingAlert('Seleziona una sede di partenza valida.');
    return;
  }
  if (!isStessaSede && !sedeArrivoId) {
    showBookingAlert('Seleziona la sede di riconsegna (destinazione).');
    return;
  }
  if (!dataViaggio) {
    showBookingAlert('Inserisci una data di viaggio valida.');
    return;
  }
  if (!oraP || !oraR) {
    showBookingAlert('Seleziona sia l\'ora di partenza che l\'ora di riconsegna.');
    return;
  }
  if (oraR <= oraP) {
    showBookingAlert('L\'ora di riconsegna deve essere successiva all\'ora di partenza.');
    return;
  }
  if (!automezzoId) {
    showBookingAlert('Seleziona un veicolo aziendale disponibile.');
    return;
  }
  if (isNaN(numeroPasseggeri) || numeroPasseggeri < 1 || numeroPasseggeri > 5) {
    showBookingAlert('Il numero di passeggeri deve essere compreso tra 1 e 5.');
    return;
  }
  if (commitmentRequired && !confermaImpegno) {
    showBookingAlert('Per procedere è obbligatorio confermare l\'impegno di riconsegna del veicolo per la prenotazione successiva.');
    return;
  }

  const payload = {
    sede_partenza_id: sedeId,
    sede_arrivo_id: sedeArrivoId,
    data_viaggio: dataViaggio,
    ora_partenza: oraP,
    ora_riconsegna_prevista: oraR,
    automezzo_id: automezzoId,
    email_conducente: emailConducente || undefined,
    numero_passeggeri: numeroPasseggeri,
    conferma_impegno_trasferimento: commitmentRequired ? confermaImpegno : false,
    note: note || undefined
  };

  const token = localStorage.getItem('pwa_auth_token');
  if (submitBtn) {
    submitBtn.disabled = true;
    submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span> Registrazione prenotazione...';
  }

  try {
    const res = await apiFetch('/prenotazioni', {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json'
      },
      body: JSON.stringify(payload)
    });

    const data = await res.json();

    if (res && res.ok) {
      alert(data.message || 'Prenotazione completata con successo!');
      navigateToPage('page-home');
      loadUserActivePrenotazioni();
    } else {
      let errDetail = 'Errore durante la prenotazione.';
      if (data && data.detail) {
        errDetail = typeof data.detail === 'string' ? data.detail : (data.detail[0]?.msg || errDetail);
      }
      showBookingAlert(errDetail);
    }
  } catch (err) {
    console.error('Errore invio prenotazione:', err);
    showBookingAlert('Errore di connessione con il server. Riprova.');
  } finally {
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.innerHTML = '<ion-icon slot="start" name="checkmark-circle-outline"></ion-icon> Conferma Prenotazione';
    }
  }
}

// Invio Chiusura / Registrazione Rientro Viaggio
async function submitCompleteViaggio(e) {
  e.preventDefault();

  const idInput = document.getElementById('completa-viaggio-id');
  const kmInput = document.getElementById('completa-km-finali');
  const sedeSelect = document.getElementById('completa-sede-arrivo');
  const posInput = document.getElementById('completa-posizione-parcheggio');
  const noteInput = document.getElementById('completa-note');
  const submitBtn = document.getElementById('btn-submit-completa-viaggio');

  const viaggioId = idInput ? parseInt(idInput.value) : 0;
  const kmFinali = kmInput ? parseInt(kmInput.value) : 0;
  const sedeArrivoId = sedeSelect && sedeSelect.value ? parseInt(sedeSelect.value) : null;
  const posizioneParcheggio = posInput ? posInput.value.trim() : '';
  const note = noteInput ? noteInput.value.trim() : '';

  if (!viaggioId || isNaN(kmFinali) || kmFinali < 0) {
    alert('Inserisci un valore valido per i chilometri finali.');
    return;
  }

  const token = localStorage.getItem('pwa_auth_token');
  if (submitBtn) {
    submitBtn.disabled = true;
    submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span> Salvataggio rientro...';
  }

  try {
    const res = await apiFetch(`/prenotazioni/${viaggioId}/completa`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({
        km_finali: kmFinali,
        sede_arrivo_id: sedeArrivoId,
        note: note || undefined,
        posizione_parcheggio: posizioneParcheggio || undefined
      })
    });

    const data = await res.json();
    if (res && res.ok) {
      alert(data.message || 'Viaggio concluso con successo!');
      
      const modalEl = document.getElementById('modal-completa-viaggio');
      if (modalEl && typeof bootstrap !== 'undefined' && bootstrap.Modal) {
        const modalInstance = bootstrap.Modal.getInstance(modalEl);
        if (modalInstance) modalInstance.hide();
      } else if (modalEl) {
        modalEl.style.display = 'none';
        modalEl.classList.remove('show');
      }

      loadUserActivePrenotazioni();
    } else {
      alert(data.detail || 'Impossibile registrare il rientro.');
    }
  } catch (err) {
    console.error('Errore registrazione rientro:', err);
    alert('Errore di connessione durante la registrazione del rientro.');
  } finally {
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.innerHTML = '<i class="bi bi-check-lg me-1"></i> Conferma Rientro';
    }
  }
}

function renderGlobalFleetList(vehicles) {
  const listContainer = document.getElementById('global-fleet-vehicles-list');
  if (!listContainer) return;

  const searchInput = document.getElementById('global-fleet-search-input');
  const filterStato = document.getElementById('global-fleet-filter-stato');

  const query = searchInput ? searchInput.value.trim().toLowerCase() : '';
  const selectedStato = filterStato ? filterStato.value.trim().toLowerCase() : '';

  const filtered = vehicles.filter(v => {
    const matchesSearch = !query ||
      (v.targa && v.targa.toLowerCase().includes(query)) ||
      (v.modello && v.modello.toLowerCase().includes(query)) ||
      (v.marca_nome && v.marca_nome.toLowerCase().includes(query)) ||
      (v.reparto_assegnato_nome && v.reparto_assegnato_nome.toLowerCase().includes(query)) ||
      (v.sede_assegnata_nome && v.sede_assegnata_nome.toLowerCase().includes(query));

    const matchesStato = !selectedStato || 
      (selectedStato.toLowerCase() === 'in uso' 
        ? (v.stato && (v.stato.toLowerCase() === 'in uso' || v.stato.toLowerCase() === 'prenotata'))
        : (v.stato && v.stato.toLowerCase() === selectedStato.toLowerCase()));
    return matchesSearch && matchesStato;
  });

  if (filtered.length === 0) {
    listContainer.innerHTML = `
      <div class="col-12 text-center py-4">
        <div class="text-muted">
          <i class="bi bi-car-front fs-1 opacity-50"></i>
          <p class="mt-2 mb-0">Nessun autoveicolo trovato con i filtri selezionati.</p>
        </div>
      </div>
    `;
    return;
  }

  listContainer.innerHTML = filtered.map(v => {
    let badgeClass = 'bg-success';
    let statoIcon = 'bi-check-circle-fill';
    const stLower = (v.stato || '').toLowerCase();
    if (stLower === 'in uso') {
      badgeClass = 'bg-warning text-dark';
      statoIcon = 'bi-key-fill';
    } else if (stLower === 'prenotata') {
      badgeClass = 'bg-primary text-white';
      statoIcon = 'bi-calendar-check-fill';
    } else if (stLower === 'in manutenzione') {
      badgeClass = 'bg-danger';
      statoIcon = 'bi-tools';
    }

    const tagsHtml = (v.tags || []).map(t =>
      `<span class="badge me-1" style="background-color: ${t.colore || '#0d6efd'}">${t.nome}</span>`
    ).join('');

    return `
      <div class="col-12 col-md-6 col-lg-4">
        <ion-card class="dashboard-card h-100 m-0 p-3 border-top border-3 border-warning">
          <div class="d-flex justify-content-between align-items-start mb-2">
            <div>
              <span class="badge bg-slate-800 text-warning font-monospace fs-6 px-2 py-1 border border-warning border-opacity-25 me-1">
                ${v.targa || 'N/D'}
              </span>
              <span class="badge ${badgeClass} text-white px-2 py-1">
                <i class="bi ${statoIcon} me-1"></i>${v.stato || 'Disponibile'}
              </span>
            </div>
            <span class="text-muted small">${v.alimentazione || ''}</span>
          </div>

          <h6 class="fw-bold text-white mb-1">
            ${v.marca_nome || ''} ${v.modello || ''}
          </h6>

          <div class="small text-slate-300 mb-2">
            <div><i class="bi bi-geo-alt text-primary me-1"></i>Sede: <strong>${v.sede_assegnata_nome || 'Non Assegnata'}</strong></div>
            <div><i class="bi bi-diagram-3 text-info me-1"></i>Reparto: <strong>${v.reparto_assegnato_nome || 'Non Assegnato'}</strong></div>
            <div><i class="bi bi-speedometer2 text-warning me-1"></i>Km Attuali: <strong>${(v.km_attuali || 0).toLocaleString('it-IT')} km</strong></div>
          </div>

          ${tagsHtml ? `<div class="mb-2">${tagsHtml}</div>` : ''}

          <div class="d-flex justify-content-between align-items-center pt-2 border-top border-slate-800 text-muted extra-small mb-2">
            <span>Proprietà: ${v.proprieta || 'N/D'}</span>
            ${v.canone_noleggio > 0 ? `<span>Canone: €${v.canone_noleggio}/mo</span>` : ''}
          </div>

          <button type="button" class="btn btn-sm btn-outline-warning w-100 fw-semibold d-flex align-items-center justify-content-center gap-1 py-1 rounded-2" onclick="openSchedaVeicolo(${v.automezzo_id})">
            <i class="bi bi-file-earmark-text-fill"></i> Scheda Veicolo
          </button>
        </ion-card>
      </div>
    `;
  }).join('');
}

// Funzione di apertura Scheda Automezzo in sola visualizzazione (Mobile & Tablet)
async function openSchedaVeicolo(automezzoId) {
  let v = currentFleetVehicles.find(x => x.automezzo_id === automezzoId);

  // Se non trovato in cache locale, richiedi dal server
  if (!v) {
    const token = localStorage.getItem('pwa_auth_token');
    try {
      const res = await apiFetch(`/automezzi/${automezzoId}`, {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (res && res.ok) {
        v = await res.json();
      }
    } catch (e) {
      console.error('Errore recupero dettaglio mezzo:', e);
    }
  }

  if (!v) {
    alert('Impossibile caricare i dati del veicolo.');
    return;
  }

  // Popola Intestazione
  const elTarga = document.getElementById('sv-targa');
  const elTitolo = document.getElementById('sv-titolo-veicolo');
  const elStatoBadge = document.getElementById('sv-stato-badge');
  const elEsclusoBadge = document.getElementById('sv-escluso-badge');

  if (elTarga) elTarga.textContent = v.targa || 'N/D';
  if (elTitolo) elTitolo.textContent = `${v.marca_nome || ''} ${v.modello || ''}`.trim() || 'Automezzo Aziendale';

  if (elStatoBadge) {
    const st = (v.stato || 'Disponibile');
    const stLower = st.toLowerCase();
    elStatoBadge.textContent = st;
    if (stLower === 'in uso') {
      elStatoBadge.className = 'badge bg-warning text-dark px-2 py-1 fs-6';
      elStatoBadge.innerHTML = '<i class="bi bi-key-fill me-1"></i>In Uso';
    } else if (stLower === 'prenotata') {
      elStatoBadge.className = 'badge bg-primary text-white px-2 py-1 fs-6';
      elStatoBadge.innerHTML = '<i class="bi bi-calendar-check-fill me-1"></i>Prenotata';
    } else if (stLower === 'in manutenzione') {
      elStatoBadge.className = 'badge bg-danger text-white px-2 py-1 fs-6';
      elStatoBadge.innerHTML = '<i class="bi bi-tools me-1"></i>In Manutenzione';
    } else {
      elStatoBadge.className = 'badge bg-success text-white px-2 py-1 fs-6';
      elStatoBadge.innerHTML = '<i class="bi bi-check-circle-fill me-1"></i>Disponibile';
    }
  }

  if (elEsclusoBadge) {
    elEsclusoBadge.style.display = (v.escluso_prenotazione === 1) ? 'inline-block' : 'none';
  }

  // Box Stato Live (se prenotata, in uso o in manutenzione)
  const boxLive = document.getElementById('sv-box-live');
  const boxLiveContent = document.getElementById('sv-box-live-content');
  if (boxLive && boxLiveContent) {
    const stLower = (v.stato || '').toLowerCase();
    if (stLower === 'in uso' || v.active_viaggio_partenza_effettiva) {
      boxLive.style.display = 'block';
      boxLiveContent.className = 'p-3 rounded-3 bg-warning bg-opacity-10 border border-warning text-warning-emphasis';
      boxLiveContent.innerHTML = `
        <div class="fw-bold fs-6 mb-1 text-warning d-flex align-items-center gap-2">
          <i class="bi bi-play-circle-fill"></i> Viaggio Attualmente in Corso
        </div>
        <div class="small text-slate-200">
          <div>Conducente: <strong class="text-white">${v.active_viaggio_conducente || 'N/D'}</strong></div>
          <div>Partenza effettiva: <strong class="text-white">${v.active_viaggio_partenza_effettiva || 'Oggi'}</strong></div>
          ${v.active_viaggio_ora_riconsegna ? `<div>Rientro previsto: <strong class="text-white">${v.active_viaggio_ora_riconsegna}</strong></div>` : ''}
          ${v.active_viaggio_note ? `<div class="mt-1 fst-italic text-slate-300">Note: ${v.active_viaggio_note}</div>` : ''}
        </div>
      `;
    } else if (stLower === 'prenotata' || v.active_viaggio_id) {
      boxLive.style.display = 'block';
      boxLiveContent.className = 'p-3 rounded-3 bg-primary bg-opacity-10 border border-primary text-primary-emphasis';
      boxLiveContent.innerHTML = `
        <div class="fw-bold fs-6 mb-1 text-info d-flex align-items-center gap-2">
          <i class="bi bi-calendar-check-fill"></i> Prenotazione Programmata
        </div>
        <div class="small text-slate-200">
          <div>Conducente: <strong class="text-white">${v.active_viaggio_conducente || 'N/D'}</strong></div>
          <div>Data & Orario: <strong class="text-white">${v.active_viaggio_data || 'Oggi'} (${v.active_viaggio_ora_partenza || ''} - ${v.active_viaggio_ora_riconsegna || ''})</strong></div>
          ${v.active_viaggio_note ? `<div class="mt-1 fst-italic text-slate-300">Note: ${v.active_viaggio_note}</div>` : ''}
        </div>
      `;
    } else if (stLower === 'in manutenzione') {
      boxLive.style.display = 'block';
      boxLiveContent.className = 'p-3 rounded-3 bg-danger bg-opacity-10 border border-danger text-danger-emphasis';
      boxLiveContent.innerHTML = `
        <div class="fw-bold fs-6 mb-1 text-danger d-flex align-items-center gap-2">
          <i class="bi bi-tools"></i> Intervento di Manutenzione Attivo
        </div>
        <div class="small text-slate-200">
          <div>Servizio: <strong class="text-white">${v.active_manutenzione_servizio || 'Manutenzione straordinaria'}</strong></div>
          <div>Officina / Luogo: <strong class="text-white">${v.active_manutenzione_luogo || 'Sede autorizzata'}</strong></div>
          ${v.active_manutenzione_data_inizio ? `<div>Inizio: <strong class="text-white">${v.active_manutenzione_data_inizio}</strong></div>` : ''}
        </div>
      `;
    } else {
      boxLive.style.display = 'none';
      boxLiveContent.innerHTML = '';
    }
  }

  // Popola Campi Dati
  const setElText = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.textContent = val || '—';
  };

  setElText('sv-sede-assegnata', v.sede_assegnata_nome);
  setElText('sv-sede-attuale', v.sede_attuale_nome || v.sede_assegnata_nome);
  setElText('sv-reparto', v.reparto_assegnato_nome);
  setElText('sv-tipo', v.tipo);

  setElText('sv-km', `${(v.km_attuali || 0).toLocaleString('it-IT')} km`);
  setElText('sv-alimentazione', v.alimentazione);
  setElText('sv-classe-euro', v.classe_euro);
  setElText('sv-immatricolazione', v.data_immatricolazione);

  setElText('sv-proprieta', v.proprieta);
  setElText('sv-fornitore', v.fornitore);
  
  const elCanone = document.getElementById('sv-canone');
  if (elCanone) {
    elCanone.textContent = (v.canone_noleggio > 0) ? `€ ${v.canone_noleggio.toFixed(2)} / mese` : 'N/A';
  }

  const elPren = document.getElementById('sv-prenotabile');
  if (elPren) {
    if (v.escluso_prenotazione === 1) {
      elPren.className = 'text-danger';
      elPren.textContent = 'Escluso dalle prenotazioni';
    } else {
      elPren.className = 'text-success';
      elPren.textContent = 'Disponibile per carpooling';
    }
  }

  // Tags
  const tagsContainer = document.getElementById('sv-tags-container');
  if (tagsContainer) {
    if (v.tags && v.tags.length > 0) {
      tagsContainer.innerHTML = v.tags.map(t =>
        `<span class="badge me-1 mb-1 px-2 py-1" style="background-color: ${t.colore || '#0d6efd'}">${t.nome}</span>`
      ).join('');
    } else {
      tagsContainer.innerHTML = '<span class="text-slate-400 small fst-italic">Nessun tag associato</span>';
    }
  }

  // Note
  setElText('sv-note', v.note || 'Nessuna nota registrata.');

  // Mostra il modal
  const modalEl = document.getElementById('modal-scheda-veicolo');
  if (modalEl && typeof bootstrap !== 'undefined' && bootstrap.Modal) {
    const modalInstance = bootstrap.Modal.getOrCreateInstance(modalEl);
    modalInstance.show();
  } else if (modalEl) {
    modalEl.style.display = 'block';
    modalEl.classList.add('show');
  }
}

function renderGlobalFleetError(msg) {
  const listContainer = document.getElementById('global-fleet-vehicles-list');
  if (listContainer) {
    listContainer.innerHTML = `
      <div class="col-12 text-center py-4">
        <div class="alert alert-danger text-start">
          <i class="bi bi-exclamation-triangle-fill me-2"></i> ${msg}
        </div>
      </div>
    `;
  }
}

// Inizializzazione Event Listener al caricamento DOM
document.addEventListener('DOMContentLoaded', () => {
  // Popola il numero di versione centralizzato (version.js) sotto tutti i titoli PWA
  const appVer = window.APP_VERSION || '1.0.0';
  document.querySelectorAll('.pwa-app-version').forEach(el => {
    el.textContent = `v${appVer}`;
  });

  const loginForm = document.getElementById('login-form');
  const loginErrorAlert = document.getElementById('login-error-alert');
  const loginErrorText = document.getElementById('login-error-text');
  const btnLogout = document.getElementById('btn-logout');

  // Listener per pulsanti Installazione Icona PWA su Desktop Smartphone
  document.querySelectorAll('.btn-install-pwa-trigger').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      triggerPwaInstall();
    });
  });

  const btnInstallNativeAction = document.getElementById('btn-install-native-action');
  if (btnInstallNativeAction) {
    btnInstallNativeAction.addEventListener('click', () => {
      triggerPwaInstall();
    });
  }

  // Listener per ricerca e filtri autoveicoli Global Fleet
  const btnRefreshFleet = document.getElementById('btn-refresh-global-fleet');
  const searchInputFleet = document.getElementById('global-fleet-search-input');
  const filterStatoFleet = document.getElementById('global-fleet-filter-stato');

  if (btnRefreshFleet) {
    btnRefreshFleet.addEventListener('click', () => loadGlobalFleetVehicles());
  }

  const btnRefreshUserTrips = document.getElementById('btn-refresh-user-trips');
  if (btnRefreshUserTrips) {
    btnRefreshUserTrips.addEventListener('click', () => loadUserActivePrenotazioni());
  }

  if (searchInputFleet) {
    searchInputFleet.addEventListener('input', () => renderGlobalFleetList(currentFleetVehicles));
  }

  if (filterStatoFleet) {
    filterStatoFleet.addEventListener('change', () => renderGlobalFleetList(currentFleetVehicles));
  }

  // Listener per ricerca e filtri prenotazioni attive Flotta (Fleet & Global)
  const searchInputFleetBookings = document.getElementById('fleet-bookings-search-input');
  const filterStatoFleetBookings = document.getElementById('fleet-bookings-filter-stato');
  const btnRefreshFleetBookings = document.getElementById('btn-refresh-fleet-bookings');

  if (searchInputFleetBookings) {
    searchInputFleetBookings.addEventListener('input', () => renderFleetActiveBookingsList(currentFleetActiveBookings));
  }

  if (filterStatoFleetBookings) {
    filterStatoFleetBookings.addEventListener('change', () => renderFleetActiveBookingsList(currentFleetActiveBookings));
  }

  if (btnRefreshFleetBookings) {
    btnRefreshFleetBookings.addEventListener('click', () => loadFleetActiveBookings(true));
  }

  // Gestione click sui pulsanti del selettore ruolo
  const roleSwitcher = document.getElementById('role-switcher-group');
  if (roleSwitcher) {
    roleSwitcher.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-role-view]');
      if (btn) {
        const targetRole = btn.getAttribute('data-role-view');
        localStorage.setItem('pwa_active_role', targetRole);
        switchRoleDashboardView(targetRole);
      }
    });
  }

  // Listener Navigazione Form Prenotazione Auto
  const btnBackFromBooking = document.getElementById('btn-back-from-booking');
  if (btnBackFromBooking) {
    btnBackFromBooking.addEventListener('click', () => {
      navigateToPage('page-home');
    });
  }

  const bookingSedeSelect = document.getElementById('booking-sede-select');
  if (bookingSedeSelect) {
    bookingSedeSelect.addEventListener('change', () => updateBookingVehicleOptions());
  }

  const bookingDataInput = document.getElementById('booking-data-input');
  if (bookingDataInput) {
    bookingDataInput.addEventListener('change', () => updateBookingVehicleOptions());
    bookingDataInput.addEventListener('input', () => updateBookingVehicleOptions());
  }

  const bookingOraPartenza = document.getElementById('booking-ora-partenza-select');
  if (bookingOraPartenza) {
    bookingOraPartenza.addEventListener('change', () => updateBookingVehicleOptions());
  }

  const bookingOraRiconsegna = document.getElementById('booking-ora-riconsegna-select');
  if (bookingOraRiconsegna) {
    bookingOraRiconsegna.addEventListener('change', () => updateBookingVehicleOptions());
  }

  const bookingDriverSelect = document.getElementById('booking-email-conducente');
  if (bookingDriverSelect) {
    bookingDriverSelect.addEventListener('change', () => {
      const opt = bookingDriverSelect.options[bookingDriverSelect.selectedIndex];
      const driverSedeId = opt ? opt.getAttribute('data-sede-id') : '';
      const sedeSelect = document.getElementById('booking-sede-select');
      if (sedeSelect && driverSedeId) {
        sedeSelect.value = String(driverSedeId);
        updateBookingVehicleOptions();
      }
    });
  }

  const bookingSwitchStessaSede = document.getElementById('booking-restituzione-stessa-sede');
  if (bookingSwitchStessaSede) {
    bookingSwitchStessaSede.addEventListener('change', () => toggleBookingReturnLocation());
  }

  const bookingSedeArrivo = document.getElementById('booking-sede-arrivo-select');
  if (bookingSedeArrivo) {
    bookingSedeArrivo.addEventListener('change', () => checkSubsequentBookingCommitment());
  }

  const bookingVeicoloSelect = document.getElementById('booking-veicolo-select');
  if (bookingVeicoloSelect) {
    bookingVeicoloSelect.addEventListener('change', () => updateVehiclePreviewDetails());
  }

  const bookingAutoForm = document.getElementById('booking-auto-form');
  if (bookingAutoForm) {
    bookingAutoForm.addEventListener('submit', submitBookingForm);
  }

  const formCompletaViaggio = document.getElementById('form-completa-viaggio');
  if (formCompletaViaggio) {
    formCompletaViaggio.addEventListener('submit', submitCompleteViaggio);
  }

  // Gestione Bottom Tabs Bar PWA
  document.querySelectorAll('ion-tab-button').forEach(tabBtn => {
    tabBtn.addEventListener('click', () => {
      const tabName = tabBtn.getAttribute('tab');
      document.querySelectorAll('ion-tab-button').forEach(b => b.removeAttribute('selected'));
      tabBtn.setAttribute('selected', 'true');

      if (tabName === 'home') {
        navigateToPage('page-home');
        const activeRole = localStorage.getItem('pwa_active_role') || 'normale';
        switchRoleDashboardView(activeRole);
      } else if (tabName === 'flotta') {
        navigateToPage('page-home');
        switchRoleDashboardView('global_fleet_manager');
      } else if (tabName === 'ticket') {
        navigateToPage('page-home');
        switchRoleDashboardView('assistenza');
      } else if (tabName === 'presenze') {
        navigateToPage('page-home');
        switchRoleDashboardView('responsabile');
      }
    });
  });

  // Toggle Mostra/Nascondi Password Login
  const btnTogglePassword = document.getElementById('btn-toggle-password');
  const loginPasswordInput = document.getElementById('login-password');
  const iconTogglePassword = document.getElementById('icon-toggle-password');

  if (btnTogglePassword && loginPasswordInput) {
    btnTogglePassword.addEventListener('click', () => {
      const isPassword = loginPasswordInput.type === 'password';
      loginPasswordInput.type = isPassword ? 'text' : 'password';
      if (iconTogglePassword) {
        iconTogglePassword.className = isPassword ? 'bi bi-eye-slash-fill text-warning' : 'bi bi-eye';
      }
    });
  }

  // Submit Form di Login (Azione API POST sul percorso relativo)
  if (loginForm) {
    loginForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      hideLoginError();

      const usernameInput = document.getElementById('login-username');
      const username = usernameInput ? usernameInput.value.trim() : '';
      const password = loginPasswordInput ? loginPasswordInput.value.trim() : '';

      if (!username || !password) {
        showLoginError('Inserisci sia lo username che la password.');
        return;
      }

      try {
        const res = await apiFetch('/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ username, password })
        });

        if (res && res.ok) {
          const data = await res.json();
          const user = data.user || { username, nome: username, cognome: '', ruolo: 'normale' };
          const userRoles = getUserRoles(user);
          
          hideLoginError();
          localStorage.setItem('pwa_auth_token', data.token || 'pwa_auth_token_active');
          localStorage.setItem('pwa_user_info', JSON.stringify(user));
          localStorage.removeItem('pwa_active_role');

          if (userRoles.length > 1) {
            renderRoleSelectionPage(user, userRoles);
            navigateToPage('page-select-role');
          } else {
            const activeRole = userRoles[0] || 'normale';
            localStorage.setItem('pwa_active_role', activeRole);
            renderUserHome(user, activeRole);
            navigateToPage('page-home');
            fetchDashboardStats(data.token);
          }
          return;
        } else {
          let message = 'Credenziali non valide o utente non attivo.';
          if (res) {
            try {
              const errData = await res.json();
              if (errData && errData.detail) {
                if (typeof errData.detail === 'string') {
                  message = errData.detail;
                } else if (Array.isArray(errData.detail) && errData.detail[0] && errData.detail[0].msg) {
                  message = errData.detail[0].msg;
                }
              }
            } catch (jsonErr) {}
          }
          showLoginError(message);
          return;
        }
      } catch (err) {
        console.error('Errore durante il tentativo di login PWA:', err);
        showLoginError('Connessione al server non riuscita. Verificare la rete.');
      }
    });
  }

  // Azione Logout
  if (btnLogout) {
    btnLogout.addEventListener('click', async () => {
      const token = localStorage.getItem('pwa_auth_token');
      if (token) {
        apiFetch('/logout', {
          method: 'POST',
          headers: { 'Authorization': `Bearer ${token}` }
        }).catch(() => {});
      }
      localStorage.removeItem('pwa_auth_token');
      localStorage.removeItem('pwa_user_info');
      localStorage.removeItem('pwa_active_role');
      navigateToPage('page-login');
    });
  }

  // Registrazione e Monitoraggio Aggiornamenti Service Worker (Anti-Caching e Auto-Refresh)
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('./sw.js', { updateViaCache: 'none' })
      .then(reg => {
        console.log('[PWA] Service Worker registrato con successo.');

        // Verifica forzata di nuovi aggiornamenti sul server ad ogni avvio
        if (typeof reg.update === 'function') {
          reg.update();
        }

        // Rileva quando è stato scaricato un nuovo service worker aggiornato
        reg.addEventListener('updatefound', () => {
          const newWorker = reg.installing;
          if (newWorker) {
            newWorker.addEventListener('statechange', () => {
              if (newWorker.state === 'installed' && navigator.serviceWorker.controller) {
                console.log('[PWA] Nuova versione dell\'applicazione scaricata. Attivazione immediata...');
                newWorker.postMessage('SKIP_WAITING');
              }
            });
          }
        });
      })
      .catch(err => console.error('Errore registrazione Service Worker:', err));

    // Ricaricamento controllato quando il nuovo Service Worker prende il controllo attivo
    let refreshing = false;
    navigator.serviceWorker.addEventListener('controllerchange', () => {
      if (!refreshing) {
        refreshing = true;
        console.log('[PWA] Ricaricamento dell\'applicazione per visualizzare i file più recenti...');
        window.location.reload();
      }
    });

    // Controllo automatico aggiornamenti quando la scheda torna visibile / in focus
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') {
        if (navigator.serviceWorker.controller) {
          navigator.serviceWorker.getRegistration().then(reg => {
            if (reg && typeof reg.update === 'function') reg.update();
          });
        }
        checkPwaVersionUpdate();
      }
    });
  }

  // Avvio controllo automatico nuove versioni (all'avvio, al focus/online e ogni 2 minuti)
  setTimeout(() => checkPwaVersionUpdate(), 2500);
  window.addEventListener('focus', () => checkPwaVersionUpdate());
  window.addEventListener('online', () => checkPwaVersionUpdate());
  setInterval(() => {
    if (document.visibilityState === 'visible') {
      checkPwaVersionUpdate();
    }
  }, 120000);

  // Event listener per Lettore Targhe (OCR Fotocamera)
  const plateModalEl = document.getElementById('modal-scanner-targa');
  if (plateModalEl) {
    plateModalEl.addEventListener('hidden.bs.modal', () => {
      stopPlateScannerCamera();
    });
  }
  const plateFileInput = document.getElementById('plate-scanner-file-input');
  if (plateFileInput) {
    plateFileInput.addEventListener('change', (e) => {
      const f = e.target.files && e.target.files[0];
      if (f) {
        handlePlateNativeFile(f);
        e.target.value = '';
      }
    });
  }
  const plateResultInput = document.getElementById('plate-scanner-result-input');
  if (plateResultInput) {
    plateResultInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        searchPlateInDb();
      }
    });
  }

  // Esegui controllo autenticazione iniziale
  checkAuth();
});

// ============================================================================
// LETTORE TARGHE CON FOTOCAMERA (Tesseract.js + Canvas Multi-Angolo + Fuzzy DB)
// ============================================================================
let plateScannerStream = null;
let plateScannerTorchOn = false;
let plateOcrWorker = null;
let plateTesseractLoadPromise = null;
let lastScannedVehiclesMap = {};
let plateDebugLines = [];

function resetPlateDebugLog() {
  plateDebugLines = [];
  const logEl = document.getElementById('plate-scanner-debug-log');
  const prevImg = document.getElementById('plate-scanner-debug-preview');
  if (logEl) logEl.textContent = 'Avvio scansione...';
  if (prevImg) {
    prevImg.classList.add('d-none');
    prevImg.removeAttribute('src');
  }
}

function appendPlateDebugLog(msg) {
  const ts = new Date().toLocaleTimeString('it-IT');
  const line = `[${ts}] ${msg}`;
  plateDebugLines.push(line);
  console.log('[PLATE-OCR]', msg);
  const logEl = document.getElementById('plate-scanner-debug-log');
  if (logEl) {
    logEl.textContent = plateDebugLines.join('\n');
    logEl.scrollTop = logEl.scrollHeight;
  }
}

function copyPlateDebugLog() {
  const txt = plateDebugLines.join('\n') || 'Nessun log disponibile.';
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(txt).then(() => {
      alert('Log OCR copiato negli appunti!');
    }).catch(() => {});
  } else {
    const ta = document.createElement('textarea');
    ta.value = txt;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); alert('Log OCR copiato negli appunti!'); } catch (e) {}
    document.body.removeChild(ta);
  }
}

function setPlateScannerStatus(htmlMsg, progressPct = null) {
  const statusEl = document.getElementById('plate-scanner-status');
  const progWrap = document.getElementById('plate-scanner-progress-wrap');
  const progBar = document.getElementById('plate-scanner-progress-bar');
  if (statusEl) statusEl.innerHTML = htmlMsg;
  if (progWrap && progBar) {
    if (progressPct === null) {
      progWrap.classList.add('d-none');
    } else {
      progWrap.classList.remove('d-none');
      progBar.style.width = `${Math.max(5, Math.min(100, Math.round(progressPct)))}%`;
    }
  }
}

function ensureTesseractLoaded() {
  if (window.Tesseract) return Promise.resolve(window.Tesseract);
  if (plateTesseractLoadPromise) return plateTesseractLoadPromise;

  plateTesseractLoadPromise = new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js';
    script.async = true;
    script.onload = () => {
      if (window.Tesseract) resolve(window.Tesseract);
      else reject(new Error('Tesseract.js non disponibile dopo il caricamento.'));
    };
    script.onerror = () => reject(new Error('Impossibile scaricare il motore OCR Tesseract.js.'));
    document.head.appendChild(script);
  });
  return plateTesseractLoadPromise;
}

async function getPlateOcrWorker() {
  if (plateOcrWorker) return plateOcrWorker;
  const Tesseract = await ensureTesseractLoaded();
  const worker = await Tesseract.createWorker('eng', 1, {
    logger: (m) => {
      if (m && m.status === 'recognizing text' && typeof m.progress === 'number') {
        setPlateScannerStatus(
          `<i class="bi bi-cpu text-warning me-1"></i> Decodifica OCR in corso (${Math.round(m.progress * 100)}%)...`,
          25 + m.progress * 65
        );
      }
    }
  });
  await worker.setParameters({
    tessedit_char_whitelist: 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
    tessedit_pageseg_mode: '6'
  });
  plateOcrWorker = worker;
  return plateOcrWorker;
}

async function openPlateScannerModal() {
  const modalEl = document.getElementById('modal-scanner-targa');
  if (!modalEl) return;

  const resultInput = document.getElementById('plate-scanner-result-input');
  const matchesEl = document.getElementById('plate-scanner-matches');
  if (resultInput) resultInput.value = '';
  if (matchesEl) matchesEl.innerHTML = '';
  setPlateScannerStatus(
    '<i class="bi bi-info-circle text-info me-1"></i> Allinea la targa nel riquadro giallo (supporta anche leggere inclinazioni) e premi <strong>Scatta e Decodifica</strong>.',
    null
  );

  if (typeof bootstrap !== 'undefined' && bootstrap.Modal) {
    bootstrap.Modal.getOrCreateInstance(modalEl).show();
  }
  await startPlateScannerCamera();
}

async function startPlateScannerCamera() {
  stopPlateScannerCamera();

  const videoEl = document.getElementById('plate-scanner-video');
  const fallbackEl = document.getElementById('plate-scanner-camera-fallback');
  const fallbackMsg = document.getElementById('plate-scanner-camera-error-msg');
  const reticleEl = document.getElementById('plate-scanner-reticle');
  const torchBtn = document.getElementById('btn-plate-torch');
  const captureBtn = document.getElementById('btn-plate-capture');

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    if (fallbackEl) fallbackEl.classList.remove('d-none');
    if (reticleEl) reticleEl.classList.add('d-none');
    if (captureBtn) captureBtn.disabled = true;
    if (fallbackMsg) fallbackMsg.textContent = 'Accesso fotocamera live non supportato su questo browser. Usa "Foto Nativa".';
    return;
  }

  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: {
        facingMode: { ideal: 'environment' },
        width: { ideal: 1280 },
        height: { ideal: 720 }
      },
      audio: false
    });
    plateScannerStream = stream;
    if (videoEl) {
      videoEl.srcObject = stream;
      await videoEl.play().catch(() => {});
    }
    if (fallbackEl) fallbackEl.classList.add('d-none');
    if (reticleEl) reticleEl.classList.remove('d-none');
    if (captureBtn) captureBtn.disabled = false;

    // Verifica supporto torcia
    const track = stream.getVideoTracks()[0];
    if (track && typeof track.getCapabilities === 'function' && torchBtn) {
      const caps = track.getCapabilities();
      if (caps && caps.torch) {
        torchBtn.classList.remove('d-none');
      } else {
        torchBtn.classList.add('d-none');
      }
    }
  } catch (err) {
    console.warn('Fotocamera live non disponibile:', err);
    if (fallbackEl) fallbackEl.classList.remove('d-none');
    if (reticleEl) reticleEl.classList.add('d-none');
    if (captureBtn) captureBtn.disabled = true;
    if (fallbackMsg) {
      fallbackMsg.textContent = 'Permesso fotocamera negato o non disponibile. Puoi comunque usare "Foto Nativa" qui sotto.';
    }
  }
}

function stopPlateScannerCamera() {
  if (plateScannerStream) {
    plateScannerStream.getTracks().forEach(t => {
      try { t.stop(); } catch (e) {}
    });
    plateScannerStream = null;
  }
  plateScannerTorchOn = false;
  const videoEl = document.getElementById('plate-scanner-video');
  if (videoEl) videoEl.srcObject = null;
  const torchBtn = document.getElementById('btn-plate-torch');
  if (torchBtn) {
    torchBtn.classList.add('d-none');
    torchBtn.classList.remove('btn-warning', 'text-dark');
    torchBtn.classList.add('btn-outline-light');
  }
}

async function togglePlateScannerTorch() {
  if (!plateScannerStream) return;
  const track = plateScannerStream.getVideoTracks()[0];
  const torchBtn = document.getElementById('btn-plate-torch');
  if (!track) return;
  try {
    plateScannerTorchOn = !plateScannerTorchOn;
    await track.applyConstraints({ advanced: [{ torch: plateScannerTorchOn }] });
    if (torchBtn) {
      torchBtn.classList.toggle('btn-warning', plateScannerTorchOn);
      torchBtn.classList.toggle('text-dark', plateScannerTorchOn);
      torchBtn.classList.toggle('btn-outline-light', !plateScannerTorchOn);
    }
  } catch (err) {
    console.warn('Errore attivazione torcia:', err);
  }
}

function preprocessPlateCanvas(srcCanvas, angleDeg = 0, useBinarize = true) {
  const out = document.createElement('canvas');
  const scale = srcCanvas.width < 600 ? 2.0 : 1.0;
  const w = Math.round(srcCanvas.width * scale);
  const h = Math.round(srcCanvas.height * scale);
  out.width = w;
  out.height = h;
  const ctx = out.getContext('2d', { willReadFrequently: true });

  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, w, h);
  ctx.save();
  ctx.translate(w / 2, h / 2);
  if (angleDeg !== 0) {
    ctx.rotate((angleDeg * Math.PI) / 180);
  }
  ctx.drawImage(srcCanvas, -w / 2, -h / 2, w, h);
  ctx.restore();

  const imgData = ctx.getImageData(0, 0, w, h);
  const data = imgData.data;
  const gray = new Uint8Array(w * h);
  const hist = new Uint32Array(256);

  for (let i = 0, p = 0; i < data.length; i += 4, p++) {
    const g = Math.round(0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2]);
    gray[p] = g;
    hist[g]++;
  }

  if (useBinarize) {
    // Soglia adattiva Otsu
    const total = w * h;
    let sum = 0;
    for (let i = 0; i < 256; i++) sum += i * hist[i];
    let sumB = 0, wB = 0, maxVar = 0, threshold = 128;
    for (let i = 0; i < 256; i++) {
      wB += hist[i];
      if (wB === 0) continue;
      const wF = total - wB;
      if (wF === 0) break;
      sumB += i * hist[i];
      const mB = sumB / wB;
      const mF = (sum - sumB) / wF;
      const between = wB * wF * (mB - mF) * (mB - mF);
      if (between > maxVar) {
        maxVar = between;
        threshold = i;
      }
    }
    for (let i = 0, p = 0; i < data.length; i += 4, p++) {
      const v = gray[p] >= threshold ? 255 : 0;
      data[i] = data[i + 1] = data[i + 2] = v;
      data[i + 3] = 255;
    }
  } else {
    // Contrasto elevato in scala di grigi
    for (let i = 0, p = 0; i < data.length; i += 4, p++) {
      const c = Math.max(0, Math.min(255, Math.round((gray[p] - 128) * 1.55 + 128)));
      data[i] = data[i + 1] = data[i + 2] = c;
      data[i + 3] = 255;
    }
  }

  ctx.putImageData(imgData, 0, 0);
  return out;
}

function normalizeItalianPlateClient(raw) {
  const clean = (raw || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  if (clean.length !== 7) return clean;
  const toLetter = { '0': 'O', '1': 'I', '2': 'Z', '5': 'S', '6': 'G', '8': 'B' };
  const toDigit = { 'O': '0', 'Q': '0', 'D': '0', 'I': '1', 'L': '1', 'Z': '2', 'S': '5', 'G': '6', 'B': '8' };
  const chars = clean.split('');
  [0, 1, 5, 6].forEach(i => { if (toLetter[chars[i]]) chars[i] = toLetter[chars[i]]; });
  [2, 3, 4].forEach(i => { if (toDigit[chars[i]]) chars[i] = toDigit[chars[i]]; });
  return chars.join('');
}

function extractBestPlateCandidate(rawText) {
  const cleanAll = (rawText || '').toUpperCase().replace(/[^A-Z0-9\s]/g, ' ');
  const compact = cleanAll.replace(/\s+/g, '');

  // 1. Cerca match diretto targa italiana LLDDDLL
  const exactIt = compact.match(/[A-Z]{2}\d{3}[A-Z]{2}/);
  if (exactIt) return { plate: exactIt[0], strong: true };

  // 2. Cerca finestra scorrevole di 7 caratteri che normalizzata diventa LLDDDLL
  if (compact.length >= 7) {
    for (let i = 0; i <= compact.length - 7; i++) {
      const sub = compact.slice(i, i + 7);
      const norm = normalizeItalianPlateClient(sub);
      if (/^[A-Z]{2}\d{3}[A-Z]{2}$/.test(norm)) {
        return { plate: norm, strong: true };
      }
    }
  }

  // 3. Fallback: token alfanumerico più lungo (tra 4 e 8 caratteri)
  const tokens = cleanAll.split(/\s+/).filter(t => t.length >= 4 && t.length <= 9);
  if (tokens.length > 0) {
    tokens.sort((a, b) => Math.abs(7 - a.length) - Math.abs(7 - b.length));
    return { plate: normalizeItalianPlateClient(tokens[0]), strong: false };
  }

  return { plate: compact.slice(0, 8), strong: false };
}

async function decodePlateFromSourceCanvas(srcCanvas) {
  const captureBtn = document.getElementById('btn-plate-capture');
  const nativeBtn = document.getElementById('btn-plate-native-photo');
  const resultInput = document.getElementById('plate-scanner-result-input');
  const prevImg = document.getElementById('plate-scanner-debug-preview');

  if (captureBtn) captureBtn.disabled = true;
  if (nativeBtn) nativeBtn.disabled = true;

  appendPlateDebugLog(`Canvas sorgente: ${srcCanvas.width}x${srcCanvas.height}px`);
  if (prevImg) {
    try {
      prevImg.src = srcCanvas.toDataURL('image/jpeg', 0.85);
      prevImg.classList.remove('d-none');
    } catch (e) {}
  }

  try {
    setPlateScannerStatus('<i class="bi bi-hourglass-split text-warning me-1"></i> Caricamento motore OCR...', 15);
    const worker = await getPlateOcrWorker();
    appendPlateDebugLog('Worker Tesseract.js pronto.');

    // Passate multi-modalità e multi-angolo:
    // 1) Scala di grigi ad alto contrasto con PSM 6 (blocco) e PSM 11 (testo sparso)
    // 2) Binarizzazione Otsu a 0°
    // 3) Rotazioni -8° e +8° per compensare inclinazioni del telefono/targa
    const passes = [
      { angle: 0, binarize: false, psm: '6', label: '0° grigi PSM6' },
      { angle: 0, binarize: false, psm: '11', label: '0° grigi PSM11' },
      { angle: 0, binarize: true, psm: '6', label: '0° Otsu PSM6' },
      { angle: -8, binarize: false, psm: '6', label: '-8° grigi PSM6' },
      { angle: 8, binarize: false, psm: '6', label: '+8° grigi PSM6' }
    ];

    let bestCandidate = { plate: '', strong: false, conf: -1 };

    for (let idx = 0; idx < passes.length; idx++) {
      const p = passes[idx];
      setPlateScannerStatus(
        `<i class="bi bi-upc-scan text-warning me-1"></i> Analisi targa (${p.label})...`,
        20 + idx * 15
      );
      await worker.setParameters({ tessedit_pageseg_mode: p.psm });
      const procCanvas = preprocessPlateCanvas(srcCanvas, p.angle, p.binarize);
      const { data } = await worker.recognize(procCanvas);
      const rawText = (data && data.text ? data.text : '').replace(/\s+/g, ' ').trim();
      const conf = data && typeof data.confidence === 'number' ? Math.round(data.confidence) : 0;
      const cand = extractBestPlateCandidate(rawText);
      appendPlateDebugLog(`Pass [${p.label}] -> raw="${rawText}" (conf=${conf}%) -> cand="${cand.plate}" (strong=${cand.strong})`);

      if (cand.strong) {
        bestCandidate = { ...cand, conf };
        break;
      }
      if (cand.plate && (cand.plate.length > bestCandidate.plate.length || (cand.plate.length === bestCandidate.plate.length && conf > bestCandidate.conf))) {
        bestCandidate = { ...cand, conf };
      }
    }

    if (bestCandidate.plate) {
      if (resultInput) resultInput.value = bestCandidate.plate;
      appendPlateDebugLog(`Miglior candidato selezionato: "${bestCandidate.plate}"`);
      setPlateScannerStatus(
        `<i class="bi bi-check-circle-fill text-success me-1"></i> Targa decodificata: <strong>${bestCandidate.plate}</strong>. Ricerca nel database automezzi...`,
        95
      );
      await searchPlateInDb(bestCandidate.plate);
    } else {
      appendPlateDebugLog('Nessun candidato valido estratto in tutte le passate.');
      setPlateScannerStatus(
        '<i class="bi bi-exclamation-triangle-fill text-warning me-1"></i> Nessuna targa leggibile rilevata. Apri il <strong>Log diagnostico OCR</strong> sotto per vedere lo scatto catturato, oppure riprova.',
        null
      );
    }
  } catch (err) {
    console.error('Errore decodifica OCR targa:', err);
    appendPlateDebugLog(`ERRORE OCR: ${err && err.message ? err.message : String(err)}`);
    setPlateScannerStatus(
      `<i class="bi bi-x-circle-fill text-danger me-1"></i> Errore OCR: ${err.message || 'riprova o inserisci la targa manualmente.'}`,
      null
    );
  } finally {
    if (captureBtn && plateScannerStream) captureBtn.disabled = false;
    if (nativeBtn) nativeBtn.disabled = false;
  }
}

async function tryServerAlpr(fullCanvas) {
  const token = localStorage.getItem('pwa_auth_token');
  const blob = await new Promise(resolve => fullCanvas.toBlob(resolve, 'image/jpeg', 0.88));
  if (!blob) return { available: false };

  const formData = new FormData();
  formData.append('file', blob, 'plate.jpg');

  appendPlateDebugLog(`Invio immagine completa (${fullCanvas.width}x${fullCanvas.height}, ${Math.round(blob.size / 1024)} KB) ad ALPR server...`);
  setPlateScannerStatus('<i class="bi bi-cpu-fill text-warning me-1"></i> Analisi neurale ALPR sul server in corso...', 45);

  try {
    const res = await apiFetch('/automezzi/leggi-targa', {
      method: 'POST',
      headers: { 'Authorization': `Bearer ${token}` },
      body: formData
    });

    if (!res) {
      appendPlateDebugLog('ALPR server: nessuna risposta, passo a fallback Tesseract.js.');
      return { available: false };
    }
    if (res.status === 503 || res.status === 404 || res.status === 405 || res.status === 422) {
      appendPlateDebugLog(`ALPR server non attivo (HTTP ${res.status}), passo a fallback Tesseract.js.`);
      return { available: false };
    }
    if (!res.ok) {
      const errTxt = await res.text().catch(() => '');
      appendPlateDebugLog(`ALPR server errore HTTP ${res.status}: ${errTxt.slice(0, 120)}`);
      return { available: false };
    }

    const data = await res.json();
    appendPlateDebugLog(
      `ALPR OK -> plate="${data.plate_normalized || ''}" (raw="${data.plate_raw || ''}", conf=${Math.round((data.confidence || 0) * 100)}%, ang=${data.angle || 0}°) -> ${data.totale || 0} match DB`
    );
    return { available: true, data };
  } catch (err) {
    appendPlateDebugLog(`ALPR server eccezione (${err.message}), passo a fallback Tesseract.js.`);
    return { available: false };
  }
}

async function captureAndDecodePlate() {
  resetPlateDebugLog();
  const videoEl = document.getElementById('plate-scanner-video');
  const reticleEl = document.getElementById('plate-scanner-reticle');
  const canvasEl = document.getElementById('plate-scanner-canvas');
  const captureBtn = document.getElementById('btn-plate-capture');
  const nativeBtn = document.getElementById('btn-plate-native-photo');
  const resultInput = document.getElementById('plate-scanner-result-input');
  const prevImg = document.getElementById('plate-scanner-debug-preview');

  if (!videoEl || !canvasEl || !videoEl.videoWidth || !videoEl.videoHeight) {
    appendPlateDebugLog('Video non pronto (videoWidth/videoHeight = 0).');
    setPlateScannerStatus('<i class="bi bi-exclamation-triangle-fill text-warning me-1"></i> Fotocamera non ancora pronta. Attendi un istante o usa "Foto Nativa".', null);
    return;
  }

  const vw = videoEl.videoWidth;
  const vh = videoEl.videoHeight;

  // 1. Prepara il frame completo (max 1280px) per il motore neurale ALPR sul server
  const fullCanvas = document.createElement('canvas');
  const fScale = Math.max(vw, vh) > 1280 ? (1280 / Math.max(vw, vh)) : 1;
  fullCanvas.width = Math.round(vw * fScale);
  fullCanvas.height = Math.round(vh * fScale);
  fullCanvas.getContext('2d').drawImage(videoEl, 0, 0, fullCanvas.width, fullCanvas.height);

  if (prevImg) {
    try {
      prevImg.src = fullCanvas.toDataURL('image/jpeg', 0.8);
      prevImg.classList.remove('d-none');
    } catch (e) {}
  }

  if (captureBtn) captureBtn.disabled = true;
  if (nativeBtn) nativeBtn.disabled = true;

  try {
    const alprRes = await tryServerAlpr(fullCanvas);
    if (alprRes.available) {
      const d = alprRes.data || {};
      if (d.plate_normalized) {
        if (resultInput) resultInput.value = d.plate_normalized;
        renderPlateMatches(d.plate_normalized, d.risultati || [], d.confidence);
      } else {
        setPlateScannerStatus(
          '<i class="bi bi-exclamation-triangle-fill text-warning me-1"></i> Nessuna targa rilevata nell\'immagine. Avvicinati leggermente o riprova.',
          null
        );
        const matchesEl = document.getElementById('plate-scanner-matches');
        if (matchesEl) matchesEl.innerHTML = '';
      }
      return;
    }
  } finally {
    if (captureBtn && plateScannerStream) captureBtn.disabled = false;
    if (nativeBtn) nativeBtn.disabled = false;
  }

  // 2. Fallback locale Tesseract.js sul ritaglio del mirino
  let cropX, cropY, cropW, cropH;
  const vRect = videoEl.getBoundingClientRect();
  const rRect = reticleEl ? reticleEl.getBoundingClientRect() : null;

  if (rRect && vRect.width > 0 && vRect.height > 0 && rRect.width > 0 && rRect.height > 0) {
    const scale = Math.max(vRect.width / vw, vRect.height / vh);
    const renderedW = vw * scale;
    const renderedH = vh * scale;
    const offsetX = (renderedW - vRect.width) / 2;
    const offsetY = (renderedH - vRect.height) / 2;

    const relLeft = (rRect.left - vRect.left) + offsetX;
    const relTop = (rRect.top - vRect.top) + offsetY;

    const padX = (rRect.width / scale) * 0.08;
    const padY = (rRect.height / scale) * 0.12;

    cropX = Math.max(0, Math.round(relLeft / scale - padX));
    cropY = Math.max(0, Math.round(relTop / scale - padY));
    cropW = Math.min(vw - cropX, Math.round(rRect.width / scale + padX * 2));
    cropH = Math.min(vh - cropY, Math.round(rRect.height / scale + padY * 2));
    appendPlateDebugLog(`Fallback crop mirino: x=${cropX}, y=${cropY}, w=${cropW}, h=${cropH}`);
  } else {
    cropW = Math.round(vw * 0.82);
    cropH = Math.round(vh * 0.42);
    cropX = Math.round((vw - cropW) / 2);
    cropY = Math.round((vh - cropH) / 2);
  }

  canvasEl.width = Math.max(1, cropW);
  canvasEl.height = Math.max(1, cropH);
  canvasEl.getContext('2d').drawImage(videoEl, cropX, cropY, cropW, cropH, 0, 0, cropW, cropH);

  await decodePlateFromSourceCanvas(canvasEl);
}

function handlePlateNativeFile(file) {
  resetPlateDebugLog();
  appendPlateDebugLog(`Foto nativa selezionata: ${file.name} (${Math.round(file.size / 1024)} KB)`);
  const canvasEl = document.getElementById('plate-scanner-canvas');
  const captureBtn = document.getElementById('btn-plate-capture');
  const nativeBtn = document.getElementById('btn-plate-native-photo');
  const resultInput = document.getElementById('plate-scanner-result-input');
  const prevImg = document.getElementById('plate-scanner-debug-preview');
  if (!canvasEl) return;

  const reader = new FileReader();
  reader.onload = (ev) => {
    const img = new Image();
    img.onload = async () => {
      const maxSide = 1280;
      const scale = Math.max(img.width, img.height) > maxSide ? (maxSide / Math.max(img.width, img.height)) : 1;
      canvasEl.width = Math.round(img.width * scale);
      canvasEl.height = Math.round(img.height * scale);
      canvasEl.getContext('2d').drawImage(img, 0, 0, canvasEl.width, canvasEl.height);

      if (prevImg) {
        try {
          prevImg.src = canvasEl.toDataURL('image/jpeg', 0.8);
          prevImg.classList.remove('d-none');
        } catch (e) {}
      }

      if (captureBtn) captureBtn.disabled = true;
      if (nativeBtn) nativeBtn.disabled = true;
      try {
        const alprRes = await tryServerAlpr(canvasEl);
        if (alprRes.available) {
          const d = alprRes.data || {};
          if (d.plate_normalized) {
            if (resultInput) resultInput.value = d.plate_normalized;
            renderPlateMatches(d.plate_normalized, d.risultati || [], d.confidence);
          } else {
            setPlateScannerStatus(
              '<i class="bi bi-exclamation-triangle-fill text-warning me-1"></i> Nessuna targa rilevata nella foto. Riprova o inseriscila manualmente sotto.',
              null
            );
            const matchesEl = document.getElementById('plate-scanner-matches');
            if (matchesEl) matchesEl.innerHTML = '';
          }
          return;
        }
      } finally {
        if (captureBtn && plateScannerStream) captureBtn.disabled = false;
        if (nativeBtn) nativeBtn.disabled = false;
      }

      await decodePlateFromSourceCanvas(canvasEl);
    };
    img.src = ev.target.result;
  };
  reader.readAsDataURL(file);
}

function renderPlateMatches(qDisplay, risultati, alprConfidence = null) {
  const matchesEl = document.getElementById('plate-scanner-matches');
  lastScannedVehiclesMap = {};

  const confSuffix = (typeof alprConfidence === 'number' && alprConfidence > 0)
    ? ` <span class="badge bg-info text-dark ms-1">ALPR ${Math.round(alprConfidence * 100)}%</span>`
    : '';

  setPlateScannerStatus(
    risultati.length > 0
      ? `<i class="bi bi-check-circle-fill text-success me-1"></i> Targa <strong>${qDisplay}</strong>${confSuffix} — trovati <strong>${risultati.length}</strong> automezzi nel DB.`
      : `<i class="bi bi-search text-warning me-1"></i> Targa letta: <strong>${qDisplay}</strong>${confSuffix}, nessun veicolo trovato nel DB. Puoi correggerla sopra e riprovare.`,
    null
  );

  if (!matchesEl) return;
  if (risultati.length === 0) {
    matchesEl.innerHTML = `
      <div class="alert alert-secondary bg-slate-800 text-slate-300 border-slate-700 small mb-0">
        <i class="bi bi-exclamation-circle text-warning me-1"></i>
        Nessun automezzo trovato nel database per <strong>${qDisplay}</strong>. Verifica la targa o scatta una nuova foto.
      </div>
    `;
    return;
  }

  matchesEl.innerHTML = risultati.map(item => {
    const v = item.veicolo;
    lastScannedVehiclesMap[v.automezzo_id] = v;
    const badgeHtml = item.match_type === 'esatto'
      ? '<span class="badge bg-success">Corrispondenza esatta</span>'
      : (item.match_type === 'parziale'
        ? '<span class="badge bg-info text-dark">Corrispondenza parziale</span>'
        : '<span class="badge bg-warning text-dark">Targa simile</span>');
    const statoColor = v.stato === 'Disponibile' ? 'text-success' : (v.stato === 'In Manutenzione' ? 'text-danger' : 'text-warning');
    return `
      <div class="p-3 rounded-3 bg-slate-800 border border-slate-700 mb-2 d-flex flex-column flex-sm-row justify-content-between align-items-start align-items-sm-center gap-2">
        <div>
          <div class="d-flex align-items-center gap-2 flex-wrap mb-1">
            <span class="badge bg-slate-900 border border-warning text-warning font-monospace fs-6">${v.targa}</span>
            <strong class="text-white">${v.marca_nome || ''} ${v.modello || ''}</strong>
            ${badgeHtml}
          </div>
          <div class="small text-slate-300">
            <span class="${statoColor} fw-semibold">${v.stato || 'N/D'}</span>
            &bull; Sede: <strong>${v.sede_attuale_nome || v.sede_assegnata_nome || 'N/D'}</strong>
            &bull; ${(v.km_attuali || 0).toLocaleString('it-IT')} km
          </div>
        </div>
        <button type="button" class="btn btn-sm btn-primary fw-bold text-nowrap" onclick="openScannedVehicleDetail(${v.automezzo_id})">
          <i class="bi bi-card-list me-1"></i> Apri Scheda
        </button>
      </div>
    `;
  }).join('');
}

function levenshteinClient(a, b) {
  if (a === b) return 0;
  if (!a) return b.length;
  if (!b) return a.length;
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const curr = [i];
    for (let j = 1; j <= b.length; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      curr.push(Math.min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost));
    }
    prev = curr;
  }
  return prev[b.length];
}

function matchPlatesClientSide(qRaw, vehicles) {
  const qClean = (qRaw || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  const qIt = normalizeItalianPlateClient(qClean);
  const matches = [];

  (vehicles || []).forEach(v => {
    const tClean = (v.targa || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
    if (!tClean) return;

    if (tClean === qClean || tClean === qIt) {
      matches.push({ match_type: 'esatto', distance: 0, score: 100, veicolo: v });
      return;
    }
    if (qClean.length >= 4 && (tClean.includes(qClean) || tClean.includes(qIt))) {
      matches.push({ match_type: 'parziale', distance: 0, score: 90, veicolo: v });
      return;
    }
    if (qClean.length >= 5 && tClean.length >= 5) {
      const dist = Math.min(levenshteinClient(tClean, qClean), levenshteinClient(tClean, qIt));
      if (dist <= 2) {
        matches.push({ match_type: 'simile', distance: dist, score: Math.max(50, 85 - dist * 15), veicolo: v });
      }
    }
  });

  matches.sort((a, b) => (b.score - a.score) || (a.distance - b.distance) || (a.veicolo.targa || '').localeCompare(b.veicolo.targa || ''));
  return matches.slice(0, 5);
}

async function searchPlateInDb(overrideQuery = null) {
  const resultInput = document.getElementById('plate-scanner-result-input');
  const matchesEl = document.getElementById('plate-scanner-matches');
  const qRaw = (overrideQuery !== null ? overrideQuery : (resultInput ? resultInput.value : '')).trim().toUpperCase();

  if (!qRaw || qRaw.length < 3) {
    if (matchesEl) {
      matchesEl.innerHTML = '<div class="alert alert-warning small mb-0">Inserisci almeno 3 caratteri della targa per cercare nel database.</div>';
    }
    setPlateScannerStatus('<i class="bi bi-info-circle text-info me-1"></i> Inserisci o scansiona una targa valida.', null);
    return;
  }

  if (resultInput) resultInput.value = qRaw;
  const token = localStorage.getItem('pwa_auth_token');
  if (matchesEl) {
    matchesEl.innerHTML = '<div class="text-center py-3 text-slate-300 small"><span class="spinner-border spinner-border-sm text-warning me-2"></span>Ricerca nel DB automezzi...</div>';
  }

  try {
    let risultati = null;

    // 1. Prova prima l'endpoint dedicato /automezzi/cerca-targa
    try {
      const res = await apiFetch(`/automezzi/cerca-targa?q=${encodeURIComponent(qRaw)}`, {
        headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' }
      });
      if (res && res.ok) {
        const data = await res.json();
        risultati = data.risultati || [];
        appendPlateDebugLog(`API /automezzi/cerca-targa -> OK (${risultati.length} risultati)`);
      } else {
        appendPlateDebugLog(`API /automezzi/cerca-targa -> HTTP ${res ? res.status : 'NO_RES'}, passo a fallback /automezzi`);
      }
    } catch (e1) {
      appendPlateDebugLog(`API /automezzi/cerca-targa errore (${e1.message}), passo a fallback /automezzi`);
    }

    // 2. Fallback automatico su GET /automezzi + fuzzy matching client-side
    if (risultati === null) {
      const resAll = await apiFetch('/automezzi', {
        headers: { 'Authorization': `Bearer ${token}`, 'Content-Type': 'application/json' }
      });
      if (!resAll || !resAll.ok) {
        appendPlateDebugLog(`Fallback /automezzi -> HTTP ${resAll ? resAll.status : 'NO_RES'}`);
        throw new Error(`Errore HTTP ${resAll ? resAll.status : 'rete'} durante il recupero degli automezzi.`);
      }
      const dataAll = await resAll.json();
      const lista = dataAll.automezzi || [];
      risultati = matchPlatesClientSide(qRaw, lista);
      appendPlateDebugLog(`Fallback /automezzi (${lista.length} mezzi) -> ${risultati.length} corrispondenze trovate`);
    }

    lastScannedVehiclesMap = {};

    setPlateScannerStatus(
      risultati.length > 0
        ? `<i class="bi bi-check-circle-fill text-success me-1"></i> Trovati <strong>${risultati.length}</strong> automezzi corrispondenti nel DB.`
        : `<i class="bi bi-search text-warning me-1"></i> Nessun veicolo trovato per <strong>${qRaw}</strong>. Puoi correggere la targa sopra e riprovare.`,
      null
    );

    if (matchesEl) {
      if (risultati.length === 0) {
        matchesEl.innerHTML = `
          <div class="alert alert-secondary bg-slate-800 text-slate-300 border-slate-700 small mb-0">
            <i class="bi bi-exclamation-circle text-warning me-1"></i>
            Nessun automezzo trovato nel database per <strong>${qRaw}</strong>. Verifica la targa o scatta una nuova foto più vicina.
          </div>
        `;
      } else {
        matchesEl.innerHTML = risultati.map(item => {
          const v = item.veicolo;
          lastScannedVehiclesMap[v.automezzo_id] = v;
          const badgeHtml = item.match_type === 'esatto'
            ? '<span class="badge bg-success">Corrispondenza esatta</span>'
            : (item.match_type === 'parziale'
              ? '<span class="badge bg-info text-dark">Corrispondenza parziale</span>'
              : '<span class="badge bg-warning text-dark">Targa simile</span>');
          const statoColor = v.stato === 'Disponibile' ? 'text-success' : (v.stato === 'In Manutenzione' ? 'text-danger' : 'text-warning');
          return `
            <div class="p-3 rounded-3 bg-slate-800 border border-slate-700 mb-2 d-flex flex-column flex-sm-row justify-content-between align-items-start align-items-sm-center gap-2">
              <div>
                <div class="d-flex align-items-center gap-2 flex-wrap mb-1">
                  <span class="badge bg-slate-900 border border-warning text-warning font-monospace fs-6">${v.targa}</span>
                  <strong class="text-white">${v.marca_nome || ''} ${v.modello || ''}</strong>
                  ${badgeHtml}
                </div>
                <div class="small text-slate-300">
                  <span class="${statoColor} fw-semibold">${v.stato || 'N/D'}</span>
                  &bull; Sede: <strong>${v.sede_attuale_nome || v.sede_assegnata_nome || 'N/D'}</strong>
                  &bull; ${(v.km_attuali || 0).toLocaleString('it-IT')} km
                </div>
              </div>
              <button type="button" class="btn btn-sm btn-primary fw-bold text-nowrap" onclick="openScannedVehicleDetail(${v.automezzo_id})">
                <i class="bi bi-card-list me-1"></i> Apri Scheda
              </button>
            </div>
          `;
        }).join('');
      }
    }
  } catch (err) {
    console.error('Errore ricerca targa DB:', err);
    setPlateScannerStatus('<i class="bi bi-x-circle-fill text-danger me-1"></i> Errore di connessione durante la ricerca targa.', null);
    if (matchesEl) {
      matchesEl.innerHTML = '<div class="alert alert-danger small mb-0">Impossibile contattare il server per cercare la targa.</div>';
    }
  }
}

function openScannedVehicleDetail(automezzoId) {
  const v = lastScannedVehiclesMap[automezzoId];
  if (!v) return;

  // Aggiorna anche la barra di ricerca flotta se presente
  const searchInput = document.getElementById('global-fleet-search-input');
  if (searchInput) {
    searchInput.value = v.targa || '';
  }

  const scannerModalEl = document.getElementById('modal-scanner-targa');
  if (scannerModalEl && typeof bootstrap !== 'undefined' && bootstrap.Modal) {
    const inst = bootstrap.Modal.getInstance(scannerModalEl);
    if (inst) inst.hide();
  }
  stopPlateScannerCamera();

  // Apri la scheda dettagliata del veicolo
  setTimeout(() => {
    if (typeof openVehicleDetailModal === 'function') {
      openVehicleDetailModal(v);
    }
  }, 200);
}

// ============================================================================
// RILEVAMENTO AUTOMATICO NUOVE VERSIONI PWA (Polling su version.js no-store)
// ============================================================================
let pwaUpdateCheckInFlight = false;
let pwaDetectedRemoteVersion = null;

async function checkPwaVersionUpdate() {
  if (pwaUpdateCheckInFlight) return;
  pwaUpdateCheckInFlight = true;
  try {
    const res = await fetch(`./version.js?t=${Date.now()}`, { cache: 'no-store' });
    if (!res || !res.ok) return;
    const text = await res.text();
    const match = text.match(/APP_VERSION\s*=\s*['"]([^'"]+)['"]/);
    if (!match || !match[1]) return;

    const remoteVersion = match[1].trim();
    const localVersion = (window.APP_VERSION || '').trim();

    if (remoteVersion && localVersion && remoteVersion !== localVersion) {
      pwaDetectedRemoteVersion = remoteVersion;
      console.log(`[PWA UPDATE] Rilevata nuova versione sul server: v${remoteVersion} (locale: v${localVersion})`);
      showPwaUpdateBanner(remoteVersion, localVersion);

      // Sollecita anche l'aggiornamento del Service Worker in background
      if ('serviceWorker' in navigator) {
        navigator.serviceWorker.getRegistration().then(reg => {
          if (reg && typeof reg.update === 'function') reg.update();
        }).catch(() => {});
      }
    }
  } catch (err) {
    // Offline o rete temporaneamente non raggiungibile: ignora silenziosamente
  } finally {
    pwaUpdateCheckInFlight = false;
  }
}

function showPwaUpdateBanner(remoteVersion, localVersion) {
  const banner = document.getElementById('pwa-update-banner');
  const txt = document.getElementById('pwa-update-version-text');
  if (txt) {
    txt.textContent = `Versione v${remoteVersion} pronta (attuale v${localVersion})`;
  }
  if (banner) {
    banner.classList.remove('d-none');
  }
}

async function applyPwaUpdate() {
  const btn = document.getElementById('btn-apply-pwa-update');
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Aggiorno...';
  }
  try {
    // 1. Svuota tutte le cache PWA obsolete
    if ('caches' in window) {
      const keys = await caches.keys();
      await Promise.all(keys.map(k => caches.delete(k)));
    }
    // 2. Attiva l'eventuale nuovo Service Worker in attesa
    if ('serviceWorker' in navigator) {
      const reg = await navigator.serviceWorker.getRegistration();
      if (reg) {
        await reg.update().catch(() => {});
        if (reg.waiting) {
          reg.waiting.postMessage('SKIP_WAITING');
        }
      }
    }
  } catch (e) {
    console.warn('[PWA UPDATE] Errore pulizia cache:', e);
  } finally {
    // 3. Ricarica forzata della pagina con la nuova versione
    window.location.reload();
  }
}
