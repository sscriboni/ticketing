# Guida al Servizio di Reperibilità H24

## 1. Introduzione

Il modulo **Reperibilità H24** consente di configurare, pianificare e pubblicare in modo trasparente i turni di reperibilità fuori orario di servizio (serali, notturni, fine settimana e festivi) per i reparti e i servizi aziendali che richiedono continuità operativa.

Il sistema integra in un unico flusso:
* la configurazione di **reparti**, **servizi coperti** e **fasce orarie**;
* la gestione degli operatori abilitati (**`Reperibile`**) e dei coordinatori dedicati (**`Rep_Admin`**);
* la pubblicazione di **avvisi operativi** con meccanismo di presa visione obbligatoria;
* le pagine informative in tempo reale (banner in Home Page e pagina dedicata `/info-reperibilita`);
* le notifiche email automatiche ai reperibili in caso di apertura di un ticket durante la fascia di reperibilità.

---

## 2. Come Attivare la Reperibilità su Reparti e Servizi

L'attivazione avviene in due passaggi gerarchici riservati agli **Amministratori**:

### A. Attivazione sul Reparto
1. Accedere a **Amministrazione &rarr; Reparti** (`/admin/reparti`).
2. Creare un nuovo reparto oppure cliccare su **Modifica** in corrispondenza del reparto desiderato (`/admin/reparti/{id}/edit`).
3. Spuntare l'opzione **Reperibilità H24** (`reperibilita_h24`).
4. Salvare la configurazione.

> **Nota:** l'attivazione sul reparto è il prerequisito necessario per poter configurare gli orari dei turni, abilitare i singoli servizi del reparto e visualizzare il reparto nel calendario di reperibilità (`/reperibilita`) e nella pagina informativa (`/info-reperibilita`).

### B. Attivazione sui Servizi
1. Accedere a **Amministrazione &rarr; Servizi** (`/admin/servizi`).
2. Creare un nuovo servizio o modificare un servizio esistente (`/admin/servizi/{id}/edit`).
3. Selezionare il **Reparto** di appartenenza (che deve avere la reperibilità attiva).
4. Spuntare la casella **Reperibilità H24** (abilitata automaticamente solo se il reparto scelto prevede la reperibilità).
5. Salvare il servizio.

Solo i servizi contrassegnati con **Reperibilità H24** verranno elencati come servizi coperti nelle pagine pubbliche e attiveranno le notifiche di reperibilità all'apertura dei ticket.

---

## 3. Come Impostare gli Orari e i Turni

Gli orari di copertura vengono definiti nella pagina di modifica del reparto (**Amministrazione &rarr; Reparti &rarr; Modifica**):

1. **Orario di inizio giorni feriali** (predefinito: `18:00`): indica l'ora di avvio della reperibilità dal lunedì al venerdì.
2. **Orario di inizio giorni festivi** (predefinito: `08:00`): indica l'ora di avvio della reperibilità per sabato, domenica e festività nazionali.
3. **Configurazione dei singoli turni (Feriali e Festivi)**:
   * È possibile suddividere ogni giornata in uno o più turni consecutivi specificando **ordine del turno** (`Turno 1`, `Turno 2`, ...) e **durata in ore** (es. `6h` + `8h` nei feriali per coprire `18:00 - 08:00 (+1g)`, oppure `12h` + `12h` nei festivi per coprire `08:00 - 08:00 (+1g)`).
   * Il sistema gestisce automaticamente lo scollinamento oltre la mezzanotte (`+1g`), mantenendo attiva la sessione iniziata la sera precedente fino al termine dell'ultimo turno del mattino seguente.
4. **Giorni festivi**: vengono considerati festivi il sabato, la domenica e le festività nazionali presenti in anagrafica **Festività** (sono escluse le festività locali associate a un singolo comune).
5. **Note e Istruzioni di Reperibilità**: campo testuale opzionale sul reparto in cui inserire indicazioni operative (es. criteri di chiamata, urgenze ammesse, procedure di escalation). Le note vengono mostrate sia nel calendario operativo `/reperibilita` sia nella pagina informativa `/info-reperibilita`.

---

## 4. Associazione degli Utenti e Ruolo `Rep_Admin`

Gli operatori vengono abilitati alla reperibilità tramite i **Tag Operatori** nella sezione **Amministrazione &rarr; Operatori** (`/admin/operatori`):

### A. Associare gli operatori reperibili (Tag `Reperibile`)
1. Aprire **Amministrazione &rarr; Operatori** e modificare la scheda dell'operatore interessato.
2. Verificare che l'operatore appartenga al reparto corretto (o sia associato ai relativi servizi) e che il campo **Telefono** sia compilato correttamente: è il numero che verrà mostrato come contatto cliccabile (`tel:`) durante il turno.
3. Assegnare il tag **`Reperibile`**.

Un operatore con tag **`Reperibile`**:
* compare tra gli operatori selezionabili nella turnazione del reparto (`/reperibilita`);
* può **auto-assegnarsi** ai turni disponibili del mese nel calendario `/reperibilita` finché la pianificazione mensile è sbloccata;
* riceve le notifiche email `[REPERIBILITÀ]` quando viene aperto un ticket su un servizio H24 del proprio reparto durante gli orari di reperibilità.

### B. Chi è il `Rep_Admin`
Il **`Rep_Admin`** (*Amministratore gestione turni reperibilità*) è l'operatore delegato al coordinamento operativo del servizio di reperibilità, con privilegi equivalenti all'amministratore limitatamente a questo modulo (senza necessità di avere il ruolo globale `admin`).

In particolare, un utente con il tag **`Rep_Admin`** (oltre agli `admin` di sistema) può:
* **Assegnare o rimuovere qualsiasi operatore reperibile** su tutti i turni del calendario `/reperibilita`;
* **Bloccare o sbloccare la pianificazione mensile**: bloccando il mese si consolidano i turni impedendo modifiche o auto-assegnazioni da parte dei singoli reperibili;
* **Accedere alle Impostazioni Reperibilità** (**Presenze &rarr; Impostazioni Reperibilità**, `/admin/reperibilita/impostazioni`) per abilitare o disabilitare la visualizzazione del banner di reperibilità sulla Home Page pubblica;
* **Partecipare lui stesso ai turni**: il tag `Rep_Admin` include automaticamente anche tutte le facoltà del tag `Reperibile`.

---

## 5. Creazione e Gestione degli Avvisi per i Servizi in Reperibilità

È possibile pubblicare avvisi mirati relativi a manutenzioni programmate, guasti noti o comunicazioni urgenti sui servizi coperti da reperibilità:

1. Accedere alla sezione **Avvisi** (`/avvisi`).
2. Compilare il modulo di creazione selezionando il **Servizio** interessato: i servizi coperti da reperibilità sono facilmente riconoscibili nell'elenco dal contrassegno **`🌙 [H24 Reperibilità]`**.
3. Inserire **Titolo**, **Testo**, **Gravità** (`info`, `warning`, `danger`) ed eventualmente le date di validità (**Data Inizio** e **Data Fine**).

### Effetto degli avvisi sulla reperibilità
Quando esiste almeno un avviso attivo collegato a un servizio con `Reperibilità H24`:
* l'avviso viene evidenziato nella parte superiore della pagina `/info-reperibilita` e segnalato con un badge **"Avviso attivo"** accanto al servizio interessato;
* se in quel momento è in corso un turno di reperibilità, **l'utente viene obbligato a leggere gli avvisi e confermarne la presa visione** (spuntando la casella dedicata e cliccando sul pulsante di conferma) prima che vengano mostrati gli orari del turno e i riferimenti telefonici/email del reperibile. Questo evita chiamate improprie per disservizi già noti e comunicati.

---

## 6. Come Funzionano le Pagine con le Info Reperibilità

Il portale mette a disposizione diverse viste complementari per utenti finali e operatori:

### A. Pagina Informativa Dedicata (`/info-reperibilita`)
* **Accesso**: **pubblico** (senza necessità di login) e **autenticato** (per qualsiasi ruolo). È raggiungibile tramite il pulsante **Info Reperibilità** in Home Page e dal menu **Info &rarr; Info Reperibilità** (o direttamente dalla barra superiore per gli utenti non autenticati).
* **Contenuti sempre visibili**:
  * elenco completo di tutti i reparti con reperibilità H24 attiva;
  * per ogni reparto, gli **orari configurati** (sia per i **Giorni Feriali** sia per **Sabato, Domenica e Festivi**, con fascia complessiva e dettaglio dei singoli turni);
  * l'elenco dei **servizi coperti** da reperibilità (con eventuali descrizioni, note e badge di avviso attivo) e le **note operative** del reparto;
  * pulsante **Aggiorna** e funzione **Stampa** ottimizzata.
* **Comportamento durante un servizio di reperibilità attivo**:
  * in cima alla pagina compare la sezione **"Servizio di Reperibilità Attualmente in Corso"** con lo stato live;
  * vengono mostrati gli **orari del turno corrente** (`IN TURNO ADESSO`), il quadro completo delle fasce della sessione e i **riferimenti del reperibile** (nome completo, pulsante verde di chiamata rapida `tel:` ed eventuale indirizzo email);
  * se sono presenti **avvisi attivi** sui servizi coperti da reperibilità, i riferimenti del reperibile rimangono nascosti fino alla conferma esplicita di presa visione da parte dell'utente.
* **Comportamento in orario ordinario**: indica che nessun servizio di reperibilità è attualmente in corso, mantenendo comunque consultabili tutti i reparti, i servizi coperti e gli orari previsti.

### B. Banner Automatico sulla Home Page (`/`)
* **Accesso**: visibile automaticamente agli **utenti non autenticati** sulla Home Page pubblica quando l'impostazione `reperibilita_messaggi_home` è abilitata in **Impostazioni Reperibilità** (`/admin/reperibilita/impostazioni`).
* **Funzionamento**: appare solo nelle fasce orarie in cui almeno un reparto ha un turno di reperibilità attivo, mettendo in primo piano il reperibile di turno con pulsante di chiamata diretta, tutte le fasce orarie della sessione e i servizi coperti.

### C. Calendario Operativo Reperibilità (`/reperibilita`)
* **Accesso**: riservato agli **utenti autenticati** dal menu **Presenze &rarr; Reperibilità**.
* **Funzionamento**: permette di consultare la turnazione mensile per reparto, effettuare auto-assegnazioni (se `Reperibile` e mese sbloccato), gestire le assegnazioni e il blocco del mese (se `Rep_Admin` o `admin`), visualizzare il riepilogo ore/turni per operatore e stampare il prospetto mensile.

### D. Notifiche Email Automatiche all'Apertura di un Ticket
Quando un utente apre un nuovo ticket (`/new`) su un servizio con **Reperibilità H24** durante una fascia di reperibilità attiva, il sistema invia automaticamente una notifica email con oggetto **`[REPERIBILITÀ]`** agli operatori assegnati ai turni della sessione in corso e agli operatori del reparto con tag `Reperibile` / `Rep_Admin`.
