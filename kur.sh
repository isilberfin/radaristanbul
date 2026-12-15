#!/bin/bash
# Mac'te zamanlanmış görevi kurar / günceller.
# Pzt-Cuma ve Pazar 09:00'da çalışır (Cumartesi çalışmaz).
# .env veya kodu değiştirdikten sonra tekrar çalıştır: ./kur.sh
set -e
PROJE="$(cd "$(dirname "$0")" && pwd)"
# macOS arka plan görevlerinin Masaüstüne erişimini engellediği için buraya kopyalanır
HEDEF="$HOME/Library/Application Support/radar-etkinlik"
ETIKET="com.radar-etkinlik.mail"
GOREV_DOSYASI="$HOME/Library/LaunchAgents/$ETIKET.plist"

[ -f "$PROJE/.env" ] || { echo ".env yok. .env.example'ı .env olarak kopyalayıp doldur."; exit 1; }

PYTHON=""
for aday in /usr/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/Current/bin/python3 "$(command -v python3)"; do
  [ -x "$aday" ] || continue
  if "$aday" -c "import zoneinfo,urllib.request;zoneinfo.ZoneInfo('Europe/Istanbul');urllib.request.urlopen(urllib.request.Request('https://www.radarturkiye.com',headers={'User-Agent':'Mozilla/5.0'}),timeout=20)" 2>/dev/null; then
    PYTHON="$aday"; break
  fi
done
[ -n "$PYTHON" ] || { echo "Uygun python3 bulunamadı (internet/SSL kontrol et)."; exit 1; }
echo "Python: $PYTHON"

mkdir -p "$HEDEF" "$HOME/Library/LaunchAgents"
rm -f "$HEDEF/radar_mail.py"   # eski sürümün dosyası
cp "$PROJE/etkinlik_maili.py" "$PROJE/.env" "$HEDEF/"
chmod 600 "$HEDEF/.env"

ZAMANLAR=""
for gun in 0 1 2 3 4 5; do   # 0=Pazar, 1=Pazartesi ... 5=Cuma
  ZAMANLAR+="<dict><key>Weekday</key><integer>$gun</integer><key>Hour</key><integer>9</integer><key>Minute</key><integer>0</integer></dict>"
done

cat > "$GOREV_DOSYASI" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$ETIKET</string>
  <key>ProgramArguments</key><array>
    <string>$PYTHON</string><string>$HEDEF/etkinlik_maili.py</string><string>otomatik</string>
  </array>
  <key>StartCalendarInterval</key><array>$ZAMANLAR</array>
  <key>StandardOutPath</key><string>$HEDEF/log.txt</string>
  <key>StandardErrorPath</key><string>$HEDEF/log.txt</string>
</dict></plist>
EOF

launchctl bootout "gui/$(id -u)/$ETIKET" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$GOREV_DOSYASI"
echo "Kuruldu. Log: $HEDEF/log.txt"
echo "Hemen test için: launchctl kickstart gui/$(id -u)/$ETIKET"
