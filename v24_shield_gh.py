import os, time, argparse, requests
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

KYIV_TZ    = ZoneInfo("Europe/Kyiv")
TG_TOKEN   = os.getenv("TG_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.getenv("TG_CHAT_ID", "").strip()

def fetch_fxstreet(s_u: datetime, e_u: datetime):
    req_s = s_u.replace(hour=0, minute=0, second=0, microsecond=0)
    req_e = e_u.replace(hour=23, minute=59, second=59, microsecond=0)
    url = f"https://calendar-api.fxstreet.com/en/api/v1/eventDates/{req_s:%Y-%m-%dT%H:%M:%SZ}/{req_e:%Y-%m-%dT%H:%M:%SZ}"
    r = requests.get(url, headers={"Origin": "https://www.fxstreet.com", "Referer": "https://www.fxstreet.com/", "User-Agent": "Mozilla/5.0"}, timeout=15)
    r.raise_for_status()
    evs = []
    for it in r.json():
        if str(it.get("volatility", "")).upper() == "HIGH":
            dt_u = datetime.fromisoformat(it["dateUtc"].replace("Z", "+00:00"))
            if s_u <= dt_u <= e_u:
                evs.append({"time": dt_u.astimezone(KYIV_TZ), "ccy": it.get("currencyCode", "ALL"), "title": it.get("name", "HIGH")})
    return sorted(evs, key=lambda x: x["time"])

def fetch_ff(s_u: datetime, e_u: datetime):
    r = requests.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json", timeout=15)
    r.raise_for_status()
    evs = []
    for it in r.json():
        if str(it.get("impact", "")).upper() == "HIGH":
            dt_u = datetime.fromisoformat(it["date"]).astimezone(timezone.utc)
            if s_u <= dt_u <= e_u:
                evs.append({"time": dt_u.astimezone(KYIV_TZ), "ccy": it.get("country", "ALL"), "title": it.get("title", "HIGH")})
    return sorted(evs, key=lambda x: x["time"])

def get_news(s_u: datetime, e_u: datetime):
    try:
        return fetch_fxstreet(s_u, e_u), "FXStreet", None
    except Exception as e1:
        try:
            return fetch_ff(s_u, e_u), "ForexFactory (РЕЗЕРВ)", f"⚠️ FXStreet недоступний ({e1}) — звір Календар у MT!"
        except Exception as e2:
            return [], "ПОМИЛКА", f"🚨 Обидва календарі недоступні (FXS: {e1} | FF: {e2}) — перевір MT вручну!"

def compute_entry(events, now_k: datetime):
    ent, shifted = now_k.replace(hour=16, minute=30, second=0, microsecond=0), False
    for ev in events:
        if ev["time"] - timedelta(minutes=5) <= ent <= ev["time"] + timedelta(minutes=5):
            ent, shifted = ev["time"] + timedelta(minutes=5), True
    return ent.strftime("%H:%M"), shifted

def format_daily(now_k: datetime):
    s_k = now_k.replace(hour=0, minute=0, second=0, microsecond=0)
    evs, src, warn = get_news(s_k.astimezone(timezone.utc), (s_k + timedelta(days=1) - timedelta(seconds=1)).astimezone(timezone.utc))
    ent_str, shifted = compute_entry(evs, now_k)

    lines = [
        f"🛡️ <b>НОВИННИЙ ЩИТ ±5 ХВ — {now_k:%d.%m.%Y} (Київ)</b>",
        f"Джерело: <i>{src}</i> | Фільтр: <b>HIGH (УСІ ВАЛЮТИ)</b>",
    ]
    if warn:
        lines.append(f"\n{warn}")
    lines.append(f"\n⏰ <b>ПЕРЕНОС ВХОДУ (2.5):</b> ставимо о <b>{ent_str}</b>!" if shifted else f"\n✅ <b>ЧАС ВХОДУ:</b> штатно о <b>{ent_str} Київ</b>.")

    if not evs:
        lines.append("\n🟢 Червоних подій HIGH сьогодні немає. Працюємо штатно до TTL 21:30.")
    else:
        lines.append(f"\n🔴 <b>ПОДІЙ СЬОГОДНІ: {len(evs)}</b> (проп ±3 хв, щит ±5 хв)")
        grp = {}
        for ev in evs:
            grp.setdefault(ev["time"].strftime("%H:%M"), []).append(f"[{ev['ccy']}] {ev['title']}")
        for hhmm, titles in grp.items():
            t = datetime.strptime(hhmm, "%H:%M").replace(year=now_k.year, month=now_k.month, day=now_k.day, tzinfo=KYIV_TZ)
            lines.append(
                f"• <b>{hhmm}</b> | 🔵 {t-timedelta(minutes=20):%H:%M} | 🟡 {t-timedelta(minutes=10):%H:%M} | 🚨 {t-timedelta(minutes=6):%H:%M}\n"
                f"   └ ⛔ Дедлайн: <b>{t-timedelta(minutes=5):%H:%M}</b> (проп {t-timedelta(minutes=3):%H:%M}–{t+timedelta(minutes=5):%H:%M})"
            )
            lines.extend(f"   └ {ttl}" for ttl in titles)
        lines.extend([
            "\n<b>📋 РЕГЛАМЕНТ ДО T-5 ХВ:</b>",
            "1) Відкладений Stop/Limit → <b>ВИДАЛИТИ</b>.",
            "2) Поза (до SL ≤ 1R) → <b>ЗАКРИТИ РУКАМИ</b> (SL не чіпати!).",
            "3) У плюсі (SL > 1R і TP > 2R) → <b>НЕ ЧІПАТИ</b>.",
            "4) Біля цілі (TP ≤ 1.5–2R) → <b>TP на +5R</b>.",
        ])
    return "\n".join(lines)

def eval_alerts(now_k: datetime, events: list, sent: set):
    grp, out = {}, []
    for ev in events:
        grp.setdefault(ev["time"].strftime("%Y-%m-%d %H:%M"), []).append(ev)
    for k, evs in sorted(grp.items()):
        t = evs[0]["time"]
        m_left = (t - now_k).total_seconds() / 60.0
        titles = "\n".join(f"• [{e['ccy']}] {e['title']}" for e in evs)
        hhmm, s5, p3, c5 = f"{t:%H:%M}", f"{t-timedelta(minutes=5):%H:%M}", f"{t-timedelta(minutes=3):%H:%M:%S}", f"{t+timedelta(minutes=5):%H:%M}"

        if 15.0 < m_left <= 20.5 and f"{k}|20" not in sent:
            out.append(f"🔵 <b>T-20 ХВ — новина о {hhmm}</b>\n{titles}\n\n⏱️ Дедлайн: <b>{s5}</b> (проп {p3}). Наступний пінг о <b>{t-timedelta(minutes=10):%H:%M}</b>.")
            sent.add(f"{k}|20")
        elif 7.0 < m_left <= 10.5 and f"{k}|10" not in sent:
            out.append(f"🟡 <b>T-10 ХВ — новина о {hhmm}</b>\n{titles}\n\n⏳ Відкрий Match Trader! Дедлайн усіх дій: <b>{s5}</b> (проп {p3}).")
            sent.add(f"{k}|10")
        elif 3.0 < m_left <= 6.5 and f"{k}|6" not in sent:
            out.append(f"🚨 <b>T-6 ХВ — ДІЙ ЗАРАЗ! Новина о {hhmm}</b>\n{titles}\n\n⛔ <b>ЗАВЕРШИ ВСЕ ДО {s5}</b> (запас 2 хв до {p3}):\n1) Відкладені → <b>ВИДАЛИТИ</b>.\n2) Поза (SL ≤ 1R) → <b>ЗАКРИТИ РУКАМИ</b>.\n3) Біля TP (≤ 2R) → <b>TP на +5R</b>.\n4) У плюсі → <b>НЕ ЧІПАТИ</b>.")
            sent.add(f"{k}|6")
        elif -8.0 <= m_left <= -5.0 and f"{k}|+5" not in sent:
            out.append(f"🟢 <b>T+5 ХВ — вікно {hhmm} закрито ({c5})</b>\n• До 21:30 можна повернути ордер (якщо рівень цілий) або повернути TP.")
            sent.add(f"{k}|+5")
    return out

def send_tg(text: str):
    if not TG_TOKEN or not TG_CHAT_ID:
        raise RuntimeError("Не задано TG_BOT_TOKEN або TG_CHAT_ID!")
    requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                  json={"chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML"}, timeout=15).raise_for_status()

def run_slot():
    now_u = datetime.now(timezone.utc)
    base = now_u.replace(minute=0, second=0, microsecond=0)
    s_u = base + timedelta(hours=1) if now_u.minute >= 15 else base
    e_u = s_u + timedelta(hours=1) - timedelta(seconds=1)
    evs, src, warn = get_news(s_u, e_u)
    print(f"Slot {s_u.astimezone(KYIV_TZ):%H:%M}-{e_u.astimezone(KYIV_TZ):%H:%M} Київ | {src} | HIGH: {len(evs)}")
    if warn and not evs:
        send_tg(f"⚠️ <b>Збій слота {s_u.astimezone(KYIV_TZ):%H:00} Київ:</b>\n{warn}")
        return
    if not evs:
        return
    sent, stop_k = set(), max(e["time"] for e in evs) + timedelta(minutes=6)
    while True:
        now_k = datetime.now(KYIV_TZ)
        for m in eval_alerts(now_k, evs, sent):
            send_tg(m)
        if now_k >= stop_k:
            break
        time.sleep(15)

def run_ttl():
    now_k = datetime.now(KYIV_TZ)
    wait = (now_k.replace(hour=21, minute=25, second=0, microsecond=0) - now_k).total_seconds()
    if 0 < wait <= 2400:
        time.sleep(wait)
    send_tg("⏰ <b>TTL 21:30 (залишилось 5 хв):</b>\n1) Зніми ВСІ неактивовані ордери.\n2) Перевір інтрадей-позиції (WTI, ДНК 2).")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["daily", "slot", "ttl", "test"], default="daily")
    mode = p.parse_args().mode
    if mode == "test":
        nk = datetime.now(KYIV_TZ)
        send_tg(f"🧪 <b>ТЕСТ GITHUB SHIELD OK</b> — {nk:%d.%m.%Y %H:%M:%S} Київ.")
        send_tg(format_daily(nk))
    elif mode == "daily":
        send_tg(format_daily(datetime.now(KYIV_TZ)))
    elif mode == "slot":
        run_slot()
    else:
        run_ttl()
