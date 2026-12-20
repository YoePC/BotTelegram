# Destinos de cobro personales (Appwrite)

La función de destinos personales usa una tabla nueva llamada `payout_destinations`.
Antes de usarla con `STORAGE_BACKEND=appwrite`, crea la tabla en Appwrite TablesDB
en la misma base de datos configurada para GalloFight.

## Tabla y columnas

ID de tabla: `payout_destinations`

| Columna | Tipo | Requerido | Configuración |
|---|---|---:|---|
| `id` | Integer | Sí | Sin valor predeterminado; ID numérico secuencial de negocio |
| `user_id` | Integer | Sí | Telegram ID del propietario |
| `kind` | Varchar(32) | Sí | `bank_account` o `zelle` |
| `currency` | Varchar(3) | Sí | `USD`, `DOP` o `CUP` |
| `holder_name` | Varchar(100) | Sí | Titular |
| `details` | Varchar(4096) | Sí | Contenido JSON cifrado Fernet |
| `is_active` | Boolean | Sí | Predeterminado `true` |
| `created_at` | Varchar(40) | Sí | ISO-8601 |
| `updated_at` | Varchar(40) | Sí | ISO-8601 |

Crea índices para `id` (único), `user_id` y `is_active`. La tabla debe permitir
las operaciones de lectura, creación y actualización al API key del servidor; no
habilites acceso público ni permisos directos para usuarios finales. Todas las
lecturas deben pasar por el bot, que filtra por Telegram ID.

## Cifrado

Configura la misma variable `PAYMENT_DATA_ENCRYPTION_KEY` en cada instancia que
necesite descifrar estos datos. Conserva la clave actual si ya hay datos cifrados.
No la incluyas en Git, mensajes ni logs. Si se pierde, los datos cifrados no se
pueden recuperar.

## Alcance actual

Esta tabla almacena exclusivamente el destino personal. No crea saldo, no acredita
depósitos y no permite solicitar ni pagar retiros. El saldo heredado de GalloFight
son puntos virtuales y no debe tratarse como dinero. Los retiros y reembolsos
monetarios requieren primero un ledger multimoneda con reservas atómicas,
conciliación, autorización administrativa e idempotencia.
