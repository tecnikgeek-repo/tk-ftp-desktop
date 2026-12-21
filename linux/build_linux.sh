#!/bin/bash
# Crea dist/tk-ftp-<versione>-<arch>.deb (Ubuntu 22.04+, Debian 12+). Da eseguire su Linux (Ubuntu di casa o runner di GitHub).
# Uso: bash linux/build_linux.sh
# Usa al massimo METÀ dei processori (JOBS per cambiarlo): con tutti, sul PC di casa la memoria si riempie.
set -euo pipefail
# accesso all'account Google: tkftp/_oauth.py lo scrive il workflow dal segreto TK_FTP_OAUTH (mai nel repo)
[ -f tkftp/_oauth.py ] || { echo "MANCA tkftp/_oauth.py (client OAuth desktop)"; exit 1; }

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export JOBS="${JOBS:-$(( $(nproc) / 2 > 0 ? $(nproc) / 2 : 1 ))}"  # esportato: dopo taskset nproc vede già la metà
if [ -z "${TK_BUILD_LIMITATA:-}" ] && command -v taskset >/dev/null; then
    export TK_BUILD_LIMITATA=1
    exec nice -n 10 taskset -c "0-$(( JOBS - 1 ))" bash "$0" "$@"
fi
ARCH="$(uname -m)"
PY="${PYTHON:-python3}"
VERSION="$($PY -c "import re;print(re.search(r'VERSION = \"(.+)\"', open('tkftp/__init__.py').read()).group(1))")"
echo "== tk-ftp $VERSION per Linux ($ARCH), $JOBS processori"

$PY -m venv .venv-linux
# shellcheck disable=SC1091
source .venv-linux/bin/activate
python -m pip install --quiet --upgrade pip
python -m pip install --quiet "pyside6-essentials==6.11.*" paramiko certifi secretstorage pyinstaller pyftpdlib pyopenssl

mkdir -p dist build
if [ "${SKIP_CORE_TEST:-0}" != "1" ]; then
    echo "== collaudo del nucleo (FTP, FTPS, SFTP contro server locali, portachiavi)"
    QT_QPA_PLATFORM=offscreen python tests/test_core.py > "dist/test-core-linux-$ARCH.txt" 2>&1 || {
        tail -n 60 "dist/test-core-linux-$ARCH.txt"; echo "COLLAUDO DEL NUCLEO FALLITO"; exit 1; }
    tail -n 4 "dist/test-core-linux-$ARCH.txt"
fi

bash linux/librerie_x11.sh

echo "== programma"
rm -rf build/tk-ftp-linux dist/tk-ftp
pyinstaller --noconfirm --clean --workpath build/tk-ftp-linux linux/tk-ftp-linux.spec

echo "== pacchetto .deb"
mkdir -p build/deb
cat > build/deb/tk-ftp.desktop <<'FINE'
[Desktop Entry]
Type=Application
Name=tk-ftp
GenericName=Client FTP
Comment=Client FTP, FTPS e SFTP con due pannelli (TecnikGeek)
Exec=tk-ftp %U
TryExec=/usr/bin/tk-ftp
Icon=tk-ftp
Terminal=false
Categories=Network;FileTransfer;
Keywords=ftp;sftp;ftps;server;trasferimento;
StartupWMClass=tk-ftp
FINE
OUT="$(bash linux/crea_deb.sh dist/tk-ftp tk-ftp "$VERSION" build/deb/tk-ftp.desktop assets/tk-ftp-512.png | tail -n 1)"
[ -f "$OUT" ] || { echo "CREAZIONE DEB FALLITA"; exit 1; }

# le prove partono dal programma installato col .deb (serve sudo senza password: runner di GitHub o Ubuntu di casa)
echo "== installazione del .deb"
sudo -n apt-get install -y -q --allow-downgrades -o DPkg::Lock::Timeout=120 "$OUT" > build/installa-deb.log 2>&1 || {
    tail -n 20 build/installa-deb.log; echo "INSTALLAZIONE DEL DEB FALLITA"; exit 1; }
PROG=/usr/bin/tk-ftp

echo "== selftest (dal programma installato)"
SHOT="$ROOT/dist/selftest-linux-$ARCH.png"
TXT="$ROOT/dist/selftest-linux-$ARCH.txt"
rm -f "$SHOT" "$TXT"
QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}" timeout 90 "$PROG" --selftest "$SHOT" || true
[ -f "$SHOT" ] || { echo "SELFTEST FALLITO: il programma non si avvia"; exit 1; }
cat "$TXT"; echo
grep -q "^OK" "$TXT" || { echo "SELFTEST FALLITO: librerie mancanti nel pacchetto"; exit 1; }

echo "== portachiavi dal pacchetto"
timeout 60 "$PROG" --vault-test "$ROOT/dist/vault-linux-$ARCH.txt" || true
cat "$ROOT/dist/vault-linux-$ARCH.txt" 2>/dev/null || true; echo

bash linux/prova_x11.sh "$OUT" --selftest FOTO

if [ "${SKIP_UPDATE_TEST:-0}" != "1" ]; then
    echo "== test aggiornamento automatico (.deb firmato, installato dal programma)"
    WORK="$(mktemp -d)"
    chmod 755 "$WORK"
    NUOVO="$(DEB_USCITA="$WORK" bash linux/crea_deb.sh dist/tk-ftp tk-ftp 99.0.0 build/deb/tk-ftp.desktop assets/tk-ftp-512.png | tail -n 1)"
    SHA="$(sha256sum "$NUOVO" | cut -d' ' -f1)"
    SIZE="$(stat -c %s "$NUOVO")"
    MANIFEST="$WORK/tk-ftp.json"
    printf '{"version":"99.0.0","notes":["test"],"linux-deb-%s":{"url":"file://%s","sha256":"%s","size":%s}}' \
        "$ARCH" "$NUOVO" "$SHA" "$SIZE" > "$MANIFEST"
    # aggiornamenti firmati: chiave usa e getta solo per questo test (la vera resta sul PC di Pietro)
    read -r SEME PUB <<< "$(python mac/firma_aggiornamenti.py prova)"
    TK_FIRMA_SEME_PROVA="$SEME" python mac/firma_aggiornamenti.py firma --slug tk-ftp "$MANIFEST"
    export TKFTP_DATI="$WORK/dati"
    # prima la prova contraria: manifest firmato con un'altra chiave = rifiutato
    read -r _ ALTRA <<< "$(python mac/firma_aggiornamenti.py prova)"
    TK_AGGIORNAMENTI_PROVA="$ALTRA" "$PROG" --update-test "file://$MANIFEST" --no-relaunch || true
    grep -q "rifiutato" "$TKFTP_DATI/update-test.log" || { cat "$TKFTP_DATI/update-test.log"; echo "TEST FIRMA FALLITO: accettato con la chiave sbagliata"; exit 1; }
    TK_AGGIORNAMENTI_PROVA="$PUB" TK_DEB_PROVA_SUDO=1 "$PROG" --update-test "file://$MANIFEST" --no-relaunch
    INSTALLATA=""
    for _ in $(seq 1 180); do
        INSTALLATA="$(dpkg-query -W -f='${Version}' tk-ftp 2>/dev/null || true)"
        [ "$INSTALLATA" = "99.0.0" ] && grep -q "^fine" "$TKFTP_DATI/aggiornamento.log" 2>/dev/null && break
        sleep 1
    done
    cat "$TKFTP_DATI/update-test.log" "$TKFTP_DATI/aggiornamento.log" 2>/dev/null || true
    unset TKFTP_DATI
    [ "$INSTALLATA" = "99.0.0" ] || { echo "TEST AGGIORNAMENTO FALLITO (installata: $INSTALLATA)"; exit 1; }
    sudo -n apt-get install -y -q --allow-downgrades -o DPkg::Lock::Timeout=120 "$OUT" > /dev/null 2>&1
    rm -rf "$WORK"
    echo "   aggiornamento OK (.deb 99.0.0 installato dal programma, firma sbagliata rifiutata)"
fi
# fuori da GitHub (Ubuntu di casa) il pacchetto della prova non resta installato: TK_TIENI_DEB=1 per tenerlo
if [ -z "${GITHUB_ACTIONS:-}" ] && [ "${TK_TIENI_DEB:-0}" != "1" ]; then sudo -n apt-get remove -y -q tk-ftp >/dev/null 2>&1 || true; fi
echo "== Pronto $OUT"
