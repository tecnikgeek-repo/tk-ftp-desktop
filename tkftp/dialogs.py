"""Finestre di tk-ftp: Informazioni, Impostazioni, aggiornamento, file già esistente, chiave SSH, certificato,
permessi, file modificato. Tutte nel nostro stile (scheda navy senza barra di sistema)."""
import os

from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import QGuiApplication, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QSpinBox, QVBoxLayout, QWidget,
)

from tkftp import APP_TITLE, VERSION
from tkftp.listing import octal_to_perms, perms_to_octal
from tkftp.lingua import T, data_ora
from tkftp.style import ACCENT, NAVY_3, TkDialog, ic, kind_badge, logo_tile, text_btn, tk_warn
from tkftp.util import IS_LINUX, IS_MAC, human_size


PHRASE_MIN = 12  # frase segreta della cartella condivisa: minimo per quelle nuove


def _fmt(t):
    return data_ora(t) if t else T("data sconosciuta")


class UpdateDialog(TkDialog):
    """Aggiornamento disponibile: novità e tre scelte."""

    def __init__(self, parent, manifest):
        super().__init__(parent, 460)
        self.choice = "later"
        self.head(logo_tile(52), T("È disponibile {0} {1}", APP_TITLE, manifest['version']),
                  T("Stai usando la versione {0} · pubblicata il {1}", VERSION, manifest['date']) if manifest.get("date")
                  else T("Stai usando la versione {0}", VERSION))
        notes = manifest.get("notes") or []
        if notes:
            card = QFrame(objectName="acard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(16, 12, 16, 12)
            cl.setSpacing(4)
            cl.addWidget(QLabel(T("NOVITÀ"), objectName="atitle"))
            for n in notes:
                lab = QLabel("•  " + str(n))
                lab.setWordWrap(True)
                lab.setStyleSheet("font-size:13px; font-weight:600;")
                cl.addWidget(lab)
            self.body.addWidget(card)
        row = QHBoxLayout()
        row.setSpacing(8)
        for label, value in ((T("Salta questa versione"), "skip"), (T("Più tardi"), "later")):
            b = QPushButton(label)
            b.setObjectName("ghost")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, v=value: self._pick(v))
            row.addWidget(b)
        row.addStretch(1)
        go = text_btn("refresh", T("Aggiorna ora"), lambda: self._pick("go"), "#fff", "accent")
        go.setDefault(True)
        row.addWidget(go)
        self.body.addLayout(row)


class OverwriteDialog(TkDialog):
    """Il file di destinazione esiste già: cosa fare (anche per tutti i file in coda)."""
    ACTIONS = [("overwrite", "upload", T("Sovrascrivi"), T("sostituisce il file che c'è")),
               ("newer", "clock", T("Se è più recente"), T("sovrascrive solo se è più nuovo")),
               ("resume", "right", T("Riprendi"), T("continua un file interrotto")),
               ("rename", "copy", T("Rinomina"), T("li tiene entrambi: «nome (1)»")),
               ("skip", "close", T("Salta"), T("lascia stare questo file"))]

    def __init__(self, parent, item, src, dst):
        super().__init__(parent, 520)
        up = item.direction == "up"
        self.head(kind_badge("ask"), T("Il file esiste già"), T("«{0}» sul server", item.name) if up else T("«{0}» sul computer", item.name))
        cards = QHBoxLayout()
        cards.setSpacing(10)
        for title, e, where in ((T("QUELLO CHE ARRIVA"), src, T("dal computer") if up else T("dal server")),
                                (T("QUELLO CHE C'È"), dst, T("sul server") if up else T("sul computer"))):
            card = QFrame(objectName="acard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 10, 14, 10)
            cl.setSpacing(2)
            cl.addWidget(QLabel(title, objectName="atitle"))
            v = QLabel(f"{human_size(e.size)}\n{_fmt(e.mtime)}\n{where}")
            v.setStyleSheet("font-size:13px; font-weight:600;")
            cl.addWidget(v)
            cards.addWidget(card, 1)
        self.body.addLayout(cards)
        self.choice = "skip"
        for value, icon, label, sub in self.ACTIONS:
            b = QPushButton(f"  {label}   ·   {sub}")
            b.setObjectName("choice")
            b.setIcon(ic(icon, ACCENT, 18))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, v=value: self._pick(v))
            if value == "overwrite":
                b.setDefault(True)
            if value == "resume" and dst.size >= src.size:
                b.setEnabled(False)
            self.body.addWidget(b)
        self.all = QCheckBox(T("Fai lo stesso per tutti i file di questa coda"))
        self.body.addWidget(self.all)

    @staticmethod
    def ask(parent, item, src, dst):
        dlg = OverwriteDialog(parent, item, src, dst)
        dlg.exec()
        return (dlg.choice or "skip"), dlg.all.isChecked()


class HostKeyDialog(TkDialog):
    def __init__(self, parent, q):
        super().__init__(parent, 500)
        changed = bool(q.old)
        self.head(kind_badge("error" if changed else "key"),
                  T("Attenzione: la chiave del server è cambiata!") if changed else T("Server SSH nuovo"),
                  f"{q.host}:{q.port}")
        text = (T("La chiave che il server mostra non è quella che conoscevi. Può succedere se il server è stato "
                "reinstallato o spostato; altrimenti qualcuno potrebbe essersi messo in mezzo. Se non sai il perché, "
                "chiedi al tuo hosting prima di continuare.") if changed else
                T("È la prima volta che ti colleghi a questo server. Se l'impronta qui sotto è quella che ti ha dato il "
                "tuo hosting, fidati: tk-ftp la ricorda e la controlla a ogni connessione."))
        lab = QLabel(text)
        lab.setWordWrap(True)
        lab.setStyleSheet("font-size:13px; color:#e2e8f0;")
        self.body.addWidget(lab)
        self.info_card(T("TIPO DI CHIAVE"), q.keytype)
        self.info_card(T("IMPRONTA"), q.fingerprint, mono=True)
        if changed:
            self.info_card(T("IMPRONTA CHE CONOSCEVI"), q.old.get("impronta", ""), mono=True)
        self.buttons([(T("Annulla"), "ghost", False),
                      (T("Sostituisci e connetti") if changed else T("Fidati e connetti"), "ghost" if changed else "accent", True)])


class CertDialog(TkDialog):
    def __init__(self, parent, q):
        super().__init__(parent, 500)
        self.head(kind_badge("error" if q.changed else "lock"),
                  T("Il certificato del server è cambiato") if q.changed else T("Certificato da confermare"),
                  f"{q.host}:{q.port} · {q.reason}")
        lab = QLabel(T("La connessione è cifrata, ma tk-ftp non può verificare chi c'è dall'altra parte. Succede spesso "
                     "con i server degli hosting (certificato intestato al server e non al tuo dominio). Se ti fidi, "
                     "tk-ftp ricorda questo certificato e non te lo chiede più."))
        lab.setWordWrap(True)
        lab.setStyleSheet("font-size:13px; color:#e2e8f0;")
        self.body.addWidget(lab)
        info = q.info or {}
        self.info_card(T("INTESTATO A"), T("{0}   ·   emesso da {1}   ·   scade il {2}", info.get('soggetto') or '—', info.get('emittente') or '—', info.get('scadenza') or '—'))
        fp = q.sha256.upper()
        self.info_card(T("IMPRONTA SHA-256"), "\n".join(  # su due righe: tutta in fila usciva dalla scheda
            ":".join(fp[r + i:r + i + 2] for i in range(0, 32, 2)) for r in (0, 32)), mono=True)
        self.buttons([(T("Annulla"), "ghost", False), (T("Fidati sempre"), "accent", True)])


class ChmodDialog(TkDialog):
    def __init__(self, parent, names, perms, has_dirs):
        super().__init__(parent, 440)
        self.head(kind_badge("lock"), T("Permessi"), names)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(8)
        for c, t in enumerate((T("Lettura"), T("Scrittura"), T("Esecuzione"))):
            lab = QLabel(t.upper(), objectName="atitle")
            grid.addWidget(lab, 0, c + 1, Qt.AlignmentFlag.AlignCenter)
        self.boxes = []
        for r, who in enumerate((T("Proprietario"), T("Gruppo"), T("Tutti gli altri"))):
            grid.addWidget(QLabel(who), r + 1, 0)
            for c in range(3):
                b = QCheckBox()
                b.toggled.connect(self._from_boxes)
                grid.addWidget(b, r + 1, c + 1, Qt.AlignmentFlag.AlignCenter)
                self.boxes.append(b)
        self.body.addLayout(grid)
        row = QHBoxLayout()
        row.addWidget(QLabel(T("Valore numerico")))
        self.octal = QLineEdit(perms_to_octal(perms) or "644")
        self.octal.setValidator(QRegularExpressionValidator(QRegularExpression("[0-7]{3}")))
        self.octal.setFixedWidth(90)
        self.octal.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.octal.textEdited.connect(self._from_octal)
        row.addWidget(self.octal)
        row.addStretch(1)
        self.body.addLayout(row)
        self.recursive = QCheckBox(T("Applica anche a tutto il contenuto delle cartelle"))
        self.recursive.setVisible(has_dirs)
        self.body.addWidget(self.recursive)
        self._from_octal(self.octal.text())
        self.buttons([(T("Annulla"), "ghost", False), (T("Applica"), "accent", True)])

    def _from_octal(self, text):
        if len(text) != 3:
            return
        p = octal_to_perms(text)
        for b, ch in zip(self.boxes, p):
            b.blockSignals(True)
            b.setChecked(ch != "-")
            b.blockSignals(False)

    def _from_boxes(self):
        p = "".join("rwx"[i % 3] if b.isChecked() else "-" for i, b in enumerate(self.boxes))
        self.octal.setText(perms_to_octal(p))


class SettingsDialog(TkDialog):
    POLICY = [("ask", T("Chiedi ogni volta")), ("overwrite", T("Sovrascrivi")), ("newer", T("Sovrascrivi se più recente")),
              ("resume", T("Riprendi")), ("skip", T("Salta"))]

    def __init__(self, parent, settings, phrase):
        super().__init__(parent, 840)
        self.s = settings
        self.head(kind_badge("gear"), T("Impostazioni"), T("Trasferimenti, doppio clic, modifica al volo, siti condivisi e account Google"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)

        def card(title):
            f = QFrame(objectName="acard")
            v = QVBoxLayout(f)
            v.setContentsMargins(16, 12, 16, 14)
            v.setSpacing(8)
            v.addWidget(QLabel(title, objectName="atitle"))
            return f, v

        def combo(options, current):
            c = QComboBox()
            for k, lab in options:
                c.addItem(lab, k)
            i = c.findData(current)
            c.setCurrentIndex(max(0, i))
            return c

        c1, v1 = card(T("TRASFERIMENTI"))
        r = QHBoxLayout()
        r.addWidget(QLabel(T("Trasferimenti in parallelo")))
        r.addStretch(1)
        self.parallel = QSpinBox()
        self.parallel.setRange(1, 10)
        self.parallel.setValue(int(settings.value("parallel", 2)))
        self.parallel.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.parallel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.parallel.setFixedWidth(64)
        r.addWidget(text_btn("", "−", lambda: self.parallel.stepBy(-1), "#fff", "ghost"))
        r.addWidget(self.parallel)
        r.addWidget(text_btn("", "+", lambda: self.parallel.stepBy(1), "#fff", "ghost"))
        v1.addLayout(r)
        v1.addWidget(QLabel(T("Se il file esiste già")))
        self.policy = combo(self.POLICY, settings.value("policy", "ask"))
        v1.addWidget(self.policy)
        grid.addWidget(c1, 0, 0)

        c2, v2 = card(T("DOPPIO CLIC"))
        v2.addWidget(QLabel(T("Su un file del server")))
        self.dbl_remote = combo([("edit", T("Modifica al volo")), ("download", T("Scarica"))],
                                settings.value("dbl_remote", "edit"))
        v2.addWidget(self.dbl_remote)
        v2.addWidget(QLabel(T("Su un file del computer")))
        self.dbl_local = combo([("upload", T("Carica sul server")), ("open", T("Apri"))], settings.value("dbl_local", "upload"))
        v2.addWidget(self.dbl_local)
        grid.addWidget(c2, 0, 1)

        c3, v3 = card(T("MODIFICA AL VOLO"))
        v3.addWidget(QLabel(T("Programma per modificare i file")))
        er = QHBoxLayout()
        self.editor = QLineEdit(settings.value("editor", ""))
        self.editor.setPlaceholderText(T("Quello del sistema"))
        self.editor.setReadOnly(True)
        er.addWidget(self.editor, 1)
        er.addWidget(text_btn("", T("Scegli…"), self._pick_editor, "#fff", "ghost"))
        er.addWidget(text_btn("", T("Predefinito"), lambda: self.editor.setText(""), "#fff", "ghost"))
        v3.addLayout(er)
        self.autoupload = QCheckBox(T("Quando salvi il file, ricaricalo sul server senza chiedere"))
        self.autoupload.setChecked(bool(settings.value("edit_autoupload", False)))
        v3.addWidget(self.autoupload)
        self.hidden = QCheckBox(T("Mostra i file nascosti del computer"))
        self.hidden.setChecked(bool(settings.value("show_hidden", False)))
        v3.addWidget(self.hidden)
        self.logos = QCheckBox(T("Mostra il logo dei siti (lo cerca sul loro sito web)"))
        self.logos.setChecked(bool(settings.value("show_logos", True)))
        v3.addWidget(self.logos)
        from tkftp import pro
        from tkftp.tk_licenza_qt import casella_statistiche
        self.stats = casella_statistiche(pro.licenza())  # si salva subito al clic (consenso dell'utente)
        v3.addWidget(self.stats)
        grid.addWidget(c3, 1, 0)

        c4, v4 = card(T("SITI CONDIVISI COL TELEFONO"))
        hint = QLabel(T("tk-ftp tiene i siti anche in una cartella condivisa (per esempio una cartella nel cloud), nel file "
                      "«tk-ftp-siti.xml»: dall'app tk-ftp sul telefono lo apri con Importa."))
        hint.setWordWrap(True)
        hint.setObjectName("asub")
        v4.addWidget(hint)
        dr = QHBoxLayout()
        self.shared = QLineEdit(settings.value("shared_dir", ""))
        self.shared.setPlaceholderText(T("Nessuna cartella condivisa"))
        self.shared.setReadOnly(True)
        dr.addWidget(self.shared, 1)
        dr.addWidget(text_btn("", T("Scegli…"), self._pick_shared, "#fff", "ghost"))
        dr.addWidget(text_btn("", T("Togli"), lambda: self.shared.setText(""), "#fff", "ghost"))
        v4.addLayout(dr)
        self.shared_pw = QCheckBox(T("Includi le password, cifrate con una frase segreta"))
        self.shared_pw.setChecked(bool(settings.value("shared_pw", False)))
        v4.addWidget(self.shared_pw)
        self.old_phrase = phrase or ""
        self.phrase = QLineEdit(phrase)
        self.phrase.setEchoMode(QLineEdit.EchoMode.Password)
        self.phrase.setPlaceholderText(T("Frase segreta (almeno {0} caratteri)", PHRASE_MIN))
        self.phrase.setToolTip(T("La stessa frase su ogni computer e sul telefono"))
        v4.addWidget(self.phrase)
        self.shared_pw.toggled.connect(self.phrase.setEnabled)
        self.phrase.setEnabled(self.shared_pw.isChecked())
        grid.addWidget(c4, 1, 1)

        # account Google: i siti uguali su tutti i computer e telefoni con tk-ftp (gdrive.py)
        from tkftp import gdrive
        self.win = parent
        c6, v6 = card(T("SITI SINCRONIZZATI CON IL TUO ACCOUNT GOOGLE"))
        h6 = QLabel(T("Colleghi lo stesso account Google su ogni computer e telefono con tk-ftp e trovi ovunque gli stessi "
                    "siti. Stanno nello spazio riservato a tk-ftp del tuo Google Drive; le password viaggiano cifrate "
                    "con la parola di sincronizzazione, che Google non conosce."))
        h6.setWordWrap(True)
        h6.setObjectName("asub")
        v6.addWidget(h6)
        r6 = QHBoxLayout()
        r6.setSpacing(10)
        self.g_stato = QLabel()
        self.g_stato.setWordWrap(True)
        r6.addWidget(self.g_stato, 1)
        self.g_btn = text_btn("", "", self._google_clic, "#fff", "accent")
        self.g_btn.setMinimumWidth(200)
        r6.addWidget(self.g_btn)
        v6.addLayout(r6)
        self.old_parola = gdrive.get_parola()
        self.parola = QLineEdit(self.old_parola)
        self.parola.setEchoMode(QLineEdit.EchoMode.Password)
        self.parola.setPlaceholderText(T("Parola di sincronizzazione (almeno {0} caratteri)", PHRASE_MIN))
        self.parola.setToolTip(T("La stessa su ogni computer e telefono. Senza, si sincronizzano i siti ma non le password."))
        v6.addWidget(self.parola)
        self._aggiorna_google()
        grid.addWidget(c6, 2, 0, 1, 2)
        for v in (v1, v2, v3, v4, v6):
            v.addStretch(1)  # contenuto in alto anche quando la scheda vicina è più alta
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        # le schede scorrono sugli schermi bassi: Annulla e Salva restano sempre in vista
        schede = QWidget(objectName="aschede")
        schede.setStyleSheet("QWidget#aschede { background:transparent; }")  # solo il contenitore, non le schede
        lista = QVBoxLayout(schede)
        lista.setContentsMargins(0, 0, 12, 0)  # spazio per la barra di scorrimento
        lista.setSpacing(14)
        schede.setMinimumWidth(1)  # le schede seguono la larghezza dell'area invece di finirci sotto
        lista.addLayout(grid)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(schede)
        area.viewport().setAutoFillBackground(False)
        area.setStyleSheet("QScrollArea { background:transparent; border:0; }"
                           f"QScrollBar::handle:vertical {{ background:{NAVY_3}; }}")
        self.body.addWidget(area, 1)
        self.buttons([(T("Annulla"), "ghost", False), (T("Salva"), "accent", True)])
        interno = self.minimumWidth() - 60 - 52
        alto = lista.totalHeightForWidth(interno) if lista.hasHeightForWidth() else schede.sizeHint().height()
        area.setFixedHeight(0)
        resto = self.sizeHint().height()
        schermo = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        area.setFixedHeight(min(alto, max(200, int(schermo.height() * 0.92) - resto)))
        self._accept = self.accept
        self.accept = self._validate  # noqa: assegnazione voluta: controllo prima di chiudere

    def _aggiorna_google(self, email=None):
        from tkftp import gdrive
        g = getattr(self.win, "google", None)
        if not gdrive.disponibile() or g is None:
            self.g_stato.setText(T("Questa versione non si collega a Google."))
            self.g_btn.setEnabled(False)
            self.g_btn.setText(T("Collega account Google"))
            return
        if email is not None:
            self.g_btn.setEnabled(True)
        if g.collegato():
            mail = self.s.value("drive_email", "") or ""
            ultima = self.s.value("drive_ultima", "") or ""
            self.g_stato.setText((T("Collegato a {0}.", mail) if mail else T("Collegato."))
                                 + (T(" Ultima sincronizzazione: {0}.", ultima) if ultima else ""))
            self.g_btn.setText(T("Scollega"))
        else:
            self.g_stato.setText(T("Non collegato."))
            self.g_btn.setText(T("Collega account Google"))

    def _google_clic(self):
        g = self.win.google
        if g.collegato():
            self.win.scollega_google()
            self._aggiorna_google()
            return
        self.g_btn.setEnabled(False)
        self.g_stato.setText(T("Completa l'accesso nel browser che si è aperto…"))
        self.win.collega_google(lambda email: self._aggiorna_google(email or ""))

    def _validate(self):
        # una frase NUOVA deve avere almeno 12 caratteri; quella già salvata (anche di 8) continua a valere,
        # così gli altri computer e il telefono che la usano non vanno riconfigurati
        p = self.phrase.text()
        if self.choice and self.shared_pw.isChecked() and self.shared.text() and \
                (len(p) < 8 or (p != self.old_phrase and len(p) < PHRASE_MIN)):
            tk_warn(self, APP_TITLE, T("La frase segreta deve avere almeno {0} caratteri: meglio qualche "
                                       "parola che non c'entra niente, es. «gatto lampada nuvola 7».", PHRASE_MIN))
            self.choice = None
            return
        q = self.parola.text()
        if self.choice and q and q != self.old_parola and len(q) < PHRASE_MIN:
            tk_warn(self, APP_TITLE, T("La parola di sincronizzazione deve avere almeno {0} caratteri: "
                                       "meglio qualche parola che non c'entra niente, es. «gatto lampada "
                                       "nuvola 7».", PHRASE_MIN))
            self.choice = None
            return
        self._accept()

    def _pick_editor(self):
        if IS_MAC:
            path = QFileDialog.getOpenFileName(self, T("Scegli il programma per modificare i file"), "/Applications",
                                               T("Applicazioni (*.app)"))[0]
        elif IS_LINUX:
            path = QFileDialog.getOpenFileName(self, T("Scegli il programma per modificare i file"), "/usr/bin",
                                               T("Programmi (*)"))[0]
        else:
            start = os.environ.get("ProgramFiles", "C:\\")
            path = QFileDialog.getOpenFileName(self, T("Scegli il programma per modificare i file"), start,
                                               T("Programmi (*.exe)"))[0]
        if path:
            self.editor.setText(os.path.normpath(path))

    def _pick_shared(self):
        start = self.shared.text() or os.path.join(os.path.expanduser("~"), "Dropbox")
        path = QFileDialog.getExistingDirectory(self, T("Cartella condivisa (es. una cartella nel cloud)"),
                                                start if os.path.isdir(start) else os.path.expanduser("~"))
        if path:
            self.shared.setText(os.path.normpath(path))

    def values(self):
        return {
            "parallel": self.parallel.value(),
            "policy": self.policy.currentData(),
            "dbl_remote": self.dbl_remote.currentData(),
            "dbl_local": self.dbl_local.currentData(),
            "editor": self.editor.text(),
            "edit_autoupload": self.autoupload.isChecked(),
            "show_hidden": self.hidden.isChecked(),
            "show_logos": self.logos.isChecked(),
            "shared_dir": self.shared.text(),
            "shared_pw": self.shared_pw.isChecked(),
        }

    def parola_nuova(self):
        """La parola di sincronizzazione se è cambiata, altrimenti None."""
        q = self.parola.text()
        return q if q != self.old_parola else None


class EditChangedDialog(TkDialog):
    def __init__(self, parent, name, host):
        super().__init__(parent, 440)
        self.head(kind_badge("upload"), T("File modificato"), T("«{0}»", name))
        lab = QLabel(T("Hai salvato delle modifiche. Lo ricarico su {0}?", host))
        lab.setWordWrap(True)
        lab.setStyleSheet("font-size:14px; color:#e2e8f0;")
        self.body.addWidget(lab)
        self.buttons([(T("Non ora"), "ghost", "no"), (T("Sempre per questo file"), "ghost", "always"), (T("Carica"), "accent", "yes")])
