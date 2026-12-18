"""Siti sincronizzati con l'account Google, uguali all'app tk-ftp per telefono (lib/sincronizzazione.dart).

Dove: lo spazio riservato all'app (appDataFolder) del Google Drive dell'utente, progetto Google «tk-ftp»: tk-ftp non vede
gli altri file. Ogni dispositivo scrive il SUO file «siti-<dispositivo>.json» e legge quelli degli altri, così due
dispositivi non si cancellano a vicenda. Di ogni sito vale l'ultimo cambiamento («agg», millisecondi).

Formato 1 (identico sul telefono):
  {"app": "tk-ftp", "formato": 1, "dispositivo": "computer",
   "cifratura": {"iterazioni": 200000, "sale": B64, "controllo": B64} | null,
   "siti": [{"uid", "agg", "nome", "host", "porta", "protocollo", "accesso", "utente", "cartella_remota",
             "cartella_locale", "passivo", "note", "gruppo", "sito_web", "file_chiave", "pw"}],
   "gruppi": [...], "eliminati": {uid: agg}}
  protocollo: ftp | ftps | ftps-implicit | ftp-plain | sftp · accesso: normal | ask | key | anonymous
  pw = password cifrata con la parola di sincronizzazione, stesso schema del file condiviso (filezilla.py):
  PBKDF2-HMAC-SHA256 (sale del file, 200.000 giri) → AES-256-GCM, base64(nonce ‖ cifrato ‖ tag); "" = nessuna.
  Senza parola le password non partono: Google non vede mai una password in chiaro.

Lo stesso sito importato su due dispositivi (stesso indirizzo, porta, utente e protocollo) ha due uid diversi:
vince l'uid più piccolo, e il dispositivo con l'altro lo rinomina. Così tutti arrivano allo stesso elenco.

Accesso: client OAuth «Applicazione desktop» con PKCE e ritorno su 127.0.0.1 (il browser dell'utente), il codice di
aggiornamento (refresh token) nel portachiavi del sistema.
"""
import base64
import hashlib
import http.server
import json
import os
import secrets
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from tkftp import VERSION, vault
from tkftp.filezilla import CHECK_WORD, ITERATIONS, _derive, _open, _seal
from tkftp.sites import PROTOCOL_SHORT, Site, default_port, get_password, set_password
from tkftp.lingua import T

PERMESSO = "https://www.googleapis.com/auth/drive.appdata"
_API = "https://www.googleapis.com/drive/v3/files"
_INVIO = "https://www.googleapis.com/upload/drive/v3/files"
_AGENTE = f"tk-ftp/{VERSION} (computer)"
FORMATO = 1
PAROLA = "parola-sincronizzazione"   # voce del portachiavi
VOCE_GOOGLE = "google-drive"

PROTOCOLLI = ("ftp", "ftps", "ftps-implicit", "ftp-plain", "sftp")
ACCESSI = ("normal", "ask", "key", "anonymous")


def adesso():
    return int(time.time() * 1000)


def _credenziali_client():
    """ID e segreto del client desktop: entrano nel programma solo alla compilazione (tkftp/_oauth.py, fuori dal
    repository) o dalla variabile TKFTP_OAUTH nelle prove. Il segreto di un'app desktop non protegge niente da solo
    (Google lo sa): l'accesso lo dà l'utente nel suo browser."""
    try:
        from tkftp import _oauth
        return _oauth.CLIENT_ID, _oauth.CLIENT_SECRET
    except ImportError:
        pass
    v = os.environ.get("TKFTP_OAUTH", "")
    if v:
        try:
            j = json.load(open(v, encoding="utf-8")) if os.path.isfile(v) else json.loads(v)
            return j["client_id"], j["client_secret"]
        except Exception:
            pass
    return "", ""


def disponibile():
    return bool(_credenziali_client()[0])


def get_parola():
    try:
        return vault.get_secret(PAROLA) or ""
    except Exception:
        return ""


def set_parola(p):
    if p:
        vault.set_secret(PAROLA, p)
    else:
        try:
            vault.delete_secret(PAROLA)
        except Exception:
            pass


def _contesto_ssl():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


_SSL = _contesto_ssl()


class Frase(Exception):
    """Errore da mostrare così com'è all'utente (già scritto in italiano semplice)."""


class ErroreRete(Exception):
    """Internet assente o lento: si riprova più tardi."""


def _http(metodo, url, dati=None, intestazioni=None, tempo=60):
    req = urllib.request.Request(url, data=dati, method=metodo, headers={"User-Agent": _AGENTE, **(intestazioni or {})})
    try:
        with urllib.request.urlopen(req, timeout=tempo, context=_SSL) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, ssl.SSLError) as e:
        raise ErroreRete(str(e))


# ───────────────────────── accesso a Google ─────────────────────────

class AccessoGoogle:
    """Collegamento all'account Google: il refresh token sta nel portachiavi, la chiave del momento in memoria."""

    def __init__(self):
        self._chiave = None
        self._scade = 0
        self._lock = threading.Lock()

    def collegato(self):
        try:
            return bool(vault.get_secret(VOCE_GOOGLE))
        except Exception:
            return False

    def collega(self, apri_browser=webbrowser.open, annullato=lambda: False, attesa=300):
        """Apre il browser sulla pagina di Google e aspetta la risposta su 127.0.0.1. Ritorna l'email collegata."""
        cid, segreto = _credenziali_client()
        if not cid:
            raise Frase(T("Questa versione di tk-ftp non può collegarsi a Google."))
        verificatore = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
        sfida = base64.urlsafe_b64encode(hashlib.sha256(verificatore.encode()).digest()).rstrip(b"=").decode()
        stato = secrets.token_urlsafe(24)
        risposta = {}

        class Gestore(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                if "code" not in q and "error" not in q:
                    self.send_response(404)
                    self.end_headers()
                    return
                risposta.update({k: v[0] for k, v in q.items()})
                ok = "code" in q and q.get("state", [""])[0] == stato
                testo = (T("Account Google collegato a tk-ftp. Puoi chiudere questa scheda e tornare al programma.")
                         if ok else T("Collegamento annullato. Puoi chiudere questa scheda e tornare a tk-ftp."))
                pagina = (f"<!doctype html><meta charset='utf-8'><title>tk-ftp</title>"
                          f"<body style='font-family:Segoe UI,Arial,sans-serif;background:#0f172a;color:#fff;"
                          f"display:flex;align-items:center;justify-content:center;height:100vh;margin:0'>"
                          f"<div style='background:#1e293b;padding:32px 40px;border-radius:20px;max-width:440px;"
                          f"text-align:center'><div style='color:#E39A2E;font-weight:800;letter-spacing:2px;"
                          f"font-size:12px'>TK-FTP</div><p style='font-size:17px;line-height:1.5'>{testo}</p>"
                          f"</div></body>").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(pagina)))
                self.end_headers()
                self.wfile.write(pagina)

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Gestore)
        server.timeout = 0.5
        ritorno = f"http://127.0.0.1:{server.server_address[1]}"
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
            "client_id": cid, "redirect_uri": ritorno, "response_type": "code",
            "scope": f"{PERMESSO} openid email", "code_challenge": sfida, "code_challenge_method": "S256",
            "state": stato, "access_type": "offline", "prompt": "consent select_account"})
        try:
            if not apri_browser(url):
                raise Frase(T("Non riesco ad aprire il browser per collegare l'account Google."))
            fine = time.time() + attesa
            while not risposta and time.time() < fine and not annullato():
                server.handle_request()
        finally:
            server.server_close()
        if not risposta:
            raise Frase(T("Collegamento non completato: riprova."))
        if risposta.get("state") != stato or "code" not in risposta:
            raise Frase(T("Collegamento annullato."))
        stato_http, _, corpo = _http("POST", "https://oauth2.googleapis.com/token", urllib.parse.urlencode({
            "code": risposta["code"], "client_id": cid, "client_secret": segreto, "redirect_uri": ritorno,
            "grant_type": "authorization_code", "code_verifier": verificatore}).encode(),
            {"Content-Type": "application/x-www-form-urlencoded"})
        j = json.loads(corpo or b"{}")
        if stato_http != 200 or not j.get("refresh_token"):
            raise Frase(T("Google non ha dato l'accesso: riprova."))
        if PERMESSO not in j.get("scope", ""):
            raise Frase(T("Per sincronizzare serve il permesso su Google Drive: riprova e lascia la casella spuntata."))
        vault.set_secret(VOCE_GOOGLE, j["refresh_token"])
        with self._lock:
            self._chiave, self._scade = j["access_token"], time.time() + int(j.get("expires_in", 3600)) - 60
        return _email_da_id_token(j.get("id_token", ""))

    def scollega(self):
        tok = None
        try:
            tok = vault.get_secret(VOCE_GOOGLE)
        except Exception:
            pass
        if tok:
            try:
                _http("POST", "https://oauth2.googleapis.com/revoke", urllib.parse.urlencode({"token": tok}).encode(),
                      {"Content-Type": "application/x-www-form-urlencoded"}, tempo=15)
            except Exception:
                pass
        try:
            vault.delete_secret(VOCE_GOOGLE)
        except Exception:
            pass
        with self._lock:
            self._chiave, self._scade = None, 0

    def chiave(self, scaduta=None):
        """Chiave del momento, senza finestre. Lancia Frase se bisogna ricollegarsi."""
        with self._lock:
            if scaduta is not None and scaduta == self._chiave:
                self._chiave = None
            if self._chiave and time.time() < self._scade:
                return self._chiave
            try:
                tok = vault.get_secret(VOCE_GOOGLE)
            except Exception:
                tok = None
            if not tok:
                raise Frase(T("Ricollega l'account Google dalle Impostazioni."))
            cid, segreto = _credenziali_client()
            stato, _, corpo = _http("POST", "https://oauth2.googleapis.com/token", urllib.parse.urlencode({
                "refresh_token": tok, "client_id": cid, "client_secret": segreto,
                "grant_type": "refresh_token"}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
            j = json.loads(corpo or b"{}")
            if stato in (400, 401) and j.get("error") in ("invalid_grant", "unauthorized_client", "invalid_client"):
                raise Frase(T("Ricollega l'account Google dalle Impostazioni."))
            if stato != 200:
                raise ErroreRete(f"token {stato}")
            self._chiave, self._scade = j["access_token"], time.time() + int(j.get("expires_in", 3600)) - 60
            return self._chiave


def _email_da_id_token(t):
    try:
        corpo = t.split(".")[1]
        corpo += "=" * (-len(corpo) % 4)
        return json.loads(base64.urlsafe_b64decode(corpo)).get("email", "")
    except Exception:
        return ""


# ───────────────────────── Google Drive ─────────────────────────

class FileNuvola:
    def __init__(self, id, nome, cambiato):
        self.id, self.nome, self.cambiato = id, nome, cambiato


class Drive:
    """Lo spazio di tk-ftp su Google Drive (appDataFolder)."""

    def __init__(self, accesso):
        self.accesso = accesso
        self._chiave = None

    def _manda(self, metodo, url, dati=None, intestazioni=None, tempo=120):
        for volta in range(2):
            if self._chiave is None:
                self._chiave = self.accesso.chiave()
            stato, testa, corpo = _http(metodo, url, dati, {"Authorization": f"Bearer {self._chiave}",
                                                             **(intestazioni or {})}, tempo)
            if stato < 300:
                return testa, corpo
            if stato == 401 and volta == 0:
                self._chiave = self.accesso.chiave(scaduta=self._chiave)
                continue
            if b"storageQuotaExceeded" in (corpo or b""):
                raise Frase(T("Lo spazio su Google Drive è finito."))
            raise ErroreRete(f"Drive {stato}")

    def account(self):
        _, corpo = self._manda("GET", "https://www.googleapis.com/drive/v3/about?fields=user(emailAddress)")
        return (json.loads(corpo).get("user") or {}).get("emailAddress", "")

    def elenco(self):
        out, pagina = [], None
        while True:
            q = {"spaces": "appDataFolder", "pageSize": "1000", "fields": "nextPageToken,files(id,name,modifiedTime)"}
            if pagina:
                q["pageToken"] = pagina
            _, corpo = self._manda("GET", _API + "?" + urllib.parse.urlencode(q))
            j = json.loads(corpo)
            for f in j.get("files", []):
                out.append(FileNuvola(f["id"], f["name"], f.get("modifiedTime", "")))
            pagina = j.get("nextPageToken")
            if not pagina:
                return out

    def leggi(self, f):
        _, corpo = self._manda("GET", f"{_API}/{f.id}?alt=media")
        return corpo.decode("utf-8")

    def scrivi(self, nome, testo, esistente=None):
        dati = testo.encode("utf-8")
        url = f"{_INVIO}/{esistente.id}?uploadType=resumable" if esistente else f"{_INVIO}?uploadType=resumable"
        meta = {"name": nome}
        if esistente is None:
            meta["parents"] = ["appDataFolder"]
        testa, _ = self._manda("PATCH" if esistente else "POST", url, json.dumps(meta).encode(),
                               {"Content-Type": "application/json; charset=UTF-8",
                                "X-Upload-Content-Length": str(len(dati))})
        dove = testa.get("Location") or testa.get("location")
        if not dove:
            raise ErroreRete("Drive: invio non iniziato")
        self._manda("PUT", dove, dati, {"Content-Length": str(len(dati)), "Content-Type": "application/json"})

    def elimina(self, f):
        self._manda("DELETE", f"{_API}/{f.id}")


# ───────────────────────── conversione dei siti ─────────────────────────

def chiave_sito(host, porta, utente, protocollo):
    """Come Site.key() e chiaveSito() del telefono: lo stesso server con lo stesso utente."""
    return (str(host or "").strip().lower(), int(porta or 0), str(utente or "").strip(), PROTOCOL_SHORT.get(protocollo, ""))


def riga_da_sito(s, pw_cifrata):
    return {"uid": s.id, "agg": int(s.updated or 0), "nome": s.name, "host": s.host, "porta": int(s.port or 0),
            "protocollo": s.protocol, "accesso": s.logon, "utente": s.user, "cartella_remota": s.remote_dir,
            "cartella_locale": s.local_dir, "passivo": bool(s.passive), "note": s.notes, "gruppo": s.group,
            "sito_web": s.website, "file_chiave": s.keyfile, "pw": pw_cifrata}


def applica_riga(s, r):
    """Copia i campi di una riga arrivata su un Site (la password a parte)."""
    s.name = str(r.get("nome") or "")
    s.host = str(r.get("host") or "")
    s.protocol = r.get("protocollo") if r.get("protocollo") in PROTOCOLLI else "ftp"
    s.port = int(r.get("porta") or default_port(s.protocol))
    s.logon = r.get("accesso") if r.get("accesso") in ACCESSI else "normal"
    s.user = str(r.get("utente") or "")
    rd = str(r.get("cartella_remota") or "")
    s.remote_dir = "" if rd == "/" else rd
    # la cartella del computer vale solo per il computer che l'ha scelta: quella del telefono non serve qui
    if r.get("_dispositivo", "computer") == "computer":
        s.local_dir = str(r.get("cartella_locale") or "")
    s.passive = bool(r.get("passivo", True))
    s.notes = str(r.get("note") or "")
    s.group = str(r.get("gruppo") or "")
    s.website = str(r.get("sito_web") or "")
    if r.get("file_chiave"):
        s.keyfile = str(r["file_chiave"])
    s.updated = int(r.get("agg") or 0)


class Cifra:
    """Chiave AES dalla parola di sincronizzazione (lenta apposta: si calcola una volta per sale)."""

    def __init__(self, parola, sale=None, iterazioni=ITERATIONS):
        self.sale = sale or os.urandom(16)
        self.iterazioni = iterazioni
        self.chiave = _derive(parola, self.sale, iterazioni)

    def intestazione(self):
        return {"iterazioni": self.iterazioni, "sale": base64.b64encode(self.sale).decode(),
                "controllo": _seal(self.chiave, CHECK_WORD)}

    def chiudi(self, testo):
        return _seal(self.chiave, testo.encode("utf-8")) if testo else ""

    def apri(self, blocco):
        return _open(self.chiave, blocco).decode("utf-8")


# ───────────────────────── sincronizzatore ─────────────────────────

class Sincronizzatore:
    """Una passata: legge gli altri dispositivi, unisce, scrive il proprio file.
    unisci_nel_thread_ui: funzione che esegue una funzione sul thread dell'interfaccia e ne ritorna il risultato
    (le modifiche all'elenco dei siti si fanno lì)."""

    def __init__(self, store, settings, accesso, unisci_nel_thread_ui=lambda fn: fn()):
        self.store = store
        self.settings = settings
        self.nuvola = Drive(accesso)
        self.ui = unisci_nel_thread_ui
        self._cifra = None   # (parola, Cifra) del mio file
        self.altri = 0

    @property
    def dispositivo(self):
        d = self.settings.value("drive_dispositivo", "") or ""
        if not d:
            d = secrets.token_hex(8)
            self.settings.setValue("drive_dispositivo", d)
        return d

    @property
    def mio_file(self):
        return f"siti-{self.dispositivo}.json"

    def _mia_cifra(self, parola):
        if not parola:
            return None
        if self._cifra and self._cifra[0] == parola:
            return self._cifra[1]
        sale = self.settings.value("drive_sale", "") or ""
        try:
            c = Cifra(parola, base64.b64decode(sale)) if sale else Cifra(parola)
        except Exception:
            c = Cifra(parola)
        self.settings.setValue("drive_sale", base64.b64encode(c.sale).decode())
        self._cifra = (parola, c)
        return c

    def esegui(self):
        """Ritorna (aggiunti, aggiornati, eliminati, avviso)."""
        parola = get_parola()
        files = self.nuvola.elenco()
        miei = [f for f in files if f.nome == self.mio_file]
        altri = [f for f in files if f.nome.startswith("siti-") and f.nome.endswith(".json") and f.nome != self.mio_file]
        self.altri = len(altri)
        stati, avviso = [], ""
        for f in altri:
            try:
                m = json.loads(self.nuvola.leggi(f))
            except ValueError:
                continue
            if m.get("app") != "tk-ftp":
                continue
            if int(m.get("formato") or 0) > FORMATO:
                raise Frase(T("Aggiorna tk-ftp: un altro dispositivo ha una versione più nuova."))
            avviso = _decifra(m, parola) or avviso
            stati.append(m)
        cifra = self._mia_cifra(parola)
        risultato = self.ui(lambda: self._unisci_e_componi(stati, cifra))
        (aggiunti, aggiornati, eliminati), stato = risultato
        self.nuvola.scrivi(self.mio_file, json.dumps(stato, ensure_ascii=False, separators=(",", ":")),
                           esistente=miei[0] if miei else None)
        for f in miei[1:]:   # doppioni lasciati da un invio interrotto
            self.nuvola.elimina(f)
        return aggiunti, aggiornati, eliminati, avviso

    def svuota(self):
        """Toglie da Drive il file di questo computer (scollegando)."""
        for f in self.nuvola.elenco():
            if f.nome == self.mio_file:
                self.nuvola.elimina(f)

    # thread dell'interfaccia
    def _unisci_e_componi(self, stati, cifra):
        conti = unisci(self.store, stati)
        stato = componi(self.store, cifra)
        return conti, stato


def _decifra(m, parola):
    """Mette in ogni riga «password» in chiaro (o None se non si può leggere). Ritorna un avviso o ""."""
    c = m.get("cifratura")
    chiave = None
    avviso = ""
    if c and parola:
        try:
            k = Cifra(parola, base64.b64decode(c["sale"]), int(c.get("iterazioni") or ITERATIONS))
            if k.apri(c["controllo"]) == CHECK_WORD.decode():
                chiave = k
            else:
                avviso = "PAROLA"
        except Exception:
            avviso = "PAROLA"
    elif c and not parola:
        avviso = "SENZA_PAROLA"
    for r in m.get("siti") or []:
        r["password"] = None
        r["_dispositivo"] = m.get("dispositivo", "computer")
        if chiave and r.get("pw"):
            try:
                r["password"] = chiave.apri(r["pw"])
            except Exception:
                pass
    return avviso


def componi(store, cifra):
    righe = []
    for s in store.sites:
        pw = get_password(s) if cifra else ""
        righe.append(riga_da_sito(s, cifra.chiudi(pw) if (cifra and pw) else ""))
    return {"app": "tk-ftp", "formato": FORMATO, "dispositivo": "computer", "programma": VERSION,
            "cifratura": cifra.intestazione() if cifra else None, "siti": righe,
            "gruppi": sorted(set(store.groups), key=str.lower), "eliminati": dict(store.eliminati)}


def unisci(store, stati):
    """Unisce gli stati degli altri dispositivi nell'elenco. Ritorna (aggiunti, aggiornati, eliminati).
    Stesse regole del telefono, nello stesso ordine."""
    aggiunti = aggiornati = tolti = 0
    cambiato = False
    for m in stati:
        # 1. eliminazioni: vince se più recente dell'ultimo cambiamento del sito
        for uid, quando in (m.get("eliminati") or {}).items():
            quando = int(quando or 0)
            if quando > int(store.eliminati.get(uid, -1)):
                store.eliminati[uid] = quando
                cambiato = True
            s = store.get(uid)
            if s is not None and int(s.updated or 0) <= quando:
                store.sites.remove(s)
                set_password(s, "")
                tolti += 1
                cambiato = True
        # 2. siti
        for r in m.get("siti") or []:
            uid = str(r.get("uid") or "")
            agg = int(r.get("agg") or 0)
            if not uid or int(store.eliminati.get(uid, -1)) >= agg:
                continue
            s = store.get(uid)
            if s is None:
                k = chiave_sito(r.get("host"), r.get("porta"), r.get("utente"), r.get("protocollo"))
                s = next((x for x in store.sites if x.key() == k), None)
                if s is not None and uid < s.id:
                    _rinomina(store, s, uid)
                    cambiato = True
            if s is None:
                s = Site()
                s.id = uid
                applica_riga(s, r)
                store.sites.append(s)
                if r.get("password"):
                    set_password(s, r["password"])
                aggiunti += 1
                cambiato = True
            elif agg > int(s.updated or 0):
                applica_riga(s, r)
                if r.get("password") and r["password"] != get_password(s):
                    set_password(s, r["password"])
                aggiornati += 1
                cambiato = True
            elif s.id == uid and r.get("password") and not get_password(s):
                set_password(s, r["password"])   # qui mancava: si prende anche se il sito non è cambiato
    # 3. gruppi: solo quelli che contengono davvero un sito di questo elenco (come nel telefono, dove i gruppi
    #    nascono dai siti). Prima si prendevano tutti i gruppi degli altri dispositivi e, siccome un gruppo
    #    tolto non si propaga, le cartelle vecchie o vuote di un dispositivo ricomparivano sugli altri.
    for g in {s.group for s in store.sites if s.group}:
        if g not in store.groups:
            store.groups.append(g)
            cambiato = True
    if cambiato:
        store.save()
    return aggiunti, aggiornati, tolti


def _rinomina(store, s, nuovo):
    """Lo stesso sito ha un uid più piccolo altrove: si passa a quello (la password si sposta nel portachiavi)."""
    pw = get_password(s)
    vecchio = s.id
    if pw:
        set_password(s, "")
    s.id = nuovo
    if pw:
        set_password(s, pw)
    store.eliminati.pop(nuovo, None)
    del vecchio
