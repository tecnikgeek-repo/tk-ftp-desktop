"""Cartella dei dati e impostazioni di tk-ftp. Sta a parte da util.py perché la legge anche lingua.py all'avvio."""
import json
import os
import shutil
import sys
import threading

from tkftp import tk_linux
from tkftp.store import cartella_pacchetto, da_store

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")


def mac_bundle_path():
    """Percorso di «tk-ftp.app» se il programma gira dal bundle macOS."""
    exe = os.path.abspath(sys.executable)
    marker = ".app/Contents/MacOS/"
    i = exe.find(marker)
    return exe[:i + 4] if i >= 0 else None


def is_installed():
    """True se gira dal pacchetto (Windows: cartella «app» col Python incluso; Mac: bundle .app; Linux: AppImage)."""
    if IS_MAC:
        return bool(getattr(sys, "frozen", False) and mac_bundle_path())
    if IS_LINUX:
        return bool(tk_linux.appimage_path())
    bundled = os.path.join(APP_ROOT, "python")
    return (os.path.isfile(os.path.join(bundled, "pythonw.exe"))
            and os.path.normcase(os.path.abspath(sys.base_prefix)) == os.path.normcase(bundled))


def _writable_dir(path):
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".prova")
        open(probe, "w").close()
        os.remove(probe)
        return True
    except OSError:
        return False


_DATA = None


def data_dir():
    """Dati del programma (siti, impostazioni, chiavi dei server). Windows: «Dati» accanto ad «app»;
    Mac: Libreria/Application Support/tk-ftp; Linux: ~/.local/share/tk-ftp. Gli aggiornamenti non la toccano.
    Le password NON stanno qui: vanno in Gestione credenziali di Windows / Portachiavi del Mac / portachiavi di Linux."""
    global _DATA
    if _DATA:
        return _DATA
    override = os.environ.get("TKFTP_DATI")
    if override:
        path = override
    elif IS_MAC:
        path = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "tk-ftp")
    elif IS_LINUX:
        path = tk_linux.cartella_dati("tk-ftp")
    elif da_store():
        # Microsoft Store: cartella vera del pacchetto (accanto al programma non si può scrivere). La prima volta
        # ci si copiano siti e impostazioni della versione scaricata dal sito, se c'è: le password stanno già in
        # Gestione credenziali di Windows, che le due versioni condividono.
        path = os.path.join(cartella_pacchetto("LocalState") or os.path.join(os.environ.get("APPDATA", ""), "tk-ftp"),
                            "Dati")
        if _writable_dir(path):
            _copia_dal_sito(path)
    else:
        base = os.path.dirname(APP_ROOT) if is_installed() else APP_ROOT
        path = os.path.join(base, "Dati")
    if not _writable_dir(path):
        path = os.path.join(os.path.expanduser("~"), "Documents", "tk-ftp")
        os.makedirs(path, exist_ok=True)
    _DATA = path
    return path


def cartella_temp():
    """Cartella per le copie temporanee che aprono altri programmi (modifica al volo, file trascinati fuori). Nello
    Store è quella del pacchetto: la cartella Temp normale lì è virtualizzata e l'editor non vedrebbe il file."""
    import tempfile
    if da_store():
        d = cartella_pacchetto("TempState")
        if d and _writable_dir(d):
            return d
    return tempfile.gettempdir()


def dati_del_sito():
    """Cartella «Dati» della versione scaricata da pietrodefilippis.it (installata o portatile) con dei siti salvati:
    la più recente. Solo Windows, vuoto se non c'è."""
    import glob
    cands = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall\tk-ftp") as k:
            cands.append(os.path.join(winreg.QueryValueEx(k, "InstallLocation")[0], "Dati"))
    except (ImportError, OSError):
        pass
    home = os.path.expanduser("~")
    cands.append(os.path.join(os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local")), "Programs",
                              "tk-ftp", "Dati"))
    for d in ("Desktop", "Downloads", "Documents", "OneDrive\\Desktop", "OneDrive\\Documenti", "OneDrive\\Documents"):
        cands += glob.glob(os.path.join(home, d, "tk-ftp*", "Dati"))
    cands.append(os.path.join(home, "Documents", "tk-ftp"))  # dove ripiega la versione portatile
    buone = []
    for c in cands:
        f = os.path.join(c, "siti.json")
        if os.path.isfile(f) and os.path.normcase(os.path.abspath(c)) not in [os.path.normcase(x) for _, x in buone]:
            buone.append((os.path.getmtime(f), os.path.abspath(c)))
    return max(buone)[1] if buone else ""


def _copia_dal_sito(dest):
    """Prima apertura della versione Store: copia siti, gruppi, impostazioni, chiavi dei server e loghi dalla
    versione del sito. Non tocca l'originale. Niente se la versione Store ha già i suoi dati."""
    if any(os.path.exists(os.path.join(dest, f)) for f in ("siti.json", "impostazioni.json")):
        return
    try:
        src = dati_del_sito()
        if not src:
            return
        shutil.copytree(src, dest, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("*.log", "*.tmp", "Leggimi.txt", "spunta.png"))
    except Exception:  # noqa: BLE001  mai bloccare l'avvio: si parte con la lista vuota
        pass


class Settings:
    """Impostazioni in un file JSON nella cartella dei dati (scrittura atomica, sicura tra thread)."""

    def __init__(self, path=None):
        self.path = path or os.path.join(data_dir(), "impostazioni.json")
        self._lock = threading.Lock()
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                self.data = json.load(fh)
        except Exception:
            self.data = {}

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value):
        with self._lock:
            self.data[key] = value
            try:
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(self.data, fh, ensure_ascii=False, indent=1)
                os.replace(tmp, self.path)
            except OSError:
                pass


