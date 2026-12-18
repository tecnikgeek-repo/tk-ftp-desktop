"""Riconosce la versione del Microsoft Store (pacchetto MSIX), dove gli aggiornamenti li fa lo Store."""
import functools
import sys


def _nome(funzione):
    """Nome dato da Windows al pacchetto in esecuzione, vuoto se tk-ftp non viene dallo Store (o non è Windows)."""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        n = ctypes.c_uint32(0)
        f = getattr(ctypes.windll.kernel32, funzione)
        if f(ctypes.byref(n), None) != 122:  # 122 = il nome c'è e serve spazio; 15700 = nessun pacchetto
            return ""
        b = ctypes.create_unicode_buffer(n.value)
        return b.value if f(ctypes.byref(n), b) == 0 else ""
    except (AttributeError, OSError):
        return ""


@functools.lru_cache(maxsize=1)
def da_store():
    return bool(_nome("GetCurrentPackageFullName"))


def id_app():
    """Identificativo con cui Windows conosce l'app (serve per aprire la sua pagina in «App predefinite»)."""
    return _nome("GetCurrentApplicationUserModelId")


def eseguibile():
    """Percorso vero del programma aperto (nel programma compilato sys.executable non è quello)."""
    import ctypes
    b = ctypes.create_unicode_buffer(32768)
    ctypes.windll.kernel32.GetModuleFileNameW(None, b, 32768)
    return b.value


def cartella_pacchetto(nome):
    """Cartella vera del pacchetto in %LOCALAPPDATA%\\Packages (LocalState, TempState…): non è virtualizzata, quindi
    Esplora file e gli editor esterni la vedono allo stesso percorso. Vuoto fuori dallo Store."""
    import os
    famiglia = _nome("GetCurrentPackageFamilyName")
    if not famiglia:
        return ""
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, "Packages", famiglia, nome)
