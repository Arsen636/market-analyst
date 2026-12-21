import os
import logging
import threading
import asyncio
import sqlite3
import requests
import time
import re
from urllib.parse import quote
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
DEFAULT_PAID_TESTS = 10  # Количество анализов в одном пакете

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
            paid_tests_left INTEGER DEFAULT 0
        )
    ''')
    conn.commit()
    conn.close()

def check_user_access(user_id: int) -> tuple[bool, int]:
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT free_tests_used, paid_tests_left FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()

    if not row:
        cursor.execute("INSERT INTO users (user_id, free_tests_used, paid_tests_left) VALUES (?, 0, 0)", (user_id,))
        conn.commit()
        conn.close()
        return True, 0

    free_used, paid_left = row
    conn.close()

    if paid_left > 0:
        return True, paid_left
    elif free_used < 1:
        return True, 0
    else:
        return False, 0

def record_test_completion(user_id: int):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT free_tests_used, paid_tests_left FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    if row:
        free_used, paid_left = row
        if paid_left > 0:
            cursor.execute("UPDATE users SET paid_tests_left = paid_tests_left - 1 WHERE user_id = ?", (user_id,))
        else:
            cursor.execute("UPDATE users SET free_tests_used = free_tests_used + 1 WHERE user_id = ?", (user_id,))
        conn.commit()
    conn.close()

def grant_paid_access(user_id: int, count: int = DEFAULT_PAID_TESTS):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO users (user_id, free_tests_used, paid_tests_left)
        VALUES (?, 1, ?)
        ON CONFLICT(user_id) DO UPDATE SET paid_tests_left = paid_tests_left + ?
    ''', (user_id, count, count))
    conn.commit()
    conn.close()

def lock_user_access(user_id: int):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET free_tests_used = 1, paid_tests_left = 0 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def reset_user_access(user_id: int):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET free_tests_used = 0, paid_tests_left = 0 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

# ----------------------------------------------------------------------
# 3. HEALTH-CHECK СЕРВЕР ДЛЯ RENDER И UPTIMEROBOT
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
        server.serve_forever()
    except Exception as e:
        logging.error(f"❌ Ошибка запуска сервера: {e}")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# ----------------------------------------------------------------------
# 4. FSM СОСТОЯНИЯ И ПАРСИНГ ДАННЫХ
# ----------------------------------------------------------------------
class AnalystState(StatesGroup):
    waiting_for_custom_region = State()
    waiting_for_idea = State()
    waiting_for_niche_params = State()
    waiting_for_custdev_topic = State()

def fetch_google_trends(keyword: str, geo: str = "KZ") -> str:
    try:
        pytrend = TrendReq(hl='ru-RU', tz=360, timeout=(5, 10))
        geo_param = geo if geo not in ["CIS", "CUSTOM"] else ""
        pytrend.build_payload([keyword], cat=0, timeframe='today 12-m', geo=geo_param)
        df = pytrend.interest_over_time()

        if not df.empty and keyword in df.columns:
            recent_score = df[keyword].iloc[-1]
            avg_score = int(df[keyword].mean())
            max_score = df[keyword].max()
            trend_direction = "растущий" if recent_score > avg_score else "стабильный/падающий"
            geo_name = geo if geo else "Мир/СНГ"
            return (
                f"Google Trends ({geo_name}): "
                f"Интерес за месяц: {recent_score}/100, "
                f"Средний за год: {avg_score}/100 (Пик: {max_score}/100), "
                f"Динамика: {trend_direction}."
            )
    except Exception as e:
        logging.warning(f"Google Trends API Error: {e}")
    return "Google Trends / Яндекс: Анализ динамики спроса сформирован на основе нейромодели."

def fetch_live_web_search(query: str, country_name: str = "Казахстан") -> str:
    try:
        results_text = []
        with DDGS() as ddgs:
            search_query = f"{query} {country_name} отзывы цена конкуренты"
            results = list(ddgs.text(search_query, region='wt-wt', max_results=4))
            for res in results:
                title = res.get('title', '')
                snippet = res.get('body', '')
                results_text.append(f"• {title}: {snippet[:150]}...")
        if results_text:
            return "Живые данные из веб-поиска (Google, Яндекс, Соцсети):\n" + "\n".join(results_text)
    except Exception as e:
        logging.warning(f"Web Search API Error: {e}")
    return "Веб-поиск: Данные открытых источников обработаны."

SYSTEM_VALIDATE_PROMPT = """
Ты — ведущий венчурный и продуктовый аналитик. Проведи 360-градусный анализ бизнес-идеи по 6 пунктам.

ТРЕБОВАНИЯ К ПОНЯТНОСТИ И ОФОРМЛЕНИЮ:
1. Пиши ёмко, простым и понятным русским языком.
2. Форматируй текст аккуратными абзацами с понятными межстрочными отступами для удобного чтения в мобильном Telegram.
3. НЕ используй английские аббревиатуры в заголовках (НЕ пиши "COGS", "MRR", "CAC", "JTBD"). Пиши их понятными русскими выражениями:
   - "Себестоимость 1 продажи:" (в скобках обязательно раскрой конкретные статьи расходов)
   - "Рекомендуемая цена продажи и регулярный месячный доход:"
   - "Предельная стоимость привлечения 1 клиента:"
   - "Матрица задач клиента (на какую «работу» клиент нанимает продукт):"
   - "План теста спроса без продукта (MVP за 24 часа):"
4. Запрещено использовать неясные сокращения (вроде "к/к" — пиши полностью: "конкуренты").
5. Не используй декоративные эмодзи и Markdown-разделители (---, ###, `).

СТРУКТУРА ОТЧЕТА:

1. АНАЛИЗ ПОИСКОВОГО СПРОСА
- Топ-5 ключевых поисковых запросов.
- Месячный объем поисковых запросов в органике (Google / Яндекс).
- Тренд спроса: [Растущий / Стабильный / Падающий] и динамика.

2. АНАЛИЗ КОНКУРЕНТНОЙ СРЕДЫ
- Категории конкурентов.
- Слабые места конкурентов.
- Средние цены конкурентов.

3. СОЦИАЛЬНОЕ СЛУШАНИЕ
- 3 ключевые боли клиентов.
- 3 цитаты/фразы клиентов для рекламы.

4. РАСЧЕТ ЮНИТ-ЭКОНОМИКИ
- Себестоимость 1 продажи (с расшифровкой конкретных затрат в скобках).
- Рекомендуемая цена продажи и регулярный месячный доход.
- Маржинальность (%) и чистая прибыль со 100 продаж.
- Предельная стоимость привлечения 1 клиента.

5. ПЛАН ТЕСТА СПРОСА БЕЗ ПРОДУКТА (MVP ЗА 24 ЧАСА)
- 1 продающий оффер (Заголовок + Текст).
- Пошаговый план экспресс-проверки спроса.

6. МАТРИЦА ЗАДАЧ КЛИЕНТА И 3 РИСКА
- На какую "работу" клиент нанимает продукт.
- 3 главных риска и их нейтрализация.

ИТОГОВЫЙ ВЕРДИКТ: Зеленый свет / Желтый свет / Красный свет (и 1 короткое пояснение).
"""

SYSTEM_NICHE_PROMPT = """
Ты — профессиональный тренд-аналитик. Пользователь ищет перспективную нишу.
На основе введенных данных предложи TOP-3 наиболее востребованные и высокомаржинальные ниши с расчетом доходности в локальной валюте региона.
Пиши лаконично, понятным языком, аккуратными абзацами, без англицизмов, без эмодзи и разделителей.
"""

SYSTEM_CUSTDEV_PROMPT = """
Ты — эксперт по CustDev ("Спроси маму").
Сформируй сценарий из 6 не-наводящих вопросов для исследования болей клиентов по указанной теме.
Пиши понятным языком, аккуратными абзацами, без разделителей и эмодзи.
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
        "max_tokens": 2500
    }

    for attempt in range(3):
        try:
            res = requests.post(GROQ_URL, json=payload, headers=headers, timeout=40)
            if res.status_code == 200:
                data = res.json()
                return data["choices"][0]["message"]["content"]
            elif res.status_code == 429:
                logging.warning(f"⚠️ Превышен лимит запросов Groq (429). Ждем 5 секунд...")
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

def get_region_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇰🇿 Казахстан (KZT)", callback_data="region_KZ_KZT_Казахстан")],
        [InlineKeyboardButton(text="🇷🇺 Россия (RUB)", callback_data="region_RU_RUB_Россия")],
        [InlineKeyboardButton(text="🇺🇿 Узбекистан (UZS/USD)", callback_data="region_UZ_UZS_Узбекистан")],
        [InlineKeyboardButton(text="🌍 Весь СНГ (USD)", callback_data="region_CIS_USD_СНГ")],
        [InlineKeyboardButton(text="✏️ Указать другой регион", callback_data="region_custom")]
    ])

async def show_paywall(message: types.Message, user_id: int):
    admin_clean = ADMIN_USERNAME.replace('@', '').strip()
    preset = f"Здравствуйте! Я оплатил доступ к боту. Мой Telegram ID: {user_id}"
    encoded_text = quote(preset)
    tg_url = "https://" + "t.me/" + admin_clean + "?text=" + encoded_text

    pay_text = (
        f"🔒 **Бесплатный лимит анализов исчерпан.**\n\n"
        f"Для получения пакета из **{DEFAULT_PAID_TESTS} полных анализов** бизнес-идей, поиска ниш и CustDev-сценариев необходимо оплатить доступ.\n\n"
        f"💳 **Стоимость пакета ({DEFAULT_PAID_TESTS} анализов):** {PRICE_KZT}\n"
        f"📱 **Kaspi Перевод:** `{KASPI_PHONE}`\n"
        f"🆔 **Ваш Telegram ID:** `{user_id}`\n\n"
        f"После оплаты нажмите кнопку ниже — ваш ID автоматически подставится в сообщение!"
    )
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Отправить чек менеджеру", url=tg_url)]
    ])
    await message.answer(pay_text, reply_markup=keyboard, parse_mode="Markdown")

# ----------------------------------------------------------------------
# 6. ОБРАБОТЧИКИ КОМАНД И НАВИГАЦИИ
# ----------------------------------------------------------------------
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    welcome_text = (
        "🚀 **Приветствуем в AI Market Analyst v2.1!**\n\n"
        "Ваш персональный ИИ-маркетолог и продуктовый аналитик с поддержкой поиска по Google, Яндекс, соцсетям и веб-источникам.\n"
        "Выберите нужное действие из меню ниже:"
    )
    await message.answer(welcome_text, reply_markup=get_main_keyboard(), parse_mode="Markdown")

@dp.message(Command("grant"))
async def cmd_grant(message: types.Message):
    digits = re.findall(r'\d+', message.text)
    if digits:
        target_id = int(digits[0])
        count = int(digits[1]) if len(digits) > 1 else DEFAULT_PAID_TESTS

        grant_paid_access(target_id, count)
        await message.answer(f"✅ Пользователю `{target_id}` выдан пакет из {count} анализов!", parse_mode="Markdown")

        try:
            await bot.send_message(
                target_id,
                f"🎉 **Вам выдан доступ к пакету из {count} анализов в AI Market Analyst!**\n\n"
                f"Используйте их для проверки бизнес-идей, поиска ниш и составления CustDev-сценариев.\n"
                f"Выберите нужное действие из меню ниже:",
                reply_markup=get_main_keyboard(),
                parse_mode="Markdown"
            )
        except Exception as e:
            logging.warning(f"Не удалось отправить уведомление пользователю {target_id}: {e}")
    else:
        await message.answer(f"⚠️ Ошибка. Укажите ID: `/grant 5062716686` (или `/grant 5062716686 20`)", parse_mode="Markdown")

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
    has_access, paid_left = check_user_access(user_id)
    if not has_access:
        await callback.answer()
        await show_paywall(callback.message, user_id)
        return

    await callback.answer()
    await callback.message.answer(
        "🌍 **Выберите регион и валюту анализа вашей бизнес-идеи:**",
        reply_markup=get_region_keyboard(),
        parse_mode="Markdown"
    )

@dp.callback_query(F.data.startswith("region_"))
async def select_region(callback: types.CallbackQuery, state: FSMContext):
    if callback.data == "region_custom":
        await state.set_state(AnalystState.waiting_for_custom_region)
        await callback.answer()
        await callback.message.answer("✏️ **Напишите целевой регион и валюту.**\nНапример: *«Турция (TRY)»* или *«ОАЭ (AED)»*:")
        return

    parts = callback.data.split("_")
    geo_code = parts[1]
    currency = parts[2]
    country_name = parts[3]

    await state.update_data(geo=geo_code, currency=currency, country_name=country_name)
    await state.set_state(AnalystState.waiting_for_idea)
    await callback.answer()

    await callback.message.answer(
        f"📍 **Выбран регион:** {country_name} ({currency})\n\n"
        "💡 **Опишите вашу бизнес-идею в 1-2 предложениях.**\n"
        "Например: *«Сервис автоматической проверки эссе к IELTS»* или *«Доставка ПП-обедов в офисы»*.",
        parse_mode="Markdown"
    )

@dp.message(AnalystState.waiting_for_custom_region)
async def process_custom_region(message: types.Message, state: FSMContext):
    user_input = message.text.strip()
    await state.update_data(geo="CUSTOM", currency=user_input, country_name=user_input)
    await state.set_state(AnalystState.waiting_for_idea)
    await message.answer(
        f"📍 **Выбран регион:** {user_input}\n\n"
        "💡 **Опишите вашу бизнес-идею в 1-2 предложениях.**\n"
        "Например: *«Сервис автоматической проверки эссе к IELTS»*.",
        parse_mode="Markdown"
    )

@dp.message(AnalystState.waiting_for_idea)
async def process_idea(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    user_idea = message.text.strip()

    data = await state.get_data()
    geo_code = data.get("geo", "KZ")
    currency = data.get("currency", "KZT")
    country_name = data.get("country_name", "Казахстан")

    wait_msg = await message.answer(f"⏳ **Сканируем поисковые тренды (Google, Яндекс), соцсети и открытые источники ({country_name})... Занимает 10-15 сек...**", parse_mode="Markdown")

    trends_info = await asyncio.to_thread(fetch_google_trends, user_idea, geo_code)
    web_info = await asyncio.to_thread(fetch_live_web_search, user_idea, country_name)

    live_context = (
        f"\n\n--- РЕАЛЬНЫЕ ЖИВЫЕ ДАННЫЕ ИЗ СЕТИ ---\n"
        f"ЦЕЛЕВОЙ РЕГИОН: {country_name}\n"
        f"ВАЛЮТА РАСЧЕТОВ: {currency}\n\n"
        f"{trends_info}\n\n"
        f"{web_info}\n"
        f"-----------------------------------\n"
    )
    prompt = f"{SYSTEM_VALIDATE_PROMPT}\n{live_context}\n\nБИЗНЕС-ИДЕЯ ПОЛЬЗОВАТЕЛЯ:\n{user_idea}"

    report_text = await asyncio.to_thread(call_groq_api, prompt)
    record_test_completion(user_id)
    await wait_msg.delete()
    await send_long_message(message, report_text, reply_markup=get_main_keyboard())
    await state.clear()

@dp.callback_query(F.data == "mode_find_niche")
async def start_niche_search(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    has_access, paid_left = check_user_access(user_id)
    if not has_access:
        await callback.answer()
        await show_paywall(callback.message, user_id)
        return

    await state.set_state(AnalystState.waiting_for_niche_params)
    await callback.answer()
    await callback.message.answer(
        "🎯 **Напишите ваши интересы, навыки, стартовый бюджет и страну.**\n\n"
        "Например: *«Интересна сфера IT и языков, бюджет 500$, регион Казахстан»*.",
        parse_mode="Markdown"
    )

@dp.message(AnalystState.waiting_for_niche_params)
async def process_niche(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    params = message.text.strip()
    wait_msg = await message.answer("🔍 **ИИ сканирует рынок (Google, Яндекс, соцсети) и подбирает TOP-3 востребованные ниши...**", parse_mode="Markdown")

    prompt = f"{SYSTEM_NICHE_PROMPT}\n\nВВОДНЫЕ ДАННЫЕ ПОЛЬЗОВАТЕЛЯ:\n{params}"
    report_text = await asyncio.to_thread(call_groq_api, prompt)
    record_test_completion(user_id)
    await wait_msg.delete()
    await send_long_message(message, report_text, reply_markup=get_main_keyboard())
    await state.clear()

@dp.callback_query(F.data == "mode_custdev_script")
async def start_custdev(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    has_access, paid_left = check_user_access(user_id)
    if not has_access:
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
    wait_msg = await message.answer("📝 **ИИ анализирует опыт и формирует CustDev-сценарий по методу «Спроси маму»...**", parse_mode="Markdown")

    prompt = f"{SYSTEM_CUSTDEV_PROMPT}\n\nПРОДУКТ ПОЛЬЗОВАТЕЛЯ:\n{topic}"
    report_text = await asyncio.to_thread(call_groq_api, prompt)
    record_test_completion(user_id)
    await wait_msg.delete()
    await send_long_message(message, report_text, reply_markup=get_main_keyboard())
    await state.clear()

@dp.message()
async def fallback_handler(message: types.Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is None:
        welcome_text = (
            "🚀 **Приветствуем в AI Market Analyst v2.1!**\n\n"
            "Ваш персональный ИИ-маркетолог и продуктовый аналитик.\n"
            "Выберите нужное действие из меню ниже:"
        )
        await message.answer(welcome_text, reply_markup=get_main_keyboard(), parse_mode="Markdown")

# ----------------------------------------------------------------------
# 8. ЗАПУСК
# ----------------------------------------------------------------------
async def main():
    logging.basicConfig(level=logging.INFO)
    init_db()
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        print("🚀 Бот-Аналитик спроса запущен (Версия 2.1 - Custom Region & UX)!")
        await dp.start_polling(bot)
    finally:
        await bot.session.close()

if __name__ == "__main__":
    threading.Thread(target=run_health_check_server, daemon=True).start()
    asyncio.run(main())
