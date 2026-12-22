"""Collaudo della versione Store dentro il suo pacchetto: run.py --prova-store <prima|dopo> <cartella>.

Prima di installare, il workflow (.github/workflows/store-prova.yml) prepara quello che c'è sul computer di chi
passa dal sito allo Store: una versione installata dal sito con un sito salvato, la sua password in Gestione
credenziali, un sitemanager.xml di FileZilla e i server FTP/SFTP di prova su 127.0.0.1 (tests/servers.py).
Nella cartella scrive <fase>.json. Nomi e server sono inventati (example.com, 127.0.0.1)."""
import json
import os
import sys
import traceback


def run(fase, cartella):
    from tkftp import VERSION, filezilla, gdrive, remote, store, trust, vault
    from tkftp.app import runtime_check
    from tkftp.lingua import LINGUA
    from tkftp.sites import Site, SiteStore, get_password
    from tkftp.util import Settings, data_dir, temp_edit_dir
    esito = {"fase": fase, "versione": VERSION, "lingua": LINGUA}

    def prova(nome, f):
        try:
            esito[nome] = f()
        except Exception:  # noqa: BLE001
            esito[nome] = "ERRORE " + traceback.format_exc()[-700:]

    prova("da_store", store.da_store)
    prova("id_app", store.id_app)
    prova("eseguibile", store.eseguibile)
    prova("cartella_dati", data_dir)
    prova("runtime", runtime_check)
    # i dati della versione del sito, copiati alla prima apertura (dati.py)
    siti = SiteStore()
    prova("siti_della_versione_sito", lambda: any(s.name == "Sito di prova" for s in siti.sites))
    prova("password_della_versione_sito", lambda: get_password(next(s for s in siti.sites
                                                                    if s.name == "Sito di prova")) == "pàssword-prova")
    prova("lingua_della_versione_sito", lambda: LINGUA == "it")
    # FileZilla scrive i suoi siti nella cartella AppData vera: dal pacchetto si legge
    prova("filezilla_trovato", lambda: filezilla.installed_sitemanager().lower().endswith("sitemanager.xml"))
    prova("filezilla_letto", lambda: [s.host for s in filezilla.read_file(filezilla.installed_sitemanager()).sites]
          == ["ftp.example.com"])

    def portachiavi():
        vault.set_secret("prova-store", "àèìòù")
        ok = vault.get_secret("prova-store") == "àèìòù"
        vault.delete_secret("prova-store")
        return ok and vault.get_secret("prova-store") is None
    prova("portachiavi", portachiavi)

    def modifica_al_volo():
        """La copia da modificare deve stare dove la vede anche l'editor (programma fuori dal pacchetto)."""
        p = os.path.join(temp_edit_dir(), "prova-store", "index.html")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("<p>prova</p>")
        esito["file_modifica"] = p
        return os.path.isfile(p)
    prova("modifica_al_volo", modifica_al_volo)

    def ritorno_google():
        """Il ritorno dell'accesso Google arriva su un server locale (127.0.0.1): deve poter ascoltare."""
        import http.server
        import threading
        import urllib.request

        class G(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), G)
        threading.Thread(target=srv.handle_request, daemon=True).start()
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/?code=prova", timeout=10) as r:
            ok = r.read() == b"ok"
        srv.server_close()
        return ok
    prova("ritorno_google", ritorno_google)
    prova("client_google", lambda: bool(gdrive.disponibile()))

    def internet():
        import ssl
        import urllib.request
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen("https://accounts.google.com/.well-known/openid-configuration", timeout=20,
                                    context=ctx) as r:
            return r.status == 200
    prova("internet_tls", internet)

    def server(protocollo, porta):
        """Connessione vera a un server di prova: carica, elenca, riscarica."""
        import io
        s = Site(name="prova", host="127.0.0.1", port=porta, protocol=protocollo, user="prova")
        for _ in range(3):
            c = remote.make_client(s, "segreta")
            try:
                c.connect()
                break
            except (remote.CertQuestion, remote.HostKeyQuestion, remote.PlainQuestion) as q:
                q.accept()
        nome = f"/store-{fase}-{protocollo}.txt"
        c.upload(io.BytesIO("àèìòù tk-ftp".encode()), nome)
        ok = any(e.name == nome[1:] for e in c.listdir("/"))
        b = io.BytesIO()
        c.download(nome, b)
        c.close()
        return ok and b.getvalue().decode() == "àèìòù tk-ftp"
    prova("ftp", lambda: server("ftp", 2121))
    prova("sftp", lambda: server("sftp", 2124))
    prova("chiave_server_ricordata", lambda: trust.known_hostkey("127.0.0.1", 2124) is not None)

    def icona_store():
        """L'icona sul desktop: l'identità dell'app c'è e il collegamento di prova si crea (e si toglie)."""
        from tkftp import tk_icona_store
        if not tk_icona_store.id_app():
            return False
        f = tk_icona_store.crea("tk-ftp-prova", "prova")
        ok = os.path.isfile(f)
        if ok:
            os.remove(f)
        return ok
    prova("icona_store", icona_store)

    s = Settings()
    segno = os.path.join(data_dir(), "prova-store.txt")
    if fase == "prima":
        def scrivi():
            with open(segno, "w", encoding="utf-8") as fh:
                fh.write("àèìòù")
            s.setValue("prova_store", "si")
            return os.path.isfile(segno)
        prova("scrive_dati", scrivi)
    else:
        prova("dati_conservati", lambda: open(segno, encoding="utf-8").read() == "àèìòù"
              and Settings().value("prova_store", "") == "si")
    with open(os.path.join(cartella, fase + ".json"), "w", encoding="utf-8") as fh:
        json.dump(esito, fh, ensure_ascii=False, indent=1)
    sys.exit(0)
