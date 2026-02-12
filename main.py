import asyncio
import logging
import os
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ReplyKeyboardRemove
from aiogram.utils.keyboard import ReplyKeyboardBuilder
import gspread
from google.oauth2.service_account import Credentials
import re

# Подробное логирование
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

user_carts = {}

# Загружаем переменные окружения из .env файла
load_dotenv()

# Настройка логирования
logging.basicConfig(level=logging.INFO)

# Токен вашего бота
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "8285092372"))
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "@VERTELLASTORE")
GOOGLE_SHEET_ID = os.getenv("GOOGLE_SHEET_ID", "1PZgY9psTRgHsVHMiUwJ753FZoEhhwU0ERy2VtfzdQF8")

if not BOT_TOKEN:
    logging.error("❌ ОШИБКА: BOT_TOKEN не найден в .env файле!")
    exit(1)

print(f"✅ Бот запускается с токеном: {BOT_TOKEN[:10]}...")
print(f"📊 Google Sheet ID: {GOOGLE_SHEET_ID}")

# Инициализация бота и диспетчера
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())


# Состояния для FSM
class OrderState(StatesGroup):
    main_menu = State()
    browsing_products = State()
    viewing_cart = State()
    choosing_model = State()
    entering_name = State()
    choosing_color = State()
    choosing_generation = State()
    entering_phone = State()
    entering_address = State()
    sending_payment = State()


# Глобальные переменные для хранения данных заказа
user_orders = {}

# Списки моделей iPhone
IPHONE_GENERATIONS = ["iPhone 11", "iPhone 12", "iPhone 13", "iPhone 14",
                      "iPhone 15", "iPhone 16", "iPhone 17"]

IPHONE_MODELS = {
    "iPhone 11": ["iPhone 11", "iPhone 11 Pro", "iPhone 11 Pro Max"],
    "iPhone 12": ["iPhone 12", "iPhone 12 Pro", "iPhone 12 Pro Max"],
    "iPhone 13": ["iPhone 13", "iPhone 13 Pro", "iPhone 13 Pro Max"],
    "iPhone 14": ["iPhone 14", "iPhone 14 Pro", "iPhone 14 Pro Max"],
    "iPhone 15": ["iPhone 15", "iPhone 15 Pro", "iPhone 15 Pro Max"],
    "iPhone 16": ["iPhone 16", "iPhone 16 Pro", "iPhone 16 Pro Max"],
    "iPhone 17": ["iPhone 17", "iPhone 17 Pro", "iPhone 17 Pro Max"]
}


# ================= GOOGLE SHEETS ФУНКЦИИ =================

@dp.message(Command("debug_search"))
async def cmd_debug_search(message: types.Message):
    """Тестирует поиск товара в базе"""
    if message.from_user.id != ADMIN_ID:
        await message.answer("Эта команда только для администратора")
        return

    try:
        # Спрашиваем параметры поиска
        parts = message.text.split()
        if len(parts) < 4:
            await message.answer(
                "Использование: /debug_search <название> <цвет> <модель>\n"
                "Пример: /debug_search Sweet dreams Синий iPhone 15 Pro"
            )
            return

        cover_name = ' '.join(parts[1:-2])
        color = parts[-2]
        model = parts[-1]

        await message.answer(
            f"🔍 <b>Тестирую поиск:</b>\n"
            f"Чехол: <code>{cover_name}</code>\n"
            f"Цвет: <code>{color}</code>\n"
            f"Модель: <code>{model}</code>",
            parse_mode="HTML"
        )

        all_covers = get_all_covers()
        found_items = []

        for cover in all_covers:
            if (cover['name'].strip().lower() == cover_name.strip().lower() and
                    cover['color'].strip().lower() == color.strip().lower() and
                    cover['model'].strip().lower() == model.strip().lower()):
                found_items.append(cover)

        if found_items:
            response = f"✅ <b>Найдено {len(found_items)} совпадений:</b>\n\n"
            for i, item in enumerate(found_items, 1):
                response += f"{i}. <b>{item['name']}</b>\n"
                response += f"   Цвет: {item['color']}\n"
                response += f"   Модель: {item['model']}\n"
                response += f"   Остаток: {item['stock']} шт.\n"
                response += f"   Цена: {item['price']} руб.\n\n"

            await message.answer(response, parse_mode="HTML")
        else:
            await message.answer(
                f"❌ <b>Товар не найден!</b>\n\n"
                f"<b>Похожие товары:</b>",
                parse_mode="HTML"
            )

            # Показываем похожие товары
            similar_items = []
            for cover in all_covers:
                if (cover['name'].strip().lower() == cover_name.strip().lower() or
                        cover['color'].strip().lower() == color.strip().lower()):
                    similar_items.append(cover)

            if similar_items:
                response = ""
                for i, item in enumerate(similar_items[:10], 1):
                    response += f"{i}. {item['name']} ({item['color']}) - {item['model']} - {item['stock']} шт.\n"
                await message.answer(response)
            else:
                await message.answer("Нет похожих товаров")

    except Exception as e:
        await message.answer(f"❌ Ошибка: {str(e)}")

def get_google_sheets_client():
    """Создает клиент для работы с Google Sheets"""
    try:
        if not os.path.exists("credentials.json"):
            logging.warning("Файл credentials.json не найден")
            return None

        scope = ["https://www.googleapis.com/auth/spreadsheets",
                 "https://www.googleapis.com/auth/drive"]
        creds = Credentials.from_service_account_file("credentials.json", scopes=scope)
        return gspread.authorize(creds)
    except Exception as e:
        logging.error(f"Ошибка создания клиента Google Sheets: {e}")
        return None


def get_available_covers(cache_time=30):
    """Получает список доступных чехлов из Google Таблицы с кэшированием"""
    import time

    # Простая реализация кэширования
    if hasattr(get_available_covers, '_cache'):
        cache_data, cache_timestamp = get_available_covers._cache
        if time.time() - cache_timestamp < cache_time:
            return cache_data

    try:
        all_covers = get_all_covers()
        available_covers = []

        for cover in all_covers:
            # Проверяем что все поля заполнены и есть в наличии
            if (cover['color'] and cover['model'] and
                    cover['stock'] > 0):
                available_covers.append(cover)

        # Кэшируем результат
        get_available_covers._cache = (available_covers, time.time())

        print(f"📊 ДЕБАГ: Загружено доступных товаров (stock > 0): {len(available_covers)}")

        # Вывод первых 5 доступных товаров
        for i, cover in enumerate(available_covers[:5], 1):
            print(f"  {i}. '{cover['color']}' | '{cover['model']}' | {cover['stock']} шт.")

        return available_covers

    except Exception as e:
        logging.error(f"❌ Ошибка загрузки данных: {e}")
        print(f"❌ ДЕБАГ: Ошибка в get_available_covers: {e}")
        return []


def get_all_covers():
    """Получает ВСЕ чехлы из Google Таблицы"""
    try:
        client = get_google_sheets_client()
        if not client:
            print("❌ ДЕБАГ: Не удалось создать клиент Google Sheets")
            return []

        if not GOOGLE_SHEET_ID:
            print("❌ ДЕБАГ: GOOGLE_SHEET_ID не указан")
            return []

        spreadsheet = client.open_by_key(GOOGLE_SHEET_ID)
        sheet = spreadsheet.sheet1

        data = sheet.get_all_records()
        print(f"📊 ДЕБАГ: Загружено {len(data)} строк из таблицы")

        all_covers = []
        for i, row in enumerate(data):
            # У нас только цвет и модель iPhone
            tsvet = row.get('Цвет') or row.get('Цвет:') or row.get('цвет') or ''
            model = row.get('Модель iPhone') or row.get('Модель') or row.get('Модель:') or row.get('модель') or ''
            nalichie = row.get('В наличии') or row.get('Наличие') or row.get('Наличие:') or row.get(
                'Количество') or row.get('Остаток') or '0'
            cena = row.get('Цена') or row.get('Цена:') or row.get('цена') or row.get('Стоимость') or '999'

            if tsvet and model:  # Нужны цвет и модель
                try:
                    # Очищаем и нормализуем данные
                    tsvet_clean = str(tsvet).strip()
                    model_clean = str(model).strip()

                    # Пробуем преобразовать наличие в число
                    if isinstance(nalichie, str):
                        stock_num = int(float(nalichie)) if nalichie.replace('.', '').isdigit() else 0
                    else:
                        stock_num = int(nalichie) if nalichie else 0

                    # Пробуем преобразовать цену в число
                    if isinstance(cena, str):
                        price_num = int(float(cena)) if cena.replace('.', '').isdigit() else 999
                    else:
                        price_num = int(cena) if cena else 999

                    cover_data = {
                        'color': tsvet_clean,
                        'model': model_clean,
                        'stock': stock_num,
                        'price': price_num
                    }

                    all_covers.append(cover_data)

                    # Выводим первые 10 товаров для отладки
                    if i < 10:
                        print(f"  {i + 1}. Цвет: '{cover_data['color']}'")
                        print(f"     Модель: '{cover_data['model']}'")
                        print(f"     Остаток: {cover_data['stock']} шт.")
                        print(f"     Цена: {cover_data['price']} руб.")
                        print(f"     ---")

                except (ValueError, TypeError) as e:
                    print(f"⚠️ ДЕБАГ: Ошибка в строке {i + 1}: {e}")
                    print(f"⚠️ ДЕБАГ: Данные строки: {row}")

        print(f"✅ ДЕБАГ: Всего обработано товаров: {len(all_covers)}")
        return all_covers

    except Exception as e:
        import traceback
        logging.error(f"❌ Ошибка загрузки всех данных: {e}")
        print(f"❌ ДЕБАГ: Критическая ошибка: {e}")
        print(f"❌ ДЕБАГ: Трассировка: {traceback.format_exc()}")
        return []

def update_stock_in_sheets(color, model, quantity_sold):
    """Обновляет остатки в Google Таблице после покупки"""
    try:
        print(f"🔄 Пытаюсь обновить остатки: Цвет='{color}' | Модель='{model}' | -{quantity_sold} шт.")

        # Проверяем наличие файла с ключами
        if not os.path.exists("credentials.json"):
            print("❌ Файл credentials.json не найден")
            return False

        # ID таблицы
        SHEET_ID = GOOGLE_SHEET_ID
        if not SHEET_ID:
            print("❌ GOOGLE_SHEET_ID не указан")
            return False

        # Авторизация
        scope = ["https://www.googleapis.com/auth/spreadsheets",
                 "https://www.googleapis.com/auth/drive"]
        creds = Credentials.from_service_account_file("credentials.json", scopes=scope)
        client = gspread.authorize(creds)

        # Открываем таблицу
        spreadsheet = client.open_by_key(SHEET_ID)
        sheet = spreadsheet.sheet1

        # Получаем все данные с заголовками
        data = sheet.get_all_values()
        print(f"📊 Найдено строк в таблице: {len(data)}")

        if len(data) < 2:
            print("❌ В таблице недостаточно данных")
            return False

        # Определяем индексы колонок по заголовкам
        headers = data[0]
        print(f"📋 Заголовки: {headers}")

        # Ищем индексы нужных колонок
        col_indices = {}
        for idx, header in enumerate(headers):
            header_lower = header.lower()
            if 'цвет' in header_lower:
                col_indices['color'] = idx
            elif 'модель' in header_lower or 'iphone' in header_lower:
                col_indices['model'] = idx
            elif 'налич' in header_lower or 'остаток' in header_lower or 'количеств' in header_lower:
                col_indices['stock'] = idx

        # Проверяем, что все нужные колонки найдены
        required_cols = ['color', 'model', 'stock']
        missing_cols = [col for col in required_cols if col not in col_indices]
        if missing_cols:
            print(f"❌ Не найдены колонки: {missing_cols}")
            print(f"   Доступные колонки: {headers}")
            return False

        # Находим подходящую строку для обновления
        found = False
        for i, row in enumerate(data[1:], start=2):  # Пропускаем заголовок (строка 1)
            if i - 1 >= len(data):
                continue

            # Получаем значения из строки
            row_color = row[col_indices['color']].strip() if len(row) > col_indices['color'] else ""
            row_model = row[col_indices['model']].strip() if len(row) > col_indices['model'] else ""

            print(f"🔍 Проверяю строку {i}: '{row_color}' | '{row_model}'")

            # Сравниваем с учетом возможных расхождений в форматировании
            if (row_color.lower() == color.lower() and
                    row_model.lower() == model.lower()):

                found = True
                # Получаем текущий остаток
                if len(row) > col_indices['stock']:
                    current_stock_str = str(row[col_indices['stock']]).strip()

                    try:
                        # Преобразуем в число, удаляя все нецифровые символы кроме точки
                        clean_str = re.sub(r'[^\d\.]', '', current_stock_str)

                        if clean_str:
                            current_stock = int(float(clean_str))
                        else:
                            current_stock = 0
                    except (ValueError, TypeError) as e:
                        print(f"⚠️ Ошибка преобразования числа: {current_stock_str}, ошибка: {e}")
                        current_stock = 0

                    new_stock = max(0, current_stock - quantity_sold)

                    # Обновляем ячейку (индексация gspread начинается с 1)
                    sheet.update_cell(i, col_indices['stock'] + 1, new_stock)

                    print(f"✅ Обновил остатки: строка {i}, {color} {model}")
                    print(f"   Было: {current_stock} → Стало: {new_stock}")
                    return True
                else:
                    print(f"⚠️ В строке {i} нет колонки 'В наличии'")
                    return False

        if not found:
            print(f"❌ Товар не найден в таблице: {color} | {model}")
            print("\n📋 Первые 5 строк таблицы:")
            for idx, row in enumerate(data[:6]):
                print(f"Строка {idx}: {row}")

        return found

    except gspread.exceptions.APIError as e:
        print(f"❌ Ошибка API Google Sheets: {e}")
        print("Проверьте:")
        print("1. Доступ сервисного аккаунта к таблице")
        print("2. ID таблицы правильный")
        print("3. Интернет соединение")
        return False
    except Exception as e:
        import traceback
        print(f"❌ Ошибка обновления остатков: {type(e).__name__}: {e}")
        print(f"Трассировка: {traceback.format_exc()}")
        return False


def check_sheet_structure():
    """Проверяет структуру Google таблицы"""
    try:
        client = get_google_sheets_client()
        if not client:
            return False

        spreadsheet = client.open_by_key(GOOGLE_SHEET_ID)
        sheet = spreadsheet.sheet1

        data = sheet.get_all_values()

        if not data:
            print("❌ Таблица пустая")
            return False

        print("\n📊 СТРУКТУРА ТАБЛИЦЫ:")
        print("=" * 50)
        print(f"Всего строк: {len(data)}")
        print(f"Заголовки (строка 1): {data[0]}")
        print("\nПервые 5 товаров:")
        for i, row in enumerate(data[1:6], 1):
            print(f"Строка {i + 1}: {row[:5] if len(row) > 5 else row}")

        return True
    except Exception as e:
        print(f"❌ Ошибка проверки структуры: {e}")
        return False


# ================= ОБРАБОТЧИКИ БОТА =================

@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()

    builder = ReplyKeyboardBuilder()

    # Клиент выбирает тип чехла
    builder.add(types.KeyboardButton(text="📱 Чехол Sweet dreams"))
    builder.add(types.KeyboardButton(text="📱 Чехол Lonely Star"))

    # Остальные кнопки
    builder.add(types.KeyboardButton(text="🛒 Корзина"))
    builder.add(types.KeyboardButton(text="📦 Оформить заказ"))
    builder.add(types.KeyboardButton(text="🛟 Поддержка"))
    builder.adjust(2)

    # Инициализируем корзину
    user_id = message.from_user.id
    if user_id not in user_carts:
        user_carts[user_id] = {"items": [], "total": 0}

    cart_info = ""
    cart = user_carts.get(user_id, {"items": [], "total": 0})
    if cart["items"]:
        items_count = len(cart['items'])
        cart_info = f"\n\n🛒 В корзине: {items_count} товар(а) на {cart['total']} руб."

    welcome_message = (
        f"👋 Добро пожаловать в магазин Vertella!{cart_info}\n\n"
        "💰 *Стоимость:*\n"
        "• Чехол: 999 рублей\n"
        "• Доставка: 400 рублей\n"
        "• Итого за 1 чехол: 1399 рублей\n\n"
        "Выберите тип чехла:"
    )

    await message.answer(
        welcome_message,
        parse_mode="Markdown",
        reply_markup=builder.as_markup(resize_keyboard=True)
    )
    await state.set_state(OrderState.main_menu)


@dp.message(OrderState.main_menu)
async def handle_main_menu(message: types.Message, state: FSMContext):
    user_id = message.from_user.id

    if message.text.startswith("📱 "):
        # Пользователь выбрал тип чехла
        cover_type = message.text.replace("📱 ", "").strip()  # "Чехол Sweet dreams" или "Чехол Lonely Star"
        await state.update_data(cover_type=cover_type)

        # Получаем доступные цвета из Google Sheets
        available_covers = get_available_covers()
        available_colors = []

        if available_covers:
            available_colors = sorted(set([
                cover['color'] for cover in available_covers
            ]))

        if not available_colors:
            # Если нет данных из Google Sheets, используем стандартные цвета
            available_colors = ["Синий", "Красный", "Зеленый", "Черный", "Белый"]

        builder = ReplyKeyboardBuilder()
        for color in available_colors:
            builder.add(types.KeyboardButton(text=color))
        builder.add(types.KeyboardButton(text="🔙 Назад"))
        builder.adjust(3)

        await message.answer(
            f"🎨 Выберите цвет для {cover_type}:",
            reply_markup=builder.as_markup(resize_keyboard=True)
        )
        await state.set_state(OrderState.choosing_color)

    elif message.text == "🛒 Корзина":
        print("🔍 ДЕБАГ: Нажата 'Корзина' в главном меню")
        await show_cart(message, state)

    elif message.text == "📦 Оформить заказ":
        print("🔍 ДЕБАГ: Нажата 'Оформить заказ' в главном меню")
        cart = user_carts.get(user_id, {"items": []})
        if not cart["items"]:
            await message.answer("🛒 Корзина пуста! Добавьте товары перед оформлением заказа.")
            return

        await message.answer(
            "✏️ Пожалуйста, введите ваше ФИО (полностью):",
            reply_markup=ReplyKeyboardRemove()
        )
        await state.set_state(OrderState.entering_name)

    elif message.text == "🛟 Поддержка":
        await message.answer(
            "🛟 *Служба поддержки*\n\n"
            "По всем вопросам пишите:\n"
            "👤 @VERTELLASTORE",
            parse_mode="Markdown"
        )
    else:
        # Если нажата неизвестная кнопка, показываем главное меню снова
        print(f"🔍 ДЕБАГ: Неизвестная команда в main_menu: '{message.text}'")
        await cmd_start(message, state)

@dp.message(OrderState.choosing_color)
async def choose_color(message: types.Message, state: FSMContext):
    user_data = await state.get_data()
    cover_type = user_data.get('cover_type')  # "Чехол Sweet dreams" или "Чехол Lonely Star"

    if message.text == "🔙 Назад":
        await cmd_start(message, state)
        return

    await state.update_data(color=message.text)

    # Получаем доступные модели для этого цвета
    available_covers = get_available_covers()
    available_models = []

    if available_covers:
        available_models = sorted(set([
            cover['model'] for cover in available_covers
            if cover['color'].strip().lower() == message.text.strip().lower()
            and cover['stock'] > 0
        ]))

    if not available_models:
        await message.answer(
            f"😔 Для цвета {message.text} нет доступных моделей.\n"
            "Пожалуйста, выберите другой цвет."
        )
        return

    builder = ReplyKeyboardBuilder()
    for model in available_models:
        builder.add(types.KeyboardButton(text=model))
    builder.add(types.KeyboardButton(text="🔙 Назад"))
    builder.adjust(2)

    await message.answer(
        f"📱 Выберите модель iPhone для {cover_type} цвета {message.text}:",
        reply_markup=builder.as_markup(resize_keyboard=True)
    )
    await state.set_state(OrderState.choosing_model)


@dp.message(OrderState.choosing_generation)
async def choose_generation(message: types.Message, state: FSMContext):
    user_data = await state.get_data()
    cover_name = user_data.get('cover_name')
    color = user_data.get('color')

    # ОБРАБОТКА КНОПКИ "НАЗАД"
    if message.text == "🔙 Назад":
        # Возвращаем к выбору цвета
        builder = ReplyKeyboardBuilder()

        # Получаем доступные цвета для этого чехла из Google Sheets - используем get_available_covers
        available_covers = get_available_covers()  # ← Изменено
        available_colors = []

        if available_covers:
            # Берем только цвета, которые есть в наличии для этого чехла
            available_colors = list(set([
                cover['color'] for cover in available_covers
                if cover['name'] == cover_name  # ← Убрана проверка stock > 0
            ]))

        if not available_colors:
            # Если нет данных из Google Sheets, используем стандартные цвета
            available_colors = ["Красный", "Зеленый", "Синий"]

        for color_btn in available_colors:
            builder.add(types.KeyboardButton(text=color_btn))
        builder.add(types.KeyboardButton(text="🔙 Назад"))
        builder.adjust(3)

        await message.answer(
            f"🎨 Выберите цвет для {cover_name}:",
            reply_markup=builder.as_markup(resize_keyboard=True)
        )
        await state.set_state(OrderState.choosing_color)
        return

    # Получаем доступные модели из Google Sheets - используем get_available_covers
    available_covers = get_available_covers()  # ← Изменено
    available_models = []

    if available_covers:
        # Ищем модели для выбранного чехла и цвета
        available_models = [
            cover['model'] for cover in available_covers
            if cover['name'] == cover_name and
               cover['color'] == color  # ← Убрана проверка stock > 0
        ]

    if not available_models:
        # Если нет данных из Google Sheets, используем стандартные модели
        generation = message.text
        if generation in IPHONE_MODELS:
            available_models = IPHONE_MODELS[generation]
        else:
            available_models = []

    if not available_models:
        await message.answer(
            f"😔 Для {cover_name} ({color}) нет доступных моделей.\n"
            "Выберите другой цвет:",
            reply_markup=ReplyKeyboardRemove()
        )
        await state.set_state(OrderState.choosing_color)
        return

    await state.update_data(generation=message.text, available_models=available_models)

    builder = ReplyKeyboardBuilder()
    for model in available_models:
        builder.add(types.KeyboardButton(text=model))
    builder.add(types.KeyboardButton(text="🔙 Назад"))
    builder.adjust(1)

    await message.answer(
        f"📱 Выберите модель iPhone для {message.text}:",
        reply_markup=builder.as_markup(resize_keyboard=True)
    )
    await state.set_state(OrderState.choosing_model)


@dp.message(OrderState.choosing_model)
async def choose_model(message: types.Message, state: FSMContext):
    user_data = await state.get_data()
    cover_type = user_data.get('cover_type')  # "Чехол Sweet dreams" или "Чехол Lonely Star"
    color = user_data.get('color')

    print(f"\n🔍 ДЕБАГ: choose_model - чехол: '{cover_type}', цвет: '{color}', модель: '{message.text}'")

    # ОБРАБОТКА КНОПКИ "НАЗАД"
    if message.text == "🔙 Назад":
        # Возвращаем к выбору цвета
        builder = ReplyKeyboardBuilder()

        available_covers = get_available_covers()
        available_colors = []

        if available_covers:
            available_colors = sorted(set([
                cover['color'] for cover in available_covers
            ]))

        if not available_colors:
            available_colors = ["Синий", "Красный", "Зеленый", "Черный", "Белый"]

        for color_btn in available_colors:
            builder.add(types.KeyboardButton(text=color_btn))
        builder.add(types.KeyboardButton(text="🔙 Назад"))
        builder.adjust(3)

        await message.answer(
            f"🎨 Выберите цвет для {cover_type}:",
            reply_markup=builder.as_markup(resize_keyboard=True)
        )
        await state.set_state(OrderState.choosing_color)
        return

    # Ищем товар в Google Sheets для получения цены и остатка
    all_covers = get_all_covers()
    item_price = 999
    item_stock = 0
    item_found = False

    print(f"\n🔍 ДЕБАГ: Загружено {len(all_covers)} товаров из таблицы")

    if all_covers:
        for cover in all_covers:
            # Используем нечувствительное к регистру сравнение
            cover_color_lower = cover['color'].strip().lower()
            cover_model_lower = cover['model'].strip().lower()

            search_color_lower = color.strip().lower()
            search_model_lower = message.text.strip().lower()

            if (cover_color_lower == search_color_lower and
                    cover_model_lower == search_model_lower):
                item_price = cover['price']
                item_stock = cover['stock']
                item_found = True
                print(f"✅ ДЕБАГ: Товар найден! Цена: {item_price}, Остаток: {item_stock}")
                break

    # ПРОВЕРКА НАЛИЧИЯ
    if not item_found:
        print(f"❌ ДЕБАГ: Товар не найден! Ищем: цвет='{color}', модель='{message.text}'")
        await message.answer(
            f"❌ Товар не найден в базе данных: цвет {color}, модель {message.text}\n\n"
            f"Пожалуйста, выберите другую модель или цвет."
        )
        return

    if item_stock <= 0:
        builder = ReplyKeyboardBuilder()
        builder.add(types.KeyboardButton(text="🔙 Назад"))
        builder.adjust(1)

        await message.answer(
            f"😔 К сожалению, чехол цвета {color} для {message.text} закончился!\n\n"
            f"Пожалуйста, выберите другой цвет или модель.",
            parse_mode="HTML",
            reply_markup=builder.as_markup(resize_keyboard=True)
        )
        return

    # Сохраняем выбранный товар (сохраняем тип чехла для админа)
    cart_item = {
        "cover_type": cover_type,  # "Чехол Sweet dreams" или "Чехол Lonely Star"
        "color": color,
        "model": message.text,
        "quantity": 1,
        "price": item_price,
        "stock": item_stock
    }

    # Добавляем в корзину
    user_id = message.from_user.id
    if user_id not in user_carts:
        user_carts[user_id] = {"items": [], "total": 0}

    user_carts[user_id]["items"].append(cart_item)
    user_carts[user_id]["total"] += item_price

    builder = ReplyKeyboardBuilder()
    builder.add(types.KeyboardButton(text="✅ Добавить еще один такой же"))
    builder.add(types.KeyboardButton(text="➕ Добавить другой товар"))
    builder.add(types.KeyboardButton(text="🛒 Перейти в корзину"))
    builder.add(types.KeyboardButton(text="🔙 В меню"))
    builder.adjust(2)

    stock_info = ""
    if item_stock <= 3:
        stock_info = f"\n⚠️ Осталось мало: {item_stock} шт."

    await message.answer(
        f"✅ Товар добавлен в корзину!\n\n"
        f"• <b>Чехол:</b> {cover_type}\n"
        f"• <b>Цвет:</b> {color}\n"
        f"• <b>Модель:</b> {message.text}\n"
        f"• <b>Цена:</b> {item_price} руб.\n"
        f"• <b>В наличии:</b> {item_stock} шт.{stock_info}\n\n"
        f"🛒 В корзине теперь {len(user_carts[user_id]['items'])} товар(а) на {user_carts[user_id]['total']} руб.",
        parse_mode="HTML",
        reply_markup=builder.as_markup(resize_keyboard=True)
    )
    await state.set_state(OrderState.viewing_cart)

# Остальные функции (enter_name, enter_phone, enter_address, show_cart, handle_cart_actions)


# Обработчик ввода ФИО
@dp.message(OrderState.entering_name)
async def enter_name(message: types.Message, state: FSMContext):
    if len(message.text.strip().split()) < 2:
        await message.answer("Пожалуйста, введите ФИО полностью (Фамилия Имя Отчество):")
        return

    await state.update_data(fio=message.text.strip())

    await message.answer(
        "📱 Теперь введите ваш номер телефона в формате +7XXXXXXXXXX:"
    )
    await state.set_state(OrderState.entering_phone)


# Обработчик ввода телефона
@dp.message(OrderState.entering_phone)
async def enter_phone(message: types.Message, state: FSMContext):
    phone = message.text.strip()
    if not phone.replace('+', '').isdigit() or len(phone.replace('+', '')) < 10:
        await message.answer("Пожалуйста, введите корректный номер телефона в формате +7XXXXXXXXXX:")
        return

    await state.update_data(phone=phone)

    await message.answer(
        "📍 Введите ближайший к вам адрес пункта выдачи СДЭК (город, улица, номер отделения):"
    )
    await state.set_state(OrderState.entering_address)


# Обработчик ввода адреса
@dp.message(OrderState.entering_address)
async def enter_address(message: types.Message, state: FSMContext):
    if len(message.text.strip()) < 5:
        await message.answer("Пожалуйста, введите полный адрес пункта СДЭК:")
        return

    await state.update_data(address=message.text.strip())

    user_id = message.from_user.id
    cart = user_carts.get(user_id, {"items": [], "total": 0})

    # Формируем детали заказа
    order_details = "📋 *Детали вашего заказа:*\n\n"

    for i, item in enumerate(cart["items"], 1):
        order_details += f"{i}. *{item['cover_type']}*\n"
        order_details += f"   Цвет: {item['color']}\n"
        order_details += f"   Модель: {item['model']}\n"
        order_details += f"   Кол-во: {item.get('quantity', 1)} шт.\n"
        order_details += f"   Сумма: {item.get('price', 999) * item.get('quantity', 1)} руб.\n\n"

    order_details += "💰 *Итого:*\n"
    order_details += f"• Товары: {cart['total']} руб.\n"
    order_details += f"• Доставка: 400 руб.\n"
    order_details += f"• *Всего к оплате: {cart['total'] + 400} руб.*\n\n"

    order_details += "💳 *Реквизиты для оплаты:*\n"
    order_details += "Номер карты: `0000 0000 0000 0000`\n\n"
    order_details += "После оплаты, пожалуйста, отправьте скриншот подтверждения оплаты."

    # Сохраняем корзину в состоянии для отправки администратору
    await state.update_data(cart_items=cart["items"], cart_total=cart["total"])

    await message.answer(
        order_details,
        parse_mode="Markdown"
    )
    await state.set_state(OrderState.sending_payment)


async def show_cart(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    cart = user_carts.get(user_id, {"items": [], "total": 0})

    if not cart["items"]:
        cart_text = "🛒 Корзина пуста"

        builder = ReplyKeyboardBuilder()
        builder.add(types.KeyboardButton(text="🛍️ Продолжить покупки"))
        builder.add(types.KeyboardButton(text="🏠 В главное меню"))
        builder.adjust(2)

        await message.answer(
            cart_text,
            parse_mode="Markdown",
            reply_markup=builder.as_markup(resize_keyboard=True)
        )
        await state.set_state(OrderState.viewing_cart)
        return

    # Получаем актуальные остатки
    all_covers = get_all_covers()

    cart_text = "🛒 *Ваша корзина:*\n\n"

    out_of_stock_count = 0
    for i, item in enumerate(cart["items"], 1):
        # Ищем актуальный остаток
        current_stock = 0
        for cover in all_covers:
            if (cover['color'].strip().lower() == item.get('color', '').strip().lower() and
                cover['model'].strip().lower() == item.get('model', '').strip().lower()):
                current_stock = cover['stock']
                break

        stock_warning = ""
        if current_stock == 0:
            stock_warning = " 🔴 НЕТ В НАЛИЧИИ"
            out_of_stock_count += 1
        elif current_stock < item.get('quantity', 1):
            stock_warning = f" ⚠️ Мало осталось ({current_stock} шт.)"

        cart_text += f"{i}. {item['cover_type']} - {item['color']}{stock_warning}\n"
        cart_text += f"   Модель: {item['model']}\n"
        cart_text += f"   Кол-во: {item.get('quantity', 1)} шт.\n"
        cart_text += f"   Цена за шт.: {item.get('price', 999)} руб.\n"
        cart_text += f"   Сумма: {item.get('price', 999) * item.get('quantity', 1)} руб.\n\n"

    cart_text += f"💰 *Итого товаров:* {cart['total']} руб.\n"
    cart_text += f"🚚 *Доставка:* 400 руб.\n"
    cart_text += f"💵 *К оплате:* {cart['total'] + 400} руб.\n"

    # Предупреждение если есть товары не в наличии
    if out_of_stock_count > 0:
        cart_text += f"\n⚠️ *Внимание!* {out_of_stock_count} товар(ов) нет в наличии.\n"
        cart_text += "Их нельзя будет заказать."

    builder = ReplyKeyboardBuilder()
    if cart["items"]:
        builder.add(types.KeyboardButton(text="🗑️ Очистить корзину"))

        # Показываем кнопку оформления только если все товары в наличии
        if out_of_stock_count == 0:
            builder.add(types.KeyboardButton(text="📦 Оформить заказ"))

    # Всегда показываем эти кнопки
    builder.add(types.KeyboardButton(text="✅ Добавить еще один такой же"))
    builder.add(types.KeyboardButton(text="➕ Добавить другой товар"))
    builder.add(types.KeyboardButton(text="🛍️ Продолжить покупки"))
    builder.add(types.KeyboardButton(text="🔙 В меню"))
    builder.adjust(2)

    await message.answer(
        cart_text,
        parse_mode="Markdown",
        reply_markup=builder.as_markup(resize_keyboard=True)
    )
    await state.set_state(OrderState.viewing_cart)


@dp.message(OrderState.viewing_cart)
async def handle_cart_actions(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    cart = user_carts.get(user_id, {"items": [], "total": 0})

    print(f"\n🔍 ДЕБАГ: handle_cart_actions - сообщение: '{message.text}'")
    print(f"🔍 ДЕБАГ: Корзина содержит {len(cart['items'])} товаров")

    # Обработка кнопок для пустой корзины
    if not cart["items"]:
        if message.text == "🛍️ Продолжить покупки":
            print("🔍 ДЕБАГ: Нажата 'Продолжить покупки' для пустой корзины")
            await cmd_start(message, state)
            return
        elif message.text == "🏠 В главное меню":
            print("🔍 ДЕБАГ: Нажата 'В главное меню' для пустой корзины")
            await cmd_start(message, state)
            return
        else:
            # Если в пустой корзине нажата другая кнопка, просто показываем корзину снова
            await show_cart(message, state)
            return

    # Обработка кнопок для непустой корзины
    if message.text == "🛍️ Продолжить покупки":
        print("🔍 ДЕБАГ: Нажата 'Продолжить покупки'")
        await cmd_start(message, state)
        return

    elif message.text == "📦 Оформить заказ":
        print("🔍 ДЕБАГ: Нажата 'Оформить заказ'")
        cart = user_carts.get(user_id, {"items": []})
        if not cart["items"]:
            await message.answer("🛒 Корзина пуста! Добавьте товары перед оформлением заказа.")
            return

        # ПРОВЕРКА НАЛИЧИЯ ПЕРЕД ОФОРМЛЕНИЕМ
        all_covers = get_all_covers()
        out_of_stock_items = []
        low_stock_items = []

        for item in cart["items"]:
            found = False
            for cover in all_covers:
                if (cover['color'].strip().lower() == item.get('color', '').strip().lower() and
                        cover['model'].strip().lower() == item.get('model', '').strip().lower()):
                    found = True

                    if cover['stock'] == 0:
                        out_of_stock_items.append({
                            'cover_type': item.get('cover_type'),
                            'color': item.get('color'),
                            'model': item.get('model')
                        })
                    elif cover['stock'] < item.get('quantity', 1):
                        low_stock_items.append({
                            'cover_type': item.get('cover_type'),
                            'color': item.get('color'),
                            'model': item.get('model'),
                            'needed': item.get('quantity', 1),
                            'available': cover['stock']
                        })
                    break

            if not found:
                out_of_stock_items.append({
                    'cover_type': item.get('cover_type'),
                    'color': item.get('color'),
                    'model': item.get('model')
                })

        # Если есть товары которых нет в наличии
        if out_of_stock_items:
            error_message = "❌ *Нельзя оформить заказ!*\n\n"
            error_message += "Эти товары закончились:\n"
            for item in out_of_stock_items:
                error_message += f"• {item['cover_type']} ({item['color']}) - {item['model']}\n"
            error_message += "\nУдалите их из корзины или выберите другие товары."

            builder = ReplyKeyboardBuilder()
            builder.add(types.KeyboardButton(text="🛒 Перейти в корзину"))
            builder.add(types.KeyboardButton(text="🛍️ Продолжить покупки"))
            builder.adjust(2)

            await message.answer(
                error_message,
                parse_mode="Markdown",
                reply_markup=builder.as_markup(resize_keyboard=True)
            )
            return

        # Если мало товаров в наличии
        if low_stock_items:
            warning_message = "⚠️ *Внимание!*\n\n"
            warning_message += "Для этих товаров недостаточно остатков:\n"
            for item in low_stock_items:
                warning_message += f"• {item['cover_type']} ({item['color']}) - {item['model']}\n"
                warning_message += f"  Нужно: {item['needed']} шт., В наличии: {item['available']} шт.\n"

            builder = ReplyKeyboardBuilder()
            builder.add(types.KeyboardButton(text="✅ Продолжить оформление"))
            builder.add(types.KeyboardButton(text="🛒 Перейти в корзину"))
            builder.add(types.KeyboardButton(text="🛍️ Продолжить покупки"))
            builder.adjust(2)

            await message.answer(
                warning_message,
                parse_mode="Markdown",
                reply_markup=builder.as_markup(resize_keyboard=True)
            )
            return

        # Если всё ок, продолжаем оформление
        await message.answer(
            "✏️ Пожалуйста, введите ваше ФИО (полностью):",
            reply_markup=ReplyKeyboardRemove()
        )
        await state.set_state(OrderState.entering_name)
        return

    elif message.text == "✅ Продолжить оформление":
        await message.answer(
            "✏️ Пожалуйста, введите ваше ФИО (полностью):",
            reply_markup=ReplyKeyboardRemove()
        )
        await state.set_state(OrderState.entering_name)
        return

    elif message.text == "🔙 В меню":
        print("🔍 ДЕБАГ: Нажата 'В меню'")
        await cmd_start(message, state)
        return

    elif message.text == "🏠 В главное меню":
        print("🔍 ДЕБАГ: Нажата 'В главное меню' (из непустой корзины)")
        await cmd_start(message, state)
        return

    elif message.text == "🗑️ Очистить корзину":
        print("🔍 ДЕБАГ: Нажата 'Очистить корзину'")
        user_carts[user_id] = {"items": [], "total": 0}
        await message.answer("🗑️ Корзина очищена!")
        await cmd_start(message, state)
        return

    elif message.text == "✅ Добавить еще один такой же":
        print("🔍 ДЕБАГ: Нажата 'Добавить еще один такой же'")
        cart = user_carts.get(user_id, {"items": []})
        if cart["items"]:
            last_item = cart["items"][-1].copy()

            # ПРОВЕРЯЕМ АКТУАЛЬНОЕ НАЛИЧИЕ ПЕРЕД ДОБАВЛЕНИЕМ
            all_covers = get_all_covers()
            current_stock = 0

            for cover in all_covers:
                if (cover['color'].strip().lower() == last_item.get('color', '').strip().lower() and
                        cover['model'].strip().lower() == last_item.get('model', '').strip().lower()):
                    current_stock = cover['stock']
                    break

            if current_stock <= 0:
                await message.answer(
                    f"😔 К сожалению, этот товар закончился!\n"
                    f"Последний экземпляр был добавлен в корзину, но больше нет в наличии."
                )
                await show_cart(message, state)
                return

            # Проверяем, сколько уже в корзине
            items_in_cart = sum(1 for item in cart["items"]
                                if (item.get('color', '').strip().lower() == last_item.get('color', '').strip().lower() and
                                    item.get('model', '').strip().lower() == last_item.get('model', '').strip().lower()))

            if items_in_cart >= current_stock:
                await message.answer(
                    f"⚠️ Нельзя добавить больше чем есть в наличии!\n"
                    f"В наличии: {current_stock} шт.\n"
                    f"Уже в корзине: {items_in_cart} шт."
                )
                await show_cart(message, state)
                return

            # Добавляем товар
            new_item = last_item.copy()
            new_item["quantity"] = 1
            cart["total"] += new_item.get("price", 999)
            cart["items"].append(new_item)

            await message.answer(
                f"✅ Добавлен еще один {new_item['cover_type']} ({new_item['color']})\n"
                f"Теперь в корзине: {len(cart['items'])} товар(а) на {cart['total']} руб.\n"
                f"Осталось в наличии: {current_stock - items_in_cart - 1} шт."
            )
            await show_cart(message, state)
        else:
            await message.answer("Корзина пуста!")
            await show_cart(message, state)
        return

    elif message.text == "➕ Добавить другой товар":
        print("🔍 ДЕБАГ: Нажата 'Добавить другой товар'")
        await cmd_start(message, state)
        return

    elif message.text == "🛒 Перейти в корзину":
        print("🔍 ДЕБАГ: Нажата 'Перейти в корзину'")
        await show_cart(message, state)
        return

    else:
        print(f"🔍 ДЕБАГ: Неизвестная команда в viewing_cart: '{message.text}'")
        # Если сообщение не распознано, показываем корзину снова
        await show_cart(message, state)
        return


@dp.message(OrderState.sending_payment)
async def receive_payment(message: types.Message, state: FSMContext):
    user_data = await state.get_data()

    if not message.photo:
        await message.answer("Пожалуйста, отправьте скриншот подтверждения оплаты:")
        return

    user_id = message.from_user.id
    cart_items = user_data.get('cart_items', [])
    cart_total = user_data.get('cart_total', 0)

    # Формируем сообщение для админа с HTML разметкой
    admin_message = "<b>🛒 НОВЫЙ ЗАКАЗ!</b>\n\n"
    admin_message += f"<b>Товаров в заказе:</b> {len(cart_items)}\n"

    # ОБНОВЛЕНИЕ ОСТАТКОВ
    print("\n" + "=" * 50)
    print("🔄 НАЧИНАЮ ОБНОВЛЕНИЕ ОСТАТКОВ В GOOGLE SHEETS")
    print("=" * 50)

    update_results = []

    for i, item in enumerate(cart_items, 1):
        admin_message += f"\n{i}. <b>{item.get('cover_type', 'Чехол')}</b>\n"
        admin_message += f"   Модель: {item.get('model', '')}\n"
        admin_message += f"   Кол-во: {item.get('quantity', 1)} шт.\n"
        admin_message += f"   Цена за шт.: {item.get('price', 999)} руб.\n"

        # Обновляем остатки
        print(f"\n🔄 Обновляю товар {i}/{len(cart_items)}:")
        print(f"   Цвет: {item.get('color')}")
        print(f"   Модель: {item.get('model')}")
        print(f"   Количество: {item.get('quantity', 1)}")

        update_success = update_stock_in_sheets(
            color=item.get('color'),
            model=item.get('model'),
            quantity_sold=item.get('quantity', 1)
        )

        update_results.append(update_success)

        if update_success:
            print(f"✅ Успешно обновлено")
        else:
            print(f"❌ Ошибка при обновлении")

    admin_message += f"\n<b>💰 Сумма заказа:</b>\n"
    admin_message += f"• Товары: {cart_total} руб.\n"
    admin_message += f"• Доставка: 400 руб.\n"
    admin_message += f"• Итого: {cart_total + 400} руб.\n\n"

    admin_message += f"<b>👤 Данные покупателя:</b>\n"
    admin_message += f"ФИО: {user_data.get('fio', 'Не указано')}\n"
    admin_message += f"Телефон: {user_data.get('phone', 'Не указан')}\n"
    admin_message += f"Адрес СДЭК: {user_data.get('address', 'Не указан')}\n"
    admin_message += f"Username: @{message.from_user.username or 'Нет'}\n"
    admin_message += f"User ID: {user_id}\n\n"

    # Добавляем информацию об обновлении остатков
    successful_updates = sum(update_results)
    admin_message += f"<b>📊 Обновление остатков:</b>\n"
    admin_message += f"Успешно обновлено: {successful_updates}/{len(cart_items)}\n"

    admin_message += "Скриншот оплаты прикреплен ниже."

    try:
        # Отправляем заказ администратору с HTML разметкой
        await bot.send_message(
            chat_id=ADMIN_ID,
            text=admin_message,
            parse_mode="HTML"
        )

        # Отправляем скриншот
        await bot.send_photo(
            chat_id=ADMIN_ID,
            photo=message.photo[-1].file_id,
            caption=f"Скриншот оплаты от @{message.from_user.username or 'пользователя'}"
        )

        # Статистика обновления остатков
        successful_updates = sum(update_results)
        print(f"\n📊 ИТОГ ОБНОВЛЕНИЯ ОСТАТКОВ:")
        print(f"Успешно: {successful_updates}/{len(cart_items)}")

        if successful_updates > 0:
            print(f"✅ Часть остатков успешно обновлена")
        else:
            print(f"⚠️ Остатки не были обновлены. Проверьте логи выше.")

        # Очищаем корзину
        if user_id in user_carts:
            user_carts[user_id] = {"items": [], "total": 0}

        await message.answer(
            "✅ <b>Заказ успешно оформлен!</b>\n\n"
            "Ваш заказ отправлен администратору.\n"
            "С вами свяжутся для подтверждения.\n\n"
            "Для нового заказа нажмите /start",
            parse_mode="HTML",
            reply_markup=ReplyKeyboardRemove()
        )

    except Exception as e:
        import traceback
        logging.error(f"Ошибка отправки админу: {str(e)}")
        logging.error(f"Трассировка: {traceback.format_exc()}")
        await message.answer(
            "⚠️ Произошла ошибка при отправке заказа. "
            "Пожалуйста, свяжитесь с поддержкой @VERTELLASTORE",
            reply_markup=ReplyKeyboardRemove()
        )

    await state.clear()


@dp.message()
async def handle_other_messages(message: types.Message):
    await message.answer(
        "Для начала заказа нажмите /start",
        reply_markup=ReplyKeyboardRemove()
    )


@dp.message(Command("check_access"))
async def cmd_check_access(message: types.Message):
    """Проверяет доступ к Google Sheets"""
    if message.from_user.id != ADMIN_ID:
        await message.answer("Эта команда только для администратора")
        return

    try:
        # Открываем файл credentials.json
        import json
        with open("credentials.json", "r") as f:
            creds_data = json.load(f)

        client_email = creds_data.get("client_email", "Не найден")

        await message.answer(
            f"🔑 <b>Информация о сервисном аккаунте:</b>\n\n"
            f"Email: <code>{client_email}</code>\n\n"
            f"<b>Инструкция:</b>\n"
            f"1. Откройте Google таблицу\n"
            f"2. Нажмите 'Поделиться'\n"
            f"3. Добавьте email выше как редактора\n"
            f"4. Сохраните изменения",
            parse_mode="HTML"
        )

        # Пытаемся открыть таблицу
        client = get_google_sheets_client()
        if client:
            try:
                spreadsheet = client.open_by_key(GOOGLE_SHEET_ID)
                sheet_title = spreadsheet.title
                await message.answer(f"✅ Таблица '{sheet_title}' доступна!")
            except Exception as e:
                await message.answer(f"❌ Ошибка доступа к таблице: {str(e)}\n\n"
                                     f"Убедитесь, что вы дали доступ email: {client_email}")
        else:
            await message.answer("❌ Не удалось создать клиент Google Sheets")

    except Exception as e:
        await message.answer(f"❌ Ошибка: {str(e)}")

async def main():
    await dp.start_polling(bot)

    @dp.message(Command("debug_cart"))
    async def cmd_debug_cart(message: types.Message, state: FSMContext):
        """Отладочная информация о корзине"""
        user_id = message.from_user.id
        cart = user_carts.get(user_id, {"items": [], "total": 0})

        await message.answer(
            f"🔍 *ДЕБАГ ИНФОРМАЦИЯ О КОРЗИНЕ:*\n"
            f"User ID: {user_id}\n"
            f"Товаров в корзине: {len(cart['items'])}\n"
            f"Сумма: {cart['total']} руб.\n"
            f"Состояние: {await state.get_state()}\n\n"
            f"*Товары:*\n"
            + "\n".join([f"{i + 1}. {item['cover_type']} {item['color']} - {item['model']}"
                         for i, item in enumerate(cart['items'])]),
            parse_mode="Markdown"
        )

        # Показываем кнопки корзины
        await show_cart(message, state)


if __name__ == "__main__":
    print("Бот запущен...")
    asyncio.run(main())