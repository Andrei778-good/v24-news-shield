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
            "2) Поза v2.4 (до SL ≤ 1R) → <b>ЗАКРИТИ РУКАМИ</b> (SL не чіпати!).",
            "3) Поза v2.4 у плюсі (SL &gt; 1R і TP &gt; 2R) → <b>НЕ ЧІПАТИ</b>.",
            "4) Поза v2.4 біля цілі (TP ≤ 1.5–2R) → <b>TP на +5R</b>.",
            "5) 🧪 <b>Модуль C (LP20)</b> → <b>ЖОРСТКИЙ T-5: ЗАКРИТИ РУКАМИ</b> по ринку (завжди, 0 порушень ±3 хв)!",
        ])
    return "\n".join(lines)

def format_pre_entry(now_k: datetime):
    s_k = now_k.replace(hour=0, minute=0, second=0, microsecond=0)
    evs, src, warn = get_news(s_k.astimezone(timezone.utc), (s_k + timedelta(days=1) - timedelta(seconds=1)).astimezone(timezone.utc))
    ent_str, shifted = compute_entry(evs, now_k)
    near_evs = [
        e for e in evs
        if timedelta(minutes=-15) <= (e["time"] - now_k) <= timedelta(hours=3)
    ]

    lines = [
        f"🎯 <b>PRE-ENTRY ПІНГ (16:15) — {now_k:%d.%m.%Y} Київ</b>",
        f"⏰ Час виставлення ордерів: <b>{ent_str}{' (ПЕРЕНОС!)' if shifted else ''}</b> | TTL: <b>21:30</b> | Джерело: <i>{src}</i>",
    ]
    if warn:
        lines.append(warn)
    if near_evs:
        lines.append("🔴 Найближчі події HIGH: " + ", ".join(f"{e['time']:%H:%M} [{e['ccy']}]" for e in near_evs))
    else:
        lines.append("🟢 Близьких червоних новин у слоті входу немає.")

    lines.extend([
        "\n<b>✅ ЧЕКЛІСТ ПЕРЕД КНОПКОЮ (до 16:30):</b>",
        "1) <b>D-1</b> закрита суворо на TV (<b>OANDA</b> 17:00 NY / <b>BINANCE</b> 00:00 UTC), не по Polygon/MT.",
        "2) <b>«Поїзд не пішов»</b> та рамка <b>≤ 1.00 ATR(14)</b> виконані на поточній ціні.",
        "3) Пріоритет: <b>ДНК 1 &gt; ДНК 2 &gt; ДНК 3 &gt; Модуль B &gt; Модуль C</b> (макс. 1 FX-ордер у Модулі B).",
        "4) Ризик/дросель: денний збиток <b>&gt; -$100</b>; при DD <b>≤ -$400</b> → ДНК 1 <b>x0.5</b>, решта <b>ПАУЗА</b> (Модуль C: ПАУЗА на $10k / x0.5 на $25k+).",
        "5) Маржа: 1 нафта <b>≤ $3 000</b> (номінал ≤ $7 500), сумарна маржа v2.4 <b>≤ 70%</b>, спред MT <b>≤ 25% SL</b>.",
        "6) 🧪 <b>Модуль C (2-й пріоритет · XAU/XAG/JPY LP20):</b> вхід MKT тільки якщо НЕ заважає v2.4, маржа <b>≤ 65%</b>, 0.01 лота ≤ 1R (XAG ATR ≤ $4.00) і <b>Жорсткий T-5</b>.",
        "7) Кинь у чат <b>скрін заповненого квитка MT</b> (+ SL/TP одразу, BE/трейлінг OFF) на фінальну звірку.",
    ])
    return "\n".join(lines)

def format_ttl(now_k: datetime):
    is_friday = (now_k.weekday() == 4)
    lines = [
        f"⏰ <b>TTL 21:30 (залишилось 5 хв) — {now_k:%d.%m.%Y} ({now_k:%a})</b>",
        "1) Рівно о <b>21:30 Київ</b> видали <b>ВСІ неактивовані GTC-ордери</b> (Тризуба та Модуля B).",
        "2) Перевір <b>EOD</b> по відкритих позах: <b>WTI / ДНК 2</b> — 1д; <b>ДНК 3 / Модуль C (LP20)</b> — 3д; інші <b>ДНК 1 та Модуль B</b> — 5д.",
        "3) Перевір будильники <b>T-6 хв</b> на наступний день (для Модуля C — <b>Жорсткий T-5</b>!).",
    ]
    if is_friday:
        lines.extend([
            "\n<b>🗂️ П'ЯТНИЧНИЙ АУДИТ (v2.4 + Модуль C):</b>",
            "• Занести всі тижневі угоди (вкл. <code>MOD_C</code>) в <code>08_Live_Trade_Journal</code>.",
            "• Зафіксувати кейси в <code>09_Observations_Watchlist</code>.",
            "• Звірити 15 хв «Сканер vs Факт MT» та за потреби оновити <code>ACCOUNT_BALANCE</code> / <code>IS_THROTTLE</code> у YAML.",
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
            out.append(
                f"🚨 <b>T-6 ХВ — ДІЙ ЗАРАЗ! Новина о {hhmm}</b>\n{titles}\n\n"
                f"⛔ <b>ЗАВЕРШИ ВСЕ ДО {s5}</b> (запас 2 хв до {p3}):\n"
                f"1) Відкладені → <b>ВИДАЛИТИ</b>.\n"
                f"2) Поза v2.4 (SL ≤ 1R) → <b>ЗАКРИТИ РУКАМИ</b>.\n"
                f"3) Поза v2.4 біля TP (≤ 2R) → <b>TP на +5R</b>.\n"
                f"4) Поза v2.4 у плюсі → <b>НЕ ЧІПАТИ</b>.\n"
                f"5) 🧪 <b>Модуль C (LP20)</b> → <b>ЖОРСТКИЙ T-5: ЗАКРИТИ РУКАМИ</b>!"
            )
            sent.add(f"{k}|6")
        elif -8.0 <= m_left <= -5.0 and f"{k}|+5" not in sent:
            out.append(f"🟢 <b>T+5 ХВ — вікно {hhmm} закрито ({c5})</b>\n• До 21:30 можна повернути відкладений ордер v2.4 (якщо рівень цілий) або повернути TP.")
            sent.add(f"{k}|+5")
    return out

def send_tg(text: str):
    if not TG_TOKEN or not TG_CHAT_ID:
        raise RuntimeError("Не задано TG_BOT_TOKEN або TG_CHAT_ID!")
    for i in range(0, len(text), 3900):
        requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                      json={"chat_id": TG_CHAT_ID, "text": text[i:i+3900], "parse_mode": "HTML"}, timeout=15).raise_for_status()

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
    send_tg(format_ttl(datetime.now(KYIV_TZ)))

def run_pre_entry():
    now_k = datetime.now(KYIV_TZ)
    wait = (now_k.replace(hour=16, minute=15, second=0, microsecond=0) - now_k).total_seconds()
    if 0 < wait <= 2400:
        time.sleep(wait)
    send_tg(format_pre_entry(datetime.now(KYIV_TZ)))

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["daily", "slot", "pre_entry", "ttl", "test"], default="daily")
    mode = p.parse_args().mode
    if mode == "test":
        nk = datetime.now(KYIV_TZ)
        send_tg(f"🧪 <b>ТЕСТ GITHUB SHIELD OK</b> — {nk:%d.%m.%Y %H:%M:%S} Київ.")
        send_tg(format_daily(nk))
        send_tg(format_pre_entry(nk))
        send_tg(format_ttl(nk))
    elif mode == "daily":
        send_tg(format_daily(datetime.now(KYIV_TZ)))
    elif mode == "slot":
        run_slot()
    elif mode == "pre_entry":
        run_pre_entry()
    else:
        run_ttl()
