"""Reglas de horario para aceptar apuestas."""
from datetime import datetime
from zoneinfo import ZoneInfo

LOCAL_TIMEZONE = ZoneInfo("America/Havana")


def is_betting_time_open(scheduled_at: str, now: datetime | None = None) -> bool:
    """Solo permite apostar antes del horario programado (hora de Cuba si no hay zona)."""
    try:
        scheduled = datetime.fromisoformat(str(scheduled_at).strip())
    except (TypeError, ValueError):
        return False
    if scheduled.tzinfo is None:
        scheduled = scheduled.replace(tzinfo=LOCAL_TIMEZONE)
    current = now or datetime.now(LOCAL_TIMEZONE)
    if current.tzinfo is None:
        current = current.replace(tzinfo=LOCAL_TIMEZONE)
    return current < scheduled
