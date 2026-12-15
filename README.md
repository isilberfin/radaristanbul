# Radar Etkinlik Maili

radarturkiye.com'daki etkinlikleri çekip mail atar.

| Gün | Saat | Mail |
|---|---|---|
| Pazar | 09:00 | Önümüzdeki hafta: Pzt–Cuma 18:00 sonrası + Cmt/Pazar tüm gün |
| Pzt–Cuma | 09:00 | O günün 18:00 sonrası etkinlikleri |
| Cumartesi | – | Mail yok |

Sinema seansları ve kurslar varsayılan olarak hariç (`.env` → `HARIC_KATEGORILER`).

## Kurulum
1. `cp .env.example .env` ve doldur (Gmail + 16 haneli Uygulama Şifresi: myaccount.google.com/apppasswords)
2. `./kur.sh`

## Kullanım
- Önizleme (mail atmaz): `python3 radar_mail.py gunluk --onizle` / `haftalik --onizle`
- Hemen gönder: `python3 radar_mail.py gunluk --zorla`
- Log: `~/Library/Application Support/radar-etkinlik/log.txt`
- Kaldırmak: `./kaldir.sh`
- `.env` veya kodu değiştirince tekrar `./kur.sh` çalıştır.

Not: Mac kapalıysa mail gitmez; uykudaysa uyanınca gönderir. Haftalık mailin hazırlanması ~10 dk sürer.
