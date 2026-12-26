#!/usr/bin/env bash
# Arslan Web ajan kurulumu (salt okunur izleme ajani).
# Kullanim (panelin urettigi komut):  curl -fsSL https://PANEL/ajan/kur.sh | sudo bash -s -- JETON
# Jeton URL'de degil, komut satiri argumaninda tasinir: web sunucusu erisim gunluklerine yazilmaz.
set -eu

PANEL="__PANEL__"
JETON="${1:-}"
DIZIN=/opt/arslan-ajan

if [ "$(id -u)" -ne 0 ]; then echo "Bu betik root yetkisiyle çalışmalı: ... | sudo bash -s -- JETON" >&2; exit 1; fi
case "$JETON" in
  ""|*[!A-Za-z0-9_-]*) echo "Geçerli bir jeton verilmedi. Komutu panelden olduğu gibi kopyalayın." >&2; exit 1 ;;
esac
if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 bulunamadı. Ubuntu/Debian: sudo apt install -y python3" >&2; exit 1
fi
if ! command -v systemctl >/dev/null 2>&1 || [ ! -d /run/systemd/system ]; then
  echo "Bu kurulum systemd gerektirir." >&2; exit 1
fi

mkdir -p "$DIZIN"
curl -fsSL "$PANEL/ajan/ajan.py" -o "$DIZIN/ajan.py.yeni"
python3 -m py_compile "$DIZIN/ajan.py.yeni"
mv "$DIZIN/ajan.py.yeni" "$DIZIN/ajan.py"
rm -rf "$DIZIN/__pycache__"
chmod 755 "$DIZIN"; chmod 644 "$DIZIN/ajan.py"

umask 077
printf 'ARSLAN_PANEL=%s\nARSLAN_JETON=%s\n' "$PANEL" "$JETON" > /etc/arslan-ajan.env
chmod 600 /etc/arslan-ajan.env

cat > /etc/systemd/system/arslan-ajan.service <<EOF
[Unit]
Description=Arslan Web izleme ajani (salt okunur)
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=/etc/arslan-ajan.env
ExecStart=$(command -v python3) $DIZIN/ajan.py
Restart=always
RestartSec=10
DynamicUser=yes
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
CapabilityBoundingSet=
MemoryMax=64M
CPUQuota=10%

[Install]
WantedBy=multi-user.target
EOF
chmod 644 /etc/systemd/system/arslan-ajan.service
systemctl daemon-reload
systemctl enable arslan-ajan >/dev/null 2>&1 || true
systemctl restart arslan-ajan
echo "Arslan ajanı kuruldu. Durum: systemctl status arslan-ajan · Günlük: journalctl -u arslan-ajan -f"
echo "Panelde birkaç saniye içinde çevrimiçi görünür."
