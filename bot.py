import asyncio
import logging
import random
import string

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery, FSInputFile
from aiogram.exceptions import TelegramBadRequest
from aiogram.client.default import DefaultBotProperties

import config
import database as db
import keyboards as kb

logging.basicConfig(level=logging.INFO)

bot = Bot(token=config.BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher()
router = Router()
dp.include_router(router)


def is_admin(user_id: int) -> bool:
    return user_id in config.ADMIN_IDS


# ================= FSM СОСТОЯНИЯ =================

class AdminStates(StatesGroup):
    ban_user = State()
    unban_user = State()
    gift_user_id = State()
    gift_amount = State()
    promo_code = State()
    promo_amount = State()
    promo_activations = State()
    add_sub_data = State()
    remove_sub_id = State()


class UserStates(StatesGroup):
    promo_input = State()


# ================= ПРОВЕРКА ОБЯЗАТЕЛЬНОЙ ПОДПИСКИ =================

async def check_subscriptions(user_id: int):
    """Возвращает список подписок, на которые пользователь НЕ подписан."""
    subs = await db.list_required_subs()
    not_subscribed = []
    for s in subs:
        try:
            member = await bot.get_chat_member(chat_id=s["chat_id"], user_id=user_id)
            if member.status in ("left", "kicked"):
                not_subscribed.append(s)
        except TelegramBadRequest:
            # Бот не админ в чате или чат недоступен — пропускаем проверку, чтобы не блокировать пользователей
            continue
        except Exception:
            continue
    return not_subscribed


# ================= СТАРТ =================

@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandStart = None):
    user_id = message.from_user.id
    args = message.text.split(maxsplit=1)
    referred_by = None
    if len(args) > 1 and args[1].startswith("ref"):
        try:
            ref_id = int(args[1].replace("ref", ""))
            if ref_id != user_id:
                referred_by = ref_id
        except ValueError:
            pass

    is_new = await db.create_user_if_not_exists(
        user_id, message.from_user.username or "", message.from_user.full_name, referred_by
    )

    user = await db.get_user(user_id)
    if user and user["is_banned"]:
        await message.answer("🚫 Вы заблокированы в этом боте.")
        return

    # Начисление за реферала только новым пользователям
    if is_new and referred_by:
        referrer = await db.get_user(referred_by)
        if referrer and not referrer["is_banned"]:
            reward = await db.add_referral(referred_by)
            if reward > 0:
                try:
                    await bot.send_message(
                        referred_by,
                        f"🎉 У вас новый реферал!\n"
                        f"Начислено: <b>{reward}⭐</b>",
                    )
                except Exception:
                    pass

    not_subscribed = await check_subscriptions(user_id)
    if not_subscribed:
        await send_subscription_required(message.chat.id, not_subscribed)
        return

    await send_welcome(message)


async def send_subscription_required(chat_id: int, not_subscribed):
    text = (
        "📢 <b>Для использования бота подпишитесь на наши каналы/боты:</b>\n\n"
        "После подписки нажмите кнопку «Я подписался»."
    )
    await bot.send_message(chat_id, text, reply_markup=kb.check_subs_keyboard(not_subscribed))


async def send_welcome(message: Message):
    text = (
        "⭐ <b>Добро пожаловать в StarBot!</b>\n\n"
        "Приглашайте друзей и зарабатывайте звёзды Telegram ⭐\n\n"
        "🔹 Уровень 1 (0+ рефералов): <b>1⭐</b> за друга\n"
        "🔹 Уровень 2 (10+ рефералов): <b>1.5⭐</b> за друга\n"
        "🔹 Уровень 3 (40+ рефералов): <b>2⭐</b> за друга\n\n"
        "Нажмите «🔗 Реферальная ссылка», чтобы получить свою персональную ссылку!"
    )
    try:
        photo = FSInputFile(config.LOGO_PATH)
        await message.answer_photo(photo=photo, caption=text, reply_markup=kb.main_menu(message.from_user.id))
    except Exception:
        await message.answer(text, reply_markup=kb.main_menu(message.from_user.id))


@router.callback_query(F.data == "check_subs")
async def cb_check_subs(call: CallbackQuery):
    not_subscribed = await check_subscriptions(call.from_user.id)
    if not_subscribed:
        await call.answer("❌ Вы ещё не подписались на все каналы!", show_alert=True)
        return
    await call.message.delete()
    await send_welcome(call.message)
    await call.answer()


# ================= ПРОФИЛЬ =================

@router.message(F.text == "👤 Профиль")
async def profile(message: Message):
    user = await db.get_user(message.from_user.id)
    if not user:
        await message.answer("Нажмите /start для регистрации.")
        return
    current, next_level = await db.get_level_info(user["referrals_count"])
    next_text = (
        f"До следующего уровня: <b>{max(0, next_level['min_refs'] - user['referrals_count'])}</b> рефералов"
        if next_level else "🏆 Вы достигли максимального уровня!"
    )
    text = (
        f"👤 <b>Ваш профиль</b>\n\n"
        f"🆔 ID: <code>{user['user_id']}</code>\n"
        f"⭐ Баланс: <b>{user['balance']}</b>\n"
        f"👥 Приглашено: <b>{user['referrals_count']}</b>\n"
        f"📈 Текущий уровень: <b>{current['name']}</b> ({current['reward']}⭐/реферал)\n"
        f"{next_text}"
    )
    await message.answer(text)


# ================= РЕФЕРАЛЬНАЯ ССЫЛКА =================

@router.message(F.text == "🔗 Реферальная ссылка")
async def ref_link(message: Message):
    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=ref{message.from_user.id}"
    await message.answer(
        f"🔗 <b>Ваша реферальная ссылка:</b>\n\n<code>{link}</code>\n\n"
        f"Делитесь ей с друзьями и получайте звёзды за каждого приглашённого!"
    )


# ================= УРОВНИ =================

@router.message(F.text == "🏆 Уровни")
async def levels_info(message: Message):
    text = "🏆 <b>Уровни наград</b>\n\n"
    for lvl in config.LEVELS:
        text += f"▫️ {lvl['name']}: от {lvl['min_refs']} рефералов — <b>{lvl['reward']}⭐</b> за каждого\n"
    await message.answer(text)


# ================= ВЫВОД ЗВЁЗД =================

@router.message(F.text == "💸 Вывод звёзд")
async def withdraw(message: Message):
    user = await db.get_user(message.from_user.id)
    if not user:
        return
    if user["balance"] < config.MIN_WITHDRAW:
        await message.answer(
            f"❌ Недостаточно звёзд для вывода.\n"
            f"Минимум: <b>{config.MIN_WITHDRAW}⭐</b>\n"
            f"Ваш баланс: <b>{user['balance']}⭐</b>"
        )
        return
    await db.create_withdraw_request(message.from_user.id, user["balance"])
    await message.answer(
        f"✅ Заявка на вывод <b>{user['balance']}⭐</b> создана!\n"
        f"Администратор скоро свяжется с вами для выплаты."
    )
    for admin_id in config.ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id,
                f"💸 Новая заявка на вывод!\n"
                f"От: {message.from_user.full_name} (@{message.from_user.username}, ID: {message.from_user.id})\n"
                f"Сумма: {user['balance']}⭐",
            )
        except Exception:
            pass


# ================= ПРОМОКОДЫ (ПОЛЬЗОВАТЕЛЬ) =================

@router.message(F.text == "🎁 Промокод")
async def promo_request(message: Message, state: FSMContext):
    await message.answer("✏️ Введите промокод:", reply_markup=kb.cancel_kb())
    await state.set_state(UserStates.promo_input)


@router.message(UserStates.promo_input)
async def promo_process(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("Отменено.", reply_markup=kb.main_menu(message.from_user.id))
        return
    code = message.text.strip().upper()
    success, text = await db.activate_promo(message.from_user.id, code)
    await state.clear()
    await message.answer(text, reply_markup=kb.main_menu(message.from_user.id))


# ===================================================================
# ============================ АДМИН-ПАНЕЛЬ ========================
# ===================================================================

@router.message(F.text == "⚙️ Админ-панель")
async def admin_panel(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer("⚙️ <b>Админ-панель</b>", reply_markup=kb.admin_menu())


@router.message(F.text == "⬅️ Главное меню")
async def back_to_main(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Главное меню:", reply_markup=kb.main_menu(message.from_user.id))


@router.message(F.text == "📊 Статистика")
async def admin_stats(message: Message):
    if not is_admin(message.from_user.id):
        return
    stats = await db.get_stats()
    text = (
        f"📊 <b>Статистика бота</b>\n\n"
        f"👥 Всего пользователей: <b>{stats['total_users']}</b>\n"
        f"🚫 Заблокировано: <b>{stats['banned_users']}</b>\n"
        f"⭐ Всего звёзд начислено: <b>{stats['total_stars']}</b>\n"
        f"🔗 Всего рефералов: <b>{stats['total_refs']}</b>"
    )
    await message.answer(text)


# ---------- БАН ----------

@router.message(F.text == "🚫 Забанить")
async def ban_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await message.answer("Введите ID пользователя, которого нужно забанить:", reply_markup=kb.cancel_kb())
    await state.set_state(AdminStates.ban_user)


@router.message(AdminStates.ban_user)
async def ban_process(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("Отменено.", reply_markup=kb.admin_menu())
        return
    try:
        user_id = int(message.text.strip())
    except ValueError:
        await message.answer("❌ Введите корректный числовой ID.")
        return
    user = await db.get_user(user_id)
    if not user:
        await message.answer("❌ Пользователь не найден в базе.")
        await state.clear()
        return
    await db.set_banned(user_id, True)
    await message.answer(f"✅ Пользователь {user_id} забанен.", reply_markup=kb.admin_menu())
    await state.clear()
    try:
        await bot.send_message(user_id, "🚫 Вы были заблокированы администратором бота.")
    except Exception:
        pass


# ---------- РАЗБАН ----------

@router.message(F.text == "✅ Разбанить")
async def unban_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await message.answer("Введите ID пользователя, которого нужно разбанить:", reply_markup=kb.cancel_kb())
    await state.set_state(AdminStates.unban_user)


@router.message(AdminStates.unban_user)
async def unban_process(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("Отменено.", reply_markup=kb.admin_menu())
        return
    try:
        user_id = int(message.text.strip())
    except ValueError:
        await message.answer("❌ Введите корректный числовой ID.")
        return
    user = await db.get_user(user_id)
    if not user:
        await message.answer("❌ Пользователь не найден в базе.")
        await state.clear()
        return
    await db.set_banned(user_id, False)
    await message.answer(f"✅ Пользователь {user_id} разбанен.", reply_markup=kb.admin_menu())
    await state.clear()
    try:
        await bot.send_message(user_id, "✅ Вы были разблокированы администратором. Снова добро пожаловать!")
    except Exception:
        pass


# ---------- ПОДАРИТЬ ЗВЁЗДЫ ----------

@router.message(F.text == "🎁 Подарить звёзды")
async def gift_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await message.answer("Введите ID пользователя, которому хотите подарить звёзды:", reply_markup=kb.cancel_kb())
    await state.set_state(AdminStates.gift_user_id)


@router.message(AdminStates.gift_user_id)
async def gift_user_id(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("Отменено.", reply_markup=kb.admin_menu())
        return
    try:
        user_id = int(message.text.strip())
    except ValueError:
        await message.answer("❌ Введите корректный числовой ID.")
        return
    user = await db.get_user(user_id)
    if not user:
        await message.answer("❌ Пользователь не найден в базе.")
        await state.clear()
        return
    await state.update_data(gift_user_id=user_id)
    await message.answer("Введите количество звёзд для начисления:")
    await state.set_state(AdminStates.gift_amount)


@router.message(AdminStates.gift_amount)
async def gift_amount(message: Message, state: FSMContext):
    try:
        amount = float(message.text.strip().replace(",", "."))
    except ValueError:
        await message.answer("❌ Введите корректное число.")
        return
    data = await state.get_data()
    user_id = data["gift_user_id"]
    await db.add_balance(user_id, amount)
    await message.answer(f"✅ Начислено {amount}⭐ пользователю {user_id}.", reply_markup=kb.admin_menu())
    await state.clear()
    try:
        await bot.send_message(user_id, f"🎁 Администратор начислил вам <b>{amount}⭐</b>!")
    except Exception:
        pass


# ---------- СОЗДАТЬ ПРОМОКОД ----------

@router.message(F.text == "🏷 Создать промокод")
async def promo_create_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    suggested = "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
    await message.answer(
        f"Введите промокод (например: <code>{suggested}</code>) или свой текст:",
        reply_markup=kb.cancel_kb(),
    )
    await state.set_state(AdminStates.promo_code)


@router.message(AdminStates.promo_code)
async def promo_code_input(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("Отменено.", reply_markup=kb.admin_menu())
        return
    code = message.text.strip().upper()
    existing = await db.get_promo(code)
    if existing:
        await message.answer("❌ Такой промокод уже существует. Введите другой:")
        return
    await state.update_data(promo_code=code)
    await message.answer("Сколько звёзд начислять за активацию?")
    await state.set_state(AdminStates.promo_amount)


@router.message(AdminStates.promo_amount)
async def promo_amount_input(message: Message, state: FSMContext):
    try:
        stars = float(message.text.strip().replace(",", "."))
    except ValueError:
        await message.answer("❌ Введите корректное число.")
        return
    await state.update_data(promo_amount=stars)
    await message.answer("Сколько раз можно активировать этот промокод (макс. количество пользователей)?")
    await state.set_state(AdminStates.promo_activations)


@router.message(AdminStates.promo_activations)
async def promo_activations_input(message: Message, state: FSMContext):
    try:
        max_act = int(message.text.strip())
    except ValueError:
        await message.answer("❌ Введите целое число.")
        return
    data = await state.get_data()
    code = data["promo_code"]
    stars = data["promo_amount"]
    await db.create_promo(code, stars, max_act)
    await message.answer(
        f"✅ Промокод создан!\n\n"
        f"🏷 Код: <code>{code}</code>\n"
        f"⭐ Звёзд: {stars}\n"
        f"🔢 Активаций: {max_act}",
        reply_markup=kb.admin_menu(),
    )
    await state.clear()


# ---------- СПИСОК ПРОМОКОДОВ ----------

@router.message(F.text == "📜 Список промокодов")
async def promo_list(message: Message):
    if not is_admin(message.from_user.id):
        return
    promos = await db.list_promos()
    if not promos:
        await message.answer("Промокодов пока нет.")
        return
    text = "📜 <b>Список промокодов</b>\n\n"
    for p in promos:
        text += (
            f"🏷 <code>{p['code']}</code> — {p['stars']}⭐ "
            f"({p['used_count']}/{p['max_activations']} использовано)\n"
        )
    await message.answer(text)


# ---------- ОБЯЗАТЕЛЬНАЯ ПОДПИСКА ----------

@router.message(F.text == "📢 Обязательная подписка")
async def force_sub_menu(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer(
        "📢 <b>Управление обязательной подпиской</b>\n\n"
        "Здесь вы можете добавить канал или другого бота, "
        "на который пользователи обязаны подписаться перед использованием бота.\n\n"
        "⚠️ Важно: для каналов этот бот должен быть администратором канала, "
        "иначе проверка подписки не сработает.",
        reply_markup=kb.force_sub_menu(),
    )


@router.message(F.text == "⬅️ Назад в админ-панель")
async def back_to_admin(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("⚙️ Админ-панель", reply_markup=kb.admin_menu())


@router.message(F.text == "➕ Добавить канал/бота")
async def add_sub_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await message.answer(
        "Отправьте данные в формате (каждое значение с новой строки):\n\n"
        "<code>@username_канала\nНазвание\nhttps://t.me/username_канала</code>\n\n"
        "Пример:\n<code>@mychannel\nНаш канал\nhttps://t.me/mychannel</code>\n\n"
        "Для приватного канала вместо @username укажите его chat_id (например -1001234567890), "
        "а ссылку — пригласительную ссылку на канал.",
        reply_markup=kb.cancel_kb(),
    )
    await state.set_state(AdminStates.add_sub_data)


@router.message(AdminStates.add_sub_data)
async def add_sub_process(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("Отменено.", reply_markup=kb.admin_menu())
        return
    lines = [l.strip() for l in message.text.strip().split("\n") if l.strip()]
    if len(lines) < 3:
        await message.answer("❌ Нужно отправить 3 строки: chat_id/username, название, ссылку.")
        return
    chat_id, title, url = lines[0], lines[1], lines[2]
    await db.add_required_sub(chat_id, title, "channel", url)
    await message.answer(f"✅ Добавлено: {title} ({chat_id})", reply_markup=kb.force_sub_menu())
    await state.clear()


@router.message(F.text == "📋 Список подписок")
async def list_subs(message: Message):
    if not is_admin(message.from_user.id):
        return
    subs = await db.list_required_subs()
    if not subs:
        await message.answer("Обязательных подписок пока нет.")
        return
    text = "📋 <b>Обязательные подписки</b>\n\n"
    for s in subs:
        text += f"#{s['id']} — {s['title']} ({s['chat_id']})\n{s['url']}\n\n"
    await message.answer(text)


@router.message(F.text == "➖ Удалить подписку")
async def remove_sub_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    subs = await db.list_required_subs()
    if not subs:
        await message.answer("Список пуст.")
        return
    text = "Введите номер (ID) подписки для удаления:\n\n"
    for s in subs:
        text += f"#{s['id']} — {s['title']}\n"
    await message.answer(text, reply_markup=kb.cancel_kb())
    await state.set_state(AdminStates.remove_sub_id)


@router.message(AdminStates.remove_sub_id)
async def remove_sub_process(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("Отменено.", reply_markup=kb.force_sub_menu())
        return
    try:
        sub_id = int(message.text.strip())
    except ValueError:
        await message.answer("❌ Введите корректный номер.")
        return
    await db.remove_required_sub(sub_id)
    await message.answer("✅ Подписка удалена.", reply_markup=kb.force_sub_menu())
    await state.clear()


# ================= ЗАПУСК =================

async def main():
    await db.init_db()
    print("Бот запущен...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
