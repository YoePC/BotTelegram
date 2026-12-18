import logging
import re

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton

from bot.config import Settings
from bot.database import Database

logger = logging.getLogger("gallofight.admin")


def admin_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🛠 Panel admin")]],
        resize_keyboard=True,
        input_field_placeholder="Administración de GalloFight",
    )


async def run_admin_bot(settings: Settings, db: Database) -> None:
    bot = Bot(token=settings.admin_bot_token)
    dp = Dispatcher()

    def is_admin(message: Message) -> bool:
        return bool(message.from_user and message.from_user.id in settings.admin_ids)

    admin_match_drafts: dict[int, dict[str, str]] = {}

        @dp.message(Command("start", "admin"))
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
            rows.insert(0, [InlineKeyboardButton(text="➕ Crear Tope", callback_data="admincreate")])
            rows.append([InlineKeyboardButton(text="📊 Ver comisiones", callback_data="admincomm")])
            await message.answer(
                "🛠 PANEL DE ADMINISTRACIÓN\nCrea Topes y gestiona los programados o en vivo con botones.",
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
                "➕ CREAR Tope\n\nEscribe los nombres de los Gallos así:\nGallo Rojo vs Gallo Azul",
                reply_markup=kb
            )
            await callback.answer()
    
    
        @dp.callback_query(F.data == "admincreatecancel")
        async def admin_create_match_cancel(callback: CallbackQuery) -> None:
            if callback.from_user:
                admin_match_drafts.pop(callback.from_user.id, None)
            await callback.message.answer("Creación de Tope cancelada.")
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
                    await message.answer("Formato no válido. Escribe los dos Gallos separados por 'vs'.\nEjemplo: Gallo Rojo vs Gallo Azul")
                    return
                draft["title"] = value
                draft["step"] = "game"
                await message.answer("🌎 ¿De qué País será el Tope?")
                return
            if draft["step"] == "game":
                if not value:
                    await message.answer("Escribe el nombre del País.")
                    return
                draft["game"] = value
                draft["step"] = "date"
                await message.answer("📅 Escribe la fecha y hora del Tope.\nEjemplo: 2026-12-25 19:00")
                return
            if draft["step"] == "date":
                if not value:
                    await message.answer("Escribe la fecha y hora del Tope.")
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
                    "🏆 ¿A qué competencia pertenece este Tope?\n"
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
                await callback.answer("No hay una creación de Tope pendiente.", show_alert=True)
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
                await callback.answer("La competencia ya no acepta Topes.", show_alert=True)
                return
    
            admin_match_drafts.pop(callback.from_user.id, None)
            competition_note = (
                f"\n🏆 Competencia: {draft.get('competition_name', '')}"
                if competition_id is not None else "\n📌 Sin competencia asociada"
            )
            if competition_id is not None:
                competition = await db.get_competition(competition_id)
                competition_note = f"\n🏆 Competencia: {competition['name']}" if competition else ""
            await callback.message.answer(
                f"✅ ¡Tope creado correctamente!\n\n"
                f"🐓 {draft['title']}\n"
                f"🌎 País: {draft['game']}\n"
                f"📅 Fecha: {draft['scheduled_at']}"
                f"{competition_note}\n\n"
                "El Tope ya aparece en la lista de Topes.",
                reply_markup=admin_keyboard()
            )
            await callback.answer("Tope creado.")
    
    
        @dp.callback_query(F.data.startswith("adminlive:"))
        async def admin_start_match(callback: CallbackQuery) -> None:
            if callback.from_user.id not in settings.admin_ids:
                await callback.answer("No autorizado.", show_alert=True)
                return
            match_id = int(callback.data.split(":")[1])
            status, refunded = await db.set_match_live(match_id, callback.from_user.id)
            if status == "ok":
                match = await db.get_match_for_betting(match_id)
                await callback.message.answer(f"🔴 Tope iniciado: {match['title']}\nApuestas sin rival reembolsadas: {refunded}.")
            else:
                await callback.message.answer("No se pudo iniciar el Tope; quizá ya cambió de estado.")
            await callback.answer()
    
    
        @dp.callback_query(F.data.startswith("adminres:"))
        async def admin_choose_result(callback: CallbackQuery) -> None:
            if callback.from_user.id not in settings.admin_ids:
                await callback.answer("No autorizado.", show_alert=True)
                return
            match_id = int(callback.data.split(":")[1])
            match = await db.get_match_for_betting(match_id)
            if not match:
                await callback.answer("Tope no encontrado.", show_alert=True)
                return
            parts = match["title"].split(" vs ")
            if len(parts) != 2:
                await callback.answer("El título debe tener formato Gallo A vs Gallo B.", show_alert=True)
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
                await callback.answer("Tope no encontrado.", show_alert=True)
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
    
    
        @dp.message(Command("nuevo_tope", "nuevo_combate"))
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
                    "/nuevo_tope Gallo Rojo vs Gallo Azul | País | Fecha y hora\n\n"
                    "Formato con competencia:\n"
                    "/nuevo_tope ID_COMPETENCIA | Gallo Rojo vs Gallo Azul | País | Fecha y hora"
                )
                return
            if not all((title, game, scheduled_at)):
                await message.answer("Completa el nombre del Tope, juego y fecha.")
                return
            match_id = await db.create_match(
                title, game, scheduled_at, message.from_user.id, competition_id
            )
            if match_id == "competition_not_found":
                await message.answer(f"No existe la competencia #{competition_id}.")
                return
            if match_id == "competition_inactive":
                await message.answer("No puedes añadir Topes a una competencia finalizada o cancelada.")
                return
            competition_note = f"\nCompetencia: #{competition_id}" if competition_id else "\nEste Tope no está asociado a una competencia."
            await message.answer(
                f"✅ Tope creado con el ID #{match_id}.\n"
                f"{title}\nPaís: {game}\nFecha: {scheduled_at}{competition_note}"
            )
    
    
        @dp.message(Command("comisiones"))
        async def show_admin_commissions(message: Message) -> None:
            if not is_admin(message):
                await message.answer("⛔ Este comando es solo para administradores.")
                return
            totals = await db.get_admin_commissions()
            await message.answer(
                "📊 COMISIONES VIRTUALES DE GALLOFIGHT\n"
                f"Total acumulado: {totals['total']} puntos\n"
                f"Enfrentamientos liquidados: {totals['pairs']}"
            )
    
    
        @dp.message(Command("iniciar_tope", "iniciar_combate"))
        async def start_match_betting_close(message: Message) -> None:
            if not is_admin(message):
                await message.answer("⛔ Este comando es solo para administradores.")
                return
            raw = (message.text or "").partition(" ")[2].strip()
            try:
                match_id = int(raw.lstrip("#"))
            except ValueError:
                await message.answer("Uso: /iniciar_tope ID_TOPE")
                return
            status, refunded = await db.set_match_live(match_id, message.from_user.id)
            if status == "not_found":
                await message.answer(f"No existe el Tope #{match_id}.")
            elif status == "invalid_status":
                await message.answer("Solo se puede iniciar un Tope que esté programado.")
            else:
                await message.answer(
                    f"🔴 Tope #{match_id} marcado EN VIVO. Las apuestas quedaron cerradas. "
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
                    "Formato:\n/transmision ID_TOPE | Plataforma | URL"
                )
                return
            try:
                match_id = int(parts[0].lstrip("#"))
            except ValueError:
                await message.answer("El ID del Tope debe ser un número.")
                return
            if not parts[2].startswith(("https://", "http://")):
                await message.answer("El enlace debe comenzar con https:// o http://")
                return
            saved = await db.add_stream(match_id, parts[1], parts[2], message.from_user.id)
            if not saved:
                await message.answer(f"No existe el Tope #{match_id}.")
                return
            await message.answer(f"✅ Transmisión agregada al Tope #{match_id}.")
    
    
        @dp.message(Command("resultado"))
        async def publish_result(message: Message) -> None:
            if not is_admin(message):
                await message.answer("⛔ Este comando es solo para administradores.")
                return
            raw = (message.text or "").partition(" ")[2].strip()
            parts = [part.strip() for part in raw.split("|", 2)]
            if len(parts) < 2 or not parts[0] or not parts[1]:
                await message.answer(
                    "Formato:\n/resultado ID_TOPE | Gallo ganador | Detalles opcionales"
                )
                return
            try:
                match_id = int(parts[0].lstrip("#"))
            except ValueError:
                await message.answer("El ID del Tope debe ser un número.")
                return
            details = parts[2] if len(parts) > 2 else ""
            outcome = await db.publish_result(
                match_id, parts[1], details, message.from_user.id
            )
            if outcome == "not_found":
                await message.answer(f"No existe el Tope #{match_id}.")
            elif outcome == "already_finished":
                await message.answer(
                    "Ese Tope ya figura como finalizado. La edición de resultados se añadirá en una versión futura."
                )
            elif outcome == "invalid_winner":
                await message.answer("El ganador debe ser uno de los dos Gallos del Tope. Para empate o cancelación escribe 'Empate' o 'Cancelado'.")
            elif outcome == "invalid_match_title":
                await message.answer("El título del Tope debe tener el formato Gallo A vs Gallo B.")
            else:
                await message.answer(
                    f"🏁 Resultado publicado para el Tope #{match_id}.\nGanador: {parts[1]}"
                )
    
        logger.info("GalloFight iniciado. Base de datos: %s", settings.database_path)
        try:
            await dp.start_polling(bot)
        finally:
            await bot.session.close()
    
    
    if __name__ == "__main__":
        asyncio.run(main())
    

    logger.info("Bot administrativo iniciado.")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
