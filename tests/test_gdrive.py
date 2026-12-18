"""Collaudo della sincronizzazione con l'account Google (tkftp/gdrive.py) con un Drive finto in memoria.
Uso: python tests/test_gdrive.py   (portachiavi su un servizio di prova, mai quello vero)"""
import os
import sys
import tempfile
import time

os.environ["TKFTP_LINGUA"] = "it"
os.environ["TKFTP_VAULT_SERVICE"] = "tk-ftp-prova-gdrive"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tkftp import gdrive, vault  # noqa: E402
from tkftp.sites import Site, SiteStore, get_password  # noqa: E402

# portachiavi in memoria: la prova non tocca quello del sistema (e gira anche senza sessione utente)
_SEGRETI = {}
vault.set_secret = lambda k, v: _SEGRETI.__setitem__(k, v)
vault.get_secret = lambda k: _SEGRETI.get(k)
vault.delete_secret = lambda k: _SEGRETI.pop(k, None)
vault.purge_service = _SEGRETI.clear


class Impostazioni(dict):
    def value(self, k, d=None):
        return self.get(k, d)

    def setValue(self, k, v):  # noqa: N802
        self[k] = v


class DriveFinto:
    def __init__(self):
        self.file = {}   # nome → testo
        self.n = 0

    def elenco(self):
        return [gdrive.FileNuvola(n, n, "") for n in self.file]

    def leggi(self, f):
        return self.file[f.id]

    def scrivi(self, nome, testo, esistente=None):
        self.file[nome] = testo

    def elimina(self, f):
        self.file.pop(f.id, None)


class Dispositivo:
    """Un computer: il suo elenco siti, le sue impostazioni, la sua parola (il portachiavi è condiviso nella prova:
    le password si distinguono perché gli uid sono diversi, finché non si unificano)."""

    def __init__(self, cartella, drive, nome):
        self.store = SiteStore(os.path.join(cartella, f"{nome}.json"))
        self.imp = Impostazioni(drive_dispositivo=nome)
        self.sinc = gdrive.Sincronizzatore(self.store, self.imp, accesso=None)
        self.sinc.nuvola = drive

    def giro(self):
        return self.sinc.esegui()


def controlla(cond, cosa):
    print(("OK   " if cond else "ERRORE ") + cosa)
    if not cond:
        controlla.errori += 1


controlla.errori = 0


def main():
    vault.purge_service()
    drive = DriveFinto()
    with tempfile.TemporaryDirectory() as d:
        gdrive.set_parola("una parola lunga di prova")
        a, b = Dispositivo(d, drive, "aaa"), Dispositivo(d, drive, "bbb")

        # 1. un sito nuovo su A arriva su B con la password
        s = Site(name="Sito uno", host="ftp.uno.it", port=21, user="mario")
        a.store.upsert(s, password="segreta1")
        a.giro()
        vault.delete_secret(f"sito:{s.id}")   # portachiavi condiviso nella prova: B deve riceverla da Drive
        r = b.giro()
        controlla(r[0] == 1 and len(b.store.sites) == 1, "il sito di A arriva su B")
        sb = b.store.sites[0]
        controlla(sb.id == s.id and sb.name == "Sito uno", "stesso uid e stesso nome")
        controlla(get_password(sb) == "segreta1", "la password arriva cifrata e si apre")
        testo = drive.file["siti-aaa.json"]
        controlla("segreta1" not in testo, "su Drive la password non è in chiaro")

        # 2. modifica su B: vince l'ultimo cambiamento
        time.sleep(0.01)
        c = sb.copy()
        c.name = "Sito uno (B)"
        b.store.upsert(c)
        b.giro()
        a.giro()
        controlla(a.store.get(s.id).name == "Sito uno (B)", "la modifica di B arriva su A")

        # 3. eliminazione su A arriva su B
        time.sleep(0.01)
        a.store.delete(s.id)
        a.giro()
        b.giro()
        controlla(b.store.get(s.id) is None, "l'eliminazione di A arriva su B")
        a.giro()
        controlla(a.store.get(s.id) is None, "e il sito non torna su A")

        # 4. stesso server importato su due dispositivi: diventa un sito solo
        x = Site(name="Doppio", host="sftp.due.it", port=65100, protocol="sftp", user="u")
        y = Site(name="Doppio", host="SFTP.due.it", port=65100, protocol="sftp", user="u")
        a.store.upsert(x, password="pa")
        b.store.upsert(y, password="pb")
        for _ in range(2):
            a.giro()
            b.giro()
        controlla(len(a.store.sites) == 1 and len(b.store.sites) == 1, "nessun doppione")
        controlla(a.store.sites[0].id == b.store.sites[0].id == min(x.id, y.id), "vince l'uid più piccolo")

        # 5. parola diversa: i siti arrivano, le password no, e c'è l'avviso
        gdrive.set_parola("un'altra parola")
        c = Dispositivo(d, drive, "ccc")
        c.sinc._cifra = None
        r = c.giro()
        controlla(len(c.store.sites) == 1, "con un'altra parola i siti arrivano lo stesso")
        controlla(r[3] == "PAROLA", "avviso di parola diversa")

        # 6. senza parola le password non partono
        gdrive.set_parola("")
        e = Dispositivo(d, drive, "eee")
        e.store.upsert(Site(name="Tre", host="ftp.tre.it", user="t"), password="pt")
        e.giro()
        controlla('"pw":""' in drive.file["siti-eee.json"].replace(" ", ""), "senza parola niente password su Drive")

        # 7. gruppi: le cartelle vuote o vecchie di un altro dispositivo non arrivano
        f, g = Dispositivo(d, drive, "fff"), Dispositivo(d, drive, "ggg")
        for dev in (f, g):
            dev.store.sites, dev.store.groups, dev.store.eliminati = [], [], {}
        drive.file.clear()
        sf = Site(name="Quattro", host="ftp.quattro.it", user="q", group="2.Generici")
        f.store.upsert(sf)
        f.store.groups.append("Cartella vuota di F")
        f.store.save()
        f.giro()
        g.giro()
        controlla("2.Generici" in g.store.groups, "il gruppo del sito arriva")
        controlla("Cartella vuota di F" not in g.store.groups, "la cartella vuota dell'altro dispositivo non arriva")
        # stesso sito con agg uguale, gruppo diverso sull'altro: non deve portarsi dietro il suo gruppo vecchio
        drive.file["siti-hhh.json"] = drive.file["siti-fff.json"].replace("2.Generici", "2.LavcoriSitiWeb")
        g.giro()
        controlla("2.LavcoriSitiWeb" not in g.store.groups, "un gruppo non usato da nessun sito qui non arriva")
    vault.purge_service()
    print("\nerrori:", controlla.errori)
    sys.exit(1 if controlla.errori else 0)


if __name__ == "__main__":
    main()
