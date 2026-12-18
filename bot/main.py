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
logger = logging.getLogger("gallofight")


def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🏆 Competencias"), KeyboardButton(text="🐓 Topes")],
            [KeyboardButton(text="📺 Transmisiones"), KeyboardButton(text="🏁 Resultados")],
            [KeyboardButton(text="🐓 Mis Gallos"), KeyboardButton(text="👤 Mi perfil")],
            [KeyboardButton(text="📊 Clasificación"), KeyboardButton(text="🏅 Ranking general")],
            [KeyboardButton(text="💰 Mi saldo"), KeyboardButton(text="🎟 Mis apuestas")],
            [KeyboardButton(text="ℹ️ Ayuda")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Selecciona una sección de GalloFight",
    )


def build_help_text() -> str:
    return (
        "🐓 GALLOFIGHT\n\n"
        "Comandos disponibles:\n"
        "/competencias — competencias abiertas y activas\n"
        "/competencia ID — detalles de una competencia\n"
        "/registrar_gallo Nombre | Descripción — registrar tu Gallo\n"
        "/mis_gallos — ver tus Gallos\n"
        "/gallo ID — perfil, estadísticas e historial de un Gallo\n"
        "/inscribir_gallo ID_COMPETENCIA | ID_GALLO — inscribir un Gallo\n"
        "/participantes ID_COMPETENCIA — ver Gallos inscritos\n"
        "/clasificacion ID_COMPETENCIA — tabla de posiciones\n"
        "/ranking — clasificación global de todos los Gallos\n"
        "/topes_competencia ID — Topes de una competencia\n"
        "/topes — próximos Topes y Topes en curso\n"
        "/transmisiones — enlaces de transmisiones\n"
        "/resultados — resultados publicados\n"
        "/perfil — tu perfil\n"
        "/saldo — consultar tus puntos virtuales\n"
        "/recargar — reclamar 500 puntos si llevas 20 minutos sin saldo\n"
        "/mercado ID_TOPE — ver apuestas esperando rival\n"
        "/apostar ID_TOPE | A/B | PUNTOS — apostar por un Gallo\n"
        "/mis_apuestas — consultar tus apuestas\n"
        "/id — tu ID de Telegram\n"
        "/ayuda — mostrar esta ayuda\n\n"
        "Los resultados y enlaces son publicados por los administradores.\n"
        "Las apuestas son virtuales, 1 contra 1, por el mismo importe y orden de llegada.\n"
        "La apuesta mínima es 10 puntos y debe ser múltiplo de 10.\n"
        "Los administradores gestionan Topes y competencias desde el bot privado de administración."
    )


async def run_user_bot(settings, db) -> None:
    bot = Bot(token=settings.bot_token)
    dp = Dispatcher()


    public_view_messages: dict[int, tuple[int, int]] = {}

    async def show_public_view(message: Message, text: str, **kwargs) -> None:
        """Actualiza la vista del usuario en un único mensaje cuando sea posible."""
        if not message.from_user:
            await message.answer(text, **kwargs)
            return
        user_id = message.from_user.id
        previous = public_view_messages.get(user_id)
        if previous:
            chat_id, message_id = previous
            edit_kwargs = dict(kwargs)
            # El teclado de respuesta se mantiene en Telegram; al editar solo
            # se admiten teclados inline.
            if isinstance(edit_kwargs.get("reply_markup"), ReplyKeyboardMarkup):
                edit_kwargs.pop("reply_markup")
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=message_id,
                    text=text,
                    **edit_kwargs,
                )
                return
            except Exception as exc:
                if "message is not modified" in str(exc).lower():
                    return
                logger.debug("No se pudo editar la vista pública; se enviará otra: %s", exc)
        sent = await message.answer(text, **kwargs)
        public_view_messages[user_id] = (sent.chat.id, sent.message_id)

    async def register(message: Message) -> None:
        if message.from_user:
            await db.register_user(
                message.from_user.id,
                message.from_user.username,
                message.from_user.first_name,
            )

    def match_bet_keyboard(match_id: int) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🎯 Apostar en este Tope", callback_data=f"betmatch:{match_id}")]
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
            await callback.answer("Este Tope ya no acepta apuestas.", show_alert=True)
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"🐓 {match['title'].split(' vs ')[0]}", callback_data=f"betside:{match_id}:A")],
            [InlineKeyboardButton(text=f"🐓 {match['title'].split(' vs ')[-1]}", callback_data=f"betside:{match_id}:B")],
        ])
        await callback.message.edit_text(f"Selecciona el Gallo por el que quieres apostar:\n{match['title']}", reply_markup=kb)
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
        await callback.message.edit_text(f"Elegiste: {robot}\nSelecciona cuánto deseas apostar:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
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
                    await callback.bot.send_message(opponent_id, f"🤝 Tu apuesta del Tope {match_id} encontró rival.")
                except Exception:
                    logger.warning("No se pudo notificar al usuario %s", opponent_id)
        else:
            errors = {
                "invalid_amount": "Importe no válido.",
                "invalid_side": "Gallo no válido.",
                "match_not_found": "El Tope ya no existe.",
                "betting_closed": "Las apuestas están cerradas.",
                "invalid_match_title": "El título del Tope no permite identificar los Gallos.",
                "already_bet": "Ya apostaste en este Tope.",
                "insufficient_balance": "No tienes puntos suficientes.",
            }
            response = "❌ " + errors.get(status, "No se pudo registrar la apuesta.")
        await callback.message.answer(response)
        await callback.answer()

    @dp.message(Command("start"))
    async def start(message: Message) -> None:
        await register(message)
        await show_public_view(message, 
            "¡Bienvenido a GalloFight! 🐓\n"
            "Aquí podrás consultar Topes, transmisiones y resultados.\n\n"
            "Usa los botones del menú o escribe /ayuda para ver los comandos.",
            reply_markup=main_keyboard(),
        )

    @dp.message(Command("menu"))
    async def menu_command(message: Message) -> None:
        await register(message)
        await show_public_view(message, "🐓 Menú principal de GalloFight:", reply_markup=main_keyboard())

    @dp.message(F.text == "ℹ️ Ayuda")
    @dp.message(Command("ayuda", "help"))
    async def help_command(message: Message) -> None:
        await register(message)
        await show_public_view(message, build_help_text())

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
        await show_public_view(message, 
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
            await message.answer("Tienes una apuesta esperando rival o un Tope pendiente. La recarga estará disponible cuando se resuelva o se reembolse.")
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
            await show_public_view(message, "Todavía no tienes apuestas. Usa /topes para elegir un Tope.")
            return
        labels = {
            "waiting": "⏳ Esperando rival", "matched": "🤝 Emparejada",
            "won": "🏆 Ganada", "lost": "❌ Perdida", "refunded": "↩️ Reembolsada",
        }
        lines = ["🎟 TUS APUESTAS"]
        for item in items:
            lines.append(
                f"\nTope #{item['match_id']} — {item['title']}\n"
                f"Gallo elegido: {'A' if item['robot_side'] == 'A' else 'B'} | "
                f"Cantidad: {item['amount']} puntos\n"
                f"Estado: {labels[item['status']]}"
            )
        await show_public_view(message, "\n".join(lines))

    @dp.message(Command("mercado"))
    async def bet_market(message: Message) -> None:
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        try:
            match_id = int(raw.lstrip("#"))
        except ValueError:
            await message.answer("Uso: /mercado ID_TOPE")
            return
        match = await db.get_match_for_betting(match_id)
        if not match:
            await message.answer(f"No existe el Tope #{match_id}.")
            return
        market = await db.get_bet_market(match_id)
        lines = [
            f"🎯 APUESTAS DISPONIBLES — Tope #{match_id}",
            match["title"],
            "A = primer Gallo | B = segundo Gallo",
        ]
        if not market:
            lines.append("Todavía no hay apuestas esperando rival.")
        else:
            for item in market:
                lines.append(
                    f"Gallo {item['robot_side']} — {item['amount']} puntos: "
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
            await message.answer("Uso: /apostar ID_TOPE | A/B | PUNTOS")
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
                f"⏳ Tu apuesta de {amount} puntos por el Gallo {parts[1].upper()} quedó esperando rival.\n"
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
                        f"🤝 Tu apuesta del Tope #{match_id} encontró rival. "
                        "Los puntos quedan bloqueados hasta el resultado oficial."
                    )
                except Exception:
                    logger.warning("No se pudo notificar al usuario %s", opponent_id)
        else:
            messages = {
                "invalid_amount": "La apuesta mínima es 10 puntos y debe ser múltiplo de 10.",
                "invalid_side": "Elige A para el primer Gallo o B para el segundo.",
                "match_not_found": f"No existe el Tope #{match_id}.",
                "betting_closed": "Las apuestas están cerradas. Solo se aceptan antes de iniciar el Tope.",
                "invalid_match_title": "El título del Tope debe tener el formato Gallo A vs Gallo B.",
                "already_bet": "Ya tienes una apuesta registrada para este Tope.",
                "insufficient_balance": "No tienes puntos suficientes. Consulta /saldo o usa /recargar cuando tu saldo llegue a cero.",
            }
            await message.answer(messages.get(status, "No se pudo registrar la apuesta."))


    @dp.message(F.text == "🏆 Competencias")
    @dp.message(Command("competencias"))
    async def competitions(message: Message) -> None:
        await register(message)
        items = await db.list_competitions()
        if not items:
            await show_public_view(message, "🏆 Todavía no hay competencias abiertas o activas.")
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
        await show_public_view(message, "\n".join(lines))

    @dp.message(Command("competencia"))
    async def competition_detail(message: Message) -> None:
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        try:
            competition_id = int(raw.lstrip("#"))
        except ValueError:
            await show_public_view(message, "Uso: /competencia ID")
            return
        item = await db.get_competition(competition_id)
        if not item:
            await show_public_view(message, f"No existe la competencia #{competition_id}.")
            return
        labels = {
            "registration": "Inscripciones abiertas", "active": "En curso",
            "finished": "Finalizada", "cancelled": "Cancelada",
        }
        participants = await db.list_competition_robots(competition_id)
        await show_public_view(message, 
            f"🏆 {item['name']} (#{item['id']})\n"
            f"{item['description'] or 'Sin descripción.'}\n"
            f"Inicio: {item['starts_at'] or 'Por anunciar'}\n"
            f"Fin: {item['ends_at'] or 'Por anunciar'}\n"
            f"Estado: {labels.get(item['status'], item['status'])}\n"
            f"Gallos inscritos: {len(participants)}\n\n"
            f"Para inscribir tu Gallo: /inscribir_gallo {item['id']} | ID_GALLO"
        )

    @dp.message(F.text == "🐓 Mis Gallos")
    @dp.message(Command("mis_gallos", "mis_robots"))
    async def my_robots(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        items = await db.list_user_robots(message.from_user.id)
        if not items:
            await show_public_view(message, 
                "Todavía no has registrado Gallos.\n"
                "Usa: /registrar_gallo Nombre del Gallo | Descripción"
            )
            return
        lines = ["🐓 TUS Gallos"]
        for item in items:
            lines.append(f"\nID #{item['id']} — {item['name']}\n{item['description'] or 'Sin descripción.'}")
        lines.append("\nPara inscribir uno: /inscribir_gallo ID_COMPETENCIA | ID_GALLO")
        await show_public_view(message, "\n".join(lines))

    @dp.message(Command("registrar_gallo", "registrar_robot"))
    async def register_robot(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|", 1)]
        if not parts or not parts[0]:
            await message.answer("Uso: /registrar_gallo Nombre del Gallo | Descripción")
            return
        description = parts[1] if len(parts) > 1 else ""
        result = await db.create_robot(parts[0], description, message.from_user.id)
        if result == "duplicate":
            await message.answer("Ya tienes un Gallo registrado con ese nombre.")
        else:
            await message.answer(
                f"✅ Gallo registrado: {parts[0]} (ID #{result}).\n"
                "Guarda su ID para inscribirlo en una competencia."
            )

    @dp.message(F.text == "🏅 Ranking general")
    @dp.message(Command("ranking"))
    async def global_ranking(message: Message) -> None:
        await register(message)
        items = await db.get_global_ranking()
        if not items:
            await show_public_view(message, "Todavía no hay Gallos registrados.")
            return
        lines = ["🏅 RANKING GENERAL — GALLOFIGHT", ""]
        for position, item in enumerate(items, start=1):
            lines.append(
                f"{position}. {item['name']} (ID #{item['robot_id']}) — {item['points']} pts\n"
                f"   Topes: {item['played']} | Victorias: {item['wins']} | "
                f"Derrotas: {item['losses']} | Efectividad: {item['win_rate']:.1f}%"
            )
        lines.append("\nPuntuación: 3 puntos por victoria y 0 por derrota.")
        lines.append("Incluye resultados válidos de todas las competencias y Topes sin competencia.")
        await show_public_view(message, "\n".join(lines))

    @dp.message(Command("gallo", "robot"))
    async def robot_profile(message: Message) -> None:
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        try:
            robot_id = int(raw.lstrip("#"))
        except ValueError:
            await show_public_view(message, "Uso: /gallo ID_GALLO")
            return

        profile = await db.get_robot_profile(robot_id)
        if not profile:
            await show_public_view(message, f"No existe el Gallo #{robot_id}.")
            return

        robot = profile["robot"]
        owner = f"@{robot['username']}" if robot["username"] else robot["first_name"]
        lines = [
            f"🐓 PERFIL — {robot['name']}",
            f"ID: #{robot['id']}",
            f"Criador: {owner or 'No disponible'}",
            f"Descripción: {robot['description'] or 'Sin descripción.'}",
            "",
            "📊 ESTADÍSTICAS",
            f"Topes: {profile['played']}",
            f"Victorias: {profile['wins']}",
            f"Derrotas: {profile['losses']}",
            f"Porcentaje de victorias: {profile['win_rate']:.1f}%",
            "",
            "📜 ÚLTIMOS Topes",
        ]
        if not profile["history"]:
            lines.append("Todavía no tiene Topes con resultados válidos.")
        else:
            for match in profile["history"]:
                outcome = "🏆 Victoria" if match["won"] else "❌ Derrota"
                competition = f" | {match['competition_name']}" if match["competition_name"] else ""
                lines.append(
                    f"#{match['match_id']} — {match['title']}\n"
                    f"{outcome} | {match['scheduled_at']}{competition}"
                )
        await show_public_view(message, "\n".join(lines))

    @dp.message(Command("inscribir_gallo", "inscribir_robot"))
    async def enroll_robot(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|")]
        if len(parts) != 2:
            await message.answer("Uso: /inscribir_gallo ID_COMPETENCIA | ID_GALLO")
            return
        try:
            competition_id, robot_id = (int(value.lstrip("#")) for value in parts)
        except ValueError:
            await message.answer("Los IDs de competencia y Gallo deben ser números.")
            return
        outcome = await db.register_robot_for_competition(competition_id, robot_id, message.from_user.id)
        messages = {
            "ok": f"✅ Tu Gallo quedó inscrito en la competencia #{competition_id}.",
            "competition_not_found": "No existe esa competencia.",
            "registration_closed": "Las inscripciones para esa competencia están cerradas.",
            "robot_not_found": "No se encontró ese Gallo entre los que tú registraste.",
            "already_registered": "Ese Gallo ya está inscrito en esta competencia.",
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
            await message.answer(f"Aún no hay Gallos inscritos en {competition['name']}.")
            return
        lines = [f"🐓 PARTICIPANTES — {competition['name']}"]
        for item in items:
            owner = f"@{item['username']}" if item['username'] else item['first_name']
            lines.append(f"\n#{item['id']} — {item['name']} | Criador: {owner}")
        await message.answer("\n".join(lines))


    async def send_competition_standings(message: Message, competition_id: int, edit: bool = False) -> None:
        async def respond(text: str) -> None:
            if edit:
                await message.edit_text(text)
            else:
                await show_public_view(message, text)

        competition = await db.get_competition(competition_id)
        if not competition:
            await respond(f"No existe la competencia #{competition_id}.")
            return

        items = await db.get_competition_standings(competition_id)
        if not items:
            await respond(
                f"🏆 CLASIFICACIÓN\n{competition['name']}\n\n"
                "🐓 Todavía no hay Gallos inscritos en esta competencia.\n"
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
                f"🐓 Gallos inscritos: {len(items)}",
                "⚔️ Topes disputados: 0",
                "",
                "📌 SISTEMA DE PUNTUACIÓN",
                "🏆 Victoria: 3 puntos",
                "❌ Derrota: 0 puntos",
                "",
                "La tabla se actualizará cuando se publiquen resultados válidos.",
            ]
            await respond("\n".join(lines))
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
                f"   ⚔️ {item['played']} Topes | "
                f"🏆 {item['wins']} victorias | ❌ {item['losses']} derrotas",
                "",
            ])

        lines.extend([
            "━━━━━━━━━━━━━━━━",
            "📌 SISTEMA DE PUNTUACIÓN",
            "🏆 Victoria: 3 puntos",
            "❌ Derrota: 0 puntos",
            "",
            "Solo se cuentan Topes finalizados con resultados válidos.",
        ])
        await respond("\n".join(lines))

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
                await show_public_view(message, "Uso: /clasificacion ID_COMPETENCIA")
                return
            await send_competition_standings(message, competition_id)
            return

        competitions = await db.list_competitions(include_all=True)
        if not competitions:
            await show_public_view(message, "Todavía no hay competencias creadas.")
            return
        rows = [
            [InlineKeyboardButton(
                text=f"📊 #{item['id']} — {item['name']}",
                callback_data=f"standings:{item['id']}"
            )]
            for item in competitions
        ]
        await show_public_view(message, 
            "📊 SELECCIONA UNA COMPETENCIA PARA VER SU CLASIFICACIÓN:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
        )

    @dp.callback_query(F.data.startswith("standings:"))
    async def competition_standings_callback(callback: CallbackQuery) -> None:
        competition_id = int(callback.data.split(":")[1])
        await send_competition_standings(callback.message, competition_id, edit=True)
        await callback.answer()

    @dp.message(F.text == "🐓 Topes")
    @dp.message(Command("topes", "combates"))
    async def matches(message: Message) -> None:
        await register(message)
        items = await db.list_matches()
        if not items:
            await show_public_view(message, "Todavía no hay Topes programados.")
            return
        lines = ["🐓 Topes"]
        for item in items:
            status = "🔴 EN VIVO" if item["status"] == "live" else "🗓 PROGRAMADO"
            competition = f"\nCompetencia: {item['competition_name']}" if item["competition_name"] else ""
            lines.append(
                f"\n{item['title']}\n"
                f"País: {item['game']}\n"
                f"Fecha: {item['scheduled_at']}\n"
                f"Estado: {status}{competition}"
            )
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"🎯 Apostar: {item['title']}", callback_data=f"betmatch:{item['id']}")]
            for item in items if item["status"] == "scheduled"
        ])
        await show_public_view(message, "\n".join(lines), reply_markup=keyboard if keyboard.inline_keyboard else None)

    @dp.message(Command("topes_competencia", "combates_competencia"))
    async def competition_matches(message: Message) -> None:
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        try:
            competition_id = int(raw.lstrip("#"))
        except ValueError:
            await message.answer("Uso: /topes_competencia ID_COMPETENCIA")
            return
        competition = await db.get_competition(competition_id)
        if not competition:
            await message.answer(f"No existe la competencia #{competition_id}.")
            return
        items = await db.list_competition_matches(competition_id)
        if not items:
            await message.answer(f"Todavía no hay Topes asociados a {competition['name']}.")
            return
        lines = [f"🐓 Topes — {competition['name']}"]
        for item in items:
            if item["status"] == "finished":
                state = f"🏁 Finalizado | Ganador: {item['winner'] or 'Pendiente'}"
            elif item["status"] == "live":
                state = "🔴 En vivo"
            else:
                state = "🗓 Programado"
            lines.append(
                f"\n#{item['id']} — {item['title']}\n"
                f"País: {item['game']}\nFecha: {item['scheduled_at']}\n{state}"
            )
        await message.answer("\n".join(lines))

    @dp.message(F.text == "📺 Transmisiones")
    @dp.message(Command("transmisiones"))
    async def streams(message: Message) -> None:
        await register(message)
        items = await db.list_streams()
        if not items:
            await show_public_view(message, "Todavía no hay enlaces de transmisión publicados.")
            return
        lines = ["📺 TRANSMISIONES"]
        for item in items:
            lines.append(
                f"\nTope #{item['match_id']}: {item['title']}\n"
                f"Plataforma: {item['platform']}\n{item['url']}"
            )
        await show_public_view(message, "\n".join(lines), disable_web_page_preview=True)

    @dp.message(F.text == "🏁 Resultados")
    @dp.message(Command("resultados"))
    async def results(message: Message) -> None:
        await register(message)
        items = await db.list_results()
        if not items:
            await show_public_view(message, "Todavía no hay resultados publicados.")
            return
        lines = ["🏁 RESULTADOS"]
        for item in items:
            detail = f"\nDetalles: {item['details']}" if item["details"] else ""
            lines.append(
                f"\nTope #{item['match_id']}: {item['title']}\n"
                f"Ganador: {item['winner']}{detail}"
            )
        await show_public_view(message, "\n".join(lines))

    @dp.message(F.text == "👤 Mi perfil")
    @dp.message(Command("perfil"))
    async def profile(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        user = await db.get_user(message.from_user.id)
        username = f"@{user['username']}" if user["username"] else "No configurado"
        await show_public_view(message, 
            "👤 TU PERFIL\n"
            f"Nombre: {user['first_name']}\n"
            f"Usuario: {username}\n"
            f"ID: {user['telegram_id']}"
        )

    logger.info("Bot público de GalloFight iniciado.")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


async def main() -> None:
    settings = load_settings()
    db = Database(settings.database_path)
    await db.initialize()
    from bot.admin import run_admin_bot
    logger.info("GalloFight iniciado. Base de datos compartida: %s", settings.database_path)
    await asyncio.gather(run_user_bot(settings, db), run_admin_bot(settings, db))


if __name__ == "__main__":
    asyncio.run(main())
