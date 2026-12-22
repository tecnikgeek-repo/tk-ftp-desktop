"""Rimozione silenziosa della copia installata dal sito, per il passaggio al Microsoft Store (tk_passa_store).

Fa quello che fa «Disinstalla tk-ftp.cmd» (tk_installa.py) ma senza domande e senza MAI toccare i dati dell'utente:
restano la cartella «Dati» (siti, gruppi, impostazioni, chiavi dei server, loghi), le password in Gestione
credenziali di Windows (voci «tk-ftp:…», le usa anche la versione dello Store) e %APPDATA%\\tk-ftp.
Si tolgono: la cartella «app», i collegamenti (menu Start, desktop, cartella del programma), «Disinstalla tk-ftp.cmd»
e la voce in «App installate». Solo Windows.
"""
import ctypes
import os
import subprocess

from tkftp.util import APP_ROOT

CHIAVE = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\tk-ftp"
LNK = "tk-ftp.lnk"
# cartella dei dati della versione dello Store: la cartella vera del pacchetto (vedi store.cartella_pacchetto)
DATI_STORE = os.path.join("Packages", "TecnikGeek.tk-ftp_gw7h2gwdznjpm", "LocalState", "Dati", "siti.json")


def _cartella_speciale(csidl):
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf)
    return buf.value


def _cartella_registrata():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHIAVE) as k:
            return winreg.QueryValueEx(k, "InstallLocation")[0] or ""
    except OSError:
        return ""


def _stessa(a, b):
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def installata():
    """True se questa copia è quella installata (voce in «App installate» che punta qui), False per la portatile."""
    return _stessa(_cartella_registrata(), os.path.dirname(APP_ROOT))


def togli_in_silenzio():
    """Toglie la copia installata senza domande né avvisi. I dati dell'utente restano tutti."""
    root = os.path.dirname(APP_ROOT)
    if not installata() or not os.path.isfile(os.path.join(APP_ROOT, "python", "pythonw.exe")):
        return  # mai su una copia portatile o di sviluppo
    for cartella in (_cartella_speciale(0x0002), _cartella_speciale(0x0010), root):  # menu Start, desktop, programma
        try:
            os.remove(os.path.join(cartella, LNK))
        except OSError:
            pass
    dati = os.path.join(root, "Dati")
    q = lambda p: f'"{p}"'
    # la voce in «App installate» si toglie solo quando la versione dello Store ha copiato i dati (la prima volta li
    # cerca proprio da quella voce, che dice dove sta la cartella «Dati»), al massimo dopo un minuto e mezzo
    attesa = ""
    if os.path.isfile(os.path.join(dati, "siti.json")):
        store = os.path.join(os.environ.get("LOCALAPPDATA", ""), DATI_STORE)
        attesa = f"for /l %i in (1,1,45) do @if not exist {q(store)} ping 127.0.0.1 -n 3"
    app = q(APP_ROOT)
    passi = [
        "ping 127.0.0.1 -n 6",  # tk-ftp intanto si chiude
        f"rmdir /s /q {app}",
        f"if exist {app} ping 127.0.0.1 -n 6",  # ancora qualche file in uso: si riprova una volta
        f"if exist {app} rmdir /s /q {app}",
        f"del /f /q {q(os.path.join(root, 'Disinstalla tk-ftp.cmd'))}",
    ]
    if attesa:
        passi.append(attesa)
    passi += [
        f'reg delete "HKCU\\{CHIAVE}" /f',
        f"rmdir {q(dati)}",   # solo se è vuota: con dentro i dati resta
        f"rmdir {q(root)}",   # idem: resta la cartella del programma con dentro solo «Dati»
    ]
    # ogni passo tra parentesi: senza, «if» e «for» si prenderebbero anche tutti i passi che seguono sulla riga
    cmd = " & ".join(f"({p}) >nul 2>nul" for p in passi)
    # riga di comando intera (non una lista): da una lista Python passerebbe le virgolette come \\" e cmd non
    # riconoscerebbe i percorsi; con /s cmd toglie solo le virgolette esterne
    subprocess.Popen(f'cmd.exe /d /s /c "{cmd}"', cwd=os.environ.get("TEMP", "C:\\"),
                     creationflags=0x08000000 | 0x00000008, close_fds=True)  # CREATE_NO_WINDOW | DETACHED_PROCESS
