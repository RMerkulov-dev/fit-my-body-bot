import asyncio
import os
import psycopg2
from datetime import datetime, timedelta
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardRemove

# ==========================================
# 1. НАСТРОЙКИ, БЕЗОПАСНОСТЬ И ИНИЦИАЛИЗАЦИЯ
# ==========================================
# Загружаем секретные переменные из файла .env
load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")

if not TOKEN or not DATABASE_URL:
    raise ValueError("❌ ОШИБКА: BOT_TOKEN или DATABASE_URL не найдены! Убедитесь, что вы создали файл .env")

bot = Bot(token=TOKEN)
dp = Dispatcher()

MEALS = {
    "breakfast": "🍳 Завтрак",
    "lunch": "🍲 Обед",
    "dinner": "🥗 Ужин",
    "snack": "🍎 Перекус"
}

# ==========================================
# 2. БАЗА ДАННЫХ (Облачная PostgreSQL)
# ==========================================
def init_db():
    """Создает таблицы в облачной базе данных PostgreSQL, если их еще нет."""
    with psycopg2.connect(DATABASE_URL) as conn:
        with conn.cursor() as cursor:
            # Таблица для веса
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS weight_log (
                    id SERIAL PRIMARY KEY,
                    user_id BIGINT,
                    weight REAL,
                    date TEXT
                )
            ''')
            # Таблица для калорий
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS calorie_log (
                    id SERIAL PRIMARY KEY,
                    user_id BIGINT,
                    meal_type TEXT,
                    calories INTEGER,
                    date TEXT
                )
            ''')
            # НОВАЯ ТАБЛИЦА: Профиль пользователя
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    user_id BIGINT PRIMARY KEY,
                    gender TEXT,
                    age INTEGER,
                    height INTEGER
                )
            ''')
        conn.commit()

init_db()

# ==========================================
# 3. СОСТОЯНИЯ (FSM)
# ==========================================
class WeightState(StatesGroup):
    waiting_for_weight = State()

class CalorieState(StatesGroup):
    waiting_for_calories = State()

class ProfileState(StatesGroup):
    waiting_for_gender = State()
    waiting_for_age = State()
    waiting_for_height = State()

# ==========================================
# 4. КЛАВИАТУРЫ
# ==========================================
def get_main_keyboard():
    kb = [
        [KeyboardButton(text="⚖️ Внести вес"), KeyboardButton(text="🍔 Внести калории")],
        [KeyboardButton(text="📊 Статистика"), KeyboardButton(text="👤 Профиль")]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def get_cancel_keyboard():
    kb = [[KeyboardButton(text="❌ Отмена")]]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def get_gender_keyboard():
    kb = [
        [InlineKeyboardButton(text="👨 Мужской", callback_data="gender_male"),
         InlineKeyboardButton(text="👩 Женский", callback_data="gender_female")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=kb)

def get_meals_keyboard():
    kb = [
        [InlineKeyboardButton(text=MEALS["breakfast"], callback_data="meal_breakfast"),
         InlineKeyboardButton(text=MEALS["lunch"], callback_data="meal_lunch")],
        [InlineKeyboardButton(text=MEALS["dinner"], callback_data="meal_dinner"),
         InlineKeyboardButton(text=MEALS["snack"], callback_data="meal_snack")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=kb)

def get_stats_keyboard():
    kb = [
        [InlineKeyboardButton(text="📅 Сегодня (Сводка)", callback_data="stat_today")],
        [InlineKeyboardButton(text="🔥 Калории (за 7 дней)", callback_data="stat_calories")],
        [InlineKeyboardButton(text="⚖️ Вес (за месяц)", callback_data="stat_weight")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=kb)

# ==========================================
# 5. ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ==========================================
def calculate_bmr(gender, weight, height, age):
    """Считает базовую норму калорий (Формула Миффлина-Сан Жеора)"""
    if gender == 'male':
        return (10 * weight) + (6.25 * height) - (5 * age) + 5
    else:
        return (10 * weight) + (6.25 * height) - (5 * age) - 161

# ==========================================
# 6. ОБРАБОТЧИКИ КОМАНД И КНОПОК
# ==========================================
@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    await message.answer(
        "Привет! Я твой фитнес-помощник. 🏋️‍♂️\n\n"
        "Рекомендую начать с заполнения <b>👤 Профиля</b>, чтобы я мог рассчитать твою суточную норму калорий!\n"
        "Затем ты сможешь вносить вес и приемы пищи.",
        reply_markup=get_main_keyboard(),
        parse_mode="HTML"
    )

# --- БЛОК ОТМЕНЫ ---
@dp.message(F.text == "❌ Отмена")
async def cancel_action(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=get_main_keyboard())

# --- БЛОК ПРОФИЛЯ ---
@dp.message(F.text == "👤 Профиль")
async def btn_profile(message: types.Message, state: FSMContext):
    await message.answer(
        "Давай настроим твой профиль для расчета нормы калорий.\nУкажи свой пол:", 
        reply_markup=get_gender_keyboard()
    )
    await state.set_state(ProfileState.waiting_for_gender)

@dp.callback_query(ProfileState.waiting_for_gender, F.data.startswith("gender_"))
async def process_gender(callback: types.CallbackQuery, state: FSMContext):
    gender = callback.data.split("_")[1]
    await state.update_data(gender=gender)
    await callback.message.delete()
    await callback.message.answer("Отлично! Теперь введи свой возраст (полных лет):", reply_markup=get_cancel_keyboard())
    await state.set_state(ProfileState.waiting_for_age)

@dp.message(ProfileState.waiting_for_age)
async def process_age(message: types.Message, state: FSMContext):
    if not message.text.isdigit() or int(message.text) <= 0:
        return await message.answer("Пожалуйста, введи корректный возраст цифрами:")
    await state.update_data(age=int(message.text))
    await message.answer("Супер! А теперь введи свой рост в сантиметрах (например, 175):")
    await state.set_state(ProfileState.waiting_for_height)

@dp.message(ProfileState.waiting_for_height)
async def process_height(message: types.Message, state: FSMContext):
    if not message.text.isdigit() or int(message.text) <= 0:
        return await message.answer("Пожалуйста, введи корректный рост цифрами:")
    
    height = int(message.text)
    data = await state.get_data()
    gender = data['gender']
    age = data['age']
    
    with psycopg2.connect(DATABASE_URL) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO users (user_id, gender, age, height) 
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (user_id) DO UPDATE 
                SET gender = EXCLUDED.gender, age = EXCLUDED.age, height = EXCLUDED.height
                """,
                (message.from_user.id, gender, age, height)
            )
        conn.commit()

    await message.answer("✅ Профиль успешно сохранен! Не забудь внести свой текущий вес, чтобы я смог рассчитать норму калорий.", reply_markup=get_main_keyboard())
    await state.clear()

# --- БЛОК ВВОДА ВЕСА ---
@dp.message(F.text == "⚖️ Внести вес")
async def btn_add_weight(message: types.Message, state: FSMContext):
    await message.answer("Введи свой текущий вес в килограммах (например, 70.5):", reply_markup=get_cancel_keyboard())
    await state.set_state(WeightState.waiting_for_weight)

@dp.message(WeightState.waiting_for_weight)
async def process_weight(message: types.Message, state: FSMContext):
    try:
        weight = float(message.text.replace(',', '.'))
        today = datetime.now().date().isoformat()
        
        with psycopg2.connect(DATABASE_URL) as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO weight_log (user_id, weight, date) VALUES (%s, %s, %s)",
                    (message.from_user.id, weight, today)
                )
            conn.commit()
            
        await message.answer(f"✅ Отлично! Записал твой вес: {weight} кг.", reply_markup=get_main_keyboard())
        await state.clear()
    except ValueError:
        await message.answer("❌ Пожалуйста, введи число (например, 70.5). Попробуй еще раз:")

# --- БЛОК ВВОДА КАЛОРИЙ ---
@dp.message(F.text == "🍔 Внести калории")
async def btn_add_calories(message: types.Message):
    await message.answer("Какой прием пищи ты хочешь записать?", reply_markup=get_meals_keyboard())

@dp.callback_query(F.data.startswith("meal_"))
async def callback_meal_chosen(callback: types.CallbackQuery, state: FSMContext):
    meal_type = callback.data.split("_")[1]
    await state.update_data(meal_type=meal_type)
    await callback.message.edit_text(f"Ты выбрал: {MEALS[meal_type]}\nВведи количество съеденных калорий (целое число):")
    await state.set_state(CalorieState.waiting_for_calories)

@dp.message(CalorieState.waiting_for_calories)
async def process_calories(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        return await cancel_action(message, state)
        
    try:
        calories = int(message.text)
        data = await state.get_data()
        meal_type = data.get("meal_type")
        today = datetime.now().date().isoformat()
        
        with psycopg2.connect(DATABASE_URL) as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO calorie_log (user_id, meal_type, calories, date) VALUES (%s, %s, %s, %s)",
                    (message.from_user.id, meal_type, calories, today)
                )
            conn.commit()
            
        await message.answer(f"✅ Записано! {MEALS[meal_type]} — {calories} ккал.", reply_markup=get_main_keyboard())
        await state.clear()
    except ValueError:
        await message.answer("❌ Пожалуйста, введи целое число (например, 450). Попробуй еще раз:")

# --- БЛОК СТАТИСТИКИ ---
@dp.message(F.text == "📊 Статистика")
async def btn_statistics(message: types.Message):
    await message.answer("Какой отчет ты хочешь посмотреть?", reply_markup=get_stats_keyboard())

@dp.callback_query(F.data == "stat_today")
async def callback_stat_today(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    today = datetime.now().date().isoformat()
    
    with psycopg2.connect(DATABASE_URL) as conn:
        with conn.cursor() as cursor:
            # Получаем профиль
            cursor.execute("SELECT gender, age, height FROM users WHERE user_id = %s", (user_id,))
            user_profile = cursor.fetchone()
            
            # Получаем последний вес
            cursor.execute("SELECT weight FROM weight_log WHERE user_id = %s ORDER BY date DESC LIMIT 1", (user_id,))
            weight_record = cursor.fetchone()
            
            # Получаем съеденное за сегодня
            cursor.execute("SELECT SUM(calories) FROM calorie_log WHERE user_id = %s AND date = %s", (user_id, today))
            eaten_today = cursor.fetchone()[0] or 0

    response = f"📊 <b>Твоя сводка на сегодня ({today}):</b>\n\n"
    response += f"🍽 Съедено: <b>{eaten_today} ккал</b>\n"

    if user_profile and weight_record:
        gender, age, height = user_profile
        weight = weight_record[0]
        # Считаем базовую норму (без учета активности)
        norm = int(calculate_bmr(gender, weight, height, age))
        left = norm - eaten_today
        
        response += f"🎯 Твоя расчетная норма: <b>~{norm} ккал</b>\n"
        if left > 0:
            response += f"🍏 Осталось съесть: <b>{left} ккал</b>"
        else:
            response += f"⚠️ Превышение нормы на: <b>{abs(left)} ккал</b>"
    else:
        response += "\nℹ️ <i>Заполни 'Профиль' и 'Внести вес', чтобы я мог рассчитать твою норму калорий.</i>"

    await callback.message.edit_text(response, parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "stat_calories")
async def callback_stat_calories(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    seven_days_ago = (datetime.now() - timedelta(days=7)).date().isoformat()
    
    with psycopg2.connect(DATABASE_URL) as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT SUM(calories) FROM calorie_log WHERE user_id = %s AND date >= %s", (user_id, seven_days_ago))
            total_calories = cursor.fetchone()[0]
        
    if total_calories:
        await callback.message.edit_text(f"🔥 За последние 7 дней ты потребил(а): <b>{total_calories} ккал</b>.", parse_mode="HTML")
    else:
        await callback.message.edit_text("🤷‍♀️ За последние 7 дней нет записей о калориях.")
    await callback.answer()

@dp.callback_query(F.data == "stat_weight")
async def callback_stat_weight(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    thirty_days_ago = (datetime.now() - timedelta(days=30)).date().isoformat()
    
    with psycopg2.connect(DATABASE_URL) as conn:
        with conn.cursor() as cursor:
            cursor.execute("SELECT weight FROM weight_log WHERE user_id = %s AND date >= %s ORDER BY date ASC LIMIT 1", (user_id, thirty_days_ago))
            old_weight_record = cursor.fetchone()
            
            cursor.execute("SELECT weight FROM weight_log WHERE user_id = %s ORDER BY date DESC LIMIT 1", (user_id,))
            new_weight_record = cursor.fetchone()
        
    if old_weight_record and new_weight_record:
        old_weight = old_weight_record[0]
        new_weight = new_weight_record[0]
        diff = new_weight - old_weight
        
        if diff > 0:
            result_text = f"📈 Изменение за месяц: +{diff:.1f} кг (Текущий вес: {new_weight} кг)"
        elif diff < 0:
            result_text = f"📉 Изменение за месяц: {diff:.1f} кг (Текущий вес: {new_weight} кг)\nОтличный результат!"
        else:
            result_text = f"⚖️ Вес стабилен (Текущий: {new_weight} кг)."
        await callback.message.edit_text(result_text)
    else:
        await callback.message.edit_text("🤷‍♀️ Недостаточно данных о весе за последний месяц.")
    await callback.answer()

# ==========================================
# 7. ЗАПУСК БОТА
# ==========================================
async def main():
    print("Бот запущен и готов к работе...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())