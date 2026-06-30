from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import ADMIN_IDS


def main_menu(user_id: int) -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="🔗 Реферальная ссылка")],
        [KeyboardButton(text="🎁 Промокод"), KeyboardButton(text="🏆 Уровни")],
        [KeyboardButton(text="💸 Вывод звёзд")],
    ]
    if user_id in ADMIN_IDS:
        kb.append([KeyboardButton(text="⚙️ Админ-панель")])
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)


def admin_menu() -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text="🚫 Забанить"), KeyboardButton(text="✅ Разбанить")],
        [KeyboardButton(text="🎁 Подарить звёзды"), KeyboardButton(text="🏷 Создать промокод")],
        [KeyboardButton(text="📜 Список промокодов"), KeyboardButton(text="📊 Статистика")],
        [KeyboardButton(text="📢 Обязательная подписка")],
        [KeyboardButton(text="⬅️ Главное меню")],
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)


def force_sub_menu() -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text="➕ Добавить канал/бота")],
        [KeyboardButton(text="📋 Список подписок"), KeyboardButton(text="➖ Удалить подписку")],
        [KeyboardButton(text="⬅️ Назад в админ-панель")],
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)


def check_subs_keyboard(subs) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for s in subs:
        title = s["title"] or s["chat_id"]
        builder.row(InlineKeyboardButton(text=f"📢 {title}", url=s["url"]))
    builder.row(InlineKeyboardButton(text="✅ Я подписался", callback_data="check_subs"))
    return builder.as_markup()


def cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="❌ Отмена")]], resize_keyboard=True)
