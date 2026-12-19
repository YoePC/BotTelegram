"""Cifrado autenticado para datos de destino de métodos de pago."""
import os

from cryptography.fernet import Fernet, InvalidToken

_PREFIX = "enc:v1:"


def _cipher() -> Fernet:
    key = os.getenv("PAYMENT_DATA_ENCRYPTION_KEY", "").strip()
    if not key:
        raise RuntimeError(
            "Falta PAYMENT_DATA_ENCRYPTION_KEY. Configura una clave Fernet antes de crear o consultar métodos."
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError("PAYMENT_DATA_ENCRYPTION_KEY no es una clave Fernet válida.") from exc


def encrypt_payment_details(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Los datos del destinatario son obligatorios.")
    if value.startswith(_PREFIX):
        raise ValueError("Formato de datos de destinatario no válido.")
    token = _cipher().encrypt(value.encode("utf-8")).decode("ascii")
    return _PREFIX + token


def decrypt_payment_details(value: str) -> str:
    if not value or not value.startswith(_PREFIX):
        # Compatibilidad con métodos antiguos que solo contenían datos no cifrados.
        return value or ""
    token = value[len(_PREFIX):]
    try:
        return _cipher().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError(
            "No se pudieron descifrar los datos de pago. Comprueba la clave PAYMENT_DATA_ENCRYPTION_KEY."
        ) from exc
