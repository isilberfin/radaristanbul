#!/bin/bash
# Zamanlanmış görevi kurar / günceller.
# Pzt-Cuma ve Pazar 09:00'da çalışır (Cumartesi çalışmaz).
# .env veya kodu değiştirdikten sonra tekrar çalıştır: ./kur.sh
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/Library/Application Support/radar-etkinlik"   # macOS, arka plan görevlerinin Masaüstüne erişimini engellediği için buraya kopyalanır
LABEL="com.radar-etkinlik.mail"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

[ -f "$SRC/.env" ] || { echo ".env yok. .env.example'ı .env olarak kopyalayıp doldur."; exit 1; }

PY=""
for p in /usr/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3 "$(command -v python3)"; do
  [ -x "$p" ] || continue
  if "$p" -c "import zoneinfo,urllib.request;zoneinfo.ZoneInfo('Europe/Istanbul');urllib.request.urlopen(urllib.request.Request('https://www.radarturkiye.com',headers={'User-Agent':'Mozilla/5.0'}),timeout=20)" 2>/dev/null; then PY="$p"; break; fi
done
[ -n "$PY" ] || { echo "Uygun python3 bulunamadı (internet/SSL kontrol et)."; exit 1; }
echo "Python: $PY"

mkdir -p "$DEST" "$HOME/Library/LaunchAgents"
cp "$SRC/radar_mail.py" "$SRC/.env" "$DEST/"
chmod 600 "$DEST/.env"

INTERVALS=""
for wd in 0 1 2 3 4 5; do   # 0=Pazar, 1=Pzt ... 5=Cuma
  INTERVALS+="<dict><key>Weekday</key><integer>$wd</integer><key>Hour</key><integer>9</integer><key>Minute</key><integer>0</integer></dict>"
done

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$PY</string><string>$DEST/radar_mail.py</string><string>otomatik</string>
  </array>
  <key>StartCalendarInterval</key><array>$INTERVALS</array>
  <key>StandardOutPath</key><string>$DEST/log.txt</string>
  <key>StandardErrorPath</key><string>$DEST/log.txt</string>
</dict></plist>
EOF

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Kuruldu. Log: $DEST/log.txt"
echo "Hemen test için: launchctl kickstart gui/$(id -u)/$LABEL"
