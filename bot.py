import os
import json
import re
import telebot
import pytz
import requests
import random
from datetime import datetime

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

# --- РОБОТА З ФАЙЛАМИ ---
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

            found_apps = []
            words = re.findall(r'\d+', text)
            for w in words:
                if w in active_apps:
                    found_apps.append(w)
            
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
                months_count = 1
                if multi_match:
                    months_count = int(multi_match.group(1))

                current_billing_m, current_billing_y = get_billing_period(now)
                
                if explicit_months:
                    for m in explicit_months:
                        y = now.year
                        if now.month == 12 and m < 6: y += 1 
                        if now.month < 6 and m > 9: y -= 1 
                        target_keys.append(f"{m:02d}-{y}")
                
                elif months_count > 1:
                    start_m = current_billing_m
                    start_y = current_billing_y
                    for i in range(months_count):
                        total_m = start_m + i
                        calc_m = ((total_m - 1) % 12) + 1
                        calc_y = start_y + ((total_m - 1) // 12)
                        target_keys.append(f"{calc_m:02d}-{calc_y}")
                else:
                    target_keys.append(f"{current_billing_m:02d}-{current_billing_y}")

                for key in set(target_keys):
                    if key not in history: history[key] = []
                    for app in set(found_apps): 
                        if app not in history[key]:
                            history[key].append(app)
                            print(f"💰 Зараховано: кв. {app} за період {key}")

        if offset is not None:
            bot.get_updates(offset=offset, limit=1, timeout=0)

    except Exception as e:
        print(f"⚠️ Помилка сканування: {e}")
    
    return history

# --- ВІДПРАВКА ПОВІДОМЛЕНЬ ---
def process_notifications(config, history, now):
    target_m, target_y = get_billing_period(now)
    key = f"{target_m:02d}-{target_y}"
    
    paid = sorted(list(set(history.get(key, []))), key=int)
    active = sorted([str(a) for a in config.get('active_apartments', [])], key=int)
    unpaid = [a for a in active if a not in paid]

    ukr_months = {
        1:"січень", 2:"лютий", 3:"березень", 4:"квітень", 5:"травень", 6:"червень", 
        7:"липень", 8:"серпень", 9:"вересень", 10:"жовтень", 11:"листопад", 12:"грудень"
    }
    month_name = ukr_months[target_m]
    day = now.day
    is_manual = (os.getenv('GITHUB_EVENT_NAME') == 'workflow_dispatch')
    
    msg = None
    should_pin = False

    if day == 1:
        print("📅 Сьогодні 1-ше число. Готуємо ПРИВІТАННЯ.")
        template = config['templates'][target_m-1]
        msg = template.format(
            month_name=month_name, 
            neighbors_list=", ".join(active), 
            card=config['card_details'], 
            amount=config['monthly_fee']
        )
        if paid:
            msg += f"\n\n🌟 **Вже сплатили наперед:** кв. {', '.join(paid)}"
        should_pin = True

    elif day == 11:
        print("📅 Сьогодні 11-те число. Готуємо ЗВІТ.")
        tpl = random.choice(config['report_templates'])
        msg = tpl.format(
            month_name=month_name,
            paid_list=", ".join(paid) if paid else "—",
            unpaid_list=", ".join(unpaid) if unpaid else "всі молодці! 🎉"
        )

    elif day == 19:
        print("📅 Сьогодні 19-те число. Готуємо НАГАДУВАННЯ.")
        if unpaid:
            tpl = random.choice(config['reminder_templates'])
            msg = tpl.format(
                month_name=month_name,
                unpaid_list=", ".join(unpaid),
                card=config['card_details']
            )
        else:
            print("🎉 Боржників немає, нагадування не потрібне.")

    else:
        print(f"📆 Сьогодні {day}-те число. Повідомлення за графіком не передбачені.")
        if is_manual:
            print("ℹ️ Ручний запуск: Тільки сканування.")

    if msg:
        try:
            sent_msg = bot.send_message(CHAT_ID, msg, message_thread_id=THREAD_ID, parse_mode='Markdown')
            print("✅ Повідомлення відправлено.")
            if should_pin:
                try:
                    bot.unpin_all_chat_messages(CHAT_ID)
                    bot.pin_chat_message(CHAT_ID, sent_msg.message_id)
                    print("📌 Повідомлення закріплено.")
                except Exception as pin_e:
                    print(f"⚠️ Не вдалося закріпити: {pin_e}")
        except Exception as e:
            print(f"❌ Помилка відправки Telegram: {e}")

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
    
    is_daytime = 9 <= now.hour < 22 # Відправка дозволена з 09:00 до 21:59
    
    # Відправляємо, якщо це 1, 11 або 19 число, вдень, і ми ще не відправляли сьогодні
    is_send_time = (now.day in [1, 11, 19] and notif_flag not in sent_logs and is_daytime)
                   
    if is_send_time or is_manual:
        process_notifications(config, history, now)
        if not is_manual:
            history.setdefault("sent_logs", []).append(notif_flag)
            save_json('history.json', history)
    else:
        if now.day in [1, 11, 19] and notif_flag not in sent_logs and not is_daytime:
             print("ℹ️ Сканування завершено. Відправка відкладена: зараз ніч або ранній ранок (дозволено з 09:00 до 22:00).")
        else:
             print("ℹ️ Сканування та синхронізація завершені (відправка повідомлення зараз не потрібна або вже була виконана сьогодні).")

if __name__ == "__main__":
    run()
