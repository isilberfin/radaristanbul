#!/usr/bin/env python3
"""
Radar Türkiye (radarturkiye.com) etkinliklerini çekip mail olarak gönderir.

Modlar:
  gunluk    -> bugünün AKSAM_SAATI (varsayılan 18:00) ve sonrası etkinlikleri
  haftalik  -> önümüzdeki hafta: Pzt-Cuma akşam etkinlikleri + Cmt/Pazar tüm gün
               (en başta Oggusto İstanbul'un son 7 gündeki yeni yazıları)
  otomatik  -> Pzt-Cuma: gunluk, Pazar: haftalik, Cumartesi: hiçbir şey

Örnekler:
  python3 etkinlik_maili.py otomatik
  python3 etkinlik_maili.py gunluk --onizle            # mail atmaz, HTML açar
  python3 etkinlik_maili.py haftalik --tarih 2026-12-20 --onizle

Sadece Python standart kütüphanesi kullanır, kurulum gerekmez.
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import smtplib
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from zoneinfo import ZoneInfo

RADAR = "https://www.radarturkiye.com"
OGGUSTO = "https://www.oggusto.com"
SAAT_DILIMI = ZoneInfo("Europe/Istanbul")
KLASOR = os.path.dirname(os.path.abspath(__file__))
TARAYICI = "Mozilla/5.0 (Macintosh) radar-etkinlik-kisisel"
GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz",
         "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]

# Radar kategori numaraları; sözlükteki sıra = maildeki sıra
KATEGORILER = {"2": "Müzik", "16": "Tiyatro", "1": "Sahne", "6": "Sanat", "4": "Müze",
               "7": "Spor", "13": "Eğitim", "8": "Diğer", "5": "Aile", "3": "Sinema"}
ATLANACAK_SEKMELER = {"0", "10"}   # Popüler / Hepsi: gerçek kategori değil

# .env'den doldurulur
haric_kategoriler = ()
haric_siteler = ()


# ----------------------------------------------------------------- ayarlar
def ayarlari_yukle():
    ayar = {"SMTP_HOST": "smtp.gmail.com", "SMTP_PORT": "465", "SEHIR": "istanbul",
            "AKSAM_SAATI": "18", "HARIC_KATEGORILER": "3,5",
            "HARIC_SITELER": "enstitu.ibb.istanbul", "OGGUSTO": "1"}
    dosya = os.path.join(KLASOR, ".env")
    if os.path.exists(dosya):
        for satir in open(dosya, encoding="utf-8"):
            satir = satir.strip()
            if not satir or satir.startswith("#") or "=" not in satir:
                continue
            anahtar, deger = satir.split("=", 1)
            deger = deger.split(" #")[0].strip().strip('"').strip("'")
            ayar[anahtar.strip()] = deger
    # Railway gibi ortamlarda ayarlar ortam değişkeninden gelir
    gecerli = set(ayar) | {"MAIL_SENDER", "MAIL_PASSWORD", "MAIL_TO", "RESEND_API_KEY", "RESEND_FROM"}
    ayar.update({k: v for k, v in os.environ.items() if k in gecerli and v})
    return ayar


def kayit(*mesaj):
    print(dt.datetime.now(SAAT_DILIMI).strftime("%Y-%m-%d %H:%M:%S"), *mesaj, flush=True)


def virgulle_ayir(metin):
    return tuple(x.strip() for x in metin.split(",") if x.strip())


# ----------------------------------------------------------------- sayfa indirme
def indir(adres, deneme=3):
    for i in range(deneme):
        try:
            istek = urllib.request.Request(adres, headers={"User-Agent": TARAYICI})
            with urllib.request.urlopen(istek, timeout=30) as yanit:
                return yanit.read().decode("utf-8", "replace")
        except Exception as hata:
            if getattr(hata, "code", None) == 404:
                return ""
            if i == deneme - 1:
                kayit("HATA", adres, hata)
                return ""
            time.sleep(2 * (i + 1))


def json_ld_bloklari(sayfa):
    for blok in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', sayfa, re.S):
        try:
            yield json.loads(blok)
        except ValueError:
            continue


# ----------------------------------------------------------------- radar
def liste_linkleri(sehir, gun, kategori=None, sayfa_no=1):
    parametre = {"city": sehir, "date": gun.isoformat()}
    if kategori is not None:
        parametre["genre"] = kategori
    if sayfa_no > 1:
        parametre["sayfa"] = sayfa_no
    sayfa = indir(f"{RADAR}/etkinlikler?{urllib.parse.urlencode(parametre)}")
    linkler = set(re.findall(r'href="(/etkinlik/[^"#?]+)"', sayfa))
    kategori_nolari = sorted(set(re.findall(r"genre=(\d+)", sayfa)), key=int)
    return linkler, kategori_nolari


def gunun_linkleri(sehir, gun):
    """Bir günün etkinlik linkleri -> {link: {kategori numaraları}}."""
    ilk_sayfa, kategori_nolari = liste_linkleri(sehir, gun)
    sonuc = {link: set() for link in ilk_sayfa}
    for kat in [k for k in kategori_nolari if k not in ATLANACAK_SEKMELER]:
        gorulen = set()
        for sayfa_no in range(1, 16):
            linkler, _ = liste_linkleri(sehir, gun, kat, sayfa_no)
            time.sleep(0.2)
            if not linkler or not (linkler - gorulen):
                break
            gorulen |= linkler
        for link in gorulen:
            sonuc.setdefault(link, set()).add(kat)
    return sonuc


_onbellek = {}


def etkinlik_bilgisi(yol):
    if yol in _onbellek:
        return _onbellek[yol]
    bilgi = None
    for veri in json_ld_bloklari(indir(RADAR + yol)):
        if not isinstance(veri, dict) or veri.get("@type") != "Event" or not veri.get("startDate"):
            continue
        yer = veri.get("location") or {}
        if isinstance(yer, list):
            yer = yer[0] if yer else {}
        adres = yer.get("address") or {}
        teklif = veri.get("offers") or {}
        if isinstance(teklif, list):
            teklif = teklif[0] if teklif else {}
        try:
            baslangic = dt.datetime.fromisoformat(veri["startDate"]).astimezone(SAAT_DILIMI)
        except ValueError:
            continue
        bilgi = {
            "ad": html.unescape(veri.get("name") or ""),
            "baslangic": baslangic,
            "mekan": html.unescape(yer.get("name") or ""),
            "adres": html.unescape(adres.get("streetAddress") or "") if isinstance(adres, dict) else "",
            "fiyat": teklif.get("price", teklif.get("lowPrice")),
            "para": teklif.get("priceCurrency") or "TRY",
            "bilet": teklif.get("url") or "",
            "link": veri.get("url") or RADAR + yol,
        }
        break
    _onbellek[yol] = bilgi
    return bilgi


def gunun_etkinlikleri(sehir, gun, en_erken_saat=None):
    linkler = gunun_linkleri(sehir, gun)
    # hariç kategorideki etkinlik sayfalarını hiç açma
    yollar = sorted(y for y, kats in linkler.items() if not (kats & set(haric_kategoriler)))
    with ThreadPoolExecutor(8) as havuz:
        bilgiler = list(havuz.map(etkinlik_bilgisi, yollar))

    etkinlikler, gorulen = [], set()
    for yol, e in zip(yollar, bilgiler):
        if not e or e["baslangic"].date() != gun:
            continue
        if any(site in e["bilet"] for site in haric_siteler):   # örn. İBB Enstitü (İSMEK) kursları
            continue
        if en_erken_saat is not None and e["baslangic"].hour < en_erken_saat:
            continue
        anahtar = (e["ad"].lower(), e["baslangic"], e["mekan"].lower())
        if anahtar in gorulen:
            continue
        gorulen.add(anahtar)
        kats = linkler[yol]
        kategori = next((ad for no, ad in KATEGORILER.items() if no in kats), "Diğer")
        etkinlikler.append(dict(e, kategori=kategori))
    etkinlikler.sort(key=lambda e: (e["baslangic"], e["ad"]))

    # aynı etkinlik + aynı mekan, farklı seanslar -> tek satır
    birlesik = {}
    for e in etkinlikler:
        anahtar = (e["ad"].lower(), e["mekan"].lower())
        saat = f'{e["baslangic"]:%H:%M}'
        if anahtar in birlesik:
            birlesik[anahtar]["saatler"].append(saat)
        else:
            birlesik[anahtar] = dict(e, saatler=[saat])
    sonuc = list(birlesik.values())
    kayit(f"{gun} -> {len(sonuc)} etkinlik")
    return sonuc


# ----------------------------------------------------------------- oggusto
def oggusto_yeni_yazilar(bugun, gun_sayisi=7, kategori="/gastronomi/istanbul"):
    """Oggusto İstanbul kategorisinde son `gun_sayisi` günde YAYINLANAN yazılar (güncellenenler değil)."""
    sayfa = indir(OGGUSTO + kategori)
    linkler = []
    for link in re.findall(r'href="(?:https://www\.oggusto\.com)?(' + re.escape(kategori) + r'/[^"?#]+)"', sayfa):
        if link not in linkler:
            linkler.append(link)
    baslangic = dt.datetime.combine(bugun - dt.timedelta(days=gun_sayisi), dt.time(), SAAT_DILIMI)
    yazilar = {}
    for link in linkler[:30]:
        for veri in json_ld_bloklari(indir(OGGUSTO + link)):
            ogeler = veri if isinstance(veri, list) else veri.get("@graph", [veri])
            makale = next((x for x in ogeler if isinstance(x, dict)
                           and x.get("@type") in ("Article", "BlogPosting", "NewsArticle")), None)
            if not makale:
                continue
            try:
                yayin = dt.datetime.fromisoformat(makale["datePublished"]).astimezone(SAAT_DILIMI)
            except (KeyError, ValueError):
                continue
            if yayin >= baslangic:
                yazilar[OGGUSTO + link] = {"baslik": html.unescape(makale.get("headline") or link),
                                           "ozet": html.unescape(makale.get("description") or ""),
                                           "tarih": yayin, "link": OGGUSTO + link}
            break
        time.sleep(0.2)
    sonuc = sorted(yazilar.values(), key=lambda y: y["tarih"], reverse=True)
    kayit(f"Oggusto: {len(sonuc)} yeni yazı")
    return sonuc


# ----------------------------------------------------------------- mail içeriği
def tarih_yaz(gun):
    return f"{gun.day} {AYLAR[gun.month - 1]} {GUNLER[gun.weekday()]}"


def fiyat_yaz(e):
    fiyat = e["fiyat"]
    if fiyat in (None, ""):
        return ""
    try:
        sayi = float(fiyat)
    except (TypeError, ValueError):
        return str(fiyat)
    if sayi == 0:
        return "Ücretsiz"
    metin = f"{sayi:,.0f}".replace(",", ".")
    return f"{metin} ₺" if e["para"] == "TRY" else f"{metin} {e['para']}"


def kategoriye_gore(etkinlikler):
    sira = list(KATEGORILER.values())
    gruplar = {}
    for e in etkinlikler:
        gruplar.setdefault(e["kategori"], []).append(e)
    return sorted(gruplar.items(), key=lambda g: sira.index(g[0]) if g[0] in sira else 99)


def html_olustur(baslik, bolumler, yazilar=None):
    k = html.escape
    parca = [f"""<div style="font-family:-apple-system,Segoe UI,Arial,sans-serif;max-width:720px;color:#222">
<h2 style="margin:0 0 4px">{k(baslik)}</h2>
<p style="color:#777;margin:0 0 16px;font-size:13px">Kaynak: radarturkiye.com{" · oggusto.com" if yazilar is not None else ""}</p>"""]

    if yazilar is not None:
        parca.append('<h3 style="background:linear-gradient(90deg,#be185d,#db2777);background-color:#be185d;color:#fff;'
                     'padding:9px 12px;border-radius:6px;margin:20px 0 6px">Oggusto · İstanbul\'da bu hafta yeni yazılar</h3>')
        if not yazilar:
            parca.append('<p style="color:#888;margin:4px 10px">Bu hafta yeni yazı yok.</p>')
        for y in yazilar:
            parca.append(f'<div style="padding:8px 10px;border-bottom:1px solid #f5d0fe">'
                         f'<a href="{k(y["link"])}" style="color:#581c87;font-weight:600;text-decoration:none">'
                         f'{k(y["baslik"])}</a> <span style="color:#999;font-size:12px">'
                         f'{y["tarih"].day} {AYLAR[y["tarih"].month - 1]}</span>'
                         f'<div style="color:#666;font-size:13px;margin-top:2px">{k(y["ozet"])}</div></div>')

    gun_seridi = len(bolumler) > 1   # günlük mailde tek gün var, şerit gereksiz
    for gun_basligi, etkinlikler in bolumler:
        if gun_seridi:
            parca.append(f'<h3 style="background:linear-gradient(90deg,#6b21a8,#c026d3);background-color:#7e22ce;'
                         f'color:#fff;padding:9px 12px;border-radius:6px;margin:26px 0 6px">'
                         f'{k(gun_basligi)} <span style="opacity:.75;font-weight:normal">({len(etkinlikler)})</span></h3>')
        if not etkinlikler:
            parca.append('<p style="color:#888;margin:4px 10px">Etkinlik bulunamadı.</p>')
            continue
        for kategori, grup in kategoriye_gore(etkinlikler):
            parca.append(f'<h4 style="margin:16px 0 4px;padding:6px 10px;background:#fce7f3;border-radius:5px;'
                         f'color:#9d174d">{k(kategori)}</h4>')
            parca.append('<table style="border-collapse:collapse;width:100%;font-size:14px">')
            for e in grup:
                bilet = f' · <a href="{k(e["bilet"])}" style="color:#c026d3">bilet</a>' if e["bilet"] else ""
                fiyat = fiyat_yaz(e)
                parca.append(
                    '<tr style="border-bottom:1px solid #f5d0fe">'
                    f'<td style="padding:7px 10px;vertical-align:top;font-weight:600;white-space:nowrap">'
                    f'{"<br>".join(e["saatler"])}</td>'
                    f'<td style="padding:7px 4px"><a href="{k(e["link"])}" style="color:#581c87;font-weight:600;'
                    f'text-decoration:none">{k(e["ad"])}</a><br>'
                    f'<span style="color:#666;font-size:13px">{k(e["mekan"])}'
                    f'{" · " + k(fiyat) if fiyat else ""}{bilet}</span></td></tr>')
            parca.append("</table>")
    parca.append("</div>")
    return "\n".join(parca)


def metin_olustur(baslik, bolumler, yazilar=None):
    satirlar = [baslik, ""]
    if yazilar is not None:
        satirlar.append("===== Oggusto · İstanbul'da bu hafta yeni yazılar =====")
        satirlar += [f"- {y['baslik']}\n  {y['link']}" for y in yazilar] or ["Bu hafta yeni yazı yok."]
        satirlar.append("")
    for gun_basligi, etkinlikler in bolumler:
        if len(bolumler) > 1:
            satirlar.append(f"===== {gun_basligi} ({len(etkinlikler)}) =====")
        for kategori, grup in kategoriye_gore(etkinlikler):
            satirlar += ["", f"-- {kategori} --"]
            for e in grup:
                fiyat = fiyat_yaz(e)
                satirlar.append(f"{', '.join(e['saatler'])}  {e['ad']} — {e['mekan']}{' — ' + fiyat if fiyat else ''}")
                satirlar.append(f"       {e['link']}")
        satirlar.append("")
    return "\n".join(satirlar)


# ----------------------------------------------------------------- gönderme
def resend_ile_gonder(ayar, konu, html_govde, metin_govde):
    """Resend HTTPS API ile gönderir (Railway Hobby planında SMTP kapalı olduğu için)."""
    govde = json.dumps({
        "from": ayar.get("RESEND_FROM") or "Radar Etkinlik <onboarding@resend.dev>",
        "to": list(virgulle_ayir(ayar["MAIL_TO"])),
        "subject": konu, "html": html_govde, "text": metin_govde,
    }).encode()
    istek = urllib.request.Request("https://api.resend.com/emails", data=govde, method="POST", headers={
        "Authorization": f"Bearer {ayar['RESEND_API_KEY']}", "Content-Type": "application/json",
        "User-Agent": TARAYICI})
    try:
        with urllib.request.urlopen(istek, timeout=60) as yanit:
            kayit("Mail gönderildi (Resend):", konu, yanit.read().decode()[:80])
    except urllib.error.HTTPError as hata:
        sys.exit(f"Resend hatası {hata.code}: {hata.read().decode()[:300]}")


def gmail_ile_gonder(ayar, konu, html_govde, metin_govde):
    for gerekli in ("MAIL_SENDER", "MAIL_PASSWORD", "MAIL_TO"):
        if not ayar.get(gerekli):
            sys.exit(f".env dosyasında {gerekli} eksik.")
    mesaj = EmailMessage()
    mesaj["Subject"] = konu
    mesaj["From"] = f"Radar Etkinlik <{ayar['MAIL_SENDER']}>"
    mesaj["To"] = ayar["MAIL_TO"]
    mesaj.set_content(metin_govde)
    mesaj.add_alternative(html_govde, subtype="html")
    port = int(ayar["SMTP_PORT"])
    if port == 465:
        sunucu = smtplib.SMTP_SSL(ayar["SMTP_HOST"], port, timeout=60)
    else:
        sunucu = smtplib.SMTP(ayar["SMTP_HOST"], port, timeout=60)
        sunucu.starttls()
    with sunucu:
        sunucu.login(ayar["MAIL_SENDER"], ayar["MAIL_PASSWORD"].replace(" ", ""))
        sunucu.send_message(mesaj)
    kayit("Mail gönderildi:", konu)


def mail_gonder(ayar, konu, html_govde, metin_govde):
    if ayar.get("RESEND_API_KEY"):
        if not ayar.get("MAIL_TO"):
            sys.exit("MAIL_TO eksik.")
        resend_ile_gonder(ayar, konu, html_govde, metin_govde)
    else:
        gmail_ile_gonder(ayar, konu, html_govde, metin_govde)


# ----------------------------------------------------------------- akış
def mail_hazirla(mod, bugun, sehir, aksam_saati):
    """(konu, başlık, bölümler) döner. Bölüm = (gün başlığı, etkinlik listesi)."""
    sehir_adi = sehir.replace("-", " ").title().replace("Istanbul", "İstanbul").replace("Izmir", "İzmir")
    if mod == "gunluk":
        etkinlikler = gunun_etkinlikleri(sehir, bugun, aksam_saati)
        baslik = f"Bu akşam {sehir_adi}: {tarih_yaz(bugun)}"
        bolum = (f"{tarih_yaz(bugun)} · {aksam_saati:02d}:00 ve sonrası", etkinlikler)
        return f"{baslik} ({len(etkinlikler)} etkinlik)", baslik, [bolum]

    # haftalık: bir sonraki Pazartesi'den başlayan hafta
    pazartesi = bugun + dt.timedelta(days=7 - bugun.weekday())
    bolumler = []
    for i in range(7):
        gun = pazartesi + dt.timedelta(days=i)
        if gun.weekday() < 5:
            bolumler.append((f"{tarih_yaz(gun)} · {aksam_saati:02d}:00 ve sonrası",
                             gunun_etkinlikleri(sehir, gun, aksam_saati)))
        else:
            bolumler.append((f"{tarih_yaz(gun)} · tüm gün", gunun_etkinlikleri(sehir, gun)))
    pazar = pazartesi + dt.timedelta(days=6)
    baslik = (f"Önümüzdeki hafta {sehir_adi}: {pazartesi.day} {AYLAR[pazartesi.month - 1]} – "
              f"{pazar.day} {AYLAR[pazar.month - 1]}")
    toplam = sum(len(e) for _, e in bolumler)
    return f"{baslik} ({toplam} etkinlik)", baslik, bolumler


def ana():
    global haric_kategoriler, haric_siteler
    arg = argparse.ArgumentParser(description="Radar etkinliklerini mail at")
    arg.add_argument("mod", choices=["otomatik", "gunluk", "haftalik"])
    arg.add_argument("--tarih", help="YYYY-AA-GG (varsayılan: bugün)")
    arg.add_argument("--onizle", action="store_true", help="Mail atma, HTML'i tarayıcıda aç")
    arg.add_argument("--zorla", action="store_true", help="Bugün zaten gönderildiyse yine de gönder")
    secim = arg.parse_args()

    ayar = ayarlari_yukle()
    haric_kategoriler = virgulle_ayir(ayar["HARIC_KATEGORILER"])
    haric_siteler = virgulle_ayir(ayar["HARIC_SITELER"])
    bugun = dt.date.fromisoformat(secim.tarih) if secim.tarih else dt.datetime.now(SAAT_DILIMI).date()

    mod = secim.mod
    if mod == "otomatik":
        if bugun.weekday() == 5:
            kayit("Cumartesi: mail yok.")
            return
        mod = "haftalik" if bugun.weekday() == 6 else "gunluk"

    # aynı gün iki kez gönderme (Mac uykudan uyanınca launchd tekrar tetikleyebilir)
    durum_dosyasi = os.path.join(KLASOR, ".son_gonderim")
    damga = f"{mod}:{bugun}"
    if (not secim.onizle and not secim.zorla and os.path.exists(durum_dosyasi)
            and open(durum_dosyasi).read().strip() == damga):
        kayit("Zaten gönderilmiş:", damga)
        return

    konu, baslik, bolumler = mail_hazirla(mod, bugun, ayar["SEHIR"], int(ayar["AKSAM_SAATI"]))

    yazilar = None
    if mod == "haftalik" and ayar["OGGUSTO"] not in ("0", "", "hayir"):
        try:
            yazilar = oggusto_yeni_yazilar(bugun)
        except Exception as hata:   # blog çekilemezse etkinlik maili yine gitsin
            kayit("Oggusto hatası:", hata)

    html_govde = html_olustur(baslik, bolumler, yazilar)
    metin_govde = metin_olustur(baslik, bolumler, yazilar)

    if secim.onizle:
        cikti = os.path.join(KLASOR, "onizleme.html")
        with open(cikti, "w", encoding="utf-8") as f:
            f.write(f"<meta charset='utf-8'><title>{html.escape(konu)}</title>{html_govde}")
        kayit("Önizleme:", cikti)
        subprocess.run(["open", cikti])
        return

    mail_gonder(ayar, konu, html_govde, metin_govde)
    with open(durum_dosyasi, "w") as f:
        f.write(damga)


if __name__ == "__main__":
    ana()
