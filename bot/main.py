import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import (KeyboardButton, Message, ReplyKeyboardMarkup, InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery)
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
            [KeyboardButton(text="🤖 Mis robots"), KeyboardButton(text="👤 Mi perfil")],
            [KeyboardButton(text="📊 Clasificación"), KeyboardButton(text="🏅 Ranking general")],
            [KeyboardButton(text="💰 Mi saldo"), KeyboardButton(text="🎟 Mis apuestas")],
            [KeyboardButton(text="🛠 Panel admin")],
            [KeyboardButton(text="ℹ️ Ayuda")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Selecciona una sección de Robot Arena",
    )


def build_help_text() -> str:
    return (
        "🤖 ROBOT ARENA\n\n"
        "Comandos disponibles:\n"
        "/competencias — competencias abiertas y activas\n"
        "/competencia ID — detalles de una competencia\n"
        "/registrar_robot Nombre | Descripción — registrar tu robot\n"
        "/mis_robots — ver tus robots\n"
        "/robot ID — perfil, estadísticas e historial de un robot\n"
        "/inscribir_robot ID_COMPETENCIA | ID_ROBOT — inscribir un robot\n"
        "/participantes ID_COMPETENCIA — ver robots inscritos\n"
        "/clasificacion ID_COMPETENCIA — tabla de posiciones\n"
        "/ranking — clasificación global de todos los robots\n"
        "/combates_competencia ID — combates de una competencia\n"
        "/combates — próximos combates y combates en curso\n"
        "/transmisiones — enlaces de transmisiones\n"
        "/resultados — resultados publicados\n"
        "/perfil — tu perfil\n"
        "/saldo — consultar tus puntos virtuales\n"
        "/recargar — reclamar 500 puntos si llevas 20 minutos sin saldo\n"
        "/mercado ID_COMBATE — ver apuestas esperando rival\n"
        "/apostar ID_COMBATE | A/B | PUNTOS — apostar por un robot\n"
        "/mis_apuestas — consultar tus apuestas\n"
        "/id — tu ID de Telegram\n"
        "/ayuda — mostrar esta ayuda\n\n"
        "Los resultados y enlaces son publicados por los administradores.\n"
        "Las apuestas son virtuales, 1 contra 1, por el mismo importe y orden de llegada.\n"
        "La apuesta mínima es 10 puntos y debe ser múltiplo de 10.\n"
        "Administradores: /iniciar_combate ID_COMBATE cierra las apuestas y marca el combate en vivo."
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

    admin_match_drafts: dict[int, dict[str, str]] = {}

    def match_bet_keyboard(match_id: int) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🎯 Apostar en este combate", callback_data=f"betmatch:{match_id}")]
        ])

    @dp.callback_query(F.data.startswith("betmatch:"))
    async def choose_bet_match(callback: CallbackQuery) -> None:
        if not callback.from_user:
            await callback.answer()
            return
        await db.register_user(callback.from_user.id, callback.from_user.username, callback.from_user.first_name)
        match_id = int(callback.data.split(":")[1])
        match = await db.get_match_for_betting(match_id)
        if not match or match["status"] != "scheduled":
            await callback.answer("Este combate ya no acepta apuestas.", show_alert=True)
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"🤖 {match['title'].split(' vs ')[0]}", callback_data=f"betside:{match_id}:A")],
            [InlineKeyboardButton(text=f"🤖 {match['title'].split(' vs ')[-1]}", callback_data=f"betside:{match_id}:B")],
        ])
        await callback.message.answer(f"Selecciona el robot por el que quieres apostar:\n{match['title']}", reply_markup=kb)
        await callback.answer()

    @dp.callback_query(F.data.startswith("betside:"))
    async def choose_bet_side(callback: CallbackQuery) -> None:
        _, match_id, side = callback.data.split(":")
        match_id = int(match_id)
        match = await db.get_match_for_betting(match_id)
        if not match or match["status"] != "scheduled":
            await callback.answer("Las apuestas están cerradas.", show_alert=True)
            return
        robot = match["title"].split(" vs ")[0 if side == "A" else -1]
        amounts = [10, 50, 100, 200, 500]
        rows = [[InlineKeyboardButton(text=f"{amount} puntos", callback_data=f"betamt:{match_id}:{side}:{amount}")] for amount in amounts]
        await callback.message.answer(f"Elegiste: {robot}\nSelecciona cuánto deseas apostar:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        await callback.answer()

    @dp.callback_query(F.data.startswith("betamt:"))
    async def confirm_bet_amount(callback: CallbackQuery) -> None:
        if not callback.from_user:
            await callback.answer()
            return
        _, raw_id, side, raw_amount = callback.data.split(":")
        match_id, amount = int(raw_id), int(raw_amount)
        outcome = await db.place_bet(match_id, callback.from_user.id, side, amount)
        status = outcome["status"]
        if status == "waiting":
            response = f"⏳ Tu apuesta de {amount} puntos quedó esperando un rival."
        elif status == "matched":
            response = f"🤝 ¡Apuesta emparejada! {amount} puntos por cada lado. Espera el resultado oficial."
            opponent_id = outcome.get("opponent_user_id")
            if opponent_id:
                try:
                    await callback.bot.send_message(opponent_id, f"🤝 Tu apuesta del combate {match_id} encontró rival.")
                except Exception:
                    logger.warning("No se pudo notificar al usuario %s", opponent_id)
        else:
            errors = {
                "invalid_amount": "Importe no válido.",
                "invalid_side": "Robot no válido.",
                "match_not_found": "El combate ya no existe.",
                "betting_closed": "Las apuestas están cerradas.",
                "invalid_match_title": "El título del combate no permite identificar los robots.",
                "already_bet": "Ya apostaste en este combate.",
                "insufficient_balance": "No tienes puntos suficientes.",
            }
            response = "❌ " + errors.get(status, "No se pudo registrar la apuesta.")
        await callback.message.answer(response)
        await callback.answer()

    @dp.message(F.text == "🛠 Panel admin")
    async def admin_panel(message: Message) -> None:
        if not is_admin(message):
            await message.answer("Esta sección es solo para administradores.")
            return
        items = await db.list_matches()
        rows = []
        for item in items:
            if item["status"] == "scheduled":
                rows.append([InlineKeyboardButton(text=f"🔴 Iniciar: {item['title']}", callback_data=f"adminlive:{item['id']}")])
            elif item["status"] == "live":
                rows.append([InlineKeyboardButton(text=f"🏁 Resultado: {item['title']}", callback_data=f"adminres:{item['id']}")])
        rows.insert(0, [InlineKeyboardButton(text="➕ Crear combate", callback_data="admincreate")])
        rows.append([InlineKeyboardButton(text="📊 Ver comisiones", callback_data="admincomm")])
        await message.answer(
            "🛠 PANEL DE ADMINISTRACIÓN\nCrea combates y gestiona los programados o en vivo con botones.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
        )

    @dp.callback_query(F.data == "admincreate")
    async def admin_create_match_start(callback: CallbackQuery) -> None:
        if callback.from_user.id not in settings.admin_ids:
            await callback.answer("No autorizado.", show_alert=True)
            return
        admin_match_drafts[callback.from_user.id] = {"step": "title"}
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Cancelar", callback_data="admincreatecancel")]
        ])
        await callback.message.answer(
            "➕ CREAR COMBATE\n\nEscribe los nombres de los robots así:\nRobot Rojo vs Robot Azul",
            reply_markup=kb
        )
        await callback.answer()

    @dp.callback_query(F.data == "admincreatecancel")
    async def admin_create_match_cancel(callback: CallbackQuery) -> None:
        if callback.from_user:
            admin_match_drafts.pop(callback.from_user.id, None)
        await callback.message.answer("Creación de combate cancelada.")
        await callback.answer()

    @dp.message(Command("cancelar"))
    async def cancel_admin_creation(message: Message) -> None:
        if message.from_user:
            removed = admin_match_drafts.pop(message.from_user.id, None)
            await message.answer("Proceso cancelado." if removed else "No tienes ningún proceso en curso.")

    @dp.message(F.text, lambda message: bool(message.from_user and message.from_user.id in admin_match_drafts))
    async def admin_create_match_steps(message: Message) -> None:
        if not message.from_user or message.from_user.id not in admin_match_drafts:
            return
        if message.from_user.id not in settings.admin_ids:
            admin_match_drafts.pop(message.from_user.id, None)
            return
        draft = admin_match_drafts[message.from_user.id]
        value = (message.text or "").strip()
        if value in ("/cancelar",):
            admin_match_drafts.pop(message.from_user.id, None)
            await message.answer("Proceso cancelado.")
            return
        if draft["step"] == "title":
            import re
            if len(re.split(r"\s+vs\.?\s+", value, maxsplit=1, flags=re.IGNORECASE)) != 2:
                await message.answer("Formato no válido. Escribe los dos robots separados por 'vs'.\nEjemplo: Robot Rojo vs Robot Azul")
                return
            draft["title"] = value
            draft["step"] = "game"
            await message.answer("🎮 ¿En qué videojuego será el combate?")
            return
        if draft["step"] == "game":
            if not value:
                await message.answer("Escribe el nombre del videojuego.")
                return
            draft["game"] = value
            draft["step"] = "date"
            await message.answer("📅 Escribe la fecha y hora del combate.\nEjemplo: 2026-12-25 19:00")
            return
        if draft["step"] == "date":
            if not value:
                await message.answer("Escribe la fecha y hora del combate.")
                return
            draft["scheduled_at"] = value
            draft["step"] = "competition"
            competitions = await db.list_competitions()
            rows = [
                [InlineKeyboardButton(
                    text=f"🏆 {item['name']}",
                    callback_data=f"adminmatchcomp:{item['id']}"
                )]
                for item in competitions
            ]
            rows.append([
                InlineKeyboardButton(
                    text="Sin competencia",
                    callback_data="adminmatchcomp:none"
                )
            ])
            rows.append([
                InlineKeyboardButton(text="❌ Cancelar", callback_data="admincreatecancel")
            ])
            await message.answer(
                "🏆 ¿A qué competencia pertenece este combate?\\n"
                "También puedes crearlo sin asociarlo a una competencia.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
            )
            return

    @dp.callback_query(F.data.startswith("adminmatchcomp:"))
    async def admin_finish_match_creation(callback: CallbackQuery) -> None:
        if not callback.from_user or callback.from_user.id not in settings.admin_ids:
            await callback.answer("No autorizado.", show_alert=True)
            return
        draft = admin_match_drafts.get(callback.from_user.id)
        if not draft or draft.get("step") != "competition":
            await callback.answer("No hay una creación de combate pendiente.", show_alert=True)
            return

        raw_competition_id = callback.data.split(":", 1)[1]
        competition_id = None if raw_competition_id == "none" else int(raw_competition_id)
        result = await db.create_match(
            draft["title"], draft["game"], draft["scheduled_at"],
            callback.from_user.id, competition_id
        )
        if result == "competition_not_found":
            await callback.answer("La competencia ya no existe.", show_alert=True)
            return
        if result == "competition_inactive":
            await callback.answer("La competencia ya no acepta combates.", show_alert=True)
            return

        admin_match_drafts.pop(callback.from_user.id, None)
        competition_note = (
            f"\\n🏆 Competencia: {draft.get('competition_name', '')}"
            if competition_id is not None else "\\n📌 Sin competencia asociada"
        )
        if competition_id is not None:
            competition = await db.get_competition(competition_id)
            competition_note = f"\\n🏆 Competencia: {competition['name']}" if competition else ""
        await callback.message.answer(
            f"✅ ¡Combate creado correctamente!\\n\\n"
            f"🥊 {draft['title']}\\n"
            f"🎮 Videojuego: {draft['game']}\\n"
            f"📅 Fecha: {draft['scheduled_at']}"
            f"{competition_note}\\n\\n"
            "El combate ya aparece en la lista de combates.",
            reply_markup=main_keyboard()
        )
        await callback.answer("Combate creado.")

    @dp.callback_query(F.data.startswith("adminlive:"))
    async def admin_start_match(callback: CallbackQuery) -> None:
        if callback.from_user.id not in settings.admin_ids:
            await callback.answer("No autorizado.", show_alert=True)
            return
        match_id = int(callback.data.split(":")[1])
        status, refunded = await db.set_match_live(match_id, callback.from_user.id)
        if status == "ok":
            match = await db.get_match_for_betting(match_id)
            await callback.message.answer(f"🔴 Combate iniciado: {match['title']}\nApuestas sin rival reembolsadas: {refunded}.")
        else:
            await callback.message.answer("No se pudo iniciar el combate; quizá ya cambió de estado.")
        await callback.answer()

    @dp.callback_query(F.data.startswith("adminres:"))
    async def admin_choose_result(callback: CallbackQuery) -> None:
        if callback.from_user.id not in settings.admin_ids:
            await callback.answer("No autorizado.", show_alert=True)
            return
        match_id = int(callback.data.split(":")[1])
        match = await db.get_match_for_betting(match_id)
        if not match:
            await callback.answer("Combate no encontrado.", show_alert=True)
            return
        parts = match["title"].split(" vs ")
        if len(parts) != 2:
            await callback.answer("El título debe tener formato Robot A vs Robot B.", show_alert=True)
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"🏆 {parts[0]}", callback_data=f"adminwin:{match_id}:A")],
            [InlineKeyboardButton(text=f"🏆 {parts[1]}", callback_data=f"adminwin:{match_id}:B")],
            [InlineKeyboardButton(text="🤝 Empate / Cancelar", callback_data=f"adminwin:{match_id}:D")],
        ])
        await callback.message.answer(f"Selecciona el resultado de:\n{match['title']}", reply_markup=kb)
        await callback.answer()

    @dp.callback_query(F.data.startswith("adminwin:"))
    async def admin_publish_result(callback: CallbackQuery) -> None:
        if callback.from_user.id not in settings.admin_ids:
            await callback.answer("No autorizado.", show_alert=True)
            return
        _, raw_id, choice = callback.data.split(":")
        match_id = int(raw_id)
        match = await db.get_match_for_betting(match_id)
        if not match:
            await callback.answer("Combate no encontrado.", show_alert=True)
            return
        parts = match["title"].split(" vs ")
        winner = "Empate" if choice == "D" else parts[0 if choice == "A" else 1]
        result = await db.publish_result(match_id, winner, "", callback.from_user.id)
        if result == "ok":
            await callback.message.answer(f"🏁 Resultado publicado.\n{match['title']}\nResultado: {winner}")
        else:
            await callback.message.answer(f"No se pudo publicar el resultado: {result}.")
        await callback.answer()

    @dp.callback_query(F.data == "admincomm")
    async def admin_commission_button(callback: CallbackQuery) -> None:
        if callback.from_user.id not in settings.admin_ids:
            await callback.answer("No autorizado.", show_alert=True)
            return
        totals = await db.get_admin_commissions()
        await callback.message.answer(f"📊 Comisiones virtuales\nTotal: {totals['total']} puntos\nParejas liquidadas: {totals['pairs']}")
        await callback.answer()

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

    @dp.message(F.text == "💰 Mi saldo")
    @dp.message(Command("saldo"))
    async def wallet_balance(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        wallet = await db.get_wallet(message.from_user.id)
        balance = wallet["balance"] if wallet else 0
        await message.answer(
            f"💰 TU BILLETERA\nSaldo disponible: {balance} puntos\n"
            "Recarga: /recargar (500 puntos cada 20 minutos cuando tu saldo llegue a cero)."
        )

    @dp.message(Command("recargar"))
    async def recharge_wallet(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        status, value = await db.claim_recharge(message.from_user.id)
        if status == "ok":
            await message.answer("🔋 ¡Recarga realizada! Recibiste 500 puntos virtuales.")
        elif status == "not_empty":
            await message.answer(f"Tu saldo todavía es de {value} puntos. La recarga se habilita cuando llegue a cero.")
        elif status == "active_bets":
            await message.answer("Tienes una apuesta esperando rival o un combate pendiente. La recarga estará disponible cuando se resuelva o se reembolse.")
        elif status == "waiting":
            minutes, seconds = divmod(value, 60)
            await message.answer(f"⏳ Debes esperar {minutes} min {seconds} s para recibir tus 500 puntos.")
        else:
            await message.answer("No se pudo consultar tu billetera. Usa /start e inténtalo de nuevo.")

    @dp.message(F.text == "🎟 Mis apuestas")
    @dp.message(Command("mis_apuestas"))
    async def my_bets(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        items = await db.list_user_bets(message.from_user.id)
        if not items:
            await message.answer("Todavía no tienes apuestas. Usa /combates para elegir un combate.")
            return
        labels = {
            "waiting": "⏳ Esperando rival", "matched": "🤝 Emparejada",
            "won": "🏆 Ganada", "lost": "❌ Perdida", "refunded": "↩️ Reembolsada",
        }
        lines = ["🎟 TUS APUESTAS"]
        for item in items:
            lines.append(
                f"\nCombate #{item['match_id']} — {item['title']}\n"
                f"Robot elegido: {'A' if item['robot_side'] == 'A' else 'B'} | "
                f"Cantidad: {item['amount']} puntos\n"
                f"Estado: {labels[item['status']]}"
            )
        await message.answer("\n".join(lines))

    @dp.message(Command("mercado"))
    async def bet_market(message: Message) -> None:
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        try:
            match_id = int(raw.lstrip("#"))
        except ValueError:
            await message.answer("Uso: /mercado ID_COMBATE")
            return
        match = await db.get_match_for_betting(match_id)
        if not match:
            await message.answer(f"No existe el combate #{match_id}.")
            return
        market = await db.get_bet_market(match_id)
        lines = [
            f"🎯 APUESTAS DISPONIBLES — COMBATE #{match_id}",
            match["title"],
            "A = primer robot | B = segundo robot",
        ]
        if not market:
            lines.append("Todavía no hay apuestas esperando rival.")
        else:
            for item in market:
                lines.append(
                    f"Robot {item['robot_side']} — {item['amount']} puntos: "
                    f"{item['total']} apuesta(s) esperando"
                )
        lines.append(f"\nPara apostar: /apostar {match_id} | A/B | PUNTOS")
        await message.answer("\n".join(lines))

    @dp.message(Command("apostar"))
    async def place_bet(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|")]
        if len(parts) != 3:
            await message.answer("Uso: /apostar ID_COMBATE | A/B | PUNTOS")
            return
        try:
            match_id = int(parts[0].lstrip("#"))
            amount = int(parts[2])
        except ValueError:
            await message.answer("El ID y la cantidad deben ser números enteros.")
            return
        outcome = await db.place_bet(match_id, message.from_user.id, parts[1], amount)
        status = outcome["status"]
        if status == "waiting":
            await message.answer(
                f"⏳ Tu apuesta de {amount} puntos por el robot {parts[1].upper()} quedó esperando rival.\n"
                f"Consulta el mercado con /mercado {match_id}."
            )
        elif status == "matched":
            await message.answer(
                f"🤝 ¡Apuesta emparejada! Encontramos un rival por {amount} puntos.\n"
                "Los puntos quedan bloqueados hasta el resultado oficial."
            )
            opponent_id = outcome.get("opponent_user_id")
            if opponent_id:
                try:
                    await message.bot.send_message(
                        opponent_id,
                        f"🤝 Tu apuesta del combate #{match_id} encontró rival. "
                        "Los puntos quedan bloqueados hasta el resultado oficial."
                    )
                except Exception:
                    logger.warning("No se pudo notificar al usuario %s", opponent_id)
        else:
            messages = {
                "invalid_amount": "La apuesta mínima es 10 puntos y debe ser múltiplo de 10.",
                "invalid_side": "Elige A para el primer robot o B para el segundo.",
                "match_not_found": f"No existe el combate #{match_id}.",
                "betting_closed": "Las apuestas están cerradas. Solo se aceptan antes de iniciar el combate.",
                "invalid_match_title": "El título del combate debe tener el formato Robot A vs Robot B.",
                "already_bet": "Ya tienes una apuesta registrada para este combate.",
                "insufficient_balance": "No tienes puntos suficientes. Consulta /saldo o usa /recargar cuando tu saldo llegue a cero.",
            }
            await message.answer(messages.get(status, "No se pudo registrar la apuesta."))


    @dp.message(F.text == "🏆 Competencias")
    @dp.message(Command("competencias"))
    async def competitions(message: Message) -> None:
        await register(message)
        items = await db.list_competitions()
        if not items:
            await message.answer("🏆 Todavía no hay competencias abiertas o activas.")
            return
        labels = {"registration": "📝 Inscripciones abiertas", "active": "🔴 En curso"}
        lines = ["🏆 COMPETENCIAS"]
        for item in items:
            lines.append(
                f"\n#{item['id']} — {item['name']}\n"
                f"Estado: {labels.get(item['status'], item['status'])}\n"
                f"Inicio: {item['starts_at'] or 'Por anunciar'}"
            )
        lines.append("\nUsa /competencia ID para ver los detalles.")
        await message.answer("\n".join(lines))

    @dp.message(Command("competencia"))
    async def competition_detail(message: Message) -> None:
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        try:
            competition_id = int(raw.lstrip("#"))
        except ValueError:
            await message.answer("Uso: /competencia ID")
            return
        item = await db.get_competition(competition_id)
        if not item:
            await message.answer(f"No existe la competencia #{competition_id}.")
            return
        labels = {
            "registration": "Inscripciones abiertas", "active": "En curso",
            "finished": "Finalizada", "cancelled": "Cancelada",
        }
        participants = await db.list_competition_robots(competition_id)
        await message.answer(
            f"🏆 {item['name']} (#{item['id']})\n"
            f"{item['description'] or 'Sin descripción.'}\n"
            f"Inicio: {item['starts_at'] or 'Por anunciar'}\n"
            f"Fin: {item['ends_at'] or 'Por anunciar'}\n"
            f"Estado: {labels.get(item['status'], item['status'])}\n"
            f"Robots inscritos: {len(participants)}\n\n"
            f"Para inscribir tu robot: /inscribir_robot {item['id']} | ID_ROBOT"
        )

    @dp.message(F.text == "🤖 Mis robots")
    @dp.message(Command("mis_robots"))
    async def my_robots(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        items = await db.list_user_robots(message.from_user.id)
        if not items:
            await message.answer(
                "Todavía no has registrado robots.\n"
                "Usa: /registrar_robot Nombre del robot | Descripción"
            )
            return
        lines = ["🤖 TUS ROBOTS"]
        for item in items:
            lines.append(f"\nID #{item['id']} — {item['name']}\n{item['description'] or 'Sin descripción.'}")
        lines.append("\nPara inscribir uno: /inscribir_robot ID_COMPETENCIA | ID_ROBOT")
        await message.answer("\n".join(lines))

    @dp.message(Command("registrar_robot"))
    async def register_robot(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|", 1)]
        if not parts or not parts[0]:
            await message.answer("Uso: /registrar_robot Nombre del robot | Descripción")
            return
        description = parts[1] if len(parts) > 1 else ""
        result = await db.create_robot(parts[0], description, message.from_user.id)
        if result == "duplicate":
            await message.answer("Ya tienes un robot registrado con ese nombre.")
        else:
            await message.answer(
                f"✅ Robot registrado: {parts[0]} (ID #{result}).\n"
                "Guarda su ID para inscribirlo en una competencia."
            )

    @dp.message(F.text == "🏅 Ranking general")
    @dp.message(Command("ranking"))
    async def global_ranking(message: Message) -> None:
        await register(message)
        items = await db.get_global_ranking()
        if not items:
            await message.answer("Todavía no hay robots registrados.")
            return
        lines = ["🏅 RANKING GENERAL — ROBOT ARENA", ""]
        for position, item in enumerate(items, start=1):
            lines.append(
                f"{position}. {item['name']} (ID #{item['robot_id']}) — {item['points']} pts\n"
                f"   Combates: {item['played']} | Victorias: {item['wins']} | "
                f"Derrotas: {item['losses']} | Efectividad: {item['win_rate']:.1f}%"
            )
        lines.append("\nPuntuación: 3 puntos por victoria y 0 por derrota.")
        lines.append("Incluye resultados válidos de todas las competencias y combates sin competencia.")
        await message.answer("\n".join(lines))

    @dp.message(Command("robot"))
    async def robot_profile(message: Message) -> None:
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        try:
            robot_id = int(raw.lstrip("#"))
        except ValueError:
            await message.answer("Uso: /robot ID_ROBOT")
            return

        profile = await db.get_robot_profile(robot_id)
        if not profile:
            await message.answer(f"No existe el robot #{robot_id}.")
            return

        robot = profile["robot"]
        owner = f"@{robot['username']}" if robot["username"] else robot["first_name"]
        lines = [
            f"🤖 PERFIL — {robot['name']}",
            f"ID: #{robot['id']}",
            f"Piloto: {owner or 'No disponible'}",
            f"Descripción: {robot['description'] or 'Sin descripción.'}",
            "",
            "📊 ESTADÍSTICAS",
            f"Combates: {profile['played']}",
            f"Victorias: {profile['wins']}",
            f"Derrotas: {profile['losses']}",
            f"Porcentaje de victorias: {profile['win_rate']:.1f}%",
            "",
            "📜 ÚLTIMOS COMBATES",
        ]
        if not profile["history"]:
            lines.append("Todavía no tiene combates con resultados válidos.")
        else:
            for match in profile["history"]:
                outcome = "🏆 Victoria" if match["won"] else "❌ Derrota"
                competition = f" | {match['competition_name']}" if match["competition_name"] else ""
                lines.append(
                    f"#{match['match_id']} — {match['title']}\n"
                    f"{outcome} | {match['scheduled_at']}{competition}"
                )
        await message.answer("\n".join(lines))

    @dp.message(Command("inscribir_robot"))
    async def enroll_robot(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|")]
        if len(parts) != 2:
            await message.answer("Uso: /inscribir_robot ID_COMPETENCIA | ID_ROBOT")
            return
        try:
            competition_id, robot_id = (int(value.lstrip("#")) for value in parts)
        except ValueError:
            await message.answer("Los IDs de competencia y robot deben ser números.")
            return
        outcome = await db.register_robot_for_competition(competition_id, robot_id, message.from_user.id)
        messages = {
            "ok": f"✅ Tu robot quedó inscrito en la competencia #{competition_id}.",
            "competition_not_found": "No existe esa competencia.",
            "registration_closed": "Las inscripciones para esa competencia están cerradas.",
            "robot_not_found": "No se encontró ese robot entre los que tú registraste.",
            "already_registered": "Ese robot ya está inscrito en esta competencia.",
        }
        await message.answer(messages[outcome])

    @dp.message(Command("participantes"))
    async def competition_participants(message: Message) -> None:
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        try:
            competition_id = int(raw.lstrip("#"))
        except ValueError:
            await message.answer("Uso: /participantes ID_COMPETENCIA")
            return
        competition = await db.get_competition(competition_id)
        if not competition:
            await message.answer(f"No existe la competencia #{competition_id}.")
            return
        items = await db.list_competition_robots(competition_id)
        if not items:
            await message.answer(f"Aún no hay robots inscritos en {competition['name']}.")
            return
        lines = [f"🤖 PARTICIPANTES — {competition['name']}"]
        for item in items:
            owner = f"@{item['username']}" if item['username'] else item['first_name']
            lines.append(f"\n#{item['id']} — {item['name']} | Piloto: {owner}")
        await message.answer("\n".join(lines))


    async def send_competition_standings(message: Message, competition_id: int) -> None:
        competition = await db.get_competition(competition_id)
        if not competition:
            await message.answer(f"No existe la competencia #{competition_id}.")
            return

        items = await db.get_competition_standings(competition_id)
        if not items:
            await message.answer(
                f"🏆 CLASIFICACIÓN\n{competition['name']}\n\n"
                "🤖 Todavía no hay robots inscritos en esta competencia.\n"
                "Cuando se registren participantes, aparecerán aquí."
            )
            return

        total_played = sum(item["played"] for item in items)
        if total_played == 0:
            lines = [
                "🏆 CLASIFICACIÓN",
                competition["name"],
                "",
                "⏳ ¡La competencia está comenzando!",
                "",
                f"🤖 Robots inscritos: {len(items)}",
                "⚔️ Combates disputados: 0",
                "",
                "📌 SISTEMA DE PUNTUACIÓN",
                "🏆 Victoria: 3 puntos",
                "❌ Derrota: 0 puntos",
                "",
                "La tabla se actualizará cuando se publiquen resultados válidos.",
            ]
            await message.answer("\n".join(lines))
            return

        medals = ["🥇", "🥈", "🥉"]
        lines = [
            "🏆 CLASIFICACIÓN",
            competition["name"],
            "",
        ]
        for position, item in enumerate(items, start=1):
            marker = medals[position - 1] if position <= 3 else f"{position}."
            lines.extend([
                f"{marker} {item['name']} — {item['points']} pts",
                f"   ⚔️ {item['played']} combates | "
                f"🏆 {item['wins']} victorias | ❌ {item['losses']} derrotas",
                "",
            ])

        lines.extend([
            "━━━━━━━━━━━━━━━━",
            "📌 SISTEMA DE PUNTUACIÓN",
            "🏆 Victoria: 3 puntos",
            "❌ Derrota: 0 puntos",
            "",
            "Solo se cuentan combates finalizados con resultados válidos.",
        ])
        await message.answer("\n".join(lines))

    @dp.message(F.text == "📊 Clasificación")
    @dp.message(Command("clasificacion"))
    async def competition_standings(message: Message) -> None:
        await register(message)
        message_text = (message.text or "").strip()
        raw = "" if message_text == "📊 Clasificación" else message_text.partition(" ")[2].strip()
        if raw:
            try:
                competition_id = int(raw.lstrip("#"))
            except ValueError:
                await message.answer("Uso: /clasificacion ID_COMPETENCIA")
                return
            await send_competition_standings(message, competition_id)
            return

        competitions = await db.list_competitions(include_all=True)
        if not competitions:
            await message.answer("Todavía no hay competencias creadas.")
            return
        rows = [
            [InlineKeyboardButton(
                text=f"📊 #{item['id']} — {item['name']}",
                callback_data=f"standings:{item['id']}"
            )]
            for item in competitions
        ]
        await message.answer(
            "📊 SELECCIONA UNA COMPETENCIA PARA VER SU CLASIFICACIÓN:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
        )

    @dp.callback_query(F.data.startswith("standings:"))
    async def competition_standings_callback(callback: CallbackQuery) -> None:
        competition_id = int(callback.data.split(":")[1])
        await send_competition_standings(callback.message, competition_id)
        await callback.answer()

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
            competition = f"\nCompetencia: {item['competition_name']}" if item["competition_name"] else ""
            lines.append(
                f"\n{item['title']}\n"
                f"Juego: {item['game']}\n"
                f"Fecha: {item['scheduled_at']}\n"
                f"Estado: {status}{competition}"
            )
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"🎯 Apostar: {item['title']}", callback_data=f"betmatch:{item['id']}")]
            for item in items if item["status"] == "scheduled"
        ])
        await message.answer("\n".join(lines), reply_markup=keyboard if keyboard.inline_keyboard else None)

    @dp.message(Command("combates_competencia"))
    async def competition_matches(message: Message) -> None:
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        try:
            competition_id = int(raw.lstrip("#"))
        except ValueError:
            await message.answer("Uso: /combates_competencia ID_COMPETENCIA")
            return
        competition = await db.get_competition(competition_id)
        if not competition:
            await message.answer(f"No existe la competencia #{competition_id}.")
            return
        items = await db.list_competition_matches(competition_id)
        if not items:
            await message.answer(f"Todavía no hay combates asociados a {competition['name']}.")
            return
        lines = [f"🥊 COMBATES — {competition['name']}"]
        for item in items:
            if item["status"] == "finished":
                state = f"🏁 Finalizado | Ganador: {item['winner'] or 'Pendiente'}"
            elif item["status"] == "live":
                state = "🔴 En vivo"
            else:
                state = "🗓 Programado"
            lines.append(
                f"\n#{item['id']} — {item['title']}\n"
                f"Juego: {item['game']}\nFecha: {item['scheduled_at']}\n{state}"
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

    @dp.message(Command("nueva_competencia"))
    async def new_competition(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ Este comando es solo para administradores.")
            return
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|", 3)]
        if len(parts) != 4 or not parts[0]:
            await message.answer(
                "Formato:\n/nueva_competencia Nombre | Descripción | Fecha de inicio | Fecha de fin"
            )
            return
        competition_id = await db.create_competition(
            parts[0], parts[1], parts[2], parts[3], message.from_user.id
        )
        await message.answer(
            f"✅ Competencia creada con ID #{competition_id}.\n"
            f"Nombre: {parts[0]}\nLas inscripciones quedaron abiertas."
        )

    @dp.message(Command("estado_competencia"))
    async def update_competition_status(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ Este comando es solo para administradores.")
            return
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip().lower() for part in raw.split("|")]
        allowed = {
            "abierta": "registration", "activa": "active",
            "finalizada": "finished", "cancelada": "cancelled",
        }
        if len(parts) != 2 or parts[1] not in allowed:
            await message.answer(
                "Formato:\n/estado_competencia ID | abierta/activa/finalizada/cancelada"
            )
            return
        try:
            competition_id = int(parts[0].lstrip("#"))
        except ValueError:
            await message.answer("El ID debe ser un número.")
            return
        saved = await db.set_competition_status(
            competition_id, allowed[parts[1]], message.from_user.id
        )
        if not saved:
            await message.answer(f"No existe la competencia #{competition_id}.")
            return
        await message.answer(f"✅ Estado de la competencia #{competition_id} actualizado.")

    @dp.message(Command("nuevo_combate"))
    async def new_match(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ Este comando es solo para administradores.")
            return
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|")]
        competition_id = None
        if len(parts) == 4:
            try:
                competition_id = int(parts[0].lstrip("#"))
            except ValueError:
                await message.answer("El primer valor debe ser el ID de la competencia.")
                return
            title, game, scheduled_at = parts[1], parts[2], parts[3]
        elif len(parts) == 3:
            title, game, scheduled_at = parts
        else:
            await message.answer(
                "Formato antiguo (sin competencia):\n"
                "/nuevo_combate Robot Rojo vs Robot Azul | Juego | Fecha y hora\n\n"
                "Formato con competencia:\n"
                "/nuevo_combate ID_COMPETENCIA | Robot Rojo vs Robot Azul | Juego | Fecha y hora"
            )
            return
        if not all((title, game, scheduled_at)):
            await message.answer("Completa el nombre del combate, juego y fecha.")
            return
        match_id = await db.create_match(
            title, game, scheduled_at, message.from_user.id, competition_id
        )
        if match_id == "competition_not_found":
            await message.answer(f"No existe la competencia #{competition_id}.")
            return
        if match_id == "competition_inactive":
            await message.answer("No puedes añadir combates a una competencia finalizada o cancelada.")
            return
        competition_note = f"\nCompetencia: #{competition_id}" if competition_id else "\nEste combate no está asociado a una competencia."
        await message.answer(
            f"✅ Combate creado con el ID #{match_id}.\n"
            f"{title}\nJuego: {game}\nFecha: {scheduled_at}{competition_note}"
        )

    @dp.message(Command("comisiones"))
    async def show_admin_commissions(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ Este comando es solo para administradores.")
            return
        totals = await db.get_admin_commissions()
        await message.answer(
            "📊 COMISIONES VIRTUALES DE ROBOT ARENA\n"
            f"Total acumulado: {totals['total']} puntos\n"
            f"Enfrentamientos liquidados: {totals['pairs']}"
        )

    @dp.message(Command("iniciar_combate"))
    async def start_match_betting_close(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ Este comando es solo para administradores.")
            return
        raw = (message.text or "").partition(" ")[2].strip()
        try:
            match_id = int(raw.lstrip("#"))
        except ValueError:
            await message.answer("Uso: /iniciar_combate ID_COMBATE")
            return
        status, refunded = await db.set_match_live(match_id, message.from_user.id)
        if status == "not_found":
            await message.answer(f"No existe el combate #{match_id}.")
        elif status == "invalid_status":
            await message.answer("Solo se puede iniciar un combate que esté programado.")
        else:
            await message.answer(
                f"🔴 Combate #{match_id} marcado EN VIVO. Las apuestas quedaron cerradas. "
                f"Apuestas sin rival reembolsadas: {refunded}."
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
        elif outcome == "invalid_winner":
            await message.answer("El ganador debe ser uno de los dos robots del combate. Para empate o cancelación escribe 'Empate' o 'Cancelado'.")
        elif outcome == "invalid_match_title":
            await message.answer("El título del combate debe tener el formato Robot A vs Robot B.")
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
