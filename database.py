import aiosqlite
import time
from config import DB_PATH, LEVELS


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                balance REAL DEFAULT 0,
                referrals_count INTEGER DEFAULT 0,
                referred_by INTEGER,
                is_banned INTEGER DEFAULT 0,
                joined_at INTEGER
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS promo_codes (
                code TEXT PRIMARY KEY,
                stars REAL NOT NULL,
                max_activations INTEGER NOT NULL,
                used_count INTEGER DEFAULT 0,
                created_at INTEGER
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS promo_activations (
                user_id INTEGER,
                code TEXT,
                PRIMARY KEY (user_id, code)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS required_subs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT NOT NULL,
                title TEXT,
                type TEXT,
                url TEXT
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS withdraw_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                stars REAL,
                status TEXT DEFAULT 'pending',
                created_at INTEGER
            )
        """)
        await db.commit()


# ---------------- USERS ----------------

async def get_user(user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
        return await cur.fetchone()


async def create_user_if_not_exists(user_id: int, username: str, full_name: str, referred_by: int = None):
    user = await get_user(user_id)
    if user:
        return False
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO users (user_id, username, full_name, referred_by, joined_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, username, full_name, referred_by, int(time.time())),
        )
        await db.commit()
    return True


async def get_reward_for_count(refs_count: int) -> float:
    """Возвращает размер награды (в звёздах) в зависимости от текущего числа
    рефералов пригласившего (после прибавления нового реферала)."""
    reward = LEVELS[0]["reward"]
    for lvl in LEVELS:
        if refs_count >= lvl["min_refs"]:
            reward = lvl["reward"]
    return reward


async def get_level_info(refs_count: int):
    current = LEVELS[0]
    next_level = None
    for i, lvl in enumerate(LEVELS):
        if refs_count >= lvl["min_refs"]:
            current = lvl
            next_level = LEVELS[i + 1] if i + 1 < len(LEVELS) else None
    return current, next_level


async def add_referral(referrer_id: int) -> float:
    """Увеличивает счётчик рефералов и начисляет звёзды. Возвращает начисленную сумму."""
    user = await get_user(referrer_id)
    if not user or user["is_banned"]:
        return 0.0
    new_count = user["referrals_count"] + 1
    reward = await get_reward_for_count(new_count)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET referrals_count=?, balance=balance+? WHERE user_id=?",
            (new_count, reward, referrer_id),
        )
        await db.commit()
    return reward


async def set_banned(user_id: int, banned: bool):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET is_banned=? WHERE user_id=?", (1 if banned else 0, user_id))
        await db.commit()


async def add_balance(user_id: int, amount: float):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (amount, user_id))
        await db.commit()


async def get_stats():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM users")
        total = (await cur.fetchone())[0]
        cur = await db.execute("SELECT COUNT(*) FROM users WHERE is_banned=1")
        banned = (await cur.fetchone())[0]
        cur = await db.execute("SELECT SUM(balance) FROM users")
        total_stars = (await cur.fetchone())[0] or 0
        cur = await db.execute("SELECT SUM(referrals_count) FROM users")
        total_refs = (await cur.fetchone())[0] or 0
        return {
            "total_users": total,
            "banned_users": banned,
            "total_stars": round(total_stars, 2),
            "total_refs": total_refs,
        }


# ---------------- PROMO CODES ----------------

async def create_promo(code: str, stars: float, max_activations: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO promo_codes (code, stars, max_activations, created_at) VALUES (?, ?, ?, ?)",
            (code, stars, max_activations, int(time.time())),
        )
        await db.commit()


async def get_promo(code: str):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM promo_codes WHERE code=?", (code,))
        return await cur.fetchone()


async def activate_promo(user_id: int, code: str):
    """Возвращает (успех: bool, сообщение: str)"""
    promo = await get_promo(code)
    if not promo:
        return False, "❌ Промокод не найден."
    if promo["used_count"] >= promo["max_activations"]:
        return False, "❌ Лимит активаций этого промокода исчерпан."

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT 1 FROM promo_activations WHERE user_id=? AND code=?", (user_id, code)
        )
        already = await cur.fetchone()
        if already:
            return False, "❌ Вы уже активировали этот промокод."

        await db.execute(
            "INSERT INTO promo_activations (user_id, code) VALUES (?, ?)", (user_id, code)
        )
        await db.execute(
            "UPDATE promo_codes SET used_count = used_count + 1 WHERE code=?", (code,)
        )
        await db.execute(
            "UPDATE users SET balance = balance + ? WHERE user_id=?", (promo["stars"], user_id)
        )
        await db.commit()
    return True, f"✅ Промокод активирован! Начислено {promo['stars']}⭐"


async def list_promos():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM promo_codes ORDER BY created_at DESC")
        return await cur.fetchall()


async def delete_promo(code: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM promo_codes WHERE code=?", (code,))
        await db.commit()


# ---------------- REQUIRED SUBSCRIPTIONS (обязательная подписка) ----------------

async def add_required_sub(chat_id: str, title: str, type_: str, url: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO required_subs (chat_id, title, type, url) VALUES (?, ?, ?, ?)",
            (chat_id, title, type_, url),
        )
        await db.commit()


async def list_required_subs():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM required_subs")
        return await cur.fetchall()


async def remove_required_sub(sub_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM required_subs WHERE id=?", (sub_id,))
        await db.commit()


# ---------------- WITHDRAW REQUESTS ----------------

async def create_withdraw_request(user_id: int, stars: float):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO withdraw_requests (user_id, stars, created_at) VALUES (?, ?, ?)",
            (user_id, stars, int(time.time())),
        )
        await db.commit()


async def get_all_users():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT user_id FROM users")
        return await cur.fetchall()
