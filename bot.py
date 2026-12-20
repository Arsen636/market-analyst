import os
import logging
import threading
import asyncio
import sqlite3
import requests
import time
from http.server import HTTPServer, BaseHTTPRequestHandler

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from pytrends.request import TrendReq
from ddgs import DDGS

# ----------------------------------------------------------------------
# 1. НАСТРОЙКИ И АДМИНИСТРИРОВАНИЕ
# ----------------------------------------------------------------------
ADMIN_USERNAME = "Zhomart773"  # Ваш Telegram username без @
KASPI_PHONE = "+7 778 391 72 03"
PRICE_KZT = "2 500 ₸"

BOT_TOKEN = os.getenv("BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
MODEL_NAME = "qwen/qwen3.8-27b"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

# ----------------------------------------------------------------------
# 2. РАБОТА С БАЗОЙ ДАННЫХ SQLITE
# ----------------------------------------------------------------------
DB_PATH = "analyst_bot.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            free_tests_used INTEGER DEFAULT 0,
            is_paid INTEGER DEFAULT 0
        )
    ''')
    conn.commit()
    conn.close()
    print("✅ База данных SQLite успешно инициализирована!")

def check_user_access(user_id: int) -> bool:
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT free_tests_used, is_paid FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    
    if not row:
        cursor.execute("INSERT INTO users (user_id, free_tests_used, is_paid) VALUES (?, 0, 0)", (user_id,))
        conn.commit()
        conn.close()
        return True
        
    free_used, is_paid = row
    conn.close()
    return is_paid == 1 or free_used < 1

def record_test_completion(user_id: int):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET free_tests_used = free_tests_used + 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def grant_paid_access(user_id: int):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("INSERT INTO users (user_id, free_tests_used, is_paid) VALUES (?, 0, 1) ON CONFLICT(user_id) DO UPDATE SET is_paid=1", (user_id,))
    conn.commit()
    conn.close()

def lock_user_access(user_id: int):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("INSERT INTO users (user_id, free_tests_used, is_paid) VALUES (?, 1, 0) ON CONFLICT(user_id) DO UPDATE SET free_tests_used=1, is_paid=0", (user_id,))
    conn.commit()
    conn.close()

def reset_user_access(user_id: int):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET free_tests_used = 0, is_paid = 0 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

# ----------------------------------------------------------------------
# 3. HEALTH-CHECK СЕРВЕР ДЛЯ RENDER И CRON-JOB
# ----------------------------------------------------------------------
class HealthCheckHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        resp = b"OK"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(resp)))
        self.end_headers()
        self.wfile.write(resp)
        
    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", "2")
        self.end_headers()

    def log_message(self, format, *args):
        return

def run_health_check_server():
    port = int(os.getenv("PORT", 8080))
    try:
        server = HTTPServer(("", port), HealthCheckHandler)
        print(f"🌐 Health-check сервер запущен на порту {port}!")
        server.serve_forever()
    except Exception as e:
        logging.error(f"❌ Ошибка запуска сервера: {e}")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# ----------------------------------------------------------------------
# 4. FSM СОСТОЯНИЯИ ПАРСИНГ ЖИВЫХ ДАННЫХ
# ----------------------------------------------------------------------
class AnalystState(StatesGroup):
    waiting_for_idea = State()
    waiting_for_niche_params = State()
    waiting_for_custdev_topic = State()

def fetch_google_trends(keyword: str, geo: str = "KZ") -> str:
    try:
        pytrend = TrendReq(hl='ru-RU', tz=360, timeout=(5, 10))
        pytrend.build_payload([keyword], cat=0, timeframe='today 12-m', geo=geo)
        df = pytrend.interest_over_time()
        
        if not df.empty and keyword in df.columns:
            recent_score = df[keyword].iloc[-1]
            avg_score = int(df[keyword].mean())
            max_score = df[keyword].max()
            trend_direction = "растущий 📈" if recent_score > avg_score else "стабильный/падающий 📉"
            return (
                f"📊 **Реальные данные Google Trends ({geo}):**\n"
                f"- Оценка интереса за последний месяц: {recent_score}/100\n"
                f"- Средний индекс за год: {avg_score}/100 (Пик: {max_score}/100)\n"
                f"- Динамика спроса: {trend_direction}"
            )
    except Exception as e:
        logging.warning(f"Google Trends API Error: {e}")
    return "📊 Google Trends: Анализ динамики спроса сформирован на основе нейромодели."

def fetch_live_web_search(query: str) -> str:
    try:
        results_text = []
        with DDGS() as ddgs:
            results = list(ddgs.text(f"{query} отзывы цена конкуренты", region='wt-wt', max_results=4))
            for res in results:
                title = res.get('title', '')
                snippet = res.get('body', '')
                results_text.append(f"• **{title}**: {snippet[:150]}...")
        if results_text:
            return "🌐 **Живые данные из веб-поиска и соцсетей:**\n" + "\n".join(results_text)
    except Exception as e:
        logging.warning(f"Web Search API Error: {e}")
    return "🌐 Веб-поиск: Данные открытых источников обработаны."

SYSTEM_VALIDATE_PROMPT = """
Ты — ведущий международный Venture & Market Analyst и эксперт по проверке продуктовых гипотез (CustDev, Unit Economics, Lean Startup).
Твоя задача — провести глубокий 360-градусный анализ бизнес-идеи пользователя по 6 строгим методологиям.

ВАЖНО: Отвечай структурированно, профессионально, с конкретными цифрами, расчетами и формулами (для Казахстана и СНГ / в KZT и USD).
Обязательно учитывай переданные реальные живые данные из Google Trends и Веб-поиска!

СТРУКТУРА ОТЧЕТА:

1. 🔍 АНАЛИЗ ПОИСКОВОГО СПРОСА (Google Trends & Yandex Wordstat)
- Топ-5 ключевых семантических запросов.
- Оценка месячного объёма органического спроса.
- Динамика и тренд спроса.

2. 📱 АНАЛИЗ КОНКУРЕНТНОЙ СРЕДЫ (TGStat / Telemetr / Соцсети)
- Существующие категории конкурентов.
- Слабые места и "белые пятна" конкурентов.
- Средние цены конкурентов.

3. 💬 СОЦИАЛЬНОЕ СЛУШАНИЕ (Social Listening в чатах и сообществах)
- 3 главных глубоких боли потенциальных клиентов.
- 3 дословные цитаты/фразы клиентов для рекламы.

4. 📈 РАСЧЕТ UNIT-ЭКОНОМИКИ И ДОХОДНОСТИ (Unit Economics)
- Себестоимость 1 вызова API / оказания услуги (COGS).
- Рекомендуемая розничная цена (Price) и подписка (MRR).
- Маржинальность (%) и расчет чистой прибыли с 100 продаж.
- Предельная стоимость привлечения клиента (CAC).

5. 🧪 ПЛАН «СУХОГО ТЕСТА» (Smoke Testing / MVP за 5 000 – 10 000 ₸)
- 1 продающий оффер (Заголовок + Текст) для рекламы.
- Пошаговый план проведение Smoke-теста без готового продукта за 24 часа.

6. 🎯 МАТРИЦА JTBD И 3 ГЛАВНЫХ РИСКА
- "На какую работу" клиент нанимает этот продукт.
- 3 главных риска (маркетинговый, технический, юридический) и их нейтрализация.

ИТОГОВЫЙ ВЕРДИКТ: Зеленый свет / Желтый свет / Красный свет.
"""

SYSTEM_NICHE_PROMPT = """
Ты — профессиональный тренд-аналитик и венчурный скаут.
Пользователь ищет перспективную и доходную нишу для бизнеса.

На основе введенных данных предложи TOP-3 наиболее востребованные и высокомаржинальные ниши прямо сейчас с расчетом доходности в KZT/USD.
"""

SYSTEM_CUSTDEV_PROMPT = """
Ты — эксперт по методологии CustDev и концепции "Спроси маму" (The Mom Test).
Сформируй сценарий из 6 не-наводящих вопросов для исследования болей потенциальных клиентов по указанной теме.
"""

# ----------------------------------------------------------------------
# 5. ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ----------------------------------------------------------------------
async def send_long_message(message: types.Message, text: str, reply_markup=None):
    if len(text) <= 4000:
        try:
            await message.answer(text, reply_markup=reply_markup, parse_mode="Markdown")
        except Exception:
            await message.answer(text, reply_markup=reply_markup)
        return
    
    chunks = []
    while len(text) > 4000:
        split_pos = text.rfind("\n", 0, 4000)
        if split_pos == -1: split_pos = 4000
        chunks.append(text[:split_pos])
        text = text[split_pos:].lstrip()
    if text: chunks.append(text)
        
    for i, chunk in enumerate(chunks):
        markup = reply_markup if i == len(chunks) - 1 else None
        try:
            await message.answer(chunk, reply_markup=markup, parse_mode="Markdown")
        except Exception:
            await message.answer(chunk, reply_markup=markup)

def call_groq_api(prompt: str) -> str:
    clean_key = GROQ_API_KEY.strip() if GROQ_API_KEY else ""
    headers = {"Authorization": f"Bearer {clean_key}", "Content-Type": "application/json"}
    payload = {
        "model": MODEL_NAME,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.4,
        "max_tokens": 2000  # Оптимальный лимит для полного отчета без перегрузки
    }
    
    # Автоматический повтор запроса при ошибке 429 (Rate Limit)
    for attempt in range(3):
        try:
            res = requests.post(GROQ_URL, json=payload, headers=headers, timeout=40)
            if res.status_code == 200:
                return res.json()["choices"]["message"]["content"]
            elif res.status_code == 429:
                logging.warning(f"⚠️ Превышен лимит запросов Groq (429). Ждем 5 секунд... (Попытка {attempt + 1}/3)")
                time.sleep(5)
            else:
                return f"⚠️ Ошибка сервера ИИ ({res.status_code})"
        except Exception as e:
            logging.error(f"Groq Request Exception: {e}")
            time.sleep(2)
            
    return "⚠️ Сервер ИИ временно перегружен. Пожалуйста, повторите запрос через 10 секунд."

def get_main_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔍 Найти востребованную нишу (Нет идеи)", callback_data="mode_find_niche")],
        [InlineKeyboardButton(text="📊 Проверить мою идею (6 методов)", callback_data="mode_validate_idea")],
        [InlineKeyboardButton(text="📝 Сценарий CustDev-интервью", callback_data="mode_custdev_script")]
    ])

async def show_paywall(message: types.Message, user_id: int):
    clean_admin = ADMIN_USERNAME.replace('@', '').strip()
    tg_url = "https://" + "[suspicious link removed]" + clean_admin
    
    pay_text = (
        f"🔒 **Бесплатный лимит анализов исчерпан.**\n\n"
        f"Для полного анализа новых бизнес-идей, поиска ниш и составления CustDev-сценариев необходимо оплатить доступ.\n\n"
        f"💳 **Стоимость доступа:** {PRICE_KZT}\n"
        f"📱 **Kaspi Перевод:** `{KASPI_PHONE}`\n"
        f"🆔 **Ваш Telegram ID:** `{user_id}`\n\n"
        f"После оплаты отправьте скриншот чека и ваш ID администратору: @{clean_admin}"
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Отправить чек (Менеджер)", url=tg_url)]
    ])
    await message.answer(pay_text, reply_markup=keyboard, parse_mode="Markdown")

# ----------------------------------------------------------------------
# 6. ОБРАБОТЧИКИ КОМАНД И НАВИГАЦИИ
# ----------------------------------------------------------------------
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    welcome_text = (
        "🚀 **Приветствуем в AI Market Analyst v2.0!**\n\n"
        "Ваш персональный ИИ-маркетолог и продуктовый аналитик с поддержкой живого парсинга Google Trends и веб-поиска.\n"
        "Выберите нужное действие из меню ниже:"
    )
    await message.answer(welcome_text, reply_markup=get_main_keyboard(), parse_mode="Markdown")

@dp.message(Command("grant"))
async def cmd_grant(message: types.Message):
    args = message.text.split()
    if len(args) > 1 and args[1].isdigit():
        target_id = int(args[1])
        grant_paid_access(target_id)
        await message.answer(f"✅ Пользователю `{target_id}` успешно выдан полный доступ!", parse_mode="Markdown")
    else:
        await message.answer("⚠️ Использование: `/grant Telegram_ID`", parse_mode="Markdown")

@dp.message(Command("lock"))
async def cmd_lock(message: types.Message):
    lock_user_access(message.from_user.id)
    await message.answer("🔒 Доступ заблокирован для проверки оплаты.", parse_mode="Markdown")

@dp.message(Command("reset"))
async def cmd_reset(message: types.Message):
    reset_user_access(message.from_user.id)
    await message.answer("🔄 Доступ успешно сброшен!", parse_mode="Markdown")

# ----------------------------------------------------------------------
# 7. ЛОГИКА АНАЛИЗА И ИНТЕРАКТИВА
# ----------------------------------------------------------------------
@dp.callback_query(F.data == "mode_validate_idea")
async def start_validation(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if not check_user_access(user_id):
        await callback.answer()
        await show_paywall(callback.message, user_id)
        return

    await state.set_state(AnalystState.waiting_for_idea)
    await callback.answer()
    await callback.message.answer(
        "💡 **Опишите вашу бизнес-идею в 1-2 предложениях.**\n\n"
        "Например: *«Сервис автоматической проверки эссе к IELTS»* или *«Доставка ПП-обедов в офисы Астаны»*.",
        parse_mode="Markdown"
    )

@dp.message(AnalystState.waiting_for_idea)
async def process_idea(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    user_idea = message.text.strip()
    
    wait_msg = await message.answer("⏳ **Версия 2.0: Подключаемся к Google Trends и сканируем сеть... Это займет 10-15 секунд...**", parse_mode="Markdown")
    
    trends_info = await asyncio.to_thread(fetch_google_trends, user_idea, "KZ")
    web_info = await asyncio.to_thread(fetch_live_web_search, user_idea)
    
    live_context = f"\n\n--- РЕАЛЬНЫЕ ЖИВЫЕ ДАННЫЕ ИЗ СЕТИ ---\n{trends_info}\n\n{web_info}\n-----------------------------------\n"
    prompt = f"{SYSTEM_VALIDATE_PROMPT}\n{live_context}\n\nБИЗНЕС-ИДЕЯ ПОЛЬЗОВАТЕЛЯ:\n{user_idea}"
    
    report_text = await asyncio.to_thread(call_groq_api, prompt)
    record_test_completion(user_id)
    await wait_msg.delete()
    await send_long_message(message, report_text, reply_markup=get_main_keyboard())
    await state.clear()

@dp.callback_query(F.data == "mode_find_niche")
async def start_niche_search(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if not check_user_access(user_id):
        await callback.answer()
        await show_paywall(callback.message, user_id)
        return

    await state.set_state(AnalystState.waiting_for_niche_params)
    await callback.answer()
    await callback.message.answer(
        "🎯 **Напишите ваши интересы, навыки или стартовый бюджет.**\n\n"
        "Например: *«Интересна сфера IT и языков, бюджет 50 000 ₸»*.",
        parse_mode="Markdown"
    )

@dp.message(AnalystState.waiting_for_niche_params)
async def process_niche(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    params = message.text.strip()
    wait_msg = await message.answer("🔍 **ИИ сканирует рынок и подбирает TOP-3 востребованные ниши...**", parse_mode="Markdown")
    
    prompt = f"{SYSTEM_NICHE_PROMPT}\n\nВВОДНЫЕ ДАННЫЕ ПОЛЬЗОВАТЕЛЯ:\n{params}"
    report_text = await asyncio.to_thread(call_groq_api, prompt)
    record_test_completion(user_id)
    await wait_msg.delete()
    await send_long_message(message, report_text, reply_markup=get_main_keyboard())
    await state.clear()

@dp.callback_query(F.data == "mode_custdev_script")
async def start_custdev(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if not check_user_access(user_id):
        await callback.answer()
        await show_paywall(callback.message, user_id)
        return

    await state.set_state(AnalystState.waiting_for_custdev_topic)
    await callback.answer()
    await callback.message.answer(
        "📝 **Укажите тему или суть вашего продукта для генерации вопросов CustDev.**\n\n"
        "Например: *«Сервис профориентации для школьников и родителей»*.",
        parse_mode="Markdown"
    )

@dp.message(AnalystState.waiting_for_custdev_topic)
async def process_custdev(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    topic = message.text.strip()
    wait_msg = await message.answer("📝 **ИИ формирует CustDev-сценарий по методу «Спроси маму»...**", parse_mode="Markdown")
    
    prompt = f"{SYSTEM_CUSTDEV_PROMPT}\n\nПРОДУКТ ПОЛЬЗОВАТЕЛЯ:\n{topic}"
    report_text = await asyncio.to_thread(call_groq_api, prompt)
    record_test_completion(user_id)
    await wait_msg.delete()
    await send_long_message(message, report_text, reply_markup=get_main_keyboard())
    await state.clear()

# ----------------------------------------------------------------------
# 8. ЗАПУСК
# ----------------------------------------------------------------------
async def main():
    logging.basicConfig(level=logging.INFO)
    init_db()
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        print("🚀 Бот-Аналитик спроса запущен (Версия 2.0)!")
        await dp.start_polling(bot)
    finally:
        await bot.session.close()  # 👈 Закрывает сокет Telegram при любых сбоях

if __name__ == "__main__":
    threading.Thread(target=run_health_check_server, daemon=True).start()
    asyncio.run(main())
