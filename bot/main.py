import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup
from aiogram import F

from bot.config import load_settings
from bot.database import Database

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("robot_arena")


def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🏆 Competencias"), KeyboardButton(text="🥊 Combates")],
            [KeyboardButton(text="📺 Transmisiones"), KeyboardButton(text="🏁 Resultados")],
            [KeyboardButton(text="👤 Mi perfil"), KeyboardButton(text="ℹ️ Ayuda")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Selecciona una sección de Robot Arena",
    )


def build_help_text() -> str:
    return (
        "🤖 ROBOT ARENA\n\n"
        "Comandos disponibles:\n"
        "/competencias — información de competencias\n"
        "/combates — próximos combates y combates en curso\n"
        "/transmisiones — enlaces de transmisiones\n"
        "/resultados — resultados publicados\n"
        "/perfil — tu perfil\n"
        "/id — tu ID de Telegram\n"
        "/ayuda — mostrar esta ayuda\n\n"
        "Los resultados y enlaces son publicados por los administradores."
    )


async def main() -> None:
    settings = load_settings()
    db = Database(settings.database_path)
    await db.initialize()

    bot = Bot(token=settings.bot_token)
    dp = Dispatcher()

    def is_admin(message: Message) -> bool:
        return bool(message.from_user and message.from_user.id in settings.admin_ids)

    async def register(message: Message) -> None:
        if message.from_user:
            await db.register_user(
                message.from_user.id,
                message.from_user.username,
                message.from_user.first_name,
            )

    @dp.message(Command("start"))
    async def start(message: Message) -> None:
        await register(message)
        await message.answer(
            "¡Bienvenido a Robot Arena! 🤖\n"
            "Aquí podrás consultar combates, transmisiones y resultados.\n\n"
            "Usa los botones del menú o escribe /ayuda para ver los comandos.",
            reply_markup=main_keyboard(),
        )

    @dp.message(Command("menu"))
    async def menu_command(message: Message) -> None:
        await register(message)
        await message.answer("🤖 Menú principal de Robot Arena:", reply_markup=main_keyboard())

    @dp.message(F.text == "ℹ️ Ayuda")
    @dp.message(Command("ayuda", "help"))
    async def help_command(message: Message) -> None:
        await register(message)
        await message.answer(build_help_text())

    @dp.message(Command("id"))
    async def show_id(message: Message) -> None:
        if message.from_user:
            await register(message)
            await message.answer(f"Tu ID numérico de Telegram es: {message.from_user.id}")

    @dp.message(F.text == "🏆 Competencias")
    @dp.message(Command("competencias"))
    async def competitions(message: Message) -> None:
        await register(message)
        await message.answer(
            "🏆 La sección de competencias está en preparación. "
            "Por ahora puedes consultar los combates con /combates."
        )

    @dp.message(F.text == "🥊 Combates")
    @dp.message(Command("combates"))
    async def matches(message: Message) -> None:
        await register(message)
        items = await db.list_matches()
        if not items:
            await message.answer("Todavía no hay combates programados.")
            return
        lines = ["🥊 COMBATES"]
        for item in items:
            status = "🔴 EN VIVO" if item["status"] == "live" else "🗓 PROGRAMADO"
            lines.append(
                f"\n#{item['id']} — {item['title']}\n"
                f"Juego: {item['game']}\n"
                f"Fecha: {item['scheduled_at']}\n"
                f"Estado: {status}"
            )
        await message.answer("\n".join(lines))

    @dp.message(F.text == "📺 Transmisiones")
    @dp.message(Command("transmisiones"))
    async def streams(message: Message) -> None:
        await register(message)
        items = await db.list_streams()
        if not items:
            await message.answer("Todavía no hay enlaces de transmisión publicados.")
            return
        lines = ["📺 TRANSMISIONES"]
        for item in items:
            lines.append(
                f"\nCombate #{item['match_id']}: {item['title']}\n"
                f"Plataforma: {item['platform']}\n{item['url']}"
            )
        await message.answer("\n".join(lines), disable_web_page_preview=True)

    @dp.message(F.text == "🏁 Resultados")
    @dp.message(Command("resultados"))
    async def results(message: Message) -> None:
        await register(message)
        items = await db.list_results()
        if not items:
            await message.answer("Todavía no hay resultados publicados.")
            return
        lines = ["🏁 RESULTADOS"]
        for item in items:
            detail = f"\nDetalles: {item['details']}" if item["details"] else ""
            lines.append(
                f"\nCombate #{item['match_id']}: {item['title']}\n"
                f"Ganador: {item['winner']}{detail}"
            )
        await message.answer("\n".join(lines))

    @dp.message(F.text == "👤 Mi perfil")
    @dp.message(Command("perfil"))
    async def profile(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        user = await db.get_user(message.from_user.id)
        username = f"@{user['username']}" if user["username"] else "No configurado"
        await message.answer(
            "👤 TU PERFIL\n"
            f"Nombre: {user['first_name']}\n"
            f"Usuario: {username}\n"
            f"ID: {user['telegram_id']}"
        )

    @dp.message(Command("nuevo_combate"))
    async def new_match(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ Este comando es solo para administradores.")
            return
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|")]
        if len(parts) != 3 or not all(parts):
            await message.answer(
                "Formato:\n/nuevo_combate Robot Rojo vs Robot Azul | Juego | Fecha y hora"
            )
            return
        match_id = await db.create_match(
            parts[0], parts[1], parts[2], message.from_user.id
        )
        await message.answer(
            f"✅ Combate creado con el ID #{match_id}.\n"
            f"{parts[0]}\nJuego: {parts[1]}\nFecha: {parts[2]}"
        )

    @dp.message(Command("transmision"))
    async def add_stream(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ Este comando es solo para administradores.")
            return
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|")]
        if len(parts) != 3 or not all(parts):
            await message.answer(
                "Formato:\n/transmision ID_COMBATE | Plataforma | URL"
            )
            return
        try:
            match_id = int(parts[0].lstrip("#"))
        except ValueError:
            await message.answer("El ID del combate debe ser un número.")
            return
        if not parts[2].startswith(("https://", "http://")):
            await message.answer("El enlace debe comenzar con https:// o http://")
            return
        saved = await db.add_stream(match_id, parts[1], parts[2], message.from_user.id)
        if not saved:
            await message.answer(f"No existe el combate #{match_id}.")
            return
        await message.answer(f"✅ Transmisión agregada al combate #{match_id}.")

    @dp.message(Command("resultado"))
    async def publish_result(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ Este comando es solo para administradores.")
            return
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|", 2)]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            await message.answer(
                "Formato:\n/resultado ID_COMBATE | Robot ganador | Detalles opcionales"
            )
            return
        try:
            match_id = int(parts[0].lstrip("#"))
        except ValueError:
            await message.answer("El ID del combate debe ser un número.")
            return
        details = parts[2] if len(parts) > 2 else ""
        outcome = await db.publish_result(
            match_id, parts[1], details, message.from_user.id
        )
        if outcome == "not_found":
            await message.answer(f"No existe el combate #{match_id}.")
        elif outcome == "already_finished":
            await message.answer(
                "Ese combate ya figura como finalizado. La edición de resultados se añadirá en una versión futura."
            )
        else:
            await message.answer(
                f"🏁 Resultado publicado para el combate #{match_id}.\nGanador: {parts[1]}"
            )

    logger.info("Robot Arena iniciado. Base de datos: %s", settings.database_path)
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
