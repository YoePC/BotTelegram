import asyncio
import logging
import re
from decimal import Decimal, InvalidOperation

from aiogram import Bot, Dispatcher, BaseMiddleware
from aiogram.filters import Command
from aiogram.types import (KeyboardButton, Message, ReplyKeyboardMarkup, InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery)
from aiogram import F

from bot.config import load_settings
from bot.database import Database
from bot.appwrite_database import AppwriteDatabase
from bot.appwrite_client import create_appwrite_store
from bot.convex_database import ConvexDatabase
from bot.betting_time import is_betting_time_open

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("gallofight")


# Rangos Unicode habituales de emoji, incluidos pictogramas, banderas y
# selectores de presentación. Se aplica solo a mensajes entrantes del cliente.
EMOJI_PATTERN = re.compile(
    "["
    "\\U0001F1E6-\\U0001F1FF"
    "\\U0001F300-\\U0001FAFF"
    "\\U00002600-\\U000027BF"
    "\\U00002300-\\U000023FF"
    "\\U0000200D"
    "\\U0000FE0F"
    "]"
)


def contains_emoji(value: str) -> bool:
    """Indica si el texto contiene pictogramas emoji."""
    return bool(EMOJI_PATTERN.search(value))


PUBLIC_MENU_BUTTONS = frozenset({
    "🏆 Competencias",
    "🐓 Topes",
    "📺 Transmisiones",
    "🏁 Resultados",
    "🐓 Mis Gallos",
    "👤 Mi perfil",
    "📊 Clasificación",
    "🏅 Ranking general",
    "💰 Mi saldo",
    "💳 Comprar créditos",
    "🎟 Mis apuestas",
    "📜 Historial de apuestas",
    "ℹ️ Ayuda",
})


def is_public_menu_button(value: str) -> bool:
    """Reconoce el texto exacto enviado por los botones del menú público."""
    return value in PUBLIC_MENU_BUTTONS


def parse_positive_callback_int(raw: str, maximum: int = 2_147_483_647) -> int | None:
    """Valida enteros positivos recibidos en callback_data de Telegram."""
    if not raw.isascii() or not raw.isdecimal():
        return None
    value = int(raw)
    return value if 1 <= value <= maximum else None


class PublicInputGuard(BaseMiddleware):
    """Bloquea archivos y contenido multimedia; solo acepta texto sin emoji."""

    async def __call__(self, handler, event: Message, data: dict):
        if event.content_type != "text":
            await event.answer(
                "⛔ Este bot solo acepta mensajes de texto. "
                "No envíes stickers, fotos, videos ni archivos."
            )
            return None
        text = event.text or ""
        # Los botones ReplyKeyboard envían su etiqueta como un mensaje de texto.
        # Se permiten únicamente las etiquetas exactas del menú; otros textos
        # escritos por el usuario siguen sujetos al bloqueo de emojis.
        if contains_emoji(text) and not is_public_menu_button(text):
            await event.answer("⛔ No se permiten emojis. Envía el texto sin símbolos emoji.")
            return None
        return await handler(event, data)


class BannedUserGuard(BaseMiddleware):
    """Impide que usuarios bloqueados utilicen mensajes o botones del bot público."""

    def __init__(self, db):
        self.db = db

    async def __call__(self, handler, event, data: dict):
        user = getattr(event, "from_user", None)
        if user:
            record = await self.db.get_user(user.id)
            try:
                is_banned = bool(record["is_banned"]) if record else False
            except (KeyError, IndexError):
                is_banned = False
            if is_banned:
                if isinstance(event, Message):
                    await event.answer("🚫 Tu cuenta está bloqueada y no puede utilizar GalloFight.")
                elif isinstance(event, CallbackQuery):
                    await event.answer("Tu cuenta está bloqueada.", show_alert=True)
                return None
        return await handler(event, data)


def is_public_competition(item) -> bool:
    """Solo muestra competencias abiertas o en curso en el bot público."""
    return item["status"] in ("registration", "active")


def is_public_match(item) -> bool:
    """Oculta Topes finalizados o cancelados en las vistas públicas."""
    return item["status"] in ("scheduled", "live")


def match_winner_label(item) -> str:
    """Obtiene el ganador de filas SQLite o diccionarios Appwrite."""
    return item["winner"] or "Pendiente"


def build_competitions_keyboard(items: list[dict]) -> InlineKeyboardMarkup:
    """Crea botones para abrir cada competencia desde el menú público."""
    rows = [
        [InlineKeyboardButton(
            text=f"🏆 {item['name']}",
            callback_data=f"compview:{item['id']}",
        )]
        for item in items
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_competition_matches_keyboard(
    items: list[dict], competition_id: int, competition_status: str
) -> InlineKeyboardMarkup:
    """Solo ofrece apuestas si la competencia sigue abierta para inscripción."""
    rows = []
    if competition_status == "registration":
        for item in items:
            if item["status"] != "scheduled" or not is_betting_time_open(item["scheduled_at"]):
                continue
            rows.append([InlineKeyboardButton(
                text=f"🎯 Apostar: {item['title'][:35]}",
                callback_data=f"betmatch:{item['id']}",
            )])
            rows.append([InlineKeyboardButton(
                text=f"📋 Ver apuestas: {item['title'][:40]}",
                callback_data=f"betmarket:{item['id']}",
            )])
    rows.append([
        InlineKeyboardButton(
            text="📊 Ver clasificación",
            callback_data=f"standings:{competition_id}",
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def build_open_bets_keyboard(items: list[dict]) -> InlineKeyboardMarkup | None:
    """Un botón independiente para aceptar cada apuesta publicada."""
    rows = []
    for item in items:
        owner = item["display_name"] or item["first_name"] or (f"@{item['username']}" if item["username"] else f"Usuario {item['user_id']}")
        rows.append([InlineKeyboardButton(
            text=f"⚔️ Ir en contra — {str(owner)[:16]} | {item['amount']} pts",
            callback_data=f"betaccept:{item['id']}",
        )])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def format_open_bets_message(match: dict, offers: list[dict]) -> str:
    """Presenta el mercado usando los nombres reales de los gallos."""
    title = str(match["title"] or "Tope").strip()
    participants = re.split(r"\s+vs\.?\s+", title, maxsplit=1, flags=re.IGNORECASE)
    first_gallo = participants[0].strip() if participants else "Gallo A"
    second_gallo = participants[1].strip() if len(participants) > 1 else "Gallo B"
    lines = [
        "🎯 MERCADO DE APUESTAS",
        f"🐓 {title}",
        "━━━━━━━━━━━━━━━━━━",
        f"🅰️ {first_gallo}",
        f"🅱️ {second_gallo}",
        "━━━━━━━━━━━━━━━━━━",
        "",
    ]
    if not offers:
        lines.extend([
            "📭 Todavía no hay ofertas disponibles.",
            "",
            "Sé el primero en publicar una apuesta:",
            " /apostar ID_TOPE | A/B | PUNTOS",
        ])
        return "\n".join(lines)

    lines.extend([f"📣 OFERTAS ABIERTAS  ·  {len(offers)}", ""])
    for index, item in enumerate(offers):
        owner = item["display_name"] or item["first_name"] or (
            f"@{item['username']}" if item["username"] else f"Usuario {item['user_id']}"
        )
        side = str(item["robot_side"]).upper()
        selected_gallo = first_gallo if side == "A" else second_gallo
        lines.extend([
            "┌ 🧾 OFERTA",
            f"│ 👤 {owner}",
            f"│ 🎯 Eligió: {selected_gallo}",
            f"│ 💰 Apuesta: {item['amount']} puntos",
            "└──────────────────",
        ])
        if index < len(offers) - 1:
            lines.append("")
    lines.extend(["", "⚔️ Para aceptar una oferta, pulsa «Ir en contra»."])
    return "\n".join(lines)


def build_user_bets_keyboard(items: list[dict]) -> InlineKeyboardMarkup | None:
    """Ofrece un botón independiente para subir la apuesta de cada Tope pendiente."""
    rows = []
    for item in items:
        if item["status"] != "waiting":
            continue
        match_label = str(item["title"] or "Tope sin nombre").strip()
        # Telegram limita el texto del botón; el callback conserva el ID exacto
        # de la apuesta para que el aumento afecte solo a ese Tope.
        rows.append([InlineKeyboardButton(
            text=f"⬆️ {match_label[:55]}",
            callback_data=f"betraise:{item['id']}",
        )])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def get_current_user_bets(items: list) -> list:
    """Apuestas activas: esperando rival o emparejadas."""
    return [item for item in items if item["status"] in ("waiting", "matched")]


def get_user_bet_history(items: list) -> list:
    """Historial: apuestas ganadas, perdidas o reembolsadas."""
    return [item for item in items if item["status"] in ("won", "lost", "refunded")]


def build_raise_amount_keyboard(bet_id: int, current_amount: int, balance: int) -> InlineKeyboardMarkup | None:
    """Muestra incrementos permitidos según el saldo disponible."""
    increments = (10, 50, 100, 500)
    options = [(inc, current_amount + inc) for inc in increments if inc <= balance]
    maximum = (balance // 10) * 10
    if maximum > 0 and maximum not in increments:
        options.append((maximum, current_amount + maximum))
    rows = [[InlineKeyboardButton(
        text=f"+{inc} ({target} pts)", callback_data=f"betraiseto:{bet_id}:{target}",
    )] for inc, target in options]
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🏆 Competencias"), KeyboardButton(text="🐓 Topes")],
            [KeyboardButton(text="📺 Transmisiones"), KeyboardButton(text="🏁 Resultados")],
            [KeyboardButton(text="🐓 Mis Gallos"), KeyboardButton(text="👤 Mi perfil")],
            [KeyboardButton(text="📊 Clasificación"), KeyboardButton(text="🏅 Ranking general")],
            [KeyboardButton(text="💰 Mi saldo"), KeyboardButton(text="💳 Comprar créditos")],
            [KeyboardButton(text="🎟 Mis apuestas")],
            [KeyboardButton(text="📜 Historial de apuestas")],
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
        "/mis_gallos — ver tus Gallos\n"
        "/gallo ID — perfil, estadísticas e historial de un Gallo\n"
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
        "/mis_apuestas — consultar tus apuestas activas\n"
        "/historial_apuestas — consultar apuestas ganadas, perdidas y reembolsadas\n"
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
    dp.message.outer_middleware(PublicInputGuard())
    dp.message.outer_middleware(BannedUserGuard(db))
    dp.callback_query.outer_middleware(BannedUserGuard(db))
    pending_display_names: set[int] = set()
    deposit_drafts: dict[int, dict[str, object]] = {}
    payout_drafts: dict[int, dict[str, str]] = {}
    withdraw_drafts: dict[int, dict[str, int | str]] = {}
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
        if not callback.from_user or not callback.message or not callback.data:
            await callback.answer()
            return
        parts = callback.data.split(":")
        match_id = parse_positive_callback_int(parts[1]) if len(parts) == 2 else None
        if match_id is None:
            await callback.answer("Solicitud no válida.", show_alert=True)
            return
        await db.register_user(callback.from_user.id, callback.from_user.username, callback.from_user.first_name)
        match = await db.get_match_for_betting(match_id)
        if (
            not match
            or match["status"] != "scheduled"
            or match["competition_status"] not in (None, "registration")
        ):
            await callback.answer("Este Tope ya no acepta apuestas. Las competencias en curso están cerradas.", show_alert=True)
            return
        participants = re.split(r"\s+vs\.?\s+", match["title"], maxsplit=1, flags=re.I)
        if len(participants) != 2:
            await callback.answer("Este Tope no admite apuestas.", show_alert=True)
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"🐓 {participants[0]}", callback_data=f"betside:{match_id}:A")],
            [InlineKeyboardButton(text=f"🐓 {participants[1]}", callback_data=f"betside:{match_id}:B")],
        ])
        await callback.message.answer(f"Selecciona el Gallo por el que quieres apostar:\n{match['title']}", reply_markup=kb)
        await callback.answer()

    @dp.callback_query(F.data.startswith("betside:"))
    async def choose_bet_side(callback: CallbackQuery) -> None:
        if not callback.message or not callback.data:
            await callback.answer()
            return
        parts = callback.data.split(":")
        match_id = parse_positive_callback_int(parts[1]) if len(parts) == 3 else None
        side = parts[2] if len(parts) == 3 else ""
        if match_id is None or side not in ("A", "B"):
            await callback.answer("Solicitud no válida.", show_alert=True)
            return
        match = await db.get_match_for_betting(match_id)
        if (
            not match
            or match["status"] != "scheduled"
            or match["competition_status"] not in (None, "registration")
        ):
            await callback.answer("Las apuestas están cerradas.", show_alert=True)
            return
        participants = re.split(r"\s+vs\.?\s+", match["title"], maxsplit=1, flags=re.I)
        if len(participants) != 2:
            await callback.answer("Este Tope no admite apuestas.", show_alert=True)
            return
        robot = participants[0 if side == "A" else 1]
        amounts = [10, 50, 100, 200, 500]
        rows = [[InlineKeyboardButton(text=f"{amount} puntos", callback_data=f"betamt:{match_id}:{side}:{amount}")] for amount in amounts]
        await callback.message.answer(f"Elegiste: {robot}\nSelecciona cuánto deseas apostar:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        await callback.answer()

    @dp.callback_query(F.data.startswith("betamt:"))
    async def confirm_bet_amount(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.message or not callback.data:
            await callback.answer()
            return
        parts = callback.data.split(":")
        match_id = parse_positive_callback_int(parts[1]) if len(parts) == 4 else None
        side = parts[2] if len(parts) == 4 else ""
        amount = parse_positive_callback_int(parts[3], maximum=2_147_483_647) if len(parts) == 4 else None
        if match_id is None or side not in ("A", "B") or amount is None or amount < 10 or amount % 10:
            await callback.answer("Solicitud de apuesta no válida.", show_alert=True)
            return
        outcome = await db.place_bet(match_id, callback.from_user.id, side, amount)
        status = outcome["status"]
        if status == "waiting":
            response = f"⏳ Tu apuesta de {amount} puntos quedó esperando un rival."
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
        if not message.from_user:
            return
        await register(message)
        user = await db.get_user(message.from_user.id)
        if not user or not user["display_name"]:
            pending_display_names.add(message.from_user.id)
            await message.answer(
                "¡Bienvenido a GalloFight! 🐓\n\n"
                "Antes de comenzar, escribe el nombre o apodo por el que quieres "
                "que los demás usuarios te reconozcan (de 2 a 24 caracteres)."
            )
            return
        await message.answer(
            "¡Bienvenido a GalloFight! 🐓\n"
            "Aquí podrás consultar Topes, transmisiones y resultados.\n\n"
            "Usa los botones del menú o escribe /ayuda para ver los comandos.",
            reply_markup=main_keyboard(),
        )

    @dp.message(lambda message: bool(message.from_user and message.from_user.id in pending_display_names))
    async def receive_first_display_name(message: Message) -> None:
        if not message.from_user or not message.text:
            return
        candidate = message.text.strip()
        if candidate in PUBLIC_MENU_BUTTONS or candidate.startswith("/"):
            await message.answer("Primero escribe el apodo que quieres usar (de 2 a 24 caracteres).")
            return
        if not 2 <= len(candidate) <= 24:
            await message.answer("El nombre debe tener entre 2 y 24 caracteres. Inténtalo de nuevo.")
            return
        if not await db.set_user_display_name(message.from_user.id, candidate):
            await message.answer("No pude guardar tu nombre. Escribe /start e inténtalo otra vez.")
            return
        pending_display_names.discard(message.from_user.id)
        await message.answer(
            f"¡Perfecto! Desde ahora te reconocerán como: {candidate}",
            reply_markup=main_keyboard(),
        )

    @dp.callback_query(F.data == "profile:rename")
    async def begin_display_name_change(callback: CallbackQuery) -> None:
        if not callback.from_user:
            await callback.answer()
            return
        pending_display_names.add(callback.from_user.id)
        if callback.message:
            await callback.message.answer("Escribe tu nuevo nombre público (de 2 a 24 caracteres).")
        await callback.answer("Puedes cambiar tu nombre.")

    @dp.message(Command("menu"))
    async def menu_command(message: Message) -> None:
        await register(message)
        await message.answer("🐓 Menú principal de GalloFight:", reply_markup=main_keyboard())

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

    async def show_deposit_currencies(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        methods = await db.list_payment_methods(active_only=True)
        currencies = sorted({str(item["currency"]) for item in methods})
        if not currencies:
            await message.answer("Todavía no hay métodos de pago disponibles. Inténtalo más tarde.")
            return
        rows = [[InlineKeyboardButton(
            text=currency, callback_data=f"depositcurrency:{currency}"
        )] for currency in currencies]
        await message.answer(
            "💳 COMPRAR CRÉDITOS\n\nSelecciona la moneda en la que realizarás el pago:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )

    @dp.message(F.text == "💳 Comprar créditos")
    @dp.message(Command("comprar_creditos"))
    async def buy_credits_start(message: Message) -> None:
        await show_deposit_currencies(message)

    @dp.callback_query(F.data.startswith("depositcurrency:"))
    async def deposit_choose_currency(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.message:
            await callback.answer()
            return
        currency = callback.data.rsplit(":", 1)[-1]
        if currency not in {"USD", "DOP", "CUP"}:
            await callback.answer("Moneda no válida.", show_alert=True)
            return
        methods = await db.list_payment_methods(active_only=True)
        available = [item for item in methods if item["currency"] == currency]
        if not available:
            await callback.answer("No hay métodos activos para esa moneda.", show_alert=True)
            return
        rows = [[InlineKeyboardButton(
            text=f"{item['name'][:45]} · {item['kind']}",
            callback_data=f"depositmethod:{item['id']}",
        )] for item in available]
        await callback.message.answer(
            f"Métodos disponibles en {currency}. Selecciona uno:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )
        await callback.answer()

    @dp.callback_query(F.data.startswith("depositmethod:"))
    async def deposit_choose_method(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.message:
            await callback.answer()
            return
        method_id = parse_positive_callback_int(callback.data.split(":", 1)[1])
        if method_id is None:
            await callback.answer("Método no válido.", show_alert=True)
            return
        methods = await db.list_payment_methods(active_only=True)
        method = next((item for item in methods if int(item["id"]) == method_id), None)
        if not method:
            await callback.answer("Este método ya no está disponible.", show_alert=True)
            return
        deposit_drafts[callback.from_user.id] = {
            "method_id": method_id, "currency": method["currency"], "step": "amount",
        }
        await callback.message.answer(
            f"💳 {method['name']} · {method['currency']}\n"
            f"Titular: {method['recipient_label'] or 'No indicado'}\n"
            f"Datos del destinatario: {method['recipient_details'] or 'No indicados'}\n"
            f"Instrucciones: {method['instructions']}\n\n"
            "Escribe el importe que enviaste (máximo 2 decimales). "
            "Ejemplo: 25.00.\n"
            "No envíes PIN, CVV, contraseñas ni códigos de seguridad.\n"
            "Escribe /cancelar para abandonar."
        )
        await callback.answer()

    @dp.message(Command("cancelar"))
    async def cancel_deposit_flow(message: Message) -> None:
        if message.from_user and deposit_drafts.pop(message.from_user.id, None):
            await message.answer("Solicitud de depósito cancelada.")
        else:
            await message.answer("No tienes una solicitud de depósito en curso.")

    @dp.message(F.text, lambda message: bool(message.from_user and message.from_user.id in deposit_drafts))
    async def receive_deposit_details(message: Message) -> None:
        if not message.from_user or not message.text:
            return
        user_id = message.from_user.id
        draft = deposit_drafts.get(user_id)
        if not draft:
            return
        value = message.text.strip()
        if value == "/cancelar":
            deposit_drafts.pop(user_id, None)
            await message.answer("Solicitud de depósito cancelada.")
            return
        if draft.get("step") == "amount":
            if not re.fullmatch(r"\d{1,9}(?:[.,]\d{1,2})?", value):
                await message.answer("Importe no válido. Usa números y hasta 2 decimales, por ejemplo 25.00.")
                return
            try:
                amount = Decimal(value.replace(",", "."))
                amount_minor = int(amount * 100)
            except (InvalidOperation, ValueError):
                await message.answer("No pude interpretar ese importe. Inténtalo otra vez.")
                return
            if amount_minor <= 0:
                await message.answer("El importe debe ser mayor que cero.")
                return
            draft["amount_minor"] = amount_minor
            draft["step"] = "reference"
            await message.answer(
                "Ahora escribe la referencia o número de operación de la transferencia. "
                "Debe coincidir con la operación real."
            )
            return
        if draft.get("step") == "reference":
            if not value or len(value) > 160:
                await message.answer("La referencia es obligatoria y no puede superar 160 caracteres.")
                return
            try:
                request_id = await db.create_deposit_request(
                    user_id, int(draft["method_id"]), str(draft["currency"]),
                    int(draft["amount_minor"]), value,
                )
            except (ValueError, TypeError) as exc:
                deposit_drafts.pop(user_id, None)
                await message.answer(f"No se pudo registrar la solicitud: {exc}")
                return
            deposit_drafts.pop(user_id, None)
            await message.answer(
                f"✅ Solicitud #{request_id} registrada.\n"
                f"Importe declarado: {int(draft['amount_minor']) // 100}."
                f"{int(draft['amount_minor']) % 100:02d} {draft['currency']}\n"
                "Estado: pendiente de revisión.\n\n"
                "Enviar una solicitud no confirma que el dinero haya llegado. "
                "Un administrador comprobará la operación por separado. "
                "No se han acreditado créditos."
            )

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
        items = get_current_user_bets(await db.list_user_bets(message.from_user.id))
        if not items:
            await message.answer("No tienes apuestas activas en este momento. Usa /topes para elegir un Tope.")
            return
        labels = {"waiting": "⏳ Esperando rival", "matched": "🤝 Emparejada"}
        lines = ["🎟 TUS APUESTAS ACTIVAS"]
        for item in items:
            lines.append(
                f"\n🐓 {item['title']}\n"
                f"Gallo elegido: {'A' if item['robot_side'] == 'A' else 'B'} | "
                f"Cantidad: {item['amount']} puntos\n"
                f"Estado: {labels[item['status']]}"
            )
        await message.answer("\n".join(lines), reply_markup=build_user_bets_keyboard(items))

    @dp.message(F.text == "📜 Historial de apuestas")
    @dp.message(Command("historial_apuestas"))
    async def bet_history(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        items = get_user_bet_history(await db.list_user_bets(message.from_user.id))
        if not items:
            await message.answer("Todavía no tienes apuestas ganadas, perdidas o reembolsadas.")
            return
        labels = {"won": "🏆 Ganada", "lost": "❌ Perdida", "refunded": "↩️ Reembolsada"}
        lines = ["📜 HISTORIAL DE APUESTAS"]
        for item in items:
            lines.append(
                f"\nTope #{item['match_id']} — {item['title']}\n"
                f"Gallo elegido: {'A' if item['robot_side'] == 'A' else 'B'} | "
                f"Cantidad: {item['amount']} puntos\n"
                f"Estado: {labels[item['status']]}"
            )
        await message.answer("\n".join(lines))

    @dp.callback_query(F.data.startswith("betraise:"))
    async def raise_bet_options(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.data or not callback.message:
            await callback.answer()
            return
        parts = callback.data.split(":")
        bet_id = parse_positive_callback_int(parts[1]) if len(parts) == 2 else None
        if bet_id is None:
            await callback.answer("Solicitud no válida.", show_alert=True)
            return
        items = await db.list_user_bets(callback.from_user.id)
        bet = next((item for item in items if int(item["id"]) == bet_id), None)
        if not bet:
            await callback.answer("No se encontró tu apuesta.", show_alert=True)
            return
        if bet["status"] != "waiting":
            await callback.answer("Solo puedes subir apuestas que esperan rival.", show_alert=True)
            return
        wallet = await db.get_wallet(callback.from_user.id)
        balance = int(wallet["balance"]) if wallet else 0
        keyboard = build_raise_amount_keyboard(bet_id, int(bet["amount"]), balance)
        if not keyboard:
            await callback.answer("No tienes saldo suficiente para aumentar la apuesta.", show_alert=True)
            return
        await callback.message.answer(
            f"⬆️ Aumentar apuesta #{bet_id}\nImporte actual: {bet['amount']} puntos\n"
            f"Saldo disponible: {balance} puntos\nSelecciona cuánto deseas añadir:",
            reply_markup=keyboard,
        )
        await callback.answer()

    @dp.callback_query(F.data.startswith("betraiseto:"))
    async def raise_bet_confirm(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.data:
            await callback.answer()
            return
        parts = callback.data.split(":")
        bet_id = parse_positive_callback_int(parts[1]) if len(parts) == 3 else None
        new_amount = parse_positive_callback_int(parts[2]) if len(parts) == 3 else None
        if bet_id is None or new_amount is None:
            await callback.answer("Solicitud no válida.", show_alert=True)
            return
        outcome = await db.raise_bet(bet_id, callback.from_user.id, new_amount)
        status = outcome["status"]
        if status in ("waiting", "matched"):
            await callback.answer("Apuesta actualizada.", show_alert=True)
            if callback.message:
                if status == "waiting":
                    await callback.message.answer(
                        f"⬆️ Apuesta aumentada de {outcome['old_amount']} a {new_amount} puntos. "
                        f"Se descontaron {outcome['difference']} puntos adicionales."
                    )
        else:
            messages = {
                "invalid_amount": "La cantidad debe ser múltiplo de 10 y como mínimo 10.",
                "bet_not_found": "No se encontró esa apuesta tuya.",
                "not_waiting": "Solo puedes subir apuestas que esperan rival.",
                "not_increased": "La nueva cantidad debe superar la apuesta actual.",
                "betting_closed": "Ya no se pueden modificar apuestas de este Tope.",
                "insufficient_balance": "No tienes saldo suficiente para cubrir la diferencia.",
            }
            await callback.answer(messages.get(status, "No se pudo subir la apuesta."), show_alert=True)

    @dp.message(Command("mercado"))
    async def bet_market(message: Message) -> None:
        if not message.from_user:
            return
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
        if (match["status"] != "scheduled"
            or match["competition_status"] not in (None, "registration")
            or not is_betting_time_open(match["scheduled_at"])):
            await message.answer("Este Tope ya no acepta apuestas.")
            return
        offers = await db.list_open_bets(match_id)
        text = format_open_bets_message(match, offers)
        await message.answer(text, reply_markup=build_open_bets_keyboard(offers))

    @dp.callback_query(F.data.startswith("betaccept:"))
    async def accept_open_bet(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.data:
            await callback.answer()
            return
        parts = callback.data.split(":")
        bet_id = parse_positive_callback_int(parts[1]) if len(parts) == 2 else None
        if bet_id is None:
            await callback.answer("Solicitud no válida.", show_alert=True)
            return
        outcome = await db.accept_bet(bet_id, callback.from_user.id)
        status = outcome["status"]
        if status == "matched":
            await callback.answer("¡Apuesta aceptada!", show_alert=True)
            if callback.message:
                await callback.message.answer(
                    f"🤝 Has ido en contra de la apuesta #{bet_id}. "
                    f"Elegiste el Gallo {outcome['side']} y bloqueaste {outcome['amount']} puntos."
                )
            opponent_id = outcome.get("opponent_user_id")
            if opponent_id:
                try:
                    await callback.bot.send_message(
                        opponent_id,
                        f"🤝 Tu apuesta del Tope #{outcome['match_id']} fue aceptada. "
                        f"Tu rival tomó el Gallo {outcome['side']} por {outcome['amount']} puntos."
                    )
                except Exception:
                    logger.warning("No se pudo notificar al usuario %s", opponent_id)
        else:
            messages = {
                "bet_not_found": "Esa apuesta ya no existe.",
                "not_available": "Esa apuesta ya fue aceptada o no está disponible.",
                "own_bet": "No puedes ir en contra de tu propia apuesta.",
                "betting_closed": "Las apuestas de este Tope están cerradas.",
                "already_bet": "Ya tienes una apuesta en este Tope.",
                "insufficient_balance": "No tienes puntos suficientes para aceptar esta apuesta.",
            }
            await callback.answer(messages.get(status, "No se pudo aceptar la apuesta."), show_alert=True)

    @dp.callback_query(F.data.startswith("betmarket:"))
    async def open_bet_market(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.data or not callback.message:
            await callback.answer()
            return
        parts = callback.data.split(":")
        match_id = parse_positive_callback_int(parts[1]) if len(parts) == 2 else None
        if match_id is None:
            await callback.answer("Solicitud no válida.", show_alert=True)
            return
        match = await db.get_match_for_betting(match_id)
        if (not match or match["status"] != "scheduled"
            or match["competition_status"] not in (None, "registration")
            or not is_betting_time_open(match["scheduled_at"])):
            await callback.answer("Este Tope ya no acepta apuestas.", show_alert=True)
            return
        offers = await db.list_open_bets(match_id)
        text = format_open_bets_message(match, offers)
        await callback.message.answer(text, reply_markup=build_open_bets_keyboard(offers))
        await callback.answer()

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
                f"⏳ Tu apuesta de {amount} puntos por el Gallo {parts[1].upper()} quedó publicada. "
                f"Para encontrar rival, espera a que otro usuario pulse «Ir en contra» en /mercado {match_id}."
            )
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
        items = [
            item for item in await db.list_competitions()
            if is_public_competition(item)
        ]
        if not items:
            await message.answer("🏆 Todavía no hay competencias abiertas o activas.")
            return
        labels = {"registration": "📝 Inscripciones abiertas", "active": "🔴 En curso"}
        lines = ["🏆 COMPETENCIAS", "", "Selecciona una competencia para consultar sus Topes y apostar."]
        for item in items:
            lines.append(
                f"\n#{item['id']} — {item['name']} | "
                f"{labels.get(item['status'], item['status'])}"
            )
        await message.answer(
            "\n".join(lines),
            reply_markup=build_competitions_keyboard(items),
        )

    @dp.callback_query(F.data.startswith("compview:"))
    async def competition_view_callback(callback: CallbackQuery) -> None:
        if not callback.message or not callback.data:
            await callback.answer()
            return
        parts = callback.data.split(":")
        competition_id = parse_positive_callback_int(parts[1]) if len(parts) == 2 else None
        if competition_id is None:
            await callback.answer("Solicitud no válida.", show_alert=True)
            return

        competition = await db.get_competition(competition_id)
        if not competition:
            await callback.answer("La competencia ya no existe.", show_alert=True)
            return

        labels = {
            "registration": "Inscripciones abiertas",
            "active": "En curso",
            "finished": "Finalizada",
            "cancelled": "Cancelada",
        }
        participants = await db.list_competition_robots(competition_id)
        matches = [
            item for item in await db.list_competition_matches(competition_id)
            if is_public_match(item)
        ]
        lines = [
            f"🏆 {competition['name']} (#{competition['id']})",
            competition["description"] or "Sin descripción.",
            f"Estado: {labels.get(competition['status'], competition['status'])}",
            f"Inicio: {competition['starts_at'] or 'Por anunciar'}",
            f"Fin: {competition['ends_at'] or 'Por anunciar'}",
            f"Gallos inscritos: {len(participants)}",
            "",
            "🐓 TOPES DE ESTA COMPETENCIA",
        ]

        if not matches:
            lines.append("Todavía no hay Topes asociados a esta competencia.")
        else:
            for item in matches:
                if item["status"] == "finished":
                    state = f"🏁 Finalizado | Ganador: {match_winner_label(item)}"
                elif item["status"] == "live":
                    state = "🔴 En vivo"
                else:
                    state = "🗓 Programado"
                lines.append(
                    f"\n#{item['id']} — {item['title']}\n"
                    f"País: {item['game']}\n"
                    f"Fecha: {item['scheduled_at']}\n{state}"
                )

        if competition["status"] == "registration" and any(item["status"] == "scheduled" for item in matches):
            lines.append("\nSelecciona un Tope programado para apostar.")
        elif competition["status"] == "active":
            lines.append("\n🔒 Las apuestas están cerradas porque esta competencia ya está en curso.")
        await callback.message.answer(
            "\n".join(lines),
            reply_markup=build_competition_matches_keyboard(matches, competition_id, competition["status"]),
        )
        await callback.answer()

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
            f"Gallos inscritos: {len(participants)}\n\n"
            "Las inscripciones de Gallos son gestionadas por los administradores."
        )

    @dp.message(F.text == "🐓 Mis Gallos")
    @dp.message(Command("mis_gallos", "mis_robots"))
    async def my_robots(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        items = await db.list_user_robots(message.from_user.id)
        if not items:
            await message.answer(
                "Todavía no has registrado Gallos.\n"
                "Los administradores gestionan el registro de Gallos desde el bot privado."
            )
            return
        lines = ["🐓 TUS Gallos"]
        for item in items:
            lines.append(f"\nID #{item['id']} — {item['name']}\n{item['description'] or 'Sin descripción.'}")
        lines.append("\nLas inscripciones son gestionadas por los administradores.")
        await message.answer("\n".join(lines))

    @dp.message(Command("registrar_gallo", "registrar_robot", "inscribir_gallo", "inscribir_robot"))
    async def admin_only_robot_commands(message: Message) -> None:
        await message.answer(
            "⛔ El registro e inscripción de Gallos se gestionan exclusivamente "
            "desde el bot privado de administración."
        )

    @dp.message(F.text == "🏅 Ranking general")
    @dp.message(Command("ranking"))
    async def global_ranking(message: Message) -> None:
        await register(message)
        items = await db.get_global_ranking()
        if not items:
            await message.answer("Todavía no hay Gallos registrados.")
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
        await message.answer("\n".join(lines))

    @dp.message(Command("gallo", "robot"))
    async def robot_profile(message: Message) -> None:
        await register(message)
        raw = (message.text or "").partition(" ")[2].strip()
        try:
            robot_id = int(raw.lstrip("#"))
        except ValueError:
            await message.answer("Uso: /gallo ID_GALLO")
            return

        profile = await db.get_robot_profile(robot_id)
        if not profile:
            await message.answer(f"No existe el Gallo #{robot_id}.")
            return

        robot = profile["robot"]
        owner = robot["display_name"] or (f"@{robot['username']}" if robot["username"] else robot["first_name"])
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
        await message.answer("\n".join(lines))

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
            owner = item["display_name"] or (f"@{item['username']}" if item['username'] else item["first_name"])
            lines.append(f"\n#{item['id']} — {item['name']} | Criador: {owner}")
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

    @dp.message(F.text == "🐓 Topes")
    @dp.message(Command("topes", "combates"))
    async def matches(message: Message) -> None:
        await register(message)
        items = await db.list_matches()
        if not items:
            await message.answer("Todavía no hay Topes programados.")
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
        keyboard_rows = []
        for item in items:
            if item["status"] != "scheduled" or not is_betting_time_open(item["scheduled_at"]):
                continue
            keyboard_rows.append([InlineKeyboardButton(
                text=f"🎯 Apostar: {item['title'][:35]}",
                callback_data=f"betmatch:{item['id']}",
            )])
            keyboard_rows.append([InlineKeyboardButton(
                text=f"📋 Ver apuestas: {item['title'][:40]}",
                callback_data=f"betmarket:{item['id']}",
            )])
        keyboard = InlineKeyboardMarkup(inline_keyboard=keyboard_rows)
        await message.answer("\n".join(lines), reply_markup=keyboard if keyboard.inline_keyboard else None)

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
        items = [
            item for item in await db.list_competition_matches(competition_id)
            if is_public_match(item)
        ]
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
            await message.answer("Todavía no hay enlaces de transmisión publicados.")
            return
        lines = ["📺 TRANSMISIONES"]
        for item in items:
            lines.append(
                f"\nTope #{item['match_id']}: {item['title']}\n"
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
                f"\nTope #{item['match_id']}: {item['title']}\n"
                f"Ganador: {item['winner']}{detail}"
            )
        await message.answer("\n".join(lines))


    async def show_user_finances(target, user_id: int, edit: bool = False) -> None:
        wallet = await db.get_wallet(user_id)
        virtual_points = int(wallet["balance"]) if wallet else 0
        currencies = ("USD", "DOP", "CUP")
        lines = [
            "📊 MI PANEL FINANCIERO",
            "━━━━━━━━━━━━━━━━━━━━",
            "Dinero real y puntos virtuales se mantienen separados.",
            "",
            "💳 SALDOS MONETARIOS",
        ]
        for currency in currencies:
            balance = await db.get_cash_balance(user_id, currency)
            total = int(balance["balance_minor"])
            reserved = int(balance["reserved_minor"])
            available = int(balance["available_minor"])
            lines.append(
                f"• {currency}: {total // 100}.{total % 100:02d} total"
                f" · {available // 100}.{available % 100:02d} disponible"
                f" · {reserved // 100}.{reserved % 100:02d} reservado"
            )
        lines.extend([
            "",
            f"🎮 BILLETERA VIRTUAL: {virtual_points} puntos",
            "Los puntos virtuales no son dinero y no se pueden retirar.",
            "",
            "🧾 OPERACIONES RECIENTES",
        ])
        recent = await db.list_financial_history(user_id, limit=5)
        labels = {"pending_review": "🟡 En revisión", "verified": "🟢 Verificado", "rejected": "🔴 Rechazado", "approved": "🔵 Aprobado · falta pagar", "paid": "🟢 Pagado", "cancelled": "⚪ Cancelado"}
        if not recent: lines.append("Todavía no tienes depósitos ni retiros registrados.")
        for item in recent[:5]:
            amount = int(item["amount_minor"]); kind_label = "Depósito" if item["kind"] == "deposit" else "Retiro"
            date = str(item.get("created_at") or item.get("requested_at") or "Fecha no disponible")
            lines.append(f"#{item['id']} · {kind_label} · {amount // 100}.{amount % 100:02d} {item['currency']}\n{labels.get(item['status'], item['status'])} · {date[:16]}")
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💸 Solicitar retiro", callback_data="cash:withdraw")],
            [InlineKeyboardButton(text="📚 Historial financiero completo", callback_data="finance:history:all:all:all:0")],
            [InlineKeyboardButton(text="💳 Mis destinos de cobro", callback_data="profile:payouts")],
            [InlineKeyboardButton(text="🔄 Actualizar", callback_data="finance:home")],
            [InlineKeyboardButton(text="⬅️ Volver al perfil", callback_data="profile:back")],
        ])
        body = "\n".join(lines)
        if edit:
            await edit_message_if_changed(target.message, body, reply_markup=keyboard)
        else:
            await target.answer(body, reply_markup=keyboard)

    @dp.message(Command("finanzas"))
    async def user_finances_command(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        await show_user_finances(message, message.from_user.id)

    @dp.callback_query(F.data == "finance:home")
    async def user_finances_callback(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.message:
            await callback.answer()
            return
        await show_user_finances(callback, callback.from_user.id, edit=True)
        await callback.answer()


    async def show_financial_history(target, user_id: int, kind: str = "all", status: str = "all", currency: str = "all", offset: int = 0) -> None:
        items = await db.list_financial_history(user_id, kind, status, currency, limit=8, offset=offset)
        has_more, page_items = len(items) > 8, items[:8]
        labels = {"pending_review": "🟡 En revisión", "verified": "🟢 Verificado", "rejected": "🔴 Rechazado", "approved": "🔵 Aprobado · falta pagar", "paid": "🟢 Pagado", "cancelled": "⚪ Cancelado"}
        lines = ["📚 HISTORIAL FINANCIERO", "━━━━━━━━━━━━━━━━━━━━", f"Tipo: {kind if kind != 'all' else 'Todos'} · Estado: {status if status != 'all' else 'Todos'} · Moneda: {currency if currency != 'all' else 'Todas'}", ""]
        rows = [
            [InlineKeyboardButton(text=label, callback_data=f"finance:history:{value}:{status}:{currency}:0") for label, value in (("Todos", "all"), ("Depósitos", "deposit"), ("Retiros", "payout"))],
            [InlineKeyboardButton(text=value, callback_data=f"finance:history:{kind}:{status}:{value}:0") for value in ("all", "USD", "DOP", "CUP")],
            [InlineKeyboardButton(text="Todos", callback_data=f"finance:history:{kind}:all:{currency}:0"), InlineKeyboardButton(text="En revisión", callback_data=f"finance:history:{kind}:pending_review:{currency}:0")],
            [InlineKeyboardButton(text="Verificados", callback_data=f"finance:history:{kind}:verified:{currency}:0"), InlineKeyboardButton(text="Aprobados", callback_data=f"finance:history:{kind}:approved:{currency}:0")],
            [InlineKeyboardButton(text="Pagados", callback_data=f"finance:history:{kind}:paid:{currency}:0"), InlineKeyboardButton(text="Rechazados", callback_data=f"finance:history:{kind}:rejected:{currency}:0")],
            [InlineKeyboardButton(text="Cancelados", callback_data=f"finance:history:{kind}:cancelled:{currency}:0")],
        ]
        if not page_items: lines.append("No hay operaciones con estos filtros.")
        for item in page_items:
            amount = int(item["amount_minor"]); label = "Depósito" if item["kind"] == "deposit" else "Retiro"
            date = str(item.get("created_at") or item.get("requested_at") or "Fecha no disponible")
            lines.append(f"#{item['id']} · {label} · {amount // 100}.{amount % 100:02d} {item['currency']}\n{labels.get(item['status'], item['status'])} · {date[:16]}")
            rows.append([InlineKeyboardButton(text=f"🔎 Ver {label.lower()} #{item['id']}", callback_data=f"finance:item:{item['kind']}:{item['id']}:{kind}:{status}:{currency}:{offset}")])
        nav = []
        if offset > 0: nav.append(InlineKeyboardButton(text="⬅️ Anterior", callback_data=f"finance:history:{kind}:{status}:{currency}:{max(0, offset-8)}"))
        if has_more: nav.append(InlineKeyboardButton(text="Siguiente ➡️", callback_data=f"finance:history:{kind}:{status}:{currency}:{offset+8}"))
        if nav: rows.append(nav)
        rows.append([InlineKeyboardButton(text="⬅️ Mi panel financiero", callback_data="finance:home")])
        await edit_message_if_changed(target.message, "\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

    @dp.callback_query(F.data.startswith("finance:history:"))
    async def user_financial_history_callback(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.message or not callback.data: await callback.answer(); return
        try:
            _, _, kind, status, currency, raw_offset = callback.data.split(":")
            offset = int(raw_offset)
            await show_financial_history(callback, callback.from_user.id, kind, status, currency, offset)
        except (ValueError, TypeError): await callback.answer("Filtro no válido.", show_alert=True); return
        await callback.answer()

    @dp.callback_query(F.data.startswith("finance:item:"))
    async def user_financial_history_detail(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.message or not callback.data: await callback.answer(); return
        try:
            _, _, kind, raw_id, filter_kind, status, currency, raw_offset = callback.data.split(":")
            request_id = parse_positive_callback_int(raw_id); offset = int(raw_offset)
            if request_id is None or offset < 0: raise ValueError
            item = await db.get_financial_history_item(callback.from_user.id, kind, request_id)
        except (ValueError, TypeError): await callback.answer("Movimiento no válido.", show_alert=True); return
        if not item: await callback.answer("No se encontró esa operación.", show_alert=True); return
        amount = int(item["amount_minor"]); label = "DEPÓSITO" if kind == "deposit" else "RETIRO"
        date = item.get("created_at") or item.get("requested_at") or "No disponible"
        lines = [f"🧾 {label} #{request_id}", "━━━━━━━━━━━━━━━━━━━━", f"Importe: {amount // 100}.{amount % 100:02d} {item['currency']}", f"Estado: {item['status']}", f"Fecha de solicitud: {date}"]
        if item.get("reviewed_at"): lines.append(f"Fecha de revisión: {item['reviewed_at']}")
        if kind == "deposit": lines.append(f"Referencia aportada: {item.get('reference') or 'No indicada'}")
        if kind == "payout":
            if item.get("paid_at"): lines.append(f"Fecha de pago: {item['paid_at']}")
            if item.get("payment_reference"): lines.append(f"Referencia externa: {item['payment_reference']}")
        lines.extend(["", "Este historial no incluye puntos de la billetera virtual."])
        await edit_message_if_changed(callback.message, "\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Volver al historial", callback_data=f"finance:history:{filter_kind}:{status}:{currency}:{offset}")],
            [InlineKeyboardButton(text="📊 Mi panel financiero", callback_data="finance:home")],
        ]))
        await callback.answer()


    @dp.callback_query(F.data == "cash:withdraw")
    async def begin_cash_withdrawal(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.message:
            await callback.answer()
            return
        destinations = [
            item for item in await db.list_user_payout_destinations(callback.from_user.id)
            if item["is_active"]
        ]
        if not destinations:
            await callback.message.answer(
                "🔒 Aún no tienes un destino de retiro activo.\n\nPrimero registra una cuenta bancaria o Zelle desde «Mi perfil» → «Mis destinos de cobro»."
            )
            await callback.answer()
            return
        lines = ["💸 SOLICITAR RETIRO", "━━━━━━━━━━━━━━━━━━━━", "Elige dónde recibir el pago.", "", "SALDO DISPONIBLE"]
        rows = []
        for item in destinations:
            balance = await db.get_cash_balance(callback.from_user.id, item["currency"])
            available = int(balance["available_minor"])
            lines.append(
                f"• {item['currency']}: {available // 100}.{available % 100:02d}"
            )
            if available > 0:
                rows.append([InlineKeyboardButton(
                    text=f"{'💵 Zelle' if item['kind'] == 'zelle' else '🏦 Banco'} · {item['masked_details']} · {item['currency']}",
                    callback_data=f"cash:dest:{item['id']}",
                )])
        if not rows:
            lines.extend(["", "📭 No tienes saldo monetario disponible para retirar.", "Los puntos virtuales de apuestas no se pueden retirar."])
        rows.append([InlineKeyboardButton(text="⬅️ Volver al perfil", callback_data="profile:back")])
        await callback.message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        await callback.answer()

    @dp.callback_query(F.data.startswith("cash:dest:"))
    async def choose_cash_withdrawal_destination(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.message or not callback.data:
            await callback.answer()
            return
        raw_id = callback.data.rsplit(":", 1)[-1]
        destination_id = parse_positive_callback_int(raw_id)
        if destination_id is None:
            await callback.answer("Destino no válido.", show_alert=True)
            return
        destinations = await db.list_user_payout_destinations(callback.from_user.id)
        destination = next(
            (item for item in destinations if int(item["id"]) == destination_id and item["is_active"]),
            None,
        )
        if not destination:
            await callback.answer("Ese destino no está disponible en tu perfil.", show_alert=True)
            return
        balance = await db.get_cash_balance(callback.from_user.id, destination["currency"])
        available = int(balance["available_minor"])
        if available <= 0:
            await callback.answer("No tienes saldo disponible en esa moneda.", show_alert=True)
            return
        withdraw_drafts[callback.from_user.id] = {
            "destination_id": destination_id,
            "available_minor": available,
            "currency": destination["currency"],
        }
        await callback.message.answer(
            f"💸 CONFIRMAR IMPORTE\n━━━━━━━━━━━━━━━━━━━━\n"
            f"Destino: {destination['masked_details']}\n"
            f"Saldo disponible: {available // 100}.{available % 100:02d} {destination['currency']}\n\n"
            "Escribe cuánto deseas retirar.\nEjemplo: 25.50\n\n"
            "El importe se reservará al enviar la solicitud. Un administrador revisará y realizará el pago externamente.\n\n"
            "Para cancelar, escribe /cancelar."
        )
        await callback.answer()

    @dp.message(lambda message: bool(message.from_user and message.from_user.id in withdraw_drafts))
    async def receive_cash_withdrawal_amount(message: Message) -> None:
        if not message.from_user or not message.text:
            return
        user_id = message.from_user.id
        value = message.text.strip()
        if value == "/cancelar":
            withdraw_drafts.pop(user_id, None)
            await message.answer("Solicitud de retiro cancelada. No se reservó saldo.")
            return
        try:
            amount = Decimal(value.replace(",", "."))
            minor = amount * 100
            if not amount.is_finite() or amount <= 0 or minor != minor.to_integral_value():
                raise InvalidOperation
            amount_minor = int(minor)
        except (InvalidOperation, ValueError):
            await message.answer("⚠️ Importe no válido. Usa una cantidad mayor que cero y hasta dos decimales (ejemplo: 25.50). Escribe /cancelar para salir.")
            return
        draft = withdraw_drafts[user_id]
        if amount_minor > int(draft["available_minor"]):
            await message.answer("⚠️ Ese importe supera tu saldo disponible. Indica una cantidad menor o escribe /cancelar.")
            return
        try:
            request_id = await db.create_payout_request(
                user_id, int(draft["destination_id"]), amount_minor
            )
        except ValueError as error:
            withdraw_drafts.pop(user_id, None)
            await message.answer(f"No se pudo crear el retiro: {error}")
            return
        currency = str(draft["currency"])
        withdraw_drafts.pop(user_id, None)
        await message.answer(
            f"✅ RETIRO SOLICITADO\n━━━━━━━━━━━━━━━━━━━━\n"
            f"Solicitud: #{request_id}\n"
            f"Importe: {amount_minor // 100}.{amount_minor % 100:02d} {currency}\n"
            "Estado: Pendiente de revisión\n\n"
            "El importe quedó reservado y ya no está disponible para otras operaciones.\n"
            "El administrador revisará la solicitud y realizará la transferencia externamente. "
            "El retiro solo figurará como pagado cuando se registre la referencia de la operación."
        )

    @dp.callback_query(F.data == "profile:payouts")
    async def show_payout_destinations(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.message:
            await callback.answer()
            return
        items = await db.list_user_payout_destinations(callback.from_user.id)
        lines = ["💳 MIS DESTINOS DE COBRO", "━━━━━━━━━━━━━━━━━━━━"]
        if not items:
            lines.append("📭 No has registrado cuentas todavía.\nAñade una cuenta bancaria o Zelle para poder solicitar retiros.")
        for item in items:
            state = "Activo" if item["is_active"] else "Inactivo"
            lines.append(
                f"\n{'💵 ZELLE' if item['kind'] == 'zelle' else '🏦 CUENTA BANCARIA'} · {item['currency']}"
                f"\nTitular: {item['holder_name']}"
                f"\nDestino: {item['masked_details']}"
                f"\nEstado: {'🟢 Activo' if item['is_active'] else '⚪ Inactivo'}"
            )
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Añadir cuenta bancaria", callback_data="payout:add:bank_account")],
            [InlineKeyboardButton(text="➕ Añadir Zelle", callback_data="payout:add:zelle")],
            *[[InlineKeyboardButton(text=f"⏸ Desactivar destino #{item['id']}", callback_data=f"payout:disable:{item['id']}")] for item in items if item["is_active"]],
            [InlineKeyboardButton(text="⬅️ Volver al perfil", callback_data="profile:back")],
        ])
        await callback.message.answer("\n".join(lines), reply_markup=keyboard)
        await callback.answer()

    @dp.callback_query(F.data == "profile:back")
    async def profile_back(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.message:
            await callback.answer()
            return
        user = await db.get_user(callback.from_user.id)
        if not user:
            await callback.answer("No se encontró tu perfil.", show_alert=True)
            return
        username = f"@{user['username']}" if user["username"] else "No configurado"
        await callback.message.answer(
            "👤 MI PERFIL\n━━━━━━━━━━━━━━━━━━━━\n"
            f"Nombre público: {user['display_name'] or 'Sin configurar'}\n"
            f"Telegram: {user['first_name']}\n"
            f"Usuario: {username}\n"
            f"ID: {user['telegram_id']}\n\n"
            "Administra tus destinos de cobro o solicita un retiro.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✏️ Cambiar mi nombre", callback_data="profile:rename")],
                [InlineKeyboardButton(text="💳 Mis destinos de cobro", callback_data="profile:payouts")],
                [InlineKeyboardButton(text="💸 Solicitar retiro", callback_data="cash:withdraw")],
            ]),
        )
        await callback.answer()

    @dp.callback_query(F.data.startswith("payout:add:"))
    async def begin_payout_destination(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.message or not callback.data:
            await callback.answer()
            return
        kind = callback.data.rsplit(":", 1)[-1]
        if kind not in {"bank_account", "zelle"}:
            await callback.answer("Tipo no válido.", show_alert=True)
            return
        payout_drafts[callback.from_user.id] = {"kind": kind, "step": "holder"}
        steps = "2" if kind == "zelle" else "4"
        await callback.message.answer(
            f"➕ REGISTRAR {'ZELLE' if kind == 'zelle' else 'CUENTA BANCARIA'} · PASO 1 DE {steps}\n\n"
            "Escribe el nombre completo del titular (2 a 100 caracteres).\n"
            "Debe coincidir con el titular de la cuenta.\n\nEscribe /cancelar para salir."
        )
        await callback.answer()

    @dp.callback_query(F.data.startswith("payout:disable:"))
    async def disable_payout_destination(callback: CallbackQuery) -> None:
        if not callback.from_user or not callback.data:
            await callback.answer()
            return
        destination_id = parse_positive_callback_int(callback.data.rsplit(":", 1)[-1])
        if destination_id is None:
            await callback.answer("Destino no válido.", show_alert=True)
            return
        ok = await db.deactivate_payout_destination(callback.from_user.id, destination_id)
        await callback.answer("Destino desactivado." if ok else "No se encontró tu destino activo.", show_alert=True)

    @dp.message(lambda message: bool(message.from_user and message.from_user.id in payout_drafts))
    async def receive_payout_destination_data(message: Message) -> None:
        if not message.from_user or not message.text:
            return
        user_id = message.from_user.id
        draft = payout_drafts[user_id]
        value = message.text.strip()
        if value.startswith("/cancelar"):
            payout_drafts.pop(user_id, None)
            await message.answer("❎ Registro cancelado. No se guardaron cambios.")
            return
        step = draft["step"]
        if step == "holder":
            if not 2 <= len(value) <= 100:
                await message.answer("Nombre no válido. Escribe entre 2 y 100 caracteres.")
                return
            draft["holder_name"] = value
            if draft["kind"] == "zelle":
                draft["step"] = "contact"
                await message.answer("➕ PASO 2 DE 2 · ZELLE\n\nEscribe el correo electrónico o teléfono asociado a Zelle. Zelle solo admite USD.\n\nEscribe /cancelar para salir.")
            else:
                draft["step"] = "bank"
                await message.answer("➕ PASO 2 DE 4 · CUENTA BANCARIA\n\nEscribe el nombre del banco.\n\nEscribe /cancelar para salir.")
            return
        if step == "bank":
            if not 2 <= len(value) <= 100:
                await message.answer("Nombre de banco no válido.")
                return
            draft["bank_name"] = value
            draft["step"] = "account"
            await message.answer("➕ PASO 3 DE 4 · CUENTA BANCARIA\n\nEscribe el número de cuenta (5 a 34 caracteres alfanuméricos).\nNunca envíes números de tarjeta, CVV, PIN ni contraseñas.\n\nEscribe /cancelar para salir.")
            return
        if step == "account":
            draft["account_number"] = value
            draft["step"] = "currency"
            await message.answer("➕ PASO 4 DE 4 · CUENTA BANCARIA\n\nEscribe la moneda de la cuenta: USD, DOP o CUP.\n\nEscribe /cancelar para salir.")
            return
        if step == "contact":
            draft["zelle_contact"] = value
            draft["currency"] = "USD"
        elif step == "currency":
            currency = value.upper()
            if currency not in {"USD", "DOP", "CUP"}:
                await message.answer("Moneda no válida. Escribe USD, DOP o CUP.")
                return
            draft["currency"] = currency
        try:
            destination_id = await db.create_payout_destination(
                user_id=user_id, kind=draft["kind"], currency=draft["currency"],
                holder_name=draft["holder_name"], bank_name=draft.get("bank_name", ""),
                account_number=draft.get("account_number", ""),
                zelle_contact=draft.get("zelle_contact", ""),
            )
        except ValueError as error:
            await message.answer(f"❌ {error}")
            return
        payout_drafts.pop(user_id, None)
        await message.answer(
            f"✅ DESTINO REGISTRADO\n━━━━━━━━━━━━━━━━━━━━\nRegistro: #{destination_id}\n\n"
            "Tus datos se guardaron cifrados y en tu perfil se mostrará una versión enmascarada.\n"
            "Registrar una cuenta no crea saldo ni genera un retiro."
        )

    @dp.message(F.text == "👤 Mi perfil")
    @dp.message(Command("perfil"))
    async def profile(message: Message) -> None:
        if not message.from_user:
            return
        await register(message)
        user = await db.get_user(message.from_user.id)
        username = f"@{user['username']}" if user["username"] else "No configurado"
        display_name = user["display_name"] or "Sin configurar"
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📊 Mi panel financiero", callback_data="finance:home")],
            [InlineKeyboardButton(text="✏️ Cambiar mi nombre", callback_data="profile:rename")],
            [InlineKeyboardButton(text="💳 Mis destinos de cobro", callback_data="profile:payouts")],
            [InlineKeyboardButton(text="💸 Solicitar retiro", callback_data="cash:withdraw")]
        ])
        await message.answer(
            "👤 MI PERFIL\n━━━━━━━━━━━━━━━━━━━━\n"
            f"Nombre público: {display_name}\n"
            f"Telegram: {user['first_name']}\n"
            f"Usuario: {username}\n"
            f"ID: {user['telegram_id']}\n\n"
            "Gestiona tus datos de cobro y consulta las opciones de retiro desde aquí.",
            reply_markup=keyboard,
        )

    logger.info("Bot público de GalloFight iniciado.")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


def build_database(settings):
    """Construye el adaptador solicitado sin cambiar el backend predeterminado."""
    if settings.storage_backend == "appwrite":
        logger.info("Almacenamiento seleccionado: Appwrite TablesDB")
        return AppwriteDatabase(create_appwrite_store(settings))
    if settings.storage_backend == "sqlite":
        logger.info("Almacenamiento seleccionado: SQLite (%s)", settings.database_path)
        return Database(settings.database_path)
    if settings.storage_backend == "convex":
        admin_id = min(settings.bot_admin_ids) if settings.bot_admin_ids else None
        logger.info("Almacenamiento seleccionado: Convex (deployment configurado)")
        return ConvexDatabase(
            settings.convex_site_url,
            settings.bot_api_secret,
            admin_id=admin_id,
        )
    raise RuntimeError("STORAGE_BACKEND debe ser 'sqlite', 'appwrite' o 'convex'.")


async def main() -> None:
    settings = load_settings()
    db = build_database(settings)
    await db.initialize()
    from bot.admin import run_admin_bot
    logger.info("GalloFight iniciado con backend %s", settings.storage_backend)
    await asyncio.gather(run_user_bot(settings, db), run_admin_bot(settings, db))


if __name__ == "__main__":
    asyncio.run(main())
