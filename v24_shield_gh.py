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
    r = requests.get(
        url,
        headers={"Origin": "https://www.fxstreet.com", "Referer": "https://www.fxstreet.com/", "User-Agent": "Mozilla/5.0"},
        timeout=15,
    )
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
    is_morning = now_k.hour < 14
    slot_tag = "06:00" if is_morning else "15:25"

    # Компактний формат у тихі дні без новин HIGH і без збоїв джерела
    if not evs and not warn:
        lines = [
            f"🛡️ <b>ТИХИЙ ЩИТ v10 — {now_k:%d.%m.%Y} ({slot_tag} Київ)</b>",
            f"🟢 <b>0 HIGH</b> (<i>{src}</i>) | Вхід: <b>{ent_str}</b> | TTL: <b>21:30</b>",
        ]
        if is_morning:
            lines.append("🔕 Немає поз → ігноруй до <b>15:25</b>. Перенесена поза з SL ≤ 1R → контроль вручну.")
        else:
            lines.append("📦 Авто-слоти <b>16:00–21:30</b> активні. У Gemini: Звірка + D1 TV + шапка MT.")
        return "\n".join(lines)

    # Повний формат у дні з новинами HIGH або при збої календаря
    lines = [
        f"🛡️ <b>ТИХИЙ ЩИТ ±5 ХВ (v10) — {now_k:%d.%m.%Y} ({slot_tag} Київ)</b>",
        f"Джерело: <i>{src}</i> | Фільтр: <b>HIGH (УСІ ВАЛЮТИ)</b> | Авто-слоти: <b>16:00–21:30</b>",
    ]
    if warn:
        lines.append(f"\n{warn}")
    lines.append(f"\n⏰ <b>ПЕРЕНОС ВХОДУ (2.5):</b> ставимо о <b>{ent_str}</b>!" if shifted else f"\n✅ <b>ЧАС ВХОДУ:</b> штатно о <b>{ent_str} Київ</b>.")

    if evs:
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

    if is_morning:
        lines.extend([
            "\n<b>🔕 РЕЖИМ «ТИХИЙ ЩИТ» (до 16:00):</b>",
            "• Немає відкритих поз → ігноруй новини до <b>15:25</b>.",
            "• Є перенесена поза в плюсі (SL &gt; 1R і TP &gt; 2R) → не чіпай.",
            "• Є перенесена слабка поза (до SL ≤ 1R) → постав ручний будильник <b>T-6 хв</b> або закрий завчасно!",
        ])
    else:
        lines.extend([
            "\n<b>📦 ПАКЕТ ДЛЯ GEMINI (15:25):</b>",
            "• Скинь Звірку + Щит + D1-скріни кандидатів TV + шапку MT (і <i>Instrument Details</i> для нових активів).",
            "• Авто-пінги T-20/T-10/T-6/T+5 активні у вікні <b>16:00–21:30</b>.",
        ])
    return "\n".join(lines)

def format_pre_entry(now_k: datetime):
    s_k = now_k.replace(hour=0, minute=0, second=0, microsecond=0)
    evs, src, warn = get_news(s_k.astimezone(timezone.utc), (s_k + timedelta(days=1) - timedelta(seconds=1)).astimezone(timezone.utc))
    ent_str, shifted = compute_entry(evs, now_k)
    near_evs = [
