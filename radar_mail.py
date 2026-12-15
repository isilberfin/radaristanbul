#!/usr/bin/env python3
"""
Radar Türkiye (radarturkiye.com) etkinliklerini çekip mail olarak gönderir.

Modlar:
  gunluk    -> bugünün AKSAM_SAATI (varsayılan 18:00) ve sonrası etkinlikleri
  haftalik  -> önümüzdeki hafta: Pzt-Cuma akşam etkinlikleri + Cmt/Pazar tüm gün
  otomatik  -> Pzt-Cuma: gunluk, Pazar: haftalik, Cumartesi: hiçbir şey

Örnekler:
  python3 radar_mail.py otomatik
  python3 radar_mail.py gunluk --onizle            # mail atmaz, HTML açar
  python3 radar_mail.py haftalik --tarih 2026-12-20 --onizle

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
import urllib.parse
import urllib.error
import urllib.request
from email.message import EmailMessage
from zoneinfo import ZoneInfo

BASE = "https://www.radarturkiye.com"
TZ = ZoneInfo("Europe/Istanbul")
HERE = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (Macintosh) radar-etkinlik-kisisel"
GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz",
         "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


# ----------------------------------------------------------------- ayarlar
def load_env():
    cfg = {"SMTP_HOST": "smtp.gmail.com", "SMTP_PORT": "465", "SEHIR": "istanbul",
           "AKSAM_SAATI": "18", "HARIC_KATEGORILER": "3,5",
           "HARIC_SITELER": "enstitu.ibb.istanbul",
           "OGGUSTO": "1"}
    path = os.path.join(HERE, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.split(" #")[0].strip().strip('"').strip("'")
            cfg[k.strip()] = v
    keys = set(cfg) | {"MAIL_SENDER", "MAIL_PASSWORD", "MAIL_TO", "RESEND_API_KEY", "RESEND_FROM"}
    cfg.update({k: v for k, v in os.environ.items() if k in keys and v})
    return cfg


def log(*a):
    print(dt.datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


# ----------------------------------------------------------------- çekme
def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            if getattr(e, "code", None) == 404:
                return ""
            if i == tries - 1:
                log("HATA", url, e)
                return ""
            time.sleep(2 * (i + 1))


def listing_links(city, day, genre=None, page=1):
    q = {"city": city, "date": day.isoformat()}
    if genre is not None:
        q["genre"] = genre
    if page > 1:
        q["sayfa"] = page
    h = get(f"{BASE}/etkinlikler?{urllib.parse.urlencode(q)}")
    links = set(re.findall(r'href="(/etkinlik/[^"#?]+)"', h))
    genres = sorted(set(re.findall(r"genre=(\d+)", h)), key=int)
    return links, genres


KATEGORI = {"2": "Müzik", "16": "Tiyatro", "1": "Sahne", "6": "Sanat", "4": "Müze",
            "7": "Spor", "13": "Eğitim", "8": "Diğer", "5": "Aile", "3": "Sinema"}
SIRA = list(KATEGORI)          # maildeki kategori sırası
ATLA = {"0", "10"}             # Popüler / Hepsi: gerçek kategori değil


def day_links(city, day):
    """Bir günün etkinlik linkleri -> {link: {kategori id'leri}}."""
    first, genres = listing_links(city, day)
    out = {p: set() for p in first}
    for g in [x for x in genres if x not in ATLA]:
        seen = set()
        for page in range(1, 16):
            links, _ = listing_links(city, day, g, page)
            time.sleep(0.2)
            if not links or not (links - seen):
                break
            seen |= links
        for p in seen:
            out.setdefault(p, set()).add(g)
    return out


_cache = {}


def event_info(path):
    if path in _cache:
        return _cache[path]
    h = get(BASE + path)
    info = None
    for m in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', h, re.S):
        try:
            d = json.loads(m)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("@type") != "Event" or not d.get("startDate"):
            continue
        loc = d.get("location") or {}
        if isinstance(loc, list):
            loc = loc[0] if loc else {}
        addr = loc.get("address") or {}
        off = d.get("offers") or {}
        if isinstance(off, list):
            off = off[0] if off else {}
        price = off.get("price", off.get("lowPrice"))
        try:
            start = dt.datetime.fromisoformat(d["startDate"]).astimezone(TZ)
        except ValueError:
            continue
        info = {
            "ad": html.unescape(d.get("name") or ""),
            "baslangic": start,
            "mekan": html.unescape(loc.get("name") or ""),
            "adres": html.unescape(addr.get("streetAddress") or "") if isinstance(addr, dict) else "",
            "fiyat": price,
            "para": off.get("priceCurrency") or "TRY",
            "bilet": off.get("url") or "",
            "link": d.get("url") or BASE + path,
        }
        break
    _cache[path] = info
    return info


EXCLUDE = ()
HARIC_SITELER = ()


def events_for_day(city, day, min_hour=None):
    from concurrent.futures import ThreadPoolExecutor
    links = day_links(city, day)
    # hariç kategorideki etkinlikleri hiç açma
    paths = sorted(p for p, gs in links.items() if not (gs & set(EXCLUDE)))
    with ThreadPoolExecutor(8) as ex:
        infos = list(ex.map(event_info, paths))
    out, seen = [], set()
    for p, e in zip(paths, infos):
        if not e or e["baslangic"].date() != day:
            continue
        if any(site in e["bilet"] for site in HARIC_SITELER):   # örn. İBB Enstitü (İSMEK) kursları
            continue
        if min_hour is not None and e["baslangic"].hour < min_hour:
            continue
        key = (e["ad"].lower(), e["baslangic"], e["mekan"].lower())
        if key in seen:
            continue
        seen.add(key)
        gs = links[p]
        kat = next((KATEGORI[g] for g in SIRA if g in gs), "Diğer")
        out.append(dict(e, kategori=kat))
    out.sort(key=lambda e: (e["baslangic"], e["ad"]))
    # aynı etkinlik + aynı mekan, farklı seanslar -> tek satır
    merged = {}
    for e in out:
        k = (e["ad"].lower(), e["mekan"].lower())
        if k in merged:
            merged[k]["saatler"].append(f'{e["baslangic"]:%H:%M}')
        else:
            merged[k] = dict(e, saatler=[f'{e["baslangic"]:%H:%M}'])
    out = list(merged.values())
    log(f"{day} -> {len(out)} etkinlik")
    return out


# ----------------------------------------------------------------- oggusto
OGGUSTO = "https://www.oggusto.com"


def oggusto_yeni(today, days=7, kategori="/gastronomi/istanbul"):
    """Oggusto İstanbul kategorisinde son `days` günde YAYINLANAN yazılar (güncellenenler değil)."""
    h = get(OGGUSTO + kategori)
    links = []
    for l in re.findall(r'href="(?:https://www\.oggusto\.com)?(' + re.escape(kategori) + r'/[^"?#]+)"', h):
        if l not in links:
            links.append(l)
    since = dt.datetime.combine(today - dt.timedelta(days=days), dt.time(), TZ)
    out = []
    for l in links[:30]:
        page = get(OGGUSTO + l)
        for m in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', page, re.S):
            try:
                d = json.loads(m)
            except ValueError:
                continue
            for x in (d if isinstance(d, list) else d.get("@graph", [d])):
                if not isinstance(x, dict) or x.get("@type") not in ("Article", "BlogPosting", "NewsArticle"):
                    continue
                try:
                    pub = dt.datetime.fromisoformat(x["datePublished"]).astimezone(TZ)
                except (KeyError, ValueError):
                    continue
                if pub >= since:
                    out.append({"baslik": html.unescape(x.get("headline") or l),
                                "ozet": html.unescape(x.get("description") or ""),
                                "tarih": pub, "link": OGGUSTO + l})
                break
        time.sleep(0.2)
    uniq = {b["link"]: b for b in out}
    res = sorted(uniq.values(), key=lambda b: b["tarih"], reverse=True)
    log(f"Oggusto: {len(res)} yeni yazı")
    return res


# ----------------------------------------------------------------- mail
def tarih_yaz(d):
    return f"{d.day} {AYLAR[d.month - 1]} {GUNLER[d.weekday()]}"


def fiyat_yaz(e):
    p = e["fiyat"]
    if p in (None, ""):
        return ""
    try:
        f = float(p)
    except (TypeError, ValueError):
        return str(p)
    if f == 0:
        return "Ücretsiz"
    s = f"{f:,.0f}".replace(",", ".")
    return f"{s} ₺" if e["para"] == "TRY" else f"{s} {e['para']}"


def by_category(events):
    order = list(KATEGORI.values())
    groups = {}
    for e in events:
        groups.setdefault(e["kategori"], []).append(e)
    return sorted(groups.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99)


def build_html(title, sections, blog=None):
    esc = html.escape
    parts = [f"""<div style="font-family:-apple-system,Segoe UI,Arial,sans-serif;max-width:720px;color:#222">
<h2 style="margin:0 0 4px">{esc(title)}</h2>
<p style="color:#777;margin:0 0 16px;font-size:13px">Kaynak: radarturkiye.com{" · oggusto.com" if blog is not None else ""}</p>"""]
    if blog is not None:
        parts.append('<h3 style="background:linear-gradient(90deg,#be185d,#db2777);background-color:#be185d;color:#fff;'
                     'padding:9px 12px;border-radius:6px;margin:20px 0 6px">Oggusto · İstanbul\'da bu hafta yeni yazılar</h3>')
        if not blog:
            parts.append('<p style="color:#888;margin:4px 10px">Bu hafta yeni yazı yok.</p>')
        for b in blog:
            parts.append(f'<div style="padding:8px 10px;border-bottom:1px solid #f5d0fe">'
                         f'<a href="{esc(b["link"])}" style="color:#581c87;font-weight:600;text-decoration:none">'
                         f'{esc(b["baslik"])}</a> <span style="color:#999;font-size:12px">'
                         f'{b["tarih"].day} {AYLAR[b["tarih"].month-1]}</span>'
                         f'<div style="color:#666;font-size:13px;margin-top:2px">{esc(b["ozet"])}</div></div>')
    for heading, events in sections:
        parts.append(f'<h3 style="background:linear-gradient(90deg,#6b21a8,#c026d3);background-color:#7e22ce;color:#fff;padding:9px 12px;border-radius:6px;margin:26px 0 6px">'
                     f'{esc(heading)} <span style="opacity:.75;font-weight:normal">({len(events)})</span></h3>')
        if not events:
            parts.append('<p style="color:#888;margin:4px 10px">Etkinlik bulunamadı.</p>')
            continue
        for kat, evs in by_category(events):
            parts.append(f'<h4 style="margin:16px 0 4px;padding:6px 10px;background:#fce7f3;border-radius:5px;'
                         f'color:#9d174d">{esc(kat)}</h4>')
            parts.append('<table style="border-collapse:collapse;width:100%;font-size:14px">')
            for e in evs:
                bilet = (f' · <a href="{esc(e["bilet"])}" style="color:#c026d3">bilet</a>' if e["bilet"] else "")
                fiyat = fiyat_yaz(e)
                parts.append(
                    '<tr style="border-bottom:1px solid #f5d0fe">'
                    f'<td style="padding:7px 10px;vertical-align:top;font-weight:600;white-space:nowrap">'
                    f'{"<br>".join(e["saatler"])}</td>'
                    f'<td style="padding:7px 4px"><a href="{esc(e["link"])}" style="color:#581c87;font-weight:600;'
                    f'text-decoration:none">{esc(e["ad"])}</a><br>'
                    f'<span style="color:#666;font-size:13px">{esc(e["mekan"])}'
                    f'{" · " + esc(fiyat) if fiyat else ""}{bilet}</span></td></tr>')
            parts.append("</table>")
    parts.append("</div>")
    return "\n".join(parts)


def build_text(title, sections, blog=None):
    lines = [title, ""]
    if blog is not None:
        lines += ["===== Oggusto · İstanbul'da bu hafta yeni yazılar ====="]
        lines += [f"- {b['baslik']}\n  {b['link']}" for b in blog] or ["Bu hafta yeni yazı yok."]
        lines.append("")
    for heading, events in sections:
        lines += [f"===== {heading} ({len(events)}) ====="]
        for kat, evs in by_category(events):
            lines += ["", f"-- {kat} --"]
            for e in evs:
                f = fiyat_yaz(e)
                lines.append(f"{', '.join(e['saatler'])}  {e['ad']} — {e['mekan']}{' — ' + f if f else ''}")
                lines.append(f"       {e['link']}")
        lines.append("")
    return "\n".join(lines)


def send_resend(cfg, subject, html_body, text_body):
    """Resend HTTPS API ile gönderir (Railway Hobby planında SMTP kapalı olduğu için)."""
    body = json.dumps({
        "from": cfg.get("RESEND_FROM") or "Radar Etkinlik <onboarding@resend.dev>",
        "to": [x.strip() for x in cfg["MAIL_TO"].split(",")],
        "subject": subject, "html": html_body, "text": text_body,
    }).encode()
    req = urllib.request.Request("https://api.resend.com/emails", data=body, method="POST", headers={
        "Authorization": f"Bearer {cfg['RESEND_API_KEY']}", "Content-Type": "application/json",
        "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            log("Mail gönderildi (Resend):", subject, r.read().decode()[:80])
    except urllib.error.HTTPError as e:
        sys.exit(f"Resend hatası {e.code}: {e.read().decode()[:300]}")


def send_mail(cfg, subject, html_body, text_body):
    if cfg.get("RESEND_API_KEY"):
        if not cfg.get("MAIL_TO"):
            sys.exit("MAIL_TO eksik.")
        return send_resend(cfg, subject, html_body, text_body)
    for k in ("MAIL_SENDER", "MAIL_PASSWORD", "MAIL_TO"):
        if not cfg.get(k):
            sys.exit(f".env dosyasında {k} eksik.")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"Radar Etkinlik <{cfg['MAIL_SENDER']}>"
    msg["To"] = cfg["MAIL_TO"]
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    port = int(cfg["SMTP_PORT"])
    if port == 465:
        s = smtplib.SMTP_SSL(cfg["SMTP_HOST"], port, timeout=60)
    else:
        s = smtplib.SMTP(cfg["SMTP_HOST"], port, timeout=60)
        s.starttls()
    with s:
        s.login(cfg["MAIL_SENDER"], cfg["MAIL_PASSWORD"].replace(" ", ""))
        s.send_message(msg)
    log("Mail gönderildi:", subject)


# ----------------------------------------------------------------- akış
def plan(mode, today, city, hour):
    cityname = city.replace("-", " ").title().replace("Istanbul", "İstanbul").replace("Izmir", "İzmir")
    if mode == "gunluk":
        ev = events_for_day(city, today, hour)
        title = f"Bu akşam {cityname}: {tarih_yaz(today)}"
        return f"{title} ({len(ev)} etkinlik)", title, [(f"{tarih_yaz(today)} · {hour:02d}:00 ve sonrası", ev)]
    # haftalik: bir sonraki Pazartesi'den başlayan hafta
    mon = today + dt.timedelta(days=7 - today.weekday())
    sections = []
    for i in range(7):
        d = mon + dt.timedelta(days=i)
        if d.weekday() < 5:
            sections.append((f"{tarih_yaz(d)} · {hour:02d}:00 ve sonrası", events_for_day(city, d, hour)))
        else:
            sections.append((f"{tarih_yaz(d)} · tüm gün", events_for_day(city, d)))
    sun = mon + dt.timedelta(days=6)
    title = f"Önümüzdeki hafta {cityname}: {mon.day} {AYLAR[mon.month-1]} – {sun.day} {AYLAR[sun.month-1]}"
    total = sum(len(e) for _, e in sections)
    return f"{title} ({total} etkinlik)", title, sections


def main():
    ap = argparse.ArgumentParser(description="Radar etkinliklerini mail at")
    ap.add_argument("mod", choices=["otomatik", "gunluk", "haftalik"])
    ap.add_argument("--tarih", help="YYYY-AA-GG (varsayılan: bugün)")
    ap.add_argument("--onizle", action="store_true", help="Mail atma, HTML'i tarayıcıda aç")
    ap.add_argument("--zorla", action="store_true", help="Bugün zaten gönderildiyse yine de gönder")
    a = ap.parse_args()

    cfg = load_env()
    global EXCLUDE, HARIC_SITELER
    HARIC_SITELER = tuple(x.strip() for x in cfg["HARIC_SITELER"].split(",") if x.strip())
    EXCLUDE = tuple(x.strip() for x in cfg["HARIC_KATEGORILER"].split(",") if x.strip())
    today = dt.date.fromisoformat(a.tarih) if a.tarih else dt.datetime.now(TZ).date()
    mode = a.mod
    if mode == "otomatik":
        wd = today.weekday()
        if wd == 5:
            log("Cumartesi: mail yok.")
            return
        mode = "haftalik" if wd == 6 else "gunluk"

    # aynı gün iki kez gönderme (Mac uykudan uyanınca launchd tekrar tetikleyebilir)
    state = os.path.join(HERE, ".son_gonderim")
    key = f"{mode}:{today}"
    if not a.onizle and not a.zorla and os.path.exists(state) and open(state).read().strip() == key:
        log("Zaten gönderilmiş:", key)
        return

    subject, title, sections = plan(mode, today, cfg["SEHIR"], int(cfg["AKSAM_SAATI"]))
    blog = None
    if mode == "haftalik" and cfg["OGGUSTO"] not in ("0", "", "hayir"):
        try:
            blog = oggusto_yeni(today)
        except Exception as e:   # blog çekilemezse etkinlik maili yine gitsin
            log("Oggusto hatası:", e)
    body_html, body_txt = build_html(title, sections, blog), build_text(title, sections, blog)

    if a.onizle:
        out = os.path.join(HERE, "onizleme.html")
        with open(out, "w", encoding="utf-8") as f:
            f.write(f"<meta charset='utf-8'><title>{html.escape(subject)}</title>{body_html}")
        log("Önizleme:", out)
        subprocess.run(["open", out])
        return

    send_mail(cfg, subject, body_html, body_txt)
    with open(state, "w") as f:
        f.write(key)


if __name__ == "__main__":
    main()
