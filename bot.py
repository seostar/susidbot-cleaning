import os
import io
import json
import re
import telebot
import pytz
import requests
import random
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont

# --- КОНФІГУРАЦІЯ ---
TOKEN = os.getenv('TELEGRAM_TOKEN')
TIMEZONE = pytz.timezone('Europe/Kyiv')

try:
    CHAT_ID = int(os.getenv('CHAT_ID')) if os.getenv('CHAT_ID') else None
    THREAD_ID = int(os.getenv('THREAD_ID')) if os.getenv('THREAD_ID') and os.getenv('THREAD_ID').strip() else None
except (ValueError, TypeError) as e:
    print(f"❌ Помилка ID: {e}")
    exit(1)

bot = telebot.TeleBot(TOKEN)

MONTHS_MAP = {
    1: ['січ', 'янв'], 2: ['лют', 'фев'], 3: ['берез', 'март'],
    4: ['квіт', 'апр'], 5: ['трав', 'май'], 6: ['черв', 'июн'],
    7: ['лип', 'июл'], 8: ['серп', 'авг'], 9: ['верес', 'сент'],
    10: ['жовт', 'окт'], 11: ['лист', 'нояб'], 12: ['груд', 'дек']
}

UKR_MONTHS = {
    1: "січень", 2: "лютий", 3: "березень", 4: "квітень", 5: "травень", 6: "червень",
    7: "липень", 8: "серпень", 9: "вересень", 10: "жовтень", 11: "листопад", 12: "грудень"
}

# --- ДОПОМІЖНІ ФУНКЦІЇ ---
def load_json(path):
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            try: return json.load(f)
            except: return {}
    return {}

def save_json(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

def get_billing_period(now):
    if now.day >= 25:
        if now.month == 12: return 1, now.year + 1
        else: return now.month + 1, now.year
    else:
        return now.month, now.year

def plural_uk(n, form1, form2, form5):
    n = abs(int(n))
    if 11 <= (n % 100) <= 19:
        return form5
    last = n % 10
    if last == 1:
        return form1
    if 2 <= last <= 4:
        return form2
    return form5

def format_money(amount):
    return f"{int(amount):,}".replace(",", " ")

def calculate_streak(history, active_apps, current_m, current_y):
    active_set = set(str(a) for a in active_apps)
    if not active_set:
        return 0
    streak = 0

    curr_key = f"{current_m:02d}-{current_y}"
    curr_paid = set(str(a) for a in history.get(curr_key, []))
    if active_set.issubset(curr_paid):
        streak += 1

    m, y = current_m, current_y
    for _ in range(36):
        m -= 1
        if m == 0:
            m = 12
            y -= 1
        key = f"{m:02d}-{y}"
        if key not in history:
            break
        paid_set = set(str(a) for a in history.get(key, []))
        if active_set.issubset(paid_set):
            streak += 1
        else:
            break
    return streak

# --- ГЕНЕРАТОР СВІТЛИХ КАРТОК (PILLOW) ---
def load_font(size, bold=False):
    candidates = (
        [
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
            "/usr/share/fonts/truetype/ubuntu/UbuntuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold else
        [
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
            "/usr/share/fonts/truetype/ubuntu/UbuntuSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()

def text_size(draw, text, font):
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]

def generate_card(mode, month_name, year, paid_count, total_count, monthly_fee, streak):
    W, H = 1080, 860
    img = Image.new("RGB", (W, H), "#F1F5F9")
    draw = ImageDraw.Draw(img)

    themes = {
        "start": {
            "accent": "#2563EB",
            "accent_dark": "#1E40AF",
            "badge_bg": "#EFF6FF",
            "badge_border": "#BFDBFE",
            "badge_text": "ЗБІР ВІДКРИТО",
            "subtitle": "Щомісячний збір на прибирання під'їзду",
            "footer": "Номер картки для копіювання — у тексті під картинкою",
        },
        "report": {
            "accent": "#059669",
            "accent_dark": "#065F46",
            "badge_bg": "#ECFDF5",
            "badge_border": "#A7F3D0",
            "badge_text": "ПРОМІЖНИЙ ЗВІТ",
            "subtitle": "Актуальний статус збору на чистоту",
            "footer": "Дякуємо кожному добросусіду за затишок у домі",
        },
        "reminder": {
            "accent": "#D97706",
            "accent_dark": "#92400E",
            "badge_bg": "#FFFBEB",
            "badge_border": "#FDE68A",
            "badge_text": "ФІНІШНА ПРЯМА",
            "subtitle": "Закриваємо місячний фонд прибирання",
            "footer": "Номер картки для копіювання — у тексті під картинкою",
        },
        "closed": {
            "accent": "#059669",
            "accent_dark": "#065F46",
            "badge_bg": "#ECFDF5",
            "badge_border": "#A7F3D0",
            "badge_text": "100% ЗАКРИТО",
            "subtitle": "Усі квартири в зборі — ідеальний місяць",
            "footer": "Дякуємо кожному добросусіду за пунктуальність",
        },
    }
    t = themes[mode]

    # Основна біла картка
    draw.rounded_rectangle([40, 40, W - 40, H - 40], radius=36, fill="#FFFFFF", outline="#E2E8F0", width=2)

    X_LEFT, X_RIGHT = 92, W - 92

    # Шрифти
    f_brand = load_font(22, bold=True)
    f_badge = load_font(21, bold=True)
    f_title = load_font(66, bold=True)
    f_sub = load_font(27, bold=False)
    f_label = load_font(20, bold=True)
    f_kpi = load_font(48, bold=True)
    f_big_pct = load_font(84, bold=True)
    f_stat_main = load_font(32, bold=True)
    f_stat_sub = load_font(25, bold=False)
    f_banner = load_font(25, bold=True)
    f_streak = load_font(23, bold=True)
    f_footer = load_font(22, bold=False)

    # Верхня шапка: бренд + бейдж
    draw.ellipse([X_LEFT, 95, X_LEFT + 18, 113], fill=t["accent"])
    draw.text((X_LEFT + 30, 90), "ДОБРОСУСІДИ • ФОНД ЧИСТОТИ", font=f_brand, fill="#64748B")

    bw, bh = text_size(draw, t["badge_text"], f_badge)
    pad_x, pad_y = 22, 11
    bx2 = X_RIGHT
    bx1 = bx2 - bw - pad_x * 2
    by1, by2 = 82, 82 + bh + pad_y * 2
    draw.rounded_rectangle([bx1, by1, bx2, by2], radius=22, fill=t["badge_bg"], outline=t["badge_border"], width=2)
    draw.text((bx1 + pad_x, by1 + pad_y - 2), t["badge_text"], font=f_badge, fill=t["accent_dark"])

    # Заголовок (місяць і рік)
    title_text = f"{month_name.upper()} {year}"
    draw.text((X_LEFT, 152), title_text, font=f_title, fill="#0F172A")
    draw.text((X_LEFT, 236), t["subtitle"], font=f_sub, fill="#64748B")

    # Центральний блок статистики
    draw.rounded_rectangle([X_LEFT, 304, X_RIGHT, 646], radius=26, fill="#F8FAFC", outline="#E2E8F0", width=2)

    sx1, sx2 = 132, W - 132
    bar_w = sx2 - sx1
    percent = round((paid_count / total_count) * 100) if total_count > 0 else 0
    left_count = max(0, total_count - paid_count)
    collected_sum = paid_count * monthly_fee
    target_sum = total_count * monthly_fee

    if mode == "start":
        # Два KPI-блоки
        mid_gap = 28
        box_w = (bar_w - mid_gap) // 2

        # Лівий блок: сума
        draw.rounded_rectangle([sx1, 338, sx1 + box_w, 502], radius=20, fill="#FFFFFF", outline="#E2E8F0", width=2)
        draw.text((sx1 + 28, 362), "МІСЯЧНИЙ ВНЕСОК", font=f_label, fill="#64748B")
        draw.text((sx1 + 28, 404), f"{monthly_fee} грн", font=f_kpi, fill=t["accent"])

        # Правий блок: команда
        rx1 = sx1 + box_w + mid_gap
        draw.rounded_rectangle([rx1, 338, sx2, 502], radius=20, fill="#FFFFFF", outline="#E2E8F0", width=2)
        draw.text((rx1 + 28, 362), "КОМАНДА ЧИСТОТИ", font=f_label, fill="#64748B")
        apt_word = plural_uk(total_count, "квартира", "квартири", "квартир")
        draw.text((rx1 + 28, 404), f"{total_count} {apt_word}", font=f_kpi, fill="#0F172A")

        # Нижня секція в центральному блоці
        if paid_count > 0:
            early_txt = f"Вже сплатили наперед: {paid_count} з {total_count} кв. ({percent}%)"
            draw.text((sx1, 534), early_txt, font=f_banner, fill="#059669")
            draw.rounded_rectangle([sx1, 580, sx2, 608], radius=14, fill="#E2E8F0")
            fill_w = max(28, int(bar_w * percent / 100))
            draw.rounded_rectangle([sx1, 580, sx1 + fill_w, 608], radius=14, fill="#059669")
        else:
            draw.rounded_rectangle([sx1, 536, sx2, 610], radius=16, fill=t["badge_bg"], outline=t["badge_border"], width=1)
            hint_text = "Після оплати напишіть у чат:  номер+   (наприклад: 26+)"
            hw, hh = text_size(draw, hint_text, f_banner)
            draw.text((sx1 + (bar_w - hw) // 2, 536 + (74 - hh) // 2 - 2), hint_text, font=f_banner, fill=t["accent_dark"])

    else:
        # Великий відсоток зліва
        pct_text = f"{percent}%"
        draw.text((sx1, 332), pct_text, font=f_big_pct, fill=t["accent"])

        # Лічильник квартир і сума справа
        apt_stat = f"{paid_count} з {total_count} {plural_uk(total_count, 'квартири', 'квартир', 'квартир')}"
        sum_stat = f"{format_money(collected_sum)} / {format_money(target_sum)} грн"

        aw, _ = text_size(draw, apt_stat, f_stat_main)
        sw, _ = text_size(draw, sum_stat, f_stat_sub)
        draw.text((sx2 - aw, 348), apt_stat, font=f_stat_main, fill="#0F172A")
        draw.text((sx2 - sw, 396), sum_stat, font=f_stat_sub, fill="#64748B")

        # Прогрес-бар
        draw.rounded_rectangle([sx1, 464, sx2, 504], radius=20, fill="#E2E8F0")
        if percent > 0:
            fill_w = max(40, int(bar_w * percent / 100))
            draw.rounded_rectangle([sx1, 464, sx1 + fill_w, 504], radius=20, fill=t["accent"])

        # Плашка статусу
        draw.rounded_rectangle([sx1, 538, sx2, 612], radius=16, fill=t["badge_bg"], outline=t["badge_border"], width=1)
        if left_count == 0:
            status_txt = f"Місяць закрито на 100% — зібрано {format_money(collected_sum)} грн!"
        else:
            left_word = plural_uk(left_count, "квартира", "квартири", "квартир")
            rem_sum = format_money(left_count * monthly_fee)
            status_txt = f"До 100% залишилось: {left_count} {left_word} ({rem_sum} грн)"
        stw, sth = text_size(draw, status_txt, f_banner)
        draw.text((sx1 + (bar_w - stw) // 2, 538 + (74 - sth) // 2 - 2), status_txt, font=f_banner, fill=t["accent_dark"])

    # Смужка серії (стрік)
    if streak >= 2:
        m_word = plural_uk(streak, "МІСЯЦЬ", "МІСЯЦІ", "МІСЯЦІВ")
        s_text = f"СЕРІЯ БЕЗ БОРГІВ: {streak} {m_word} ПОСПІЛЬ НА 100%"
        s_bg, s_border, s_fg = "#FFFBEB", "#FDE68A", "#B45309"
    elif streak == 1:
        s_text = "ПОПЕРЕДНІЙ МІСЯЦЬ ЗАКРИТО НА 100% — ТРИМАЄМО ТЕМП!"
        s_bg, s_border, s_fg = "#ECFDF5", "#A7F3D0", "#047857"
    else:
        s_text = "ЧИСТОТА ПІД'ЇЗДУ — НАША СПІЛЬНА СПРАВА"
        s_bg, s_border, s_fg = "#F8FAFC", "#E2E8F0", "#475569"

    draw.rounded_rectangle([X_LEFT, 674, X_RIGHT, 738], radius=18, fill=s_bg, outline=s_border, width=2)
    stw, sth = text_size(draw, s_text, f_streak)
    draw.text((X_LEFT + ((X_RIGHT - X_LEFT) - stw) // 2, 674 + (64 - sth) // 2 - 2), s_text, font=f_streak, fill=s_fg)

    # Підвал
    fw, _ = text_size(draw, t["footer"], f_footer)
    draw.text(((W - fw) // 2, 764), t["footer"], font=f_footer, fill="#94A3B8")

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    buf.seek(0)
    buf.name = "card.png"
    return buf

# --- СИНХРОНІЗАЦІЯ З GOOGLE SHEETS ---
def sync_to_google(history, config):
    script_url = os.getenv('GOOGLE_SCRIPT_URL')
    if not script_url:
        print("ℹ️ GOOGLE_SCRIPT_URL не знайдено. Синхронізація пропущена.")
        return

    print("🚀 Відправка даних в Google Sheets...")
    payload = {
        "history": history,
        "active_apartments": config.get('active_apartments', [])
    }

    try:
        response = requests.post(script_url, json=payload, timeout=10)
        if response.status_code == 200:
            print("✅ Дані успішно оновлено в Google Таблиці.")
        else:
            print(f"⚠️ Google Script повернув помилку: {response.status_code} - {response.text}")
    except Exception as e:
        print(f"❌ Помилка з'єднання з Google: {e}")

# --- СМАРТ-СКАНУВАННЯ ---
def scan_chat(config, history, now):
    active_apps = [str(a) for a in config.get('active_apartments', [])]
    valid_triggers = ['опл', 'спла', 'скин', 'перек', '✅', '➕', 'плюс', 'грн', 'за']

    print("🔍 Сканую чат (всі нові повідомлення)...")

    try:
        all_updates = []
        offset = None

        while True:
            batch = bot.get_updates(offset=offset, limit=100, timeout=5)
            if not batch:
                break
            all_updates.extend(batch)
            offset = batch[-1].update_id + 1
            if len(batch) < 100:
                break

        print(f"📥 Отримано оновлень: {len(all_updates)}")

        for u in all_updates:
            msg_obj = u.message or u.edited_message
            if not msg_obj or msg_obj.chat.id != CHAT_ID:
                continue
            if msg_obj.from_user and msg_obj.from_user.is_bot:
                continue

            text = (msg_obj.text or msg_obj.caption or "").lower().strip()
            if not text:
                continue

            found_apps = [w for w in re.findall(r'\d+', text) if w in active_apps]
            if not found_apps:
                continue

            is_payment = (
                any(t in text for t in valid_triggers)
                or bool(re.search(r'(\d+\s*\+|\+\s*\d+)', text))
                or len(text) < 10
            )

            if is_payment:
                target_keys = []
                explicit_months = []
                for m_idx, roots in MONTHS_MAP.items():
                    if any(root in text for root in roots):
                        explicit_months.append(m_idx)

                multi_match = re.search(r'(\d+)\s*(міс|мес)', text)
                months_count = int(multi_match.group(1)) if multi_match else 1
                current_billing_m, current_billing_y = get_billing_period(now)

                if explicit_months:
                    for m in explicit_months:
                        y = now.year
                        if now.month == 12 and m < 6: y += 1
                        if now.month < 6 and m > 9: y -= 1
                        target_keys.append(f"{m:02d}-{y}")
                elif months_count > 1:
                    for i in range(months_count):
                        total_m = current_billing_m + i
                        calc_m = ((total_m - 1) % 12) + 1
                        calc_y = current_billing_y + ((total_m - 1) // 12)
                        target_keys.append(f"{calc_m:02d}-{calc_y}")
                else:
                    target_keys.append(f"{current_billing_m:02d}-{current_billing_y}")

                newly_added = False
                for key in set(target_keys):
                    if key not in history:
                        history[key] = []
                    for app in set(found_apps):
                        if app not in history[key]:
                            history[key].append(app)
                            newly_added = True
                            print(f"💰 Зараховано: кв. {app} за період {key}")

                if newly_added:
                    try:
                        bot.set_message_reaction(
                            CHAT_ID,
                            msg_obj.message_id,
                            [telebot.types.ReactionTypeEmoji("👍")]
                        )
                    except Exception as react_e:
                        print(f"ℹ️ Реакцію не поставлено: {react_e}")

        if offset is not None:
            bot.get_updates(offset=offset, limit=1, timeout=0)

    except Exception as e:
        print(f"⚠️ Помилка сканування: {e}")

    return history

# --- ВІДПРАВКА ПОВІДОМЛЕНЬ ---
def process_notifications(config, history, now):
    target_m, target_y = get_billing_period(now)
    key = f"{target_m:02d}-{target_y}"

    active = sorted([str(a) for a in config.get('active_apartments', [])], key=int)
    raw_paid = [str(a) for a in history.get(key, []) if str(a) in active]
    paid_unique = sorted(list(set(raw_paid)), key=int)
    unpaid = [a for a in active if a not in paid_unique]

    early_birds = []
    for a in raw_paid:
        if a not in early_birds:
            early_birds.append(a)
        if len(early_birds) == 3:
            break

    total_count = len(active)
    paid_count = len(paid_unique)
    left_count = len(unpaid)
    percent = round((paid_count / total_count) * 100) if total_count > 0 else 0
    streak = calculate_streak(history, active, target_m, target_y)

    month_name = UKR_MONTHS[target_m]
    day = now.day
    is_manual = (os.getenv('GITHUB_EVENT_NAME') == 'workflow_dispatch')

    fmt_data = {
        "month_name": month_name,
        "year": target_y,
        "neighbors_list": ", ".join(active),
        "card": config['card_details'],
        "amount": config['monthly_fee'],
        "paid_list": ", ".join(paid_unique) if paid_unique else "—",
        "unpaid_list": ", ".join(unpaid) if unpaid else "всі молодці! 🎉",
        "early_birds": ", ".join(early_birds) if early_birds else "ще є шанс бути першими!",
        "paid_count": paid_count,
        "total_count": total_count,
        "left_count": left_count,
        "percent": percent,
    }

    msg = None
    card_mode = None
    should_pin = False

    if day == 1:
        print("📅 Сьогодні 1-ше число. Готуємо ПРИВІТАННЯ.")
        template = config['templates'][target_m - 1]
        msg = template.format(**fmt_data)
        if paid_unique:
            msg += f"\n\n🌟 <b>Вже сплатили наперед:</b> кв. {', '.join(paid_unique)}"
        card_mode = "start"
        should_pin = True

    elif day == 11:
        print("📅 Сьогодні 11-те число. Готуємо ЗВІТ.")
        if not unpaid:
            tpl = random.choice(config['closed_templates'])
            card_mode = "closed"
        else:
            tpl = random.choice(config['report_templates'])
            card_mode = "report"
        msg = tpl.format(**fmt_data)

    elif day == 19:
        print("📅 Сьогодні 19-те число. Готуємо НАГАДУВАННЯ.")
        if unpaid:
            tpl = random.choice(config['reminder_templates'])
            card_mode = "reminder"
        else:
            tpl = random.choice(config['closed_templates'])
            card_mode = "closed"
        msg = tpl.format(**fmt_data)

    else:
        print(f"📆 Сьогодні {day}-те число. Повідомлення за графіком не передбачені.")
        if is_manual:
            print("ℹ️ Ручний запуск: Тільки сканування.")

    if msg and card_mode:
        sent_msg = None
        try:
            card_img = generate_card(
                mode=card_mode,
                month_name=month_name,
                year=target_y,
                paid_count=paid_count,
                total_count=total_count,
                monthly_fee=config['monthly_fee'],
                streak=streak
            )
            sent_msg = bot.send_photo(
                CHAT_ID,
                card_img,
                caption=msg,
                message_thread_id=THREAD_ID,
                parse_mode='HTML'
            )
            print("✅ Картку з повідомленням відправлено.")
        except Exception as img_e:
            print(f"⚠️ Не вдалося відправити картку ({img_e}), відправляю текстом...")
            try:
                sent_msg = bot.send_message(
                    CHAT_ID,
                    msg,
                    message_thread_id=THREAD_ID,
                    parse_mode='HTML'
                )
                print("✅ Текстове повідомлення відправлено.")
            except Exception as e:
                print(f"❌ Помилка відправки Telegram: {e}")

        if sent_msg and should_pin:
            try:
                bot.unpin_all_chat_messages(CHAT_ID)
                bot.pin_chat_message(CHAT_ID, sent_msg.message_id)
                print("📌 Повідомлення закріплено.")
            except Exception as pin_e:
                print(f"⚠️ Не вдалося закріпити: {pin_e}")

# --- MAIN ---
def run():
    now = datetime.now(TIMEZONE)
    print(f"🕒 Запуск бота: {now.strftime('%Y-%m-%d %H:%M:%S')} (Kyiv)")

    config = load_json('config.json')
    history = load_json('history.json')

    # 1. Скануємо чат та зберігаємо історію
    history = scan_chat(config, history, now)
    save_json('history.json', history)

    # 2. Синхронізація з Google Таблицею
    sync_to_google(history, config)

    # 3. Відправка повідомлень із захистом від затримок GitHub Actions
    is_manual = (os.getenv('GITHUB_EVENT_NAME') == 'workflow_dispatch')

    target_m, target_y = get_billing_period(now)
    notif_flag = f"{target_m:02d}-{target_y}_day_{now.day}"
    sent_logs = history.get("sent_logs", [])

    is_daytime = 9 <= now.hour < 22
    is_send_time = (now.day in [1, 11, 19] and notif_flag not in sent_logs and is_daytime)

    if is_send_time or is_manual:
        process_notifications(config, history, now)
        if not is_manual and is_send_time:
            history.setdefault("sent_logs", []).append(notif_flag)
            save_json('history.json', history)
    else:
        if now.day in [1, 11, 19] and notif_flag not in sent_logs and not is_daytime:
            print("ℹ️ Сканування завершено. Відправка відкладена: дозволено з 09:00 до 22:00.")
        else:
            print("ℹ️ Сканування та синхронізація завершені (відправка зараз не потрібна або вже виконана).")

if __name__ == "__main__":
    run()
