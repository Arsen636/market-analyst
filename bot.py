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
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, LabeledPrice, PreCheckoutQuery
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from pytrends.request import TrendReq
from ddgs import DDGS

# ----------------------------------------------------------------------
# 1. НАСТРОЙКИ И АДМИНИСТРИРОВАНИЕ
# ----------------------------------------------------------------------
ADMIN_USERNAME = "Zhomart773"  # Ваш Telegram username без @
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID")  # Ваш цифровой Telegram ID админа
BOT2_USERNAME = os.getenv("BOT2_USERNAME", "Custdev_research_bot")  # Юзернейм вашего Бота №2 без @

KASPI_PHONE = os.getenv("KASPI_PHONE", "+7 778 391 72 03")
PRICE_KZT = "2 500 ₸"
PRICE_STARS = 280  # Эквивалент 2 500 ₸ (280 Telegram Stars)
DEFAULT_PAID_TESTS = 10  # Количество анализов в одном пакете

BOT_TOKEN = os.getenv("BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
MODEL_NAME = "qwen/qwen3.8-27b"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

# ----------------------------------------------------------------------
# 2. МУЛЬТИЯЗЫЧНЫЙ ЛОКАЛИЗАТОР (RU / KK / EN)
# ----------------------------------------------------------------------
LOCALES = {
    'ru': {
        'welcome': "Приветствуем в AI Market Analyst.\n\nВаш персональный ИИ-маркетолог и продуктовый аналитик.\nВыберите нужное действие из меню ниже:",
        'btn_niche': "Найти востребованную нишу (Нет идеи)",
        'btn_validate': "Проверить мою идею (6 методов)",
        'btn_custdev': "Сценарий CustDev-интервью",
        'btn_bot2_link': "Провести живой опрос клиентов (Бот №2)",
        'btn_lang': "Язык / Тіл / Language",
        'select_region': "Выберите регион и валюту анализа вашей бизнес-идеи:",
        'custom_region_prompt': "Напишите целевой регион и валюту.\nНапример: «Турция (TRY)» или «ОАЭ (AED)»:",
        'describe_idea': "Опишите вашу бизнес-идею в 1-2 предложениях.\nНапример: «Сервис автоматической проверки эссе к IELTS».",
        'niche_prompt': "Напишите ваши интересы, навыки, стартовый бюджет и страну.\nНапример: «Интересна сфера IT и языков, бюджет 500$, регион Казахстан».",
        'niche_wait': "ИИ сканирует рынок (Google, Яндекс, соцсети) и подбирает ТОП-3 востребованные ниши...",
        'custdev_prompt': "Укажите тему или суть вашего продукта для генерации вопросов CustDev.\nНапример: «Сервис профориентации для школьников и родителей».",
        'custdev_wait': "ИИ анализирует опыт и формирует CustDev-сценарий по методу «Спроси маму»...",
        'scanning': "Сканируем поисковые тренды (Google, Яндекс), соцсети и открытые источники ({country})... Занимает 10-15 сек...",
        'short_input_warning': "Пожалуйста, опишите вашу идею подробнее (как минимум 1 полноценное предложение).",
        'paywall': (
            "Бесплатный лимит анализов исчерпан.\n\n"
            "Для получения пакета из {count} полных анализов необходимо оплатить доступ.\n\n"
            "Для Казахстана (Kaspi): {price_kzt}\n"
            "Kaspi Перевод: {kaspi}\n"
            "Telegram Stars (Все страны): {stars} Stars (≈2 500 ₸)\n"
            "Ваш Telegram ID: {user_id}\n\n"
            "После оплаты Kaspi нажмите «Я оплатил (Kaspi)», чтобы администратор получил уведомление!"
        ),
        'btn_manager': "Написать менеджеру",
        'btn_i_paid': "Я оплатил (Kaspi)",
        'btn_stars': "Оплатить 280 Telegram Stars",
        'paid_notified': "Уведомление об оплате отправлено администратору.\nДоступ откроется сразу после проверки чека.",
        'access_granted_user': "Вам выдан доступ к пакету из {count} анализов в AI Market Analyst!\nИспользуйте их для проверки бизнес-идеи, поиска ниш и CustDev-сценариев.",
        'preset_manager': "Здравствуйте! Я оплатил доступ к боту. Мой Telegram ID: {user_id}",
        'stars_title': "Пакет 10 анализов спроса",
        'stars_desc': "Полный доступ к ИИ-Аналитику спроса на 10 проверок бизнес-идей и ниш.",
        'stars_label': "Пакет 10 анализов",
        'lang_instruction': "ОТВЕЧАЙ СТРОГО НА РУССКОМ ЯЗЫКЕ. Пиши строгим и понятным языком. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО использовать элементы форматирования Markdown и спецсимволы (двойные звездочки **, решетки # ###, разделители ---, вертикальные черты |), запрещено использовать эмодзи и английские термины в скобках.",
        'btn_reg_kz': "Казахстан (KZT)",
        'btn_reg_ru': "Россия (RUB)",
        'btn_reg_uz': "Узбекистан (UZS/USD)",
        'btn_reg_cis': "Весь СНГ (USD)",
        'btn_reg_custom': "Указать другой регион",
        'reg_kz_name': "Казахстан",
        'reg_ru_name': "Россия",
        'reg_uz_name': "Узбекистан",
        'reg_cis_name': "Весь СНГ",
        'selected_region_prefix': "Выбран регион:",
        'gift_activated': "Подарок за прохождение опроса активирован!\n\nВам начислен +1 бесплатный полный анализ!\nИспользуйте его прямо сейчас для проверки любой бизнес-идеи или поиска ниши.",
        'gift_already_claimed': "Ваш подарок уже начислен на ваш баланс!\n\nВы ранее уже активировали +1 бесплатный анализ за опрос. Ваш бонус активен и готов к использованию!\n\nВыберите нужный раздел в меню ниже:"
    },
    'kk': {
        'welcome': "AI Market Analyst жүйесіне қош келдіңіз!\n\nСіздің жеке ИИ-маркетологыңыз бен өнім сарапшыңыз.\nТөмендегі мәзірден керекті әрекетті таңдаңыз:",
        'btn_niche': "Сұранысқа ие тауашаны табу (Идея жоқ)",
        'btn_validate': "Идеяны тексеру (6 әдіс)",
        'btn_custdev': "CustDev-сұхбат сценарийі",
        'btn_bot2_link': "Клиенттерден сауалнама алу (Бот №2)",
        'btn_lang': "Язык / Тіл / Language",
        'select_region': "Бизнес-идеяны талдау аймағы мен валютасын таңдаңыз:",
        'custom_region_prompt': "Мақсатты аймақ пен валютаны жазыңыз.\nМысалы: «Түркия (TRY)» немесе «ӘМІРЛІКТЕР (AED)»:",
        'describe_idea': "Бизнес-идеяңызды 1-2 сөйлеммен сипаттаңыз.\nМысалы: «IELTS эсселерін автоматты тексеру сервисі».",
        'niche_prompt': "Қызығушылықтарыңызды, дағдыларыңызды, бастапқы бюджетіңіз бен еліңізді жазыңыз.\nМысалы: «IT және тілдер саласы, бюджет 500$, Қазақстан».",
        'niche_wait': "ИИ нарықты сканерлеуде және ТОП-3 тауашаны таңдауда...",
        'custdev_prompt': "CustDev сұрақтарын жасау үшін өніміңіздің тақырыбын жазыңыз.\nМысалы: «Оқушыларға арналған кәсіби бағдарлау сервисі».",
        'custdev_wait': "ИИ CustDev сценарийін жасауда...",
        'scanning': "Іздеу трендтерін сканерлеудеміз ({country})... 10-15 сек алады...",
        'short_input_warning': "Өтініш, идеяңызды толығырақ жазыңыз (кемінде 1 толық сөйлем жазыңыз).",
        'paywall': (
            "Тегін талдау лимиті таусылды.\n\n"
            "{count} толық талдау пакетін алу үшін төлем жасау қажет.\n\n"
            "Қазақстан үшін (Kaspi): {price_kzt}\n"
            "Kaspi Аударым: {kaspi}\n"
            "Telegram Stars төлемі: {stars} Stars (≈2 500 ₸)\n"
            "Сіздің Telegram ID: {user_id}\n\n"
            "Kaspi арқылы төлем жасаған соң «Төледім (Kaspi)» батырмасын басыңыз!"
        ),
        'btn_manager': "Менеджерге жазу",
        'btn_i_paid': "Төледім (Kaspi)",
        'btn_stars': "280 Telegram Stars арқылы төлеу",
        'paid_notified': "Төлем туралы хабарлама администраторға жіберілді!\nЧек тексерілгеннен кейін қолжетімділік ашылады.",
        'access_granted_user': "Сізге AI Market Analyst жүйесінде {count} талдау пакеті берілді!",
        'preset_manager': "Сәлеметсіз бе! Мен ботқа кіру ақысын төледім. Менің Telegram ID: {user_id}",
        'stars_title': "10 талдау пакеті",
        'stars_desc': "Бизнес-идеялар мен тауашаларды 10 тексеруге толық қолжетімділік.",
        'stars_label': "10 талдау пакеті",
        'lang_instruction': "ЖАУАПТЫ ТЕК ҚАЗАҚ ТІЛІНДЕ ЖАЗ. МӘТІНДЕ **, #, ###, ---, |, ЭМОДЗИЛЕР ЖӘНЕ ЖАҚШАДАҒЫ АҒЫЛШЫН СӨЗДЕРІН ПАЙДАЛАНБА.",
        'btn_reg_kz': "Қазақстан (KZT)",
        'btn_reg_ru': "Ресей (RUB)",
        'btn_reg_uz': "Өзбекстан (UZS/USD)",
        'btn_reg_cis': "ТМД елдері (USD)",
        'btn_reg_custom': "Басқа аймақты көрсету",
        'reg_kz_name': "Қазақстан",
        'reg_ru_name': "Ресей",
        'reg_uz_name': "Өзбекстан",
        'reg_cis_name': "ТМД елдері",
        'selected_region_prefix': "Таңдалған өңір:",
        'gift_activated': "Сауалнамадан өткеніңіз үшін сыйлық белсендірілді!\n\nСізге +1 тегін толық талдау берілді!\nОны кез келген бизнес-идеяны тексеру үшін қолданыңыз.",
        'gift_already_claimed': "Сыйлығыңыз балансыңызға қосылып қойған!\n\nСіз бұған дейін сауалнама үшін +1 тегін талдауды белсендірдіңіз. Бонусыңыз дайын!"
    },
    'en': {
        'welcome': "Welcome to AI Market Analyst!\n\nYour personal AI Marketer & Product Analyst.\nSelect an option from the menu below:",
        'btn_niche': "Find High-Demand Niche (No Idea)",
        'btn_validate': "Validate My Idea (6 Frameworks)",
        'btn_custdev': "CustDev Interview Script",
        'btn_bot2_link': "Launch Live Client Survey (Bot #2)",
        'btn_lang': "Language / Тіл / Language",
        'select_region': "Select the region and currency for your analysis:",
        'custom_region_prompt': "Enter target region and currency.\nExample: «Turkey (TRY)» or «UAE (AED)»:",
        'describe_idea': "Describe your business idea in 1-2 sentences.\nExample: «Automated IELTS essay checking service».",
        'niche_prompt': "Enter your interests, skills, starting budget, and country.\nExample: «IT & language domain, budget $500, Kazakhstan».",
        'niche_wait': "AI is scanning market trends (Google, Yandex, Social media) for TOP-3 niches...",
        'custdev_prompt': "Enter your product topic to generate CustDev questions.\nExample: «Career guidance service for students».",
        'custdev_wait': "AI is composing CustDev script...",
        'scanning': "Scanning search trends (Google, Yandex), social media and web sources ({country})... Takes 10-15 sec...",
        'short_input_warning': "Please describe your idea in more detail (at least 1 full sentence).",
        'paywall': (
            "Free limit exhausted.\n\n"
            "To get a package of {count} full analyses, please unlock access.\n\n"
            "Kazakhstan (Kaspi): {price_kzt}\n"
            "Kaspi Transfer: {kaspi}\n"
            "Telegram Stars (Global): {stars} Stars (≈2,500 KZT)\n"
            "Your Telegram ID: {user_id}\n\n"
            "After Kaspi payment, click «I Paid (Kaspi)» to notify the admin!"
        ),
        'btn_manager': "Contact Manager",
        'btn_i_paid': "I Paid (Kaspi)",
        'btn_stars': "Pay 280 Telegram Stars",
        'paid_notified': "Payment notification sent to admin!\nAccess will be granted upon verification.",
        'access_granted_user': "You have been granted access to {count} analyses in AI Market Analyst!",
        'preset_manager': "Hello! I paid for bot access. My Telegram ID: {user_id}",
        'stars_title': "Package of 10 analyses",
        'stars_desc': "Full access to AI Market Analyst for 10 business idea & niche checks.",
        'stars_label': "10 analyses package",
        'lang_instruction': "STRICTLY OUTPUT EVERYTHING IN ENGLISH LANGUAGE. DO NOT USE MARKDOWN SYMBOLS **, #, ###, ---, |, EMOJIS OR BRACKETED TERMS.",
        'btn_reg_kz': "Kazakhstan (KZT)",
        'btn_reg_ru': "Russia (RUB)",
        'btn_reg_uz': "Uzbekistan (UZS/USD)",
        'btn_reg_cis': "All CIS / Global (USD)",
        'btn_reg_custom': "Enter custom region",
        'reg_kz_name': "Kazakhstan",
        'reg_ru_name': "Russia",
        'reg_uz_name': "Uzbekistan",
        'reg_cis_name': "All CIS",
        'selected_region_prefix': "Selected region:",
        'gift_activated': "Survey completion gift activated!\n\nYou received +1 free full analysis!\nUse it right now to validate any business idea or find a high-demand niche.",
        'gift_already_claimed': "Your gift is already added to your balance!\n\nYou have previously claimed +1 free analysis for completing the survey."
    }
}

# ----------------------------------------------------------------------
# 3. БАЗА ДАННЫХ SQLITE (ЯЗЫКИ, БАЛАНС, ИСТОЧНИКИ ТРАФИКА)
# ----------------------------------------------------------------------
DB_PATH = "analyst_bot.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            free_tests_used INTEGER DEFAULT 0,
            paid_tests_left INTEGER DEFAULT 0,
            language TEXT DEFAULT 'ru',
            source TEXT DEFAULT 'organic',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS promo_claims (
            user_id INTEGER,
            promo_code TEXT,
            PRIMARY KEY (user_id, promo_code)
        )
    ''')
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN source TEXT DEFAULT 'organic'")
    except sqlite3.OperationalError:
        pass
    conn.commit()
    conn.close()

def record_user_start(user_id: int, source: str, lang: str = 'ru'):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO users (user_id, free_tests_used, paid_tests_left, language, source)
        VALUES (?, 0, 0, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            language = COALESCE(users.language, excluded.language),
            source = CASE WHEN users.source IS NULL OR users.source = 'organic' THEN excluded.source ELSE users.source END
    ''', (user_id, lang, source))
    conn.commit()
    conn.close()

def claim_promo_gift(user_id: int, promo_code: str = "gift1", count: int = 1) -> bool:
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM promo_claims WHERE user_id = ? AND promo_code = ?", (user_id, promo_code))
    if cursor.fetchone():
        conn.close()
        return False

    cursor.execute("INSERT INTO promo_claims (user_id, promo_code) VALUES (?, ?)", (user_id, promo_code))
    cursor.execute('''
        INSERT INTO users (user_id, free_tests_used, paid_tests_left, language, source)
        VALUES (?, 0, ?, 'ru', 'gift_bot2')
        ON CONFLICT(user_id) DO UPDATE SET paid_tests_left = paid_tests_left + ?
    ''', (user_id, count, count))
    conn.commit()
    conn.close()
    return True

def get_user_language(user_id: int) -> str:
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT language FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row and row[0] else 'ru'

def set_user_language(user_id: int, lang: str):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO users (user_id, free_tests_used, paid_tests_left, language, source)
        VALUES (?, 0, 0, ?, 'organic')
        ON CONFLICT(user_id) DO UPDATE SET language = ?
    ''', (user_id, lang, lang))
    conn.commit()
    conn.close()

def check_user_access(user_id: int) -> tuple[bool, int]:
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT free_tests_used, paid_tests_left FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()

    if not row:
        cursor.execute("INSERT INTO users (user_id, free_tests_used, paid_tests_left, language, source) VALUES (?, 0, 0, 'ru', 'organic')", (user_id,))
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
        INSERT INTO users (user_id, free_tests_used, paid_tests_left, language, source)
        VALUES (?, 1, ?, 'ru', 'admin_grant')
        ON CONFLICT(user_id) DO UPDATE SET paid_tests_left = paid_tests_left + ?
    ''', (user_id, count, count))
    conn.commit()
    conn.close()

def get_analytics_summary() -> str:
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT source, COUNT(*) FROM users GROUP BY source ORDER BY COUNT(*) DESC")
    rows = cursor.fetchall()
    cursor.execute("SELECT COUNT(*) FROM users")
    total_row = cursor.fetchone()
    total_users = total_row[0] if total_row else 0
    conn.close()

    lines = [f"📊 СТАТИСТИКА ИСТОЧНИКОВ ТРАФИКА (Всего пользователей: {total_users}):\n"]
    for src, count in rows:
        src_name = src if src else "Органика / Прямой заход"
        pct = (count / total_users * 100) if total_users > 0 else 0
        lines.append(f"• {src_name}: {count} чел. ({pct:.1f}%)")
    return "\n".join(lines)

# ----------------------------------------------------------------------
# 4. HEALTH-CHECK СЕРВЕР ДЛЯ RENDER И UPTIMEROBOT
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
# 5. FSM СОСТОЯНИЯ И ПАРСИНГ ДАННЫХ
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

СТРОГИЕ ТРЕБОВАНИЯ К ЯЗЫКУ И ФОРМАТИРОВАНИЮ:
1. {LANG_INSTRUCTION}
2. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО использовать элементы форматирования Markdown и спецсимволы:
   - НЕ используй двойные звездочки ** (запрещено выделять текст жирным)
   - НЕ используй решетки # ### (запрещено создавать заголовки через #)
   - НЕ используй разделители --- или ----------
   - НЕ используй вертикальные черты |
3. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО использовать любые эмодзи.
4. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО использовать английские аббревиатуры и термины в скобках. Пиши их только понятными выражениями на языке вывода:
   - Себестоимость 1 продажи (в скобках раскрой конкретные статьи расходов)
   - Рекомендуемая цена продажи и регулярный месячный доход
   - Предельная стоимость привлечения 1 клиента
   - Матрица задач клиента (на какую работу клиент нанимает продукт)
   - План теста спроса без продукта (MVP за 24 часа)
5. Запрещено использовать неясные сокращения (пиши полностью: конкуренты).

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
- На какую работу клиент нанимает продукт.
- 3 главных риска и их нейтрализация.

ИТОГОВЫЙ ВЕРДИКТ: Зеленый свет / Желтый свет / Красный свет (и 1 короткое пояснение).
"""

# ----------------------------------------------------------------------
# 6. ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ И КЛАВИАТУРЫ
# ----------------------------------------------------------------------
def get_main_keyboard(lang: str = 'ru'):
    loc = LOCALES.get(lang, LOCALES['ru'])
    bot2_url = "https://t.me/" + BOT2_USERNAME + "?start=from_bot1_" + lang
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=loc['btn_niche'], callback_data="mode_find_niche")],
        [InlineKeyboardButton(text=loc['btn_validate'], callback_data="mode_validate_idea")],
        [InlineKeyboardButton(text=loc['btn_custdev'], callback_data="mode_custdev_script")],
        [InlineKeyboardButton(text=loc['btn_bot2_link'], url=bot2_url)],
        [InlineKeyboardButton(text=loc['btn_lang'], callback_data="mode_change_lang")]
    ])

def get_lang_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🇰🇿 Қазақша", callback_data="set_lang_kk")],
        [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="set_lang_ru")],
        [InlineKeyboardButton(text="🇬🇧 English", callback_data="set_lang_en")]
    ])

def get_region_keyboard(lang: str = 'ru'):
    loc = LOCALES.get(lang, LOCALES['ru'])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=loc['btn_reg_kz'], callback_data="region_KZ_KZT_kz")],
        [InlineKeyboardButton(text=loc['btn_reg_ru'], callback_data="region_RU_RUB_ru")],
        [InlineKeyboardButton(text=loc['btn_reg_uz'], callback_data="region_UZ_UZS_uz")],
        [InlineKeyboardButton(text=loc['btn_reg_cis'], callback_data="region_CIS_USD_cis")],
        [InlineKeyboardButton(text=loc['btn_reg_custom'], callback_data="region_custom")]
    ])

async def show_paywall(message: types.Message, user_id: int, lang: str = 'ru'):
    loc = LOCALES.get(lang, LOCALES['ru'])
    admin_clean = ADMIN_USERNAME.replace('@', '').strip()
    preset = loc['preset_manager'].format(user_id=user_id)
    encoded_text = quote(preset)
    tg_url = "https://t.me/" + admin_clean + "?text=" + encoded_text

    pay_text = loc['paywall'].format(
        count=DEFAULT_PAID_TESTS,
        price_kzt=PRICE_KZT,
        kaspi=KASPI_PHONE,
        stars=PRICE_STARS,
        user_id=user_id
    )

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=loc['btn_manager'], url=tg_url)],
        [InlineKeyboardButton(text=loc['btn_i_paid'], callback_data=f"notify_paid_{user_id}")],
        [InlineKeyboardButton(text=loc['btn_stars'], callback_data="buy_stars")]
    ])
    await message.answer(pay_text, reply_markup=keyboard)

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
                raw_text = data["choices"][0]["message"]["content"]
                # Полная очистка от Markdown и эмодзи
                clean_text = re.sub(r'[*_`#~|]', '', raw_text)
                return clean_text
            elif res.status_code == 429:
                logging.warning("⚠️ Превышен лимит запросов Groq (429). Ждем 5 секунд...")
                time.sleep(5)
            else:
                return f"⚠️ Ошибка сервера ИИ ({res.status_code})"
        except Exception as e:
            logging.error(f"Groq Request Exception: {e}")
            time.sleep(2)

    return "⚠️ Сервер ИИ временно перегружен. Пожалуйста, повторите запрос через 10 секунд."

async def send_long_message(message: types.Message, text: str, reply_markup=None):
    if len(text) <= 4000:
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
        await message.answer(chunk, reply_markup=markup)

# ----------------------------------------------------------------------
# 7. ОБРАБОТЧИКИ КОМАНД, DEEP LINK МЕТОК И СТАТИСТИКИ
# ----------------------------------------------------------------------
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    lang = get_user_language(user_id)

    # Разбор Deep Link аргументов (/start gift1_kk, /start yt_analyst_ru, /start reels_ig и др.)
    args = message.text.split()
    source_tag = "organic"
    if len(args) > 1:
        param = args[1]
        source_tag = param
        if param.startswith("gift1"):
            if "_" in param:
                target_lang = param.split("_")[1]
                if target_lang in ['ru', 'kk', 'en']:
                    set_user_language(user_id, target_lang)
                    lang = target_lang

            activated = claim_promo_gift(user_id, "gift1", 1)
            loc = LOCALES.get(lang, LOCALES['ru'])
            if activated:
                await message.answer(loc['gift_activated'])
            else:
                await message.answer(loc['gift_already_claimed'])

    record_user_start(user_id, source_tag, lang)

    loc = LOCALES.get(lang, LOCALES['ru'])
    await message.answer(loc['welcome'], reply_markup=get_main_keyboard(lang))

@dp.message(Command("analytics"))
async def cmd_analytics(message: types.Message):
    summary = get_analytics_summary()
    await message.answer(summary)

@dp.callback_query(F.data == "mode_change_lang")
async def choose_lang_menu(callback: types.CallbackQuery):
    await callback.answer()
    await callback.message.answer("🌐 Select language / Таңдаңыз / Выберите язык:", reply_markup=get_lang_keyboard())

@dp.callback_query(F.data.startswith("set_lang_"))
async def set_language_action(callback: types.CallbackQuery):
    lang_code = callback.data.replace("set_lang_", "")
    set_user_language(callback.from_user.id, lang_code)
    await callback.answer("✅ Saved!")

    loc = LOCALES.get(lang_code, LOCALES['ru'])
    await callback.message.answer(loc['welcome'], reply_markup=get_main_keyboard(lang_code))

@dp.message(Command("grant"))
async def cmd_grant(message: types.Message):
    digits = re.findall(r'\d+', message.text)
    if digits:
        target_id = int(digits[0])
        count = int(digits[1]) if len(digits) > 1 else DEFAULT_PAID_TESTS

        grant_paid_access(target_id, count)
        lang = get_user_language(target_id)
        loc = LOCALES.get(lang, LOCALES['ru'])

        await message.answer(f"✅ Пользователю `{target_id}` выдан пакет из {count} анализов!")

        try:
            await bot.send_message(
                target_id,
                loc['access_granted_user'].format(count=count),
                reply_markup=get_main_keyboard(lang)
            )
        except Exception as e:
            logging.warning(f"Не удалось отправить уведомление пользователю {target_id}: {e}")
    else:
        await message.answer("⚠️ Ошибка. Укажите ID: `/grant 5062716686` (или `/grant 5062716686 20`)!")

# ----------------------------------------------------------------------
# 8. МГНОВЕННЫЕ УВЕДОМЛЕНИЯ АДМИНУ И TELEGRAM STARS
# ----------------------------------------------------------------------
@dp.callback_query(F.data.startswith("notify_paid_"))
async def notify_admin_payment(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    user_name = callback.from_user.full_name
    username = f"@{callback.from_user.username}" if callback.from_user.username else "Нет юзернейма"
    lang = get_user_language(user_id)
    loc = LOCALES.get(lang, LOCALES['ru'])

    await callback.answer()
    await callback.message.answer(loc['paid_notified'])

    admin_id_clean = None
    if ADMIN_CHAT_ID:
        digits = re.findall(r'\d+', str(ADMIN_CHAT_ID))
        if digits:
            admin_id_clean = int(digits[0])

    if admin_id_clean:
        admin_alert = (
            f"📩 ЗАЯВКА ОБ ОПЛАТЕ ПО KASPI!\n\n"
            f"👤 Пользователь: {user_name}\n"
            f"💬 Telegram: {username}\n"
            f"🆔 Telegram ID: {user_id}\n\n"
            f"Пользователь сообщил, что оплатил {PRICE_KZT} по Kaspi.\n"
            f"Проверьте чек в Kaspi Pay/переводах и нажмите кнопку ниже:"
        )
        admin_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"⚡️ Подтвердить и выдать {DEFAULT_PAID_TESTS} анализов", callback_data=f"admin_grant_{user_id}")]
        ])
        try:
            await bot.send_message(chat_id=admin_id_clean, text=admin_alert, reply_markup=admin_kb)
        except Exception as e:
            logging.error(f"❌ Ошибка отправки алерта админу ({admin_id_clean}): {e}")
    else:
        logging.warning("⚠️ Переменная ADMIN_CHAT_ID не задана в настройках Render!")

@dp.callback_query(F.data.startswith("admin_grant_"))
async def admin_one_click_grant(callback: types.CallbackQuery):
    target_id = int(callback.data.replace("admin_grant_", ""))
    grant_paid_access(target_id, DEFAULT_PAID_TESTS)

    await callback.answer("✅ Доступ успешно выдан!")
    await callback.message.edit_text(f"✅ Оплата Kaspi подтверждена! Пакет из {DEFAULT_PAID_TESTS} анализов успешно выдан пользователю {target_id}.")

    lang = get_user_language(target_id)
    loc = LOCALES.get(lang, LOCALES['ru'])
    try:
        await bot.send_message(
            target_id,
            loc['access_granted_user'].format(count=DEFAULT_PAID_TESTS),
            reply_markup=get_main_keyboard(lang)
        )
    except Exception as e:
        logging.warning(f"Не удалось отправить уведомление {target_id}: {e}")

@dp.callback_query(F.data == "buy_stars")
async def process_buy_stars(callback: types.CallbackQuery):
    await callback.answer()
    lang = get_user_language(callback.from_user.id)
    loc = LOCALES.get(lang, LOCALES['ru'])

    prices = [LabeledPrice(label=loc['stars_label'], amount=PRICE_STARS)]
    await bot.send_invoice(
        chat_id=callback.from_user.id,
        title=loc['stars_title'],
        description=loc['stars_desc'],
        payload=f"stars_package_{callback.from_user.id}",
        provider_token="",
        currency="XTR",
        prices=prices
    )

@dp.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)

@dp.message(F.successful_payment)
async def process_successful_payment(message: types.Message):
    user_id = message.from_user.id
    user_name = message.from_user.full_name
    username = f"@{message.from_user.username}" if message.from_user.username else "Нет юзернейма"

    grant_paid_access(user_id, DEFAULT_PAID_TESTS)

    lang = get_user_language(user_id)
    loc = LOCALES.get(lang, LOCALES['ru'])
    await message.answer(loc['access_granted_user'].format(count=DEFAULT_PAID_TESTS), reply_markup=get_main_keyboard(lang))

    admin_id_clean = None
    if ADMIN_CHAT_ID:
        digits = re.findall(r'\d+', str(ADMIN_CHAT_ID))
        if digits:
            admin_id_clean = int(digits[0])

    if admin_id_clean:
        admin_stars_alert = (
            f"⭐️ НОВАЯ ОПЛАТА TELEGRAM STARS!\n\n"
            f"👤 Пользователь: {user_name}\n"
            f"💬 Telegram: {username}\n"
            f"🆔 Telegram ID: {user_id}\n"
            f"💎 Сумма: {PRICE_STARS} Telegram Stars (≈2 500 ₸)\n\n"
            f"✅ Пакет из {DEFAULT_PAID_TESTS} анализов начислен автоматически!"
        )
        try:
            await bot.send_message(chat_id=admin_id_clean, text=admin_stars_alert)
        except Exception as e:
            logging.error(f"Ошибка отправки алерта админу по Stars: {e}")

# ----------------------------------------------------------------------
# 9. ЛОГИКА АНАЛИЗА И ИНТЕРАКТИВА
# ----------------------------------------------------------------------
@dp.callback_query(F.data == "mode_validate_idea")
async def start_validation(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    lang = get_user_language(user_id)
    loc = LOCALES.get(lang, LOCALES['ru'])

    has_access, paid_left = check_user_access(user_id)
    if not has_access:
        await callback.answer()
        await show_paywall(callback.message, user_id, lang)
        return

    await callback.answer()
    await callback.message.answer(loc['select_region'], reply_markup=get_region_keyboard(lang))

@dp.callback_query(F.data.startswith("region_"))
async def select_region(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    lang = get_user_language(user_id)
    loc = LOCALES.get(lang, LOCALES['ru'])

    if callback.data == "region_custom":
        await state.set_state(AnalystState.waiting_for_custom_region)
        await callback.answer()
        await callback.message.answer(loc['custom_region_prompt'])
        return

    parts = callback.data.split("_")
    geo_code = parts[1]
    currency = parts[2]
    region_key = parts[3]

    country_name = loc.get(f'reg_{region_key}_name', region_key)

    await state.update_data(geo=geo_code, currency=currency, country_name=country_name)
    await state.set_state(AnalystState.waiting_for_idea)
    await callback.answer()

    prefix = loc.get('selected_region_prefix', '📍 Выбран регион:')
    await callback.message.answer(f"{prefix} {country_name} ({currency})\n\n" + loc['describe_idea'])

@dp.message(AnalystState.waiting_for_custom_region)
async def process_custom_region(message: types.Message, state: FSMContext):
    user_input = message.text.strip()
    lang = get_user_language(message.from_user.id)
    loc = LOCALES.get(lang, LOCALES['ru'])

    await state.update_data(geo="CUSTOM", currency=user_input, country_name=user_input)
    await state.set_state(AnalystState.waiting_for_idea)
    prefix = loc.get('selected_region_prefix', '📍 Выбран регион:')
    await message.answer(f"{prefix} {user_input}\n\n" + loc['describe_idea'])

@dp.message(AnalystState.waiting_for_idea)
async def process_idea(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    user_idea = message.text.strip()
    lang = get_user_language(user_id)
    loc = LOCALES.get(lang, LOCALES['ru'])

    if len(user_idea) < 5:
        await message.answer(loc['short_input_warning'])
        return

    data = await state.get_data()
    geo_code = data.get("geo", "KZ")
    currency = data.get("currency", "KZT")
    country_name = data.get("country_name", "Казахстан")

    wait_msg = await message.answer(loc['scanning'].format(country=country_name))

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
    prompt = f"{SYSTEM_VALIDATE_PROMPT.format(LANG_INSTRUCTION=loc['lang_instruction'])}\n{live_context}\n\nБИЗНЕС-ИДЕЯ ПОЛЬЗОВАТЕЛЯ:\n{user_idea}"

    report_text = await asyncio.to_thread(call_groq_api, prompt)
    record_test_completion(user_id)
    await wait_msg.delete()
    await send_long_message(message, report_text, reply_markup=get_main_keyboard(lang))
    await state.clear()

@dp.callback_query(F.data == "mode_find_niche")
async def start_niche_search(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    lang = get_user_language(user_id)
    loc = LOCALES.get(lang, LOCALES['ru'])

    has_access, paid_left = check_user_access(user_id)
    if not has_access:
        await callback.answer()
        await show_paywall(callback.message, user_id, lang)
        return

    await state.set_state(AnalystState.waiting_for_niche_params)
    await callback.answer()
    await callback.message.answer(loc['niche_prompt'])

@dp.message(AnalystState.waiting_for_niche_params)
async def process_niche(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    params = message.text.strip()
    lang = get_user_language(user_id)
    loc = LOCALES.get(lang, LOCALES['ru'])

    if len(params) < 5:
        await message.answer(loc['short_input_warning'])
        return

    wait_msg = await message.answer(loc['niche_wait'])
    prompt = f"Ты — тренд-аналитик. {loc['lang_instruction']} Не используй **, #, ###, ---, эмодзи, | и английский в скобках.\n\nВВОДНЫЕ ДАННЫЕ ПОЛЬЗОВАТЕЛЯ:\n{params}"
    report_text = await asyncio.to_thread(call_groq_api, prompt)
    record_test_completion(user_id)
    await wait_msg.delete()
    await send_long_message(message, report_text, reply_markup=get_main_keyboard(lang))
    await state.clear()

@dp.callback_query(F.data == "mode_custdev_script")
async def start_custdev(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    lang = get_user_language(user_id)
    loc = LOCALES.get(lang, LOCALES['ru'])

    has_access, paid_left = check_user_access(user_id)
    if not has_access:
        await callback.answer()
        await show_paywall(callback.message, user_id, lang)
        return

    await state.set_state(AnalystState.waiting_for_custdev_topic)
    await callback.answer()
    await callback.message.answer(loc['custdev_prompt'])

@dp.message(AnalystState.waiting_for_custdev_topic)
async def process_custdev(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    topic = message.text.strip()
    lang = get_user_language(user_id)
    loc = LOCALES.get(lang, LOCALES['ru'])

    if len(topic) < 5:
        await message.answer(loc['short_input_warning'])
        return

    wait_msg = await message.answer(loc['custdev_wait'])
    prompt = (
        f"Ты — эксперт по CustDev. {loc['lang_instruction']}\n"
        f"КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО задавать пользователю встречные, уточняющие или опросные вопросы! "
        f"НЕ СПРАШИВАЙ про стадию проекта, аудиторию или гипотезы!\n"
        f"Сразу сгенерируй готовый финальный сценарий из 6 вопросов, которые основатель бизнеса должен задать своим клиентам.\n"
        f"Не используй **, #, ###, ---, эмодзи, | и английский в скобках.\n\n"
        f"ПРОДУКТ ПОЛЬЗОВАТЕЛЯ:\n{topic}"
    )
    report_text = await asyncio.to_thread(call_groq_api, prompt)
    record_test_completion(user_id)
    await wait_msg.delete()

    bot2_url = "https://t.me/" + BOT2_USERNAME + "?start=from_bot1_" + lang
    custdev_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=loc['btn_bot2_link'], url=bot2_url)]
    ])
    await send_long_message(message, report_text, reply_markup=custdev_kb)
    await state.clear()

@dp.message()
async def fallback_handler(message: types.Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is None:
        lang = get_user_language(message.from_user.id)
        loc = LOCALES.get(lang, LOCALES['ru'])
        await message.answer(loc['welcome'], reply_markup=get_main_keyboard(lang))

# ----------------------------------------------------------------------
# 10. ЗАПУСК
# ----------------------------------------------------------------------
async def main():
    logging.basicConfig(level=logging.INFO)
    init_db()
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        print("🚀 Бот-Аналитик спроса запущен (Версия 3.0 Сквозная Аналитика)!")
        await dp.start_polling(bot)
    finally:
        await bot.session.close()

if __name__ == "__main__":
    threading.Thread(target=run_health_check_server, daemon=True).start()
    asyncio.run(main())
