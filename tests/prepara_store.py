"""Prepara sul computer della prova quello che lascia la versione del sito: un sito salvato e la sua password.

    python tests/prepara_store.py <cartella Dati>      usato da .github/workflows/store-prova.yml; nomi inventati"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.update(TKFTP_DATI=os.path.abspath(sys.argv[1]), TKFTP_LINGUA="it")
from tkftp.sites import Site, SiteStore, set_password  # noqa: E402
from tkftp.util import Settings  # noqa: E402

siti = SiteStore()
s = Site(name="Sito di prova", host="ftp.example.com", user="prova")
siti.sites.append(s)
siti.save()
set_password(s, "pàssword-prova")
Settings().setValue("parallel", 3)
print("preparato", os.listdir(sys.argv[1]))
