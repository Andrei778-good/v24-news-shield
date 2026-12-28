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
        "\n<b>✅ ЧЕКЛІСТ ПЕРЕД КНОПКОЮ (v10 · #675976):</b>",
        "1) <b>D-1</b> закрита на TV (<b>OANDA</b> / <b>TICKMILL:BRENT</b> / <b>THINKMARKETS:WTI</b> / <b>BINANCE</b>), не по Polygon/MT.",
        "2) <b>«Поїзд не пішов»</b> (поточна ціна о 16:30) та рамка <b>≤ 1.00 ATR(14)</b> виконані.",
        "3) Пріоритет: <b>ДНК 1 &gt; ДНК 2 &gt; ДНК 3 &gt; Модуль B &gt; Модуль C</b> (макс. 1 FX-ордер у Модулі B).",
        "4) Ризик/дросель: день <b>&gt; -$100</b>; при DD <b>≤ -$400</b> → ДНК 1 <b>x0.5</b>, решта <b>ПАУЗА</b>.",
        "5) <b>Маржа ≤ 65% min(Bal, Eq)</b> (проп ≤ 70%!), спред MT <b>≤ 25% SL</b>. Факт-плечі #675976: <b>XAU 1:5</b> | <b>XAG 1:5</b> | <b>FX 1:50</b> | <b>BTC 1:2</b> | <b>BRENT/WTI 1:1</b> (кап 30% або соло 65%).",
        "6) 🧪 <b>Модуль C (2-й пріоритет · LP20):</b> тільки якщо не заважає v2.4, маржа <b>≤ 65%</b>, 0.01 лота ≤ 1R (XAG ATR ≤ $4.00) і <b>Жорсткий T-5</b>.",
        "7) Кинь у Gemini <b>скрін квитка MT</b> (+ SL/TP одразу, BE OFF, <i>Instrument Details</i> при сумніві по плечу) на аудит <b>🚨 Червона сирена</b>.",
    ])
    return "\n".join(lines)

def format_ttl(now_k: datetime):
    is_friday = (now_k.weekday() == 4)
    lines = [
        f"⏰ <b>TTL 21:30 (залишилось 5 хв) — {now_k:%d.%m.%Y} ({now_k:%a})</b>",
        "1) Рівно о <b>21:30 Київ</b> видали <b>ВСІ неактивовані GTC-ордери</b> (Тризуба та Модуля B).",
        "2) Перевір <b>EOD</b> по відкритих позах: <b>WTI / ДНК 2</b> — 1д; <b>ДНК 3 / Модуль C (LP20)</b> — 3д; інші <b>ДНК 1 та Модуль B</b> — 5д.",
        "3) <b>Тихий щит:</b> якщо поза йде через ніч і до SL ≤ 1R — завтра о <b>06:00</b> перевір ранкові новини та постав будильник <b>T-6 хв</b>.",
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
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    for i in range(0, len(text), 3900):
        chunk = text[i:i+3900]
        for attempt in range(1, 4):
            try:
                r = requests.post(
                    url,
                    json={
                        "chat_id": TG_CHAT_ID,
                        "text": chunk,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    },
                    timeout=(10, 30),
                )
                if r.status_code == 200:
                    break
                if r.status_code == 429:
                    retry_after = r.json().get("parameters", {}).get("retry_after", 5)
                    print(f"[TG] 429 rate limit, sleep {retry_after + 1}s")
                    time.sleep(retry_after + 1)
                    continue
                if 500 <= r.status_code < 600:
                    print(f"[TG] HTTP {r.status_code}, retry {attempt}/3")
                    time.sleep(3 * attempt)
                    continue
                print(f"[TG] Permanent error {r.status_code}: {r.text}")
                break
            except (requests.exceptions.ConnectTimeout, requests.exceptions.ConnectionError) as e:
                print(f"[TG] Connect error ({attempt}/3): {e}")
                time.sleep(3 * attempt)
            except requests.exceptions.ReadTimeout as e:
                print(f"[TG] ReadTimeout (30s) — skip retry to avoid duplicate: {e}")
                break

def run_slot():
    now_u = datetime.now(timezone.utc)
    # Вікно: від (зараз - 10 хв) до (зараз + 85 хв), щоб о :00 ловити і T+5 минулих, і T-20 для подій на початку наступної години
    s_u = now_u - timedelta(minutes=10)
    e_u = now_u + timedelta(minutes=85)
    evs, src, warn = get_news(s_u, e_u)
    print(f"Slot {now_u.astimezone(KYIV_TZ):%H:%M} Київ | {src} | HIGH: {len(evs)}")
    if warn and not evs:
        send_tg(f"⚠️ <b>Збій слота {now_u.astimezone(KYIV_TZ):%H:%M} Київ:</b>\n{warn}")
        return
    if not evs:
        return
    sent = set()
    hard_stop_k = datetime.now(KYIV_TZ) + timedelta(minutes=58)
    ev_stop_k = max(e["time"] for e in evs) + timedelta(minutes=6)
    stop_k = min(hard_stop_k, ev_stop_k)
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
        send_tg(f"🧪 <b>ТЕСТ ТИХИЙ ЩИТ v10 OK</b> — {nk:%d.%m.%Y %H:%M:%S} Київ.")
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
