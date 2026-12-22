import logging
import re
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton

from bot.config import Settings
from bot.database import Database

logger = logging.getLogger("gallofight.admin")


def is_authorized_admin(user_id: int | None, chat_type: str | None, admin_ids) -> bool:
    """Solo permite gestionar el bot desde un chat privado y con ID autorizado."""
    return user_id is not None and chat_type == "private" and user_id in admin_ids


async def edit_message_if_changed(message, text: str, reply_markup=None) -> bool:
    """Edita un mensaje y trata como éxito los cambios que Telegram considera idénticos."""
    try:
        await message.edit_text(text, reply_markup=reply_markup)
        return True
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return False
        raise


def parse_competition_datetime(value: str) -> datetime | None:
    """Acepta fecha y hora local en formato YYYY-MM-DD HH:MM."""
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return None


def admin_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🏠 Inicio"), KeyboardButton(text="📋 Topes")],
            [KeyboardButton(text="🏆 Competencias"), KeyboardButton(text="📊 Comisiones")],
            [KeyboardButton(text="👥 Usuarios"), KeyboardButton(text="💳 Métodos de pago")],
            [KeyboardButton(text="💵 Depósitos"), KeyboardButton(text="🏦 Destinos de cobro")],
            [KeyboardButton(text="💸 Retiros"), KeyboardButton(text="📈 Centro de pagos")],
            [KeyboardButton(text="➕ Crear Tope"), KeyboardButton(text="❔ Ayuda")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Administración de GalloFight",
    )


async def run_admin_bot(settings: Settings, db: Database) -> None:
    bot = Bot(token=settings.admin_bot_token)
    dp = Dispatcher()

    def is_admin(message: Message) -> bool:
        return bool(message.from_user and is_authorized_admin(
            message.from_user.id, message.chat.type, settings.admin_ids
        ))

    def is_admin_callback(callback: CallbackQuery) -> bool:
        chat = callback.message.chat if callback.message else None
        return bool(callback.from_user and chat and is_authorized_admin(
            callback.from_user.id, chat.type, settings.admin_ids
        ))

    admin_match_drafts: dict[int, dict[str, str]] = {}
    admin_competition_drafts: dict[int, dict[str, str]] = {}

    def user_value(user, key: str, default=None):
        try:
            value = user[key]
            return default if value is None else value
        except (KeyError, IndexError):
            return default

    async def show_admin_dashboard(target, answer_callback=None) -> None:
        matches = await db.list_matches()
        competitions = await db.list_competitions(include_all=True)
        total_users = await db.count_users()
        banned_users = await db.count_users(banned_only=True)
        scheduled = [item for item in matches if item["status"] == "scheduled"]
        live = [item for item in matches if item["status"] == "live"]
        finished = [item for item in matches if item["status"] == "finished"]
        rows = [
            [InlineKeyboardButton(text="➕ Crear Tope", callback_data="admincreate")],
            [
                InlineKeyboardButton(text=f"🗓 Programados ({len(scheduled)})", callback_data="adminmatches:scheduled"),
                InlineKeyboardButton(text=f"🔴 En vivo ({len(live)})", callback_data="adminmatches:live"),
            ],
            [
                InlineKeyboardButton(text=f"🏁 Finalizados ({len(finished)})", callback_data="adminmatches:finished"),
                InlineKeyboardButton(text=f"🏆 Competencias ({len(competitions)})", callback_data="admincompetitions"),
            ],
            [InlineKeyboardButton(text="📈 Centro de control de pagos", callback_data="adminpayments")],
            [InlineKeyboardButton(text="📊 Comisiones", callback_data="admincomm")],
            [InlineKeyboardButton(text="📚 Historial de Topes", callback_data="adminmatchhistory")],
            [InlineKeyboardButton(text="🏆 Historial de competencias", callback_data="admincomphistory")],
            [InlineKeyboardButton(text=f"👥 Usuarios ({total_users}) · 🚫 Baneados ({banned_users})", callback_data="adminusers:all:0")],
            [InlineKeyboardButton(text="🔄 Actualizar", callback_data="adminhome")],
        ]
        text = (
            "🛠 PANEL DE ADMINISTRACIÓN — GALLOFIGHT\n\n"
            f"🐓 Topes totales: {len(matches)}\n"
            f"🗓 Programados: {len(scheduled)}\n"
            f"🔴 En vivo: {len(live)}\n"
            f"🏁 Finalizados: {len(finished)}\n"
            f"🏆 Competencias: {len(competitions)}\n"
            f"👥 Usuarios: {total_users} · 🚫 Baneados: {banned_users}\n\n"
            "Selecciona una sección para gestionar el torneo."
        )
        if isinstance(target, Message):
            await target.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        else:
            await edit_message_if_changed(
                target.message, text,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            )
            if answer_callback:
                await target.answer(answer_callback)

    @dp.message(Command("start", "admin", "panel"))
    @dp.message(F.text == "🏠 Inicio")
    async def admin_panel(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ Esta sección es solo para administradores.")
            return
        await show_admin_dashboard(message)
        await message.answer("Usa los botones inferiores para navegar.", reply_markup=admin_keyboard())

    @dp.message(F.text == "📋 Topes")
    async def admin_matches_menu(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        await message.answer(
            "📋 GESTIÓN DE TOPES\nSelecciona qué estado deseas consultar:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🗓 Programados", callback_data="adminmatches:scheduled")],
                [InlineKeyboardButton(text="🔴 En vivo", callback_data="adminmatches:live")],
                [InlineKeyboardButton(text="🏁 Finalizados", callback_data="adminmatches:finished")],
                [InlineKeyboardButton(text="📚 Historial completo", callback_data="adminmatchhistory")],
                [InlineKeyboardButton(text="➕ Crear Tope", callback_data="admincreate")],
            ])
        )

    @dp.message(F.text == "👥 Usuarios")
    async def admin_users_menu(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        await show_users_page(message, "all", 0)

    async def show_users_page(target, status: str, offset: int = 0, answer_callback: bool = False) -> None:
        banned_only = True if status == "banned" else None
        users = await db.list_users(limit=8, offset=offset, banned_only=banned_only)
        total = await db.count_users(banned_only=banned_only)
        lines = ["👥 USUARIOS DEL BOT", f"Total: {total}", ""]
        rows = [
            [
                InlineKeyboardButton(text="👥 Todos", callback_data="adminusers:all:0"),
                InlineKeyboardButton(text="🚫 Baneados", callback_data="adminusers:banned:0"),
            ]
        ]
        if not users:
            lines.append("No hay usuarios en esta sección.")
        for user in users:
            display = user_value(user, "display_name") or user_value(user, "first_name") or "Sin nombre"
            username_value = user_value(user, "username")
            username = f"@{username_value}" if username_value else "Sin @usuario"
            is_banned = bool(user_value(user, "is_banned", False))
            state = "🚫 BANEADO" if is_banned else "🟢 Activo"
            lines.append(f"{display} · {state}\n{username} · ID: {user['telegram_id']}")
            rows.append([InlineKeyboardButton(
                text=f"{'🚫' if is_banned else '👤'} {str(display)[:25]} · {user['telegram_id']}",
                callback_data=f"adminuser:{user['telegram_id']}",
            )])
        nav = []
        if offset > 0:
            nav.append(InlineKeyboardButton(text="⬅️ Anterior", callback_data=f"adminusers:{status}:{max(0, offset - 8)}"))
        if offset + 8 < total:
            nav.append(InlineKeyboardButton(text="Siguiente ➡️", callback_data=f"adminusers:{status}:{offset + 8}"))
        if nav:
            rows.append(nav)
        rows.append([InlineKeyboardButton(text="⬅️ Volver al panel", callback_data="adminhome")])
        markup = InlineKeyboardMarkup(inline_keyboard=rows)
        text = "\n".join(lines)
        if isinstance(target, Message):
            await target.answer(text, reply_markup=markup)
        else:
            await edit_message_if_changed(target.message, text, reply_markup=markup)
            if answer_callback:
                await target.answer()

    @dp.callback_query(F.data.startswith("adminusers:"))
    async def admin_users_page_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        try:
            _, status, raw_offset = callback.data.split(":")
            offset = int(raw_offset)
            if status not in ("all", "banned") or offset < 0:
                raise ValueError
        except (ValueError, AttributeError):
            await callback.answer("Filtro no válido.", show_alert=True)
            return
        await show_users_page(callback, status, offset, answer_callback=True)

    @dp.callback_query(F.data.startswith("adminuser:"))
    async def admin_user_detail_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        try:
            user_id = int(callback.data.split(":", 1)[1])
        except (ValueError, AttributeError):
            await callback.answer("Usuario no válido.", show_alert=True)
            return
        user = await db.get_user(user_id)
        if not user:
            await callback.answer("Usuario no encontrado.", show_alert=True)
            return
        display = user_value(user, "display_name") or user_value(user, "first_name") or "Sin nombre"
        username_value = user_value(user, "username")
        username = f"@{username_value}" if username_value else "No configurado"
        banned = bool(user_value(user, "is_banned", False))
        rows = []
        if banned:
            rows.append([InlineKeyboardButton(text="♻️ Desbanear usuario", callback_data=f"adminuserunban:{user_id}")])
        else:
            rows.append([InlineKeyboardButton(text="🚫 Banear usuario", callback_data=f"adminuserban:{user_id}")])
        rows.append([InlineKeyboardButton(text="⬅️ Volver a usuarios", callback_data="adminusers:all:0")])
        await callback.message.edit_text(
            "👤 DETALLES DEL USUARIO\n\n"
            f"Nombre público: {display}\n"
            f"Nombre de Telegram: {user['first_name']}\n"
            f"Usuario: {username}\n"
            f"ID: {user_id}\n"
            f"Estado: {'🚫 BANEADO' if banned else '🟢 ACTIVO'}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )
        await callback.answer()

    @dp.callback_query(F.data.startswith("adminuserban:"))
    async def admin_user_ban_prompt(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        try:
            user_id = int(callback.data.split(":", 1)[1])
        except (ValueError, AttributeError):
            await callback.answer("Usuario no válido.", show_alert=True)
            return
        if user_id in settings.admin_ids:
            await callback.answer("No puedes banear a un administrador.", show_alert=True)
            return
        user = await db.get_user(user_id)
        if not user:
            await callback.answer("Usuario no encontrado.", show_alert=True)
            return
        display = user_value(user, "display_name") or user_value(user, "first_name") or str(user_id)
        await callback.message.edit_text(
            f"⚠️ ¿Confirmas banear a {display} (ID {user_id})?\n"
            "No podrá utilizar el bot público. Sus datos y saldo se conservarán.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🚫 Sí, banear", callback_data=f"adminuserbanconfirm:{user_id}")],
                [InlineKeyboardButton(text="Cancelar", callback_data=f"adminuser:{user_id}")],
            ]),
        )
        await callback.answer()

    @dp.callback_query(F.data.startswith("adminuserbanconfirm:"))
    async def admin_user_ban_confirm(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        try:
            user_id = int(callback.data.split(":", 1)[1])
        except (ValueError, AttributeError):
            await callback.answer("Usuario no válido.", show_alert=True)
            return
        if user_id in settings.admin_ids:
            await callback.answer("No puedes banear a un administrador.", show_alert=True)
            return
        changed = await db.set_user_banned(user_id, True)
        if not changed:
            await callback.answer("Usuario no encontrado.", show_alert=True)
            return
        await callback.message.edit_text(
            f"🚫 Usuario {user_id} baneado correctamente.\n"
            "Sus apuestas, saldo e historial se conservaron.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="👥 Volver a usuarios", callback_data="adminusers:all:0")],
                [InlineKeyboardButton(text="🏠 Panel", callback_data="adminhome")],
            ]),
        )
        await callback.answer("Usuario baneado.")

    @dp.callback_query(F.data.startswith("adminuserunban:"))
    async def admin_user_unban_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        try:
            user_id = int(callback.data.split(":", 1)[1])
        except (ValueError, AttributeError):
            await callback.answer("Usuario no válido.", show_alert=True)
            return
        changed = await db.set_user_banned(user_id, False)
        if not changed:
            await callback.answer("Usuario no encontrado.", show_alert=True)
            return
        await callback.message.edit_text(
            f"🟢 Usuario {user_id} desbaneado. Ya puede utilizar el bot público.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="👥 Volver a usuarios", callback_data="adminusers:all:0")],
                [InlineKeyboardButton(text="🏠 Panel", callback_data="adminhome")],
            ]),
        )
        await callback.answer("Usuario desbaneado.")

    @dp.message(Command("buscar_usuario"))
    async def admin_search_user(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        term = (message.text or "").partition(" ")[2].strip()
        if not term:
            await message.answer("Uso: /buscar_usuario ID, nombre o @usuario")
            return
        users = await db.search_users(term, limit=10)
        if not users:
            await message.answer("No encontré usuarios con ese dato.")
            return
        rows = []
        lines = [f"🔎 RESULTADOS DE BÚSQUEDA: {term}", ""]
        for user in users:
            display = user_value(user, "display_name") or user_value(user, "first_name") or "Sin nombre"
            state = "🚫 Baneado" if bool(user_value(user, "is_banned", False)) else "🟢 Activo"
            lines.append(f"{display} · {state} · ID: {user['telegram_id']}")
            rows.append([InlineKeyboardButton(
                text=f"{str(display)[:25]} · {user['telegram_id']}",
                callback_data=f"adminuser:{user['telegram_id']}",
            )])
        rows.append([InlineKeyboardButton(text="👥 Ver todos", callback_data="adminusers:all:0")])
        await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

    @dp.message(F.text == "🏆 Competencias")
    async def admin_competitions_menu(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        await message.answer(
            "🏆 GESTIÓN DE COMPETENCIAS",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📋 Ver competencias", callback_data="admincompetitions")],
                [InlineKeyboardButton(text="🏆 Historial de competencias", callback_data="admincomphistory")],
                [InlineKeyboardButton(text="➕ Crear competencia", callback_data="admincompcreate")],
            ])
        )

    @dp.message(F.text == "📊 Comisiones")
    async def admin_commissions_menu(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        totals = await db.get_admin_commissions()
        await message.answer(
            "📊 COMISIONES VIRTUALES\n"
            f"Total acumulado: {totals['total']} puntos\n"
            f"Parejas liquidadas: {totals['pairs']}"
        )

    @dp.message(F.text == "➕ Crear Tope")
    async def admin_create_from_menu(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        await start_match_wizard(message)

    @dp.message(F.text == "❔ Ayuda")
    async def admin_help(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        await message.answer(
            "❔ AYUDA ADMINISTRATIVA\n\n"
            "/panel — abrir el panel principal\n"
            "/nueva_competencia Nombre | Descripción | YYYY-MM-DD HH:MM inicio | YYYY-MM-DD HH:MM fin\n"
            "/estado_competencia ID | abierta/activa/finalizada/cancelada\n"
            "/registrar_gallo ID_TELEGRAM | Nombre | Descripción\n"
            "/inscribir_gallo ID_COMPETENCIA | ID_GALLO\n"
            "/nuevo_tope Gallo A vs Gallo B | País | Fecha y hora\n"
            "/iniciar_tope ID — iniciar un Tope\n"
            "/transmision ID | Plataforma | URL\n"
            "/resultado ID | Gallo ganador | Detalles (combates históricos)\n"
            "Para combates con robots por ID, usa el botón 🏁 Resultado del panel.\n"
            "/comisiones — consultar comisiones\n"
            "/metodos — gestionar métodos de pago\n"
            "/depositos — revisar solicitudes de depósito\n"
            "/retiros — revisar solicitudes de retiro\n"
            "/pagar_retiro ID | REFERENCIA — registrar transferencia ya realizada\n"
            "/historial_pagos ID_USUARIO o D123/R123 — consultar historial financiero\n"
            "/buscar_usuario ID, nombre o @usuario — buscar usuarios\n"
            "/cancelar — cancelar un proceso en curso"
        )

    @dp.message(Command("registrar_gallo", "registrar_robot"))
    async def admin_register_robot(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ Este comando es solo para administradores.")
            return
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|", 2)]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            await message.answer(
                "Formato:\n/registrar_gallo ID_TELEGRAM | Nombre del Gallo | Descripción"
            )
            return
        try:
            owner_id = int(parts[0])
        except ValueError:
            await message.answer("El ID de Telegram debe ser un número.")
            return
        owner = await db.get_user(owner_id)
        if not owner:
            await message.answer(
                "Ese usuario todavía no está registrado en GalloFight. "
                "Debe iniciar el bot público con /start antes de registrar su Gallo."
            )
            return
        description = parts[2] if len(parts) > 2 else ""
        result = await db.create_robot(parts[1], description, owner_id)
        if result == "duplicate":
            await message.answer("Ese usuario ya tiene un Gallo con ese nombre.")
            return
        await message.answer(
            f"✅ Gallo registrado correctamente.\n"
            f"Propietario: {owner['first_name'] or owner_id} (ID {owner_id})\n"
            f"Gallo: {parts[1]} (ID #{result})"
        )

    @dp.message(Command("inscribir_gallo", "inscribir_robot"))
    async def admin_enroll_robot(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ Este comando es solo para administradores.")
            return
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|")]
        if len(parts) != 2:
            await message.answer("Formato:\n/inscribir_gallo ID_COMPETENCIA | ID_GALLO")
            return
        try:
            competition_id, robot_id = (int(value.lstrip("#")) for value in parts)
        except ValueError:
            await message.answer("Los IDs de competencia y Gallo deben ser números.")
            return
        profile = await db.get_robot_profile(robot_id)
        if not profile:
            await message.answer(f"No existe el Gallo #{robot_id}.")
            return
        owner_id = profile["robot"]["owner_telegram_id"]
        outcome = await db.register_robot_for_competition(
            competition_id, robot_id, owner_id
        )
        messages = {
            "ok": f"✅ Gallo #{robot_id} inscrito en la competencia #{competition_id}.",
            "competition_not_found": "No existe esa competencia.",
            "registration_closed": "La competencia ya no acepta inscripciones.",
            "robot_not_found": "No se pudo verificar el propietario del Gallo.",
            "already_registered": "Ese Gallo ya está inscrito en esta competencia.",
        }
        await message.answer(messages[outcome])

    @dp.callback_query(F.data == "adminhome")
    async def admin_home_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        await show_admin_dashboard(callback, "Panel actualizado.")

    @dp.callback_query(F.data.startswith("adminmatches:"))
    async def admin_matches_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        status = callback.data.split(":", 1)[1]
        allowed = {"scheduled": "🗓 TOPES PROGRAMADOS", "live": "🔴 TOPES EN VIVO", "finished": "🏁 TOPES FINALIZADOS"}
        if status not in allowed:
            await callback.answer("Filtro no válido.", show_alert=True)
            return
        matches = await db.list_matches()
        selected = [item for item in matches if item["status"] == status]
        rows = []
        for item in selected[:35]:
            if status == "scheduled":
                action = InlineKeyboardButton(text=f"🔴 Iniciar #{item['id']} · {item['title'][:35]}", callback_data=f"adminlive:{item['id']}")
            elif status == "live":
                action = InlineKeyboardButton(text=f"🏁 Resultado #{item['id']} · {item['title'][:35]}", callback_data=f"adminres:{item['id']}")
            else:
                action = InlineKeyboardButton(text=f"#{item['id']} · {item['title'][:45]}", callback_data=f"adminmatchinfo:{item['id']}")
            rows.append([action])
        rows.append([InlineKeyboardButton(text="⬅️ Volver al panel", callback_data="adminhome")])
        body = [allowed[status], ""]
        if not selected:
            body.append("No hay Topes en esta sección.")
        else:
            for item in selected[:35]:
                body.append(f"#{item['id']} · {item['title']}\n🌎 {item['game']} · 📅 {item['scheduled_at']}")
        await callback.message.edit_text("\n".join(body), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        await callback.answer()

    @dp.callback_query(F.data == "adminmatchhistory")
    async def admin_match_history_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        matches = await db.list_matches(limit=1000, include_all=True)
        matches.sort(key=lambda item: (item["scheduled_at"], int(item["id"])), reverse=True)
        lines = ["📚 HISTORIAL DE TOPES", ""]
        if not matches:
            lines.append("Todavía no hay Topes registrados.")
        else:
            for item in matches:
                state = {"scheduled": "Programado", "live": "En vivo", "finished": "Finalizado", "cancelled": "Cancelado"}.get(item["status"], item["status"])
                lines.append(
                    f"🐓 {item['title']}\n"
                    f"Estado: {state} · 🌎 {item['game']}\n"
                    f"📅 {item['scheduled_at']}"
                )
        await edit_message_if_changed(
            callback.message, "\n\n".join(lines),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Volver al panel", callback_data="adminhome")]
            ]),
        )
        await callback.answer()

    @dp.callback_query(F.data == "admincomphistory")
    async def admin_competition_history_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        competitions = await db.list_competitions(include_all=True)
        lines = ["🏆 HISTORIAL DE COMPETENCIAS", ""]
        if not competitions:
            lines.append("Todavía no hay competencias registradas.")
        else:
            for item in competitions:
                state = {
                    "registration": "Inscripciones abiertas",
                    "active": "En curso",
                    "finished": "Finalizada",
                    "cancelled": "Cancelada",
                }.get(item["status"], item["status"])
                lines.append(
                    f"🏆 {item['name']}\n"
                    f"Estado: {state}\n"
                    f"📅 Inicio: {item['starts_at'] or 'Por anunciar'} · "
                    f"Fin: {item['ends_at'] or 'Por anunciar'}"
                )
        await edit_message_if_changed(
            callback.message, "\n\n".join(lines),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Volver al panel", callback_data="adminhome")]
            ]),
        )
        await callback.answer()

    @dp.callback_query(F.data == "admincompetitions")
    async def admin_competitions_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        competitions = await db.list_competitions(include_all=True)
        rows = []
        lines = ["🏆 COMPETENCIAS", ""]
        for item in competitions[:35]:
            state = {"registration": "Inscripciones", "active": "En curso", "finished": "Finalizada", "cancelled": "Cancelada"}.get(item["status"], item["status"])
            lines.append(f"#{item['id']} · {item['name']}\nEstado: {state} · Inicio: {item['starts_at'] or 'Por anunciar'}")
            rows.append([InlineKeyboardButton(text=f"#{item['id']} · {item['name'][:40]}", callback_data=f"admincompstatus:{item['id']}")])
        if not competitions:
            lines.append("Todavía no hay competencias.")
        rows.append([InlineKeyboardButton(text="⬅️ Volver al panel", callback_data="adminhome")])
        await callback.message.edit_text("\n\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        await callback.answer()

    @dp.callback_query(F.data == "admincompcreate")
    async def admin_competition_create_start(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        admin_competition_drafts[callback.from_user.id] = {"step": "name"}
        await callback.message.edit_text(
            "➕ CREAR COMPETENCIA\n\n1/4 · Escribe el nombre de la competencia.\n"
            "Ejemplo: Copa Nacional\n\nUsa /cancelar para salir.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="❌ Cancelar", callback_data="admincompcreatecancel")]
            ]),
        )
        await callback.answer()

    @dp.callback_query(F.data == "admincompcreatecancel")
    async def admin_competition_create_cancel(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        admin_competition_drafts.pop(callback.from_user.id, None)
        await callback.message.edit_text(
            "Creación de competencia cancelada.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Volver a competencias", callback_data="adminhome")]
            ]),
        )
        await callback.answer()

    @dp.message(F.text, lambda message: bool(message.from_user and message.from_user.id in admin_competition_drafts))
    async def admin_competition_create_steps(message: Message) -> None:
        if not is_admin(message) or not message.from_user:
            return
        draft = admin_competition_drafts.get(message.from_user.id)
        if not draft:
            return
        value = (message.text or "").strip()
        if value == "/cancelar":
            admin_competition_drafts.pop(message.from_user.id, None)
            await message.answer("Creación de competencia cancelada.")
            return
        if not value:
            await message.answer("El dato no puede estar vacío. Inténtalo de nuevo.")
            return
        step = draft["step"]
        if step == "name":
            draft["name"] = value
            draft["step"] = "description"
            await message.answer("2/4 · Escribe la descripción de la competencia.")
        elif step == "description":
            draft["description"] = value
            draft["step"] = "starts_at"
            await message.answer("3/4 · Escribe la fecha y hora de inicio (hora de Cuba).\nFormato obligatorio: 2026-12-20 18:00")
        elif step == "starts_at":
            parsed_start = parse_competition_datetime(value)
            if not parsed_start:
                await message.answer("Formato no válido. Escribe fecha y hora como 2026-12-20 18:00 (hora de Cuba).")
                return
            draft["starts_at"] = parsed_start.strftime("%Y-%m-%d %H:%M")
            draft["step"] = "ends_at"
            await message.answer("4/4 · Escribe la fecha y hora de finalización.\nFormato obligatorio: 2026-12-30 23:00")
        elif step == "ends_at":
            parsed_end = parse_competition_datetime(value)
            if not parsed_end:
                await message.answer("Formato no válido. Escribe fecha y hora como 2026-12-30 23:00 (hora de Cuba).")
                return
            parsed_start = parse_competition_datetime(draft["starts_at"])
            if parsed_end <= parsed_start:
                await message.answer("La fecha y hora de fin debe ser posterior al inicio. Vuelve a escribir la fecha y hora de finalización.")
                return
            draft["ends_at"] = parsed_end.strftime("%Y-%m-%d %H:%M")
            competition_id = await db.create_competition(
                draft["name"], draft["description"], draft["starts_at"],
                draft["ends_at"], message.from_user.id
            )
            admin_competition_drafts.pop(message.from_user.id, None)
            await message.answer(
                "✅ ¡Competencia creada correctamente!\n\n"
                f"🏆 {draft['name']}\n"
                f"Descripción: {draft['description']}\n"
                f"📅 Inicio: {draft['starts_at']}\n"
                f"📅 Fin: {draft['ends_at']}\n"
                f"ID: #{competition_id}\n\n"
                "Las inscripciones quedaron abiertas.",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🏆 Ver competencias", callback_data="admincompetitions")],
                    [InlineKeyboardButton(text="🏠 Panel", callback_data="adminhome")],
                ]),
            )

    @dp.callback_query(F.data.startswith("admincompstatus:"))
    async def admin_competition_status_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        competition_id = int(callback.data.split(":", 1)[1])
        competition = await db.get_competition(competition_id)
        if not competition:
            await callback.answer("Competencia no encontrada.", show_alert=True)
            return
        options = [
            ("📝 Abrir inscripciones", "registration"),
            ("🔴 Marcar en curso", "active"),
            ("🏁 Finalizar", "finished"),
            ("🚫 Cancelar", "cancelled"),
        ]
        rows = [[InlineKeyboardButton(text=label, callback_data=f"adminsetcomp:{competition_id}:{status}")] for label, status in options]
        rows.append([InlineKeyboardButton(text="⬅️ Volver", callback_data="admincompetitions")])
        await callback.message.edit_text(
            f"🏆 {competition['name']}\nEstado actual: {competition['status']}\n\nSelecciona el nuevo estado:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
        )
        await callback.answer()

    @dp.callback_query(F.data.startswith("adminsetcomp:"))
    async def admin_set_competition_status_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        _, raw_id, status = callback.data.split(":")
        allowed = {"registration", "active", "finished", "cancelled"}
        if status not in allowed:
            await callback.answer("Estado no válido.", show_alert=True)
            return
        saved = await db.set_competition_status(int(raw_id), status, callback.from_user.id)
        if not saved:
            await callback.answer("No se pudo actualizar la competencia.", show_alert=True)
            return
        await callback.message.edit_text("✅ Estado de la competencia actualizado.")
        await callback.answer("Actualizado.")

    @dp.callback_query(F.data.startswith("adminmatchinfo:"))
    async def admin_match_info_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        match_id = int(callback.data.split(":", 1)[1])
        match = await db.get_match_for_betting(match_id)
        if not match:
            await callback.answer("Tope no encontrado.", show_alert=True)
            return
        participant_lines = ""
        if user_value(match, "robot_a_id") and user_value(match, "robot_b_id"):
            robot_a = await db.get_robot_profile(int(user_value(match, "robot_a_id")))
            robot_b = await db.get_robot_profile(int(user_value(match, "robot_b_id")))
            if robot_a and robot_b:
                participant_lines = (
                    f"\nRobot A: #{user_value(match, 'robot_a_id')} · {robot_a['robot']['name']}"
                    f"\nRobot B: #{user_value(match, 'robot_b_id')} · {robot_b['robot']['name']}"
                )
        await callback.message.edit_text(
            f"🏁 {match['title']}\nPaís: {match['game']}\nEstado: {match['status']}"
            f"{participant_lines}"
        )
        await callback.answer()

    async def start_match_wizard(message: Message) -> None:
        admin_match_drafts[message.from_user.id] = {"step": "title"}
        await message.answer(
            "➕ CREAR TOPE\n\n1/4 · Escribe un título provisional con el formato Gallo Rojo vs Gallo Azul.\nSi eliges robots registrados en los siguientes pasos, sus nombres reemplazarán este título.\n\n/cancelar para salir"
        )

    @dp.callback_query(F.data == "admincreate")
    async def admin_create_match_start(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        admin_match_drafts[callback.from_user.id] = {"step": "title"}
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Cancelar", callback_data="admincreatecancel")]
        ])
        await callback.message.edit_text(
            "➕ CREAR Tope\n\nEscribe un título provisional: Gallo Rojo vs Gallo Azul.\nSi eliges robots registrados, se usarán automáticamente sus nombres.",
            reply_markup=kb
        )
        await callback.answer()
    
    
    @dp.callback_query(F.data == "admincreatecancel")
    async def admin_create_match_cancel(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        admin_match_drafts.pop(callback.from_user.id, None)
        await callback.message.edit_text("Creación de Tope cancelada.")
        await callback.answer()
    
    
    @dp.message(Command("cancelar"))
    async def cancel_admin_creation(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        if message.from_user:
            removed_match = admin_match_drafts.pop(message.from_user.id, None)
            removed_competition = admin_competition_drafts.pop(message.from_user.id, None)
            removed_payment_method = payment_method_drafts.pop(message.from_user.id, None)
            await message.answer(
                "Proceso cancelado." if removed_match or removed_competition or removed_payment_method
                else "No tienes ningún proceso en curso."
            )
    
    
    @dp.message(F.text, lambda message: bool(message.from_user and message.from_user.id in admin_match_drafts))
    async def admin_create_match_steps(message: Message) -> None:
        if not is_admin(message) or not message.from_user or message.from_user.id not in admin_match_drafts:
            return
        if not is_admin(message):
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
    
    
    async def show_match_robot_picker(callback: CallbackQuery, side: str) -> None:
        draft = admin_match_drafts.get(callback.from_user.id)
        if not draft:
            await callback.answer("No hay una creación de Tope pendiente.", show_alert=True)
            return
        if draft.get("competition_id") is not None:
            robots = await db.list_competition_robots(draft["competition_id"])
        else:
            robots = await db.list_robots()
        if side == "B":
            robots = [robot for robot in robots if int(robot["id"]) != int(draft["robot_a_id"])]
        rows = [
            [InlineKeyboardButton(
                text=f"🐓 #{robot['id']} · {str(robot['name'])[:35]}",
                callback_data=f"adminmatchrobot:{side}:{robot['id']}",
            )]
            for robot in robots[:40]
        ]
        if not robots:
            rows.append([InlineKeyboardButton(
                text="Continuar sin IDs (modo histórico)",
                callback_data="adminmatchlegacy",
            )])
        rows.append([InlineKeyboardButton(text="❌ Cancelar", callback_data="admincreatecancel")])
        label = "A" if side == "A" else "B"
        await callback.message.edit_text(
            f"🐓 Selecciona el robot {label} del combate.\n"
            "En competencias solo aparecen robots inscritos.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )

    async def finish_match_creation(callback: CallbackQuery, robot_a_id=None, robot_b_id=None) -> None:
        draft = admin_match_drafts.get(callback.from_user.id)
        if not draft:
            await callback.answer("No hay una creación de Tope pendiente.", show_alert=True)
            return
        title = draft["title"]
        if robot_a_id is not None and robot_b_id is not None:
            robot_a = await db.get_robot_profile(robot_a_id)
            robot_b = await db.get_robot_profile(robot_b_id)
            if not robot_a or not robot_b:
                await callback.answer("Uno de los robots ya no existe.", show_alert=True)
                return
            title = f"{robot_a['robot']['name']} vs {robot_b['robot']['name']}"
        competition_id = draft.get("competition_id")
        result = await db.create_match(
            title, draft["game"], draft["scheduled_at"], callback.from_user.id,
            competition_id, robot_a_id, robot_b_id,
        )
        if result in ("competition_not_found", "competition_inactive", "robot_not_found",
                      "robots_not_registered", "invalid_participants"):
            messages = {
                "competition_not_found": "La competencia ya no existe.",
                "competition_inactive": "La competencia ya no acepta Topes.",
                "robot_not_found": "Uno de los robots ya no existe.",
                "robots_not_registered": "Ambos robots deben estar inscritos en la competencia.",
                "invalid_participants": "Selecciona dos robots diferentes.",
            }
            await callback.answer(messages[result], show_alert=True)
            return
        admin_match_drafts.pop(callback.from_user.id, None)
        competition_note = "\n📌 Sin competencia asociada"
        if competition_id is not None:
            competition = await db.get_competition(competition_id)
            competition_note = f"\n🏆 Competencia: {competition['name']}" if competition else ""
        participants_note = (
            f"\n🐓 Robot A: #{robot_a_id}\n🐓 Robot B: #{robot_b_id}"
            if robot_a_id is not None else "\n⚠️ Combate histórico: sin IDs de participantes"
        )
        await callback.message.edit_text(
            f"✅ ¡Tope creado correctamente!\n\n"
            f"🐓 {title}\n🌎 País: {draft['game']}\n📅 Fecha: {draft['scheduled_at']}"
            f"{competition_note}{participants_note}\n\n"
            "El Tope ya aparece en la lista de Topes.",
            reply_markup=admin_keyboard(),
        )
        await callback.answer("Tope creado.")

    @dp.callback_query(F.data.startswith("adminmatchcomp:"))
    async def admin_finish_match_creation(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        draft = admin_match_drafts.get(callback.from_user.id)
        if not draft or draft.get("step") != "competition":
            await callback.answer("No hay una creación de Tope pendiente.", show_alert=True)
            return
        raw = callback.data.split(":", 1)[1]
        try:
            competition_id = None if raw == "none" else int(raw)
            if competition_id is not None and competition_id <= 0:
                raise ValueError
        except ValueError:
            await callback.answer("Competencia no válida.", show_alert=True)
            return
        draft["competition_id"] = competition_id
        draft["step"] = "robot_a"
        await show_match_robot_picker(callback, "A")
        await callback.answer()

    @dp.callback_query(F.data.startswith("adminmatchrobot:"))
    async def admin_select_match_robot(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        try:
            _, side, raw_id = callback.data.split(":")
            robot_id = int(raw_id)
            if side not in ("A", "B") or robot_id <= 0:
                raise ValueError
        except (ValueError, AttributeError):
            robot_id = None
            side = ""
        draft = admin_match_drafts.get(callback.from_user.id)
        expected = "robot_a" if side == "A" else "robot_b"
        if not robot_id or not draft or draft.get("step") != expected:
            await callback.answer("Selección no válida o proceso vencido.", show_alert=True)
            return
        if side == "A":
            draft["robot_a_id"] = robot_id
            draft["step"] = "robot_b"
            await show_match_robot_picker(callback, "B")
            await callback.answer("Robot A seleccionado.")
            return
        await finish_match_creation(callback, draft["robot_a_id"], robot_id)

    @dp.callback_query(F.data == "adminmatchlegacy")
    async def admin_create_legacy_match(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        draft = admin_match_drafts.get(callback.from_user.id)
        if not draft or draft.get("step") not in ("robot_a", "robot_b"):
            await callback.answer("No hay una creación pendiente.", show_alert=True)
            return
        await finish_match_creation(callback)

    @dp.callback_query(F.data.startswith("adminlive:"))
    async def admin_start_match(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        match_id = int(callback.data.split(":")[1])
        status, refunded = await db.set_match_live(match_id, callback.from_user.id)
        if status == "ok":
            match = await db.get_match_for_betting(match_id)
            await callback.message.edit_text(f"🔴 Tope iniciado: {match['title']}\nApuestas sin rival reembolsadas: {refunded}.")
        else:
            await callback.message.edit_text("No se pudo iniciar el Tope; quizá ya cambió de estado.")
        await callback.answer()
    
    
    @dp.callback_query(F.data.startswith("adminres:"))
    async def admin_choose_result(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        match_id = int(callback.data.split(":")[1])
        match = await db.get_match_for_betting(match_id)
        if not match:
            await callback.answer("Tope no encontrado.", show_alert=True)
            return
        if user_value(match, "robot_a_id") and user_value(match, "robot_b_id"):
            robot_a = await db.get_robot_profile(int(user_value(match, "robot_a_id")))
            robot_b = await db.get_robot_profile(int(user_value(match, "robot_b_id")))
            if not robot_a or not robot_b:
                await callback.answer("No se pudieron cargar los participantes.", show_alert=True)
                return
            labels = [f"#{user_value(match, 'robot_a_id')} · {robot_a['robot']['name']}", f"#{user_value(match, 'robot_b_id')} · {robot_b['robot']['name']}"]
        else:
            parts = re.split(r"\s+vs\.?\s+", match["title"], maxsplit=1, flags=re.IGNORECASE)
            if len(parts) != 2:
                await callback.answer("El título debe tener formato Gallo A vs Gallo B.", show_alert=True)
                return
            labels = [part.strip() for part in parts]
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"🏆 {labels[0]}", callback_data=f"adminwin:{match_id}:A")],
            [InlineKeyboardButton(text=f"🏆 {labels[1]}", callback_data=f"adminwin:{match_id}:B")],
            [InlineKeyboardButton(text="🤝 Empate", callback_data=f"adminwin:{match_id}:D")],
            [InlineKeyboardButton(text="🚫 Cancelar combate", callback_data=f"adminwin:{match_id}:C")],
        ])
        await callback.message.edit_text(f"Selecciona el resultado de:\n{match['title']}", reply_markup=kb)
        await callback.answer()
    
    
    @dp.callback_query(F.data.startswith("adminwin:"))
    async def admin_publish_result(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        _, raw_id, choice = callback.data.split(":")
        match_id = int(raw_id)
        match = await db.get_match_for_betting(match_id)
        if not match:
            await callback.answer("Tope no encontrado.", show_alert=True)
            return
        winner_robot_id = None
        if choice in ("D", "C"):
            winner = "Empate" if choice == "D" else "Cancelado"
        elif user_value(match, "robot_a_id") and user_value(match, "robot_b_id"):
            winner_robot_id = int(user_value(match, "robot_a_id") if choice == "A" else user_value(match, "robot_b_id"))
            profile = await db.get_robot_profile(winner_robot_id)
            if not profile:
                await callback.answer("No se encontró el robot ganador.", show_alert=True)
                return
            winner = profile["robot"]["name"]
        else:
            parts = re.split(r"\s+vs\.?\s+", match["title"], maxsplit=1, flags=re.IGNORECASE)
            if len(parts) != 2:
                await callback.answer("El título no permite identificar los participantes.", show_alert=True)
                return
            winner = parts[0 if choice == "A" else 1].strip()
        result = await db.publish_result(match_id, winner, "", callback.from_user.id, winner_robot_id)
        if result == "ok":
            await callback.message.edit_text(f"🏁 Resultado publicado.\n{match['title']}\nResultado: {winner}")
        else:
            await callback.message.edit_text(f"No se pudo publicar el resultado: {result}.")
        await callback.answer()
    
    
    @dp.callback_query(F.data == "admincomm")
    async def admin_commission_button(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        totals = await db.get_admin_commissions()
        await callback.message.edit_text(f"📊 Comisiones virtuales\nTotal: {totals['total']} puntos\nParejas liquidadas: {totals['pairs']}")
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
                "Formato:\n/nueva_competencia Nombre | Descripción | YYYY-MM-DD HH:MM inicio | YYYY-MM-DD HH:MM fin\n"
                "Ejemplo: /nueva_competencia Copa Nacional | Torneo virtual | 2026-12-20 18:00 | 2026-12-30 23:00"
            )
            return
        starts_at = parse_competition_datetime(parts[2])
        ends_at = parse_competition_datetime(parts[3])
        if not starts_at or not ends_at:
            await message.answer("Las fechas deben incluir hora y usar el formato YYYY-MM-DD HH:MM (hora de Cuba).")
            return
        if ends_at <= starts_at:
            await message.answer("La fecha y hora de fin debe ser posterior a la de inicio.")
            return
        parts[2] = starts_at.strftime("%Y-%m-%d %H:%M")
        parts[3] = ends_at.strftime("%Y-%m-%d %H:%M")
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
        elif outcome == "winner_robot_required":
            await message.answer("Este Tope usa participantes registrados por ID. Publica el resultado desde los botones de administración para evitar confundir Gallos con nombres iguales.")
        elif outcome == "invalid_match_title":
            await message.answer("El título del Tope debe tener el formato Gallo A vs Gallo B.")
        else:
            await message.answer(
                f"🏁 Resultado publicado para el Tope #{match_id}.\nGanador: {parts[1]}"
            )
    

    payment_method_drafts: dict[int, dict[str, str]] = {}

    async def show_payment_methods(target, edit: bool = False) -> None:
        methods = await db.list_payment_methods()
        lines = ["💳 MÉTODOS DE PAGO", ""]
        rows = [[InlineKeyboardButton(text="➕ Agregar método", callback_data="paymethod:add")]]
        if not methods:
            lines.append("Todavía no has agregado métodos.")
        for item in methods:
            active = bool(item["is_active"])
            lines.append(
                f"#{item['id']} · {item['name']}\n"
                f"Tipo: {item['kind']} · Moneda: {item['currency']}\n"
                f"Estado: {'🟢 Activo' if active else '⚪ Inactivo'}"
            )
            rows.append([
                InlineKeyboardButton(
                    text=f"ℹ️ {item['name'][:18]} · {item['currency']}",
                    callback_data=f"paymethod:view:{item['id']}",
                ),
                InlineKeyboardButton(
                    text="🔴 Desactivar" if active else "🟢 Activar",
                    callback_data=f"paymethod:toggle:{item['id']}:{'0' if active else '1'}",
                ),
            ])
        rows.append([InlineKeyboardButton(text="🔄 Actualizar", callback_data="paymethod:list")])
        markup = InlineKeyboardMarkup(inline_keyboard=rows)
        text_value = "\n\n".join(lines)
        if edit and hasattr(target, "message"):
            await edit_message_if_changed(target.message, text_value, reply_markup=markup)
        elif edit:
            await edit_message_if_changed(target, text_value, reply_markup=markup)
        else:
            await target.answer(text_value, reply_markup=markup)

    async def ask_payment_method_field(message: Message, admin_id: int, field: str, prompt: str) -> None:
        payment_method_drafts[admin_id]["step"] = field
        await message.answer(prompt + "\n\nEscribe /cancelar para abandonar el registro.")


    @dp.message(Command("destinos_cobro"))
    @dp.message(F.text == "🏦 Destinos de cobro")
    async def admin_payout_destinations(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        items = await db.list_payout_destinations_for_admin(50)
        if not items:
            await message.answer("No hay destinos de cobro registrados.")
            return
        rows = []
        for item in items:
            owner = item.get("display_name") or item.get("first_name") or f"Usuario {item['user_id']}"
            rows.append([InlineKeyboardButton(
                text=f"#{item['id']} · {owner[:18]} · {item['kind']} · {item['currency']}",
                callback_data=f"adminpayout:view:{item['id']}",
            )])
        await message.answer(
            "🏦 DESTINOS DE COBRO\nSelecciona un registro para consultar sus datos completos. "
            "Esta información solo se muestra en el chat privado de administradores.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )

    async def show_payment_center(target, edit: bool = False) -> None:
        deposits = await db.list_deposit_requests(limit=100)
        payouts = await db.list_payout_requests(limit=100)
        deposit_counts = {
            status: sum(1 for item in deposits if item["status"] == status)
            for status in ("pending_review", "verified", "rejected")
        }
        payout_counts = {
            status: sum(1 for item in payouts if item["status"] == status)
            for status in ("pending_review", "approved", "paid", "rejected", "cancelled")
        }
        pending_deposits = deposit_counts["pending_review"]
        pending_payouts = payout_counts["pending_review"]
        approved_payouts = payout_counts["approved"]
        rows = [
            [InlineKeyboardButton(text=f"📥 Revisar depósitos ({pending_deposits})", callback_data="adminpayments:deposits")],
            [InlineKeyboardButton(text=f"💸 Revisar retiros ({pending_payouts})", callback_data="adminwithdraw:list")],
            [InlineKeyboardButton(text=f"🏦 Pagos aprobados por completar ({approved_payouts})", callback_data="adminwithdraw:list")],
            [InlineKeyboardButton(text="🔄 Actualizar", callback_data="adminpayments")],
            [InlineKeyboardButton(text="⬅️ Volver al panel", callback_data="adminhome")],
        ]
        body = "\n".join([
            "📈 CENTRO DE CONTROL DE PAGOS",
            "━━━━━━━━━━━━━━━━━━━━",
            "DEPÓSITOS",
            f"🟡 Pendientes de revisión: {pending_deposits}",
            f"🟢 Verificados: {deposit_counts['verified']}",
            f"🔴 Rechazados: {deposit_counts['rejected']}",
            "",
            "RETIROS",
            f"🟡 Pendientes de revisión: {pending_payouts}",
            f"🔵 Aprobados · falta pagar: {approved_payouts}",
            f"🟢 Pagados: {payout_counts['paid']}",
            f"🔴 Rechazados: {payout_counts['rejected']}",
            f"⚪ Cancelados: {payout_counts['cancelled']}",
            "",
            "Las transferencias se ejecutan externamente; este panel registra su revisión y estado.",
        ])
        markup = InlineKeyboardMarkup(inline_keyboard=rows)
        if edit:
            await edit_message_if_changed(target.message, body, reply_markup=markup)
        else:
            await target.answer(body, reply_markup=markup)

    @dp.message(F.text == "📈 Centro de pagos")
    async def admin_payment_center_message(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        await show_payment_center(message)

    @dp.callback_query(F.data == "adminpayments")
    async def admin_payment_center_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        await show_payment_center(callback, edit=True)
        await callback.answer()

    @dp.callback_query(F.data == "adminpayments:deposits")
    async def admin_payment_center_deposits(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        items = await db.list_deposit_requests(status="pending_review", limit=50)
        rows = [[InlineKeyboardButton(
            text=f"#{item['id']} · {int(item['amount_minor']) / 100:.2f} {item['currency']}",
            callback_data=f"depositreview:view:{item['id']}",
        )] for item in items]
        rows.append([InlineKeyboardButton(text="⬅️ Volver al centro de pagos", callback_data="adminpayments")])
        body = "📥 DEPÓSITOS PENDIENTES\n━━━━━━━━━━━━━━━━━━━━"
        if not items:
            body += "\nNo hay depósitos pendientes de revisión."
        await edit_message_if_changed(
            callback.message, body,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )
        await callback.answer()

    async def show_payout_requests(target, edit: bool = False) -> None:
        requests = await db.list_payout_requests(status="pending_review", limit=50)
        approved = await db.list_payout_requests(status="approved", limit=50)
        items = sorted([*requests, *approved], key=lambda row: int(row["id"]), reverse=True)
        lines = ["💸 GESTIÓN DE RETIROS", "━━━━━━━━━━━━━━━━━━━━", "Revisa las solicitudes y registra el pago solo después de transferirlo.", ""]
        rows = []
        if not items:
            lines.append("📭 No hay retiros pendientes de revisión ni pagos aprobados por completar.")
        for item in items:
            amount = int(item["amount_minor"])
            state = "🟡 Pendiente de revisión" if item["status"] == "pending_review" else "🔵 Aprobada · pendiente de pago"
            lines.append(
                f"#{item['id']} · Usuario {item['user_id']}\n"
                f"{amount // 100}.{amount % 100:02d} {item['currency']} · {state}"
            )
            rows.append([InlineKeyboardButton(
                text=f"🔎 #{item['id']} · {amount // 100}.{amount % 100:02d} {item['currency']} · {'Revisar' if item['status'] == 'pending_review' else 'Registrar pago'}",
                callback_data=f"adminwithdraw:view:{item['id']}",
            )])
        rows.append([InlineKeyboardButton(text="🔄 Actualizar", callback_data="adminwithdraw:list")])
        rows.append([InlineKeyboardButton(text="⬅️ Volver al panel", callback_data="adminhome")])
        body = "\n".join(lines)
        if edit:
            await edit_message_if_changed(target.message if hasattr(target, "message") else target, body, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        else:
            await target.answer(body, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

    @dp.message(Command("retiros"))
    @dp.message(F.text == "💸 Retiros")
    async def admin_withdrawals(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        await show_payout_requests(message)

    @dp.callback_query(F.data == "adminwithdraw:list")
    async def admin_withdrawals_refresh(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        await show_payout_requests(callback, edit=True)
        await callback.answer()

    @dp.callback_query(F.data.startswith("adminwithdraw:view:"))
    async def admin_withdrawal_detail(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        raw_id = callback.data.rsplit(":", 1)[-1] if callback.data else ""
        if not raw_id.isascii() or not raw_id.isdecimal() or not 1 <= int(raw_id) <= 2_147_483_647:
            await callback.answer("Solicitud no válida.", show_alert=True)
            return
        request_id = int(raw_id)
        item = await db.get_payout_request_for_admin(request_id, callback.from_user.id)
        if not item:
            await callback.answer("Solicitud no encontrada.", show_alert=True)
            return
        snapshot = item["destination_snapshot"]
        details = snapshot["details"]
        if snapshot["kind"] == "zelle":
            destination = f"Zelle: {details['zelle_contact']}"
        else:
            destination = f"Banco: {details['bank_name']}\nCuenta: {details['account_number']}"
        amount = int(item["amount_minor"])
        state = item["status"]
        lines = [
            f"💸 DETALLE DEL RETIRO #{request_id}",
            "━━━━━━━━━━━━━━━━━━━━",
            f"Usuario Telegram: {item['user_id']}",
            f"Importe solicitado: {amount // 100}.{amount % 100:02d} {item['currency']}",
            f"Estado: {'🟡 Pendiente de revisión' if state == 'pending_review' else '🔵 Aprobado · falta pagar' if state == 'approved' else state}",
            "",
            f"Titular: {snapshot['holder_name']}",
            destination,
            f"Fecha de solicitud: {item.get('requested_at') or 'No disponible'}",
        ]
        if item.get("review_note"):
            lines.append(f"Nota: {item['review_note']}")
        if item.get("payment_reference"):
            lines.append(f"Referencia externa: {item['payment_reference']}")
        rows = []
        if state == "pending_review":
            rows.extend([
                [InlineKeyboardButton(text="✅ Aprobar", callback_data=f"adminwithdraw:set:{request_id}:approved")],
                [InlineKeyboardButton(text="❌ Rechazar y liberar saldo", callback_data=f"adminwithdraw:set:{request_id}:rejected")],
            ])
        elif state == "approved":
            lines.append("\n⚠️ Primero realiza la transferencia fuera del bot. Después registra el comprobante de referencia con:\n"
                         f"/pagar_retiro {request_id} | REFERENCIA_EXTERNA")
        rows.append([InlineKeyboardButton(text="⬅️ Volver a retiros", callback_data="adminwithdraw:list")])
        await edit_message_if_changed(
            callback.message, "\n".join(lines),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )
        await callback.answer("Consulta registrada en auditoría.")

    @dp.callback_query(F.data.startswith("adminwithdraw:set:"))
    async def admin_withdrawal_review(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        try:
            _, _, raw_id, action = callback.data.split(":")
            request_id = int(raw_id)
        except (ValueError, AttributeError):
            await callback.answer("Solicitud no válida.", show_alert=True)
            return
        if action not in {"approved", "rejected"}:
            await callback.answer("Acción no válida.", show_alert=True)
            return
        changed = await db.review_payout_request(request_id, callback.from_user.id, action)
        if not changed:
            await callback.answer("La solicitud cambió de estado o no se pudo actualizar.", show_alert=True)
            return
        message = (
            f"✅ RETIRO #{request_id} APROBADO\n\nRealiza la transferencia externamente. Después registra la referencia con /pagar_retiro."
            if action == "approved"
            else f"❌ RETIRO #{request_id} RECHAZADO\n\nEl importe reservado fue liberado y vuelve a estar disponible."
        )
        await edit_message_if_changed(
            callback.message, message,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📥 Ver retiros", callback_data="adminwithdraw:list")]
            ]),
        )
        await callback.answer("Estado actualizado.")

    @dp.message(Command("pagar_retiro"))
    async def admin_mark_withdrawal_paid(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        raw = (message.text or "").partition(" ")[2].strip()
        parts = [part.strip() for part in raw.split("|", 1)]
        if len(parts) != 2 or not parts[0].isascii() or not parts[0].isdecimal() or not parts[1]:
            await message.answer("Formato: /pagar_retiro ID_SOLICITUD | REFERENCIA_EXTERNA\nUsa este comando solo después de completar la transferencia.")
            return
        request_id = int(parts[0])
        if not 1 <= request_id <= 2_147_483_647 or len(parts[1]) > 200:
            await message.answer("ID o referencia no válidos.")
            return
        changed = await db.review_payout_request(
            request_id, message.from_user.id, "paid",
            payment_reference=parts[1],
        )
        if not changed:
            await message.answer("No se registró el pago. Comprueba que la solicitud esté aprobada, pendiente de pago y que la referencia sea válida.")
            return
        await message.answer(
            f"✅ Retiro #{request_id} marcado como pagado. La referencia externa quedó registrada."
        )

    @dp.callback_query(F.data.startswith("adminpayout:view:"))
    async def admin_view_payout_destination(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("⛔ No autorizado.", show_alert=True)
            return
        if not callback.data or not callback.message:
            await callback.answer()
            return
        raw_id = callback.data.rsplit(":", 1)[-1]
        if not raw_id.isascii() or not raw_id.isdecimal() or not 1 <= int(raw_id) <= 2_147_483_647:
            await callback.answer("Destino no válido.", show_alert=True)
            return
        item = await db.get_payout_destination_for_admin(int(raw_id))
        if not item:
            await callback.answer("No se encontró el destino activo.", show_alert=True)
            return
        await db.audit_payout_destination_access(callback.from_user.id, int(raw_id))
        owner = item.get("display_name") or item.get("first_name") or "Usuario"
        details = item["details"]
        if item["kind"] == "zelle":
            destination = f"Contacto Zelle: {details['zelle_contact']}"
        else:
            destination = f"Banco: {details['bank_name']}\nNúmero de cuenta: {details['account_number']}"
        await callback.message.answer(
            "🔐 DATOS DE COBRO — SOLO ADMINISTRACIÓN\n"
            f"Registro: #{item['id']}\nUsuario: {owner} (ID {item['user_id']})\n"
            f"Titular: {item['holder_name']}\nMoneda: {item['currency']}\n{destination}\n\n"
            "Usa estos datos únicamente para una operación autorizada. "
            "No se ha creado ni pagado ningún retiro.",
        )
        await callback.answer("Datos mostrados en el chat privado.")

    @dp.message(Command("metodos"))
    @dp.message(F.text == "💳 Métodos de pago")
    async def admin_payment_methods(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        await show_payment_methods(message)

    @dp.callback_query(F.data == "paymethod:list")
    async def payment_methods_refresh(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        await show_payment_methods(callback, edit=True)
        await callback.answer()

    @dp.callback_query(F.data.startswith("paymethod:view:"))
    async def payment_method_view(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        try:
            method_id = int(callback.data.rsplit(":", 1)[-1])
        except (ValueError, AttributeError):
            await callback.answer("Método no válido.", show_alert=True)
            return
        methods = await db.list_payment_methods()
        item = next((method for method in methods if int(method["id"]) == method_id), None)
        if not item:
            await callback.answer("No existe ese método.", show_alert=True)
            return
        details = (
            f"💳 MÉTODO #{item['id']} · {item['name']}\n\n"
            f"Tipo: {item['kind']}\nMoneda: {item['currency']}\n"
            f"Estado: {'Activo' if item['is_active'] else 'Inactivo'}\n"
            f"Instrucciones: {item['instructions']}\n"
            f"Titular: {item['recipient_label'] or 'No indicado'}\n"
            f"Datos del destinatario: {item['recipient_details'] or 'No indicados'}"
        )
        await edit_message_if_changed(
            callback.message, details,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Volver a métodos", callback_data="paymethod:list")]
            ]),
        )
        await callback.answer()

    @dp.callback_query(F.data.startswith("paymethod:toggle:"))
    async def payment_method_toggle(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        try:
            _, _, raw_id, raw_active = callback.data.split(":")
            method_id, active = int(raw_id), raw_active == "1"
        except (ValueError, AttributeError):
            await callback.answer("Datos no válidos.", show_alert=True)
            return
        changed = await db.set_payment_method_active(method_id, active, callback.from_user.id)
        if not changed:
            await callback.answer("No existe ese método.", show_alert=True)
            return
        await show_payment_methods(callback, edit=True)
        await callback.answer("Método activado." if active else "Método desactivado.")

    @dp.callback_query(F.data == "paymethod:add")
    async def payment_method_add_start(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        admin_id = callback.from_user.id
        # Evita que otro asistente administrativo intercepte el siguiente mensaje.
        admin_match_drafts.pop(admin_id, None)
        admin_competition_drafts.pop(admin_id, None)
        payment_method_drafts[admin_id] = {"step": "name"}
        await callback.message.answer(
            "➕ NUEVO MÉTODO DE PAGO\n\n"
            "Paso 1 de 6: escribe un nombre corto para identificarlo.\n"
            "Ejemplo: Transferencia Banco Popular"
        )
        await callback.answer()

    @dp.callback_query(F.data.startswith("paymethod:kind:"))
    async def payment_method_choose_kind(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        draft = payment_method_drafts.get(callback.from_user.id)
        kind = callback.data.rsplit(":", 1)[-1]
        if not draft or draft.get("step") != "kind" or kind not in {"transferencia", "tarjeta", "billetera", "zelle", "otro"}:
            await callback.answer("Este registro expiró. Inicia de nuevo.", show_alert=True)
            return
        draft["kind"] = kind
        draft["step"] = "currency"
        await callback.message.answer(
            "Paso 3 de 6: selecciona la moneda:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="USD · Dólar", callback_data="paymethod:currency:USD")],
                [InlineKeyboardButton(text="DOP · Peso dominicano", callback_data="paymethod:currency:DOP")],
                [InlineKeyboardButton(text="CUP · Peso cubano", callback_data="paymethod:currency:CUP")],
            ])
        )
        await callback.answer()

    @dp.callback_query(F.data.startswith("paymethod:currency:"))
    async def payment_method_choose_currency(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        draft = payment_method_drafts.get(callback.from_user.id)
        currency = callback.data.rsplit(":", 1)[-1]
        if not draft or draft.get("step") != "currency" or currency not in {"USD", "DOP", "CUP"}:
            await callback.answer("Este registro expiró. Inicia de nuevo.", show_alert=True)
            return
        draft["currency"] = currency
        draft["step"] = "instructions"
        await callback.message.answer(
            "Paso 4 de 6: escribe las instrucciones que verá el usuario para realizar el pago. "
            "No incluyas números de tarjetas, cuentas ni credenciales aquí; esos datos se solicitan cifrados en el paso 6."
        )
        await callback.answer()

    @dp.message(Command("metodo_add"))
    async def admin_add_payment_method_legacy(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        await message.answer(
            "Para evitar errores, ahora se registra desde el asistente: pulsa «💳 Métodos de pago» "
            "y después «Agregar método»."
        )

    @dp.message(Command("metodo_estado"))
    async def admin_toggle_payment_method_legacy(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        await message.answer("Usa «💳 Métodos de pago» y pulsa Activar o Desactivar junto al método.")

    @dp.message(F.text)
    async def payment_method_wizard_text(message: Message) -> None:
        if not is_admin(message) or not message.from_user:
            return
        admin_id = message.from_user.id
        draft = payment_method_drafts.get(admin_id)
        if not draft:
            return
        value = (message.text or "").strip()
        if value == "/cancelar":
            payment_method_drafts.pop(admin_id, None)
            await message.answer("Registro de método cancelado.")
            return
        step = draft.get("step", "name")
        limits = {"name": 100, "instructions": 2000, "recipient_label": 120, "recipient_details": 2000}
        if step in limits and (not value or len(value) > limits[step]):
            await message.answer(f"El dato es obligatorio y no puede superar {limits[step]} caracteres. Inténtalo otra vez.")
            return
        if step == "name":
            draft["name"] = value
            draft["step"] = "kind"
            await message.answer(
                "Paso 2 de 6: selecciona el tipo de método:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🏦 Transferencia", callback_data="paymethod:kind:transferencia")],
                    [InlineKeyboardButton(text="💳 Tarjeta", callback_data="paymethod:kind:tarjeta")],
                    [InlineKeyboardButton(text="👛 Billetera", callback_data="paymethod:kind:billetera")],
                    [InlineKeyboardButton(text="💵 Zelle", callback_data="paymethod:kind:zelle")],
                    [InlineKeyboardButton(text="➕ Otro", callback_data="paymethod:kind:otro")],
                ])
            )
        elif step == "instructions":
            draft["instructions"] = value
            draft["step"] = "recipient_label"
            await message.answer("Paso 5 de 6: escribe el nombre del titular o destinatario (máximo 120 caracteres).")
        elif step == "recipient_label":
            draft["recipient_label"] = value
            draft["step"] = "recipient_details"
            await message.answer(
                "Paso 6 de 6: introduce el número de cuenta o tarjeta receptora, o el correo/teléfono asociado a Zelle. Estos datos se guardarán cifrados. Nunca introduzcas CVV, PIN, contraseña ni códigos de autenticación."
            )
        elif step == "recipient_details":
            draft["recipient_details"] = value
            try:
                ident = await db.create_payment_method(
                    draft["name"], draft["kind"], draft["currency"], draft["instructions"],
                    draft["recipient_label"], draft["recipient_details"], admin_id,
                )
            except (ValueError, TypeError) as exc:
                payment_method_drafts.pop(admin_id, None)
                await message.answer(f"No se pudo guardar el método: {exc}")
                return
            payment_method_drafts.pop(admin_id, None)
            await message.answer(
                f"✅ Método #{ident} creado y activado.\n"
                f"Nombre: {draft['name']}\nTipo: {draft['kind']}\nMoneda: {draft['currency']}\n\n"
                "Recuerda que registrar un método no verifica automáticamente los pagos."
            )
            await show_payment_methods(message)


    @dp.message(Command("historial_pagos"))
    async def admin_financial_history_search(message: Message) -> None:
        if not is_admin(message): await message.answer("⛔ No autorizado."); return
        query = (message.text or "").partition(" ")[2].strip()
        if not query:
            await message.answer("Formato: /historial_pagos ID_USUARIO\nTambién puedes consultar una solicitud: D123 (depósito) o R123 (retiro)."); return
        items = await db.search_financial_history(query, limit=10)
        if not items: await message.answer("No se encontraron operaciones para esa búsqueda."); return
        lines = ["🔐 HISTORIAL FINANCIERO · ADMIN", "━━━━━━━━━━━━━━━━━━━━"]
        for item in items:
            kind = "Depósito" if item["kind"] == "deposit" else "Retiro"
            ident = f"D{item['id']}" if item["kind"] == "deposit" else f"R{item['id']}"
            amount = int(item["amount_minor"]); date = item.get("created_at") or item.get("requested_at") or "Fecha no disponible"
            lines.append(f"{ident} · Usuario {item['user_id']} · {kind}\n{amount // 100}.{amount % 100:02d} {item['currency']} · {item['status']}\n{str(date)[:16]}")
        lines.append("La búsqueda no muestra datos bancarios ni destinos cifrados.")
        await message.answer("\n".join(lines))


    @dp.message(Command("depositos"))
    @dp.message(F.text == "💵 Depósitos")
    async def admin_deposit_requests(message: Message) -> None:
        if not is_admin(message):
            await message.answer("⛔ No autorizado.")
            return
        requests = await db.list_deposit_requests(status="pending_review", limit=30)
        if not requests:
            await message.answer("No hay solicitudes de depósito pendientes.")
            return
        await message.answer(
            "💵 REVISIÓN DE DEPÓSITOS\n━━━━━━━━━━━━━━━━━━━━\n"
            "Selecciona una solicitud para comprobarla. Verifica la entrada directamente en la cuenta receptora.\n\n"
            "⚠️ No apruebes basándote únicamente en una referencia o captura.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text=f"#{item['id']} · {item.get('display_name') or item.get('first_name') or item['user_id']} · "
                         f"{int(item['amount_minor']) // 100}.{int(item['amount_minor']) % 100:02d} {item['currency']}",
                    callback_data=f"depositreview:view:{item['id']}",
                )]
                for item in requests
            ]),
        )

    @dp.callback_query(F.data.startswith("depositreview:view:"))
    async def admin_deposit_detail(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        try:
            request_id = int(callback.data.rsplit(":", 1)[-1])
        except (ValueError, AttributeError):
            await callback.answer("Solicitud no válida.", show_alert=True)
            return
        requests = await db.list_deposit_requests(status="pending_review", limit=100)
        item = next((row for row in requests if int(row["id"]) == request_id), None)
        if not item:
            await callback.answer("La solicitud ya fue revisada o no existe.", show_alert=True)
            return
        username = f"@{item['username']}" if item.get("username") else "Sin username"
        amount = f"{int(item['amount_minor']) // 100}.{int(item['amount_minor']) % 100:02d}"
        detail = (
            f"💵 SOLICITUD #{request_id}\n\n"
            f"Usuario: {item.get('display_name') or item.get('first_name') or item['user_id']}\n"
            f"ID Telegram: {item['user_id']} · {username}\n"
            f"Método: {item.get('method_name') or 'No disponible'}\n"
            f"Importe declarado: {amount} {item['currency']}\n"
            f"Referencia: {item.get('reference') or 'No indicada'}\n"
            f"Fecha: {item.get('created_at') or 'No disponible'}\n\n"
            "Comprueba la entrada directamente en la cuenta receptora. "
            "La referencia o una captura no sustituyen la verificación bancaria. "
            "Esta acción no acredita créditos."
        )
        await edit_message_if_changed(
            callback.message, detail,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✅ Marcar como verificado", callback_data=f"depositreview:set:{request_id}:verified")],
                [InlineKeyboardButton(text="❌ Rechazar solicitud", callback_data=f"depositreview:set:{request_id}:rejected")],
                [InlineKeyboardButton(text="⬅️ Volver", callback_data="depositreview:list")],
            ]),
        )
        await callback.answer()

    @dp.callback_query(F.data == "depositreview:list")
    async def admin_deposit_list_callback(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        requests = await db.list_deposit_requests(status="pending_review", limit=30)
        if not requests:
            await edit_message_if_changed(callback.message, "No hay solicitudes de depósito pendientes.")
        else:
            rows = [[InlineKeyboardButton(
                text=f"#{item['id']} · {item.get('display_name') or item.get('first_name') or item['user_id']} · "
                     f"{int(item['amount_minor']) // 100}.{int(item['amount_minor']) % 100:02d} {item['currency']}",
                callback_data=f"depositreview:view:{item['id']}",
            )] for item in requests]
            await edit_message_if_changed(
                callback.message, "💵 SOLICITUDES PENDIENTES",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            )
        await callback.answer()

    @dp.callback_query(F.data.startswith("depositreview:set:"))
    async def admin_deposit_review(callback: CallbackQuery) -> None:
        if not is_admin_callback(callback):
            await callback.answer("No autorizado.", show_alert=True)
            return
        try:
            _, _, raw_id, status = callback.data.split(":")
            request_id = int(raw_id)
        except (ValueError, AttributeError):
            await callback.answer("Solicitud no válida.", show_alert=True)
            return
        if status not in {"verified", "rejected"}:
            await callback.answer("Acción no válida.", show_alert=True)
            return
        changed = await db.review_deposit_request(request_id, status, callback.from_user.id)
        if not changed:
            await callback.answer("La solicitud ya fue revisada o no existe.", show_alert=True)
            return
        label = "marcada como verificada" if status == "verified" else "rechazada"
        await edit_message_if_changed(
            callback.message,
            f"Solicitud #{request_id} {label}.\n"
            "No se modificó ningún saldo ni se acreditaron créditos. "
            "La revisión contable y la billetera multimoneda son una fase separada.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📥 Ver pendientes", callback_data="depositreview:list")]
            ]),
        )
        await callback.answer("Revisión guardada.")

    logger.info("Bot administrativo iniciado.")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
