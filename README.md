# Radar İstanbul Etkinlik Maili

[radarturkiye.com](https://www.radarturkiye.com)'daki etkinlikleri çekip mail atar.

| Gün | Saat | Mail |
|---|---|---|
| Pazar | 09:00 | Önümüzdeki hafta: Pzt–Cuma 18:00 sonrası + Cmt/Pazar tüm gün. En başta [Oggusto İstanbul](https://www.oggusto.com/gastronomi/istanbul)'un son 7 gündeki yeni yazıları |
| Pzt–Cuma | 09:00 | O günün 18:00 sonrası etkinlikleri |
| Cumartesi | – | Mail yok |

Etkinlikler kategoriye göre gruplanır (Müzik, Tiyatro, Sahne, Sanat, Müze, Spor, Eğitim, Diğer).
Varsayılan olarak Sinema, Aile ve İBB Enstitü (İSMEK) kursları gelmez.

## Dosyalar
| Dosya | Ne işe yarar |
|---|---|
| `etkinlik_maili.py` | Asıl program (sadece Python standart kütüphanesi) |
| `.env.example` | Ayar örneği — `.env` olarak kopyalayıp doldur |
| `kur.sh` / `kaldir.sh` | Mac'te zamanlanmış görevi kurar / kaldırır |
| `railway.json` | Railway cron ayarı (06:00 UTC = 09:00 TR) |
| `requirements.txt` | Railway için saat dilimi verisi |

## Ayarlar (`.env` veya Railway → Variables)
| Ayar | Açıklama |
|---|---|
| `MAIL_TO` | Mailin gideceği adres |
| `RESEND_API_KEY` | Doluysa Resend ile gönderir (Railway için gerekli) |
| `MAIL_SENDER`, `MAIL_PASSWORD` | Resend yoksa Gmail + Uygulama Şifresi ile gönderir |
| `SEHIR` | `istanbul`, `ankara`, `izmir` … |
| `AKSAM_SAATI` | Hafta içi bu saat ve sonrası (varsayılan 18) |
| `HARIC_KATEGORILER` | Gelmeyecek kategoriler: 1=Sahne 2=Müzik 3=Sinema 4=Müze 5=Aile 6=Sanat 7=Spor 8=Diğer 13=Eğitim 16=Tiyatro |
| `HARIC_SITELER` | Bilet linki bu sitelere gidenler gelmez (`enstitu.ibb.istanbul` = İSMEK) |
| `OGGUSTO` | Pazar mailine Oggusto yazıları eklensin mi (1/0) |

## Kullanım
- Önizleme (mail atmaz): `python3 etkinlik_maili.py gunluk --onizle` / `haftalik --onizle`
- Hemen gönder: `python3 etkinlik_maili.py gunluk --zorla`

### Mac'te
`./kur.sh` → her gün otomatik çalışır. Log: `~/Library/Application Support/radar-etkinlik/log.txt`.
`.env` veya kodu değiştirince tekrar `./kur.sh`. Kaldırmak için `./kaldir.sh`.
Mac kapalıysa mail gitmez; uykudaysa uyanınca gönderir.

### Railway'de
Repo'yu bağla, Variables'a ayarları gir. Cron `railway.json`'dan gelir.
Railway Hobby planında SMTP kapalı olduğu için `RESEND_API_KEY` gerekir.

Haftalık mailin hazırlanması ~15 dk sürer.
