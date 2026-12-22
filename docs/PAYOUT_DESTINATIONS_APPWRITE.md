# Destinos de cobro personales (Appwrite)

La función de destinos personales usa una tabla nueva llamada `payout_destinations`.
Antes de usarla con `STORAGE_BACKEND=appwrite`, crea la tabla en Appwrite TablesDB
en la misma base de datos configurada para GalloFight.

## Crear las tablas automáticamente

El repositorio incluye `scripts/setup_appwrite.py`. Desde la raíz del proyecto, con el entorno virtual activo, ejecuta:

```powershell
python -m scripts.setup_appwrite
```

El script es idempotente: crea las tablas, columnas e índices que falten y conserva los que ya existen. Prepara el esquema completo definido por el proyecto, incluidas `payout_destinations`, `cash_accounts`, `cash_ledger` y `payout_requests`.

En el archivo local `.env` configura:
- `APPWRITE_ENDPOINT`
- `APPWRITE_PROJECT_ID`
- `APPWRITE_DATABASE_ID`
- `APPWRITE_SETUP_API_KEY`

La API key de configuración debe tener permisos de administración de tablas, columnas e índices (`tables.write`, `columns.write`, `indexes.write`). No reutilices la API key de ejecución del bot si solo tiene permisos de filas. No pegues la clave en el chat ni la subas a GitHub. El script usa `APPWRITE_SETUP_API_KEY` y no imprime su valor.

Al terminar, verifica en Appwrite Console → Databases → la base configurada → Tables que aparezcan las cuatro tablas y sus índices. Si Appwrite aún está procesando un índice, espera a que su estado sea activo antes de arrancar el bot.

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


## Ledger monetario y solicitudes de retiro (Appwrite)

La fase de ledger agrega tres tablas adicionales. Créelas antes de iniciar el bot con Appwrite:

### `cash_accounts`

| Columna | Tipo | Requerido | Configuración |
|---|---|---:|---|
| `id` | Integer | Sí | ID secuencial único |
| `user_id` | Integer | Sí | Telegram ID |
| `currency` | Varchar(3) | Sí | USD, DOP o CUP |
| `balance_minor` | Integer | Sí | Predeterminado 0 |
| `reserved_minor` | Integer | Sí | Predeterminado 0 |
| `updated_at` | Varchar(40) | Sí | ISO-8601 |

Índices: `id` único, `user_id`, `currency`. La combinación usuario/moneda debe ser única.

### `cash_ledger`

| Columna | Tipo | Requerido | Configuración |
|---|---|---:|---|
| `id` | Integer | Sí | ID secuencial único |
| `user_id` | Integer | Sí | Telegram ID |
| `currency` | Varchar(3) | Sí | USD, DOP o CUP |
| `amount_minor` | Integer | Sí | Movimiento firmado, nunca cero |
| `kind` | Varchar(40) | Sí | Tipo de movimiento |
| `reference_type` | Varchar(32) | Sí | Tipo de referencia |
| `reference_id` | Integer | Sí | ID de la operación |
| `idempotency_key` | Varchar(120) | Sí | Único; impide duplicados |
| `created_at` | Varchar(40) | Sí | ISO-8601 |

Índices: `id` único, `user_id`, `idempotency_key` único.

### `payout_requests`

| Columna | Tipo | Requerido | Configuración |
|---|---|---:|---|
| `id` | Integer | Sí | ID secuencial único |
| `user_id` | Integer | Sí | Telegram ID |
| `destination_id` | Integer | Sí | ID del destino personal |
| `currency` | Varchar(3) | Sí | USD, DOP o CUP |
| `amount_minor` | Integer | Sí | Importe positivo en unidades menores |
| `destination_snapshot` | Varchar(8192) | Sí | JSON cifrado Fernet |
| `status` | Varchar(24) | Sí | pending_review, approved, paid, rejected o cancelled |
| `requested_at` | Varchar(40) | Sí | ISO-8601 |
| `reviewed_by` | Integer | No | ID del administrador |
| `reviewed_at` | Varchar(40) | No | ISO-8601 |
| `review_note` | Varchar(1000) | Sí | Texto; predeterminado vacío |
| `paid_by` | Integer | No | ID del administrador que confirmó el pago |
| `paid_at` | Varchar(40) | No | ISO-8601 |
| `payment_reference` | Varchar(200) | Sí | Referencia externa; predeterminado vacío |

Índices: `id` único, `user_id`, `status`, `destination_id`.

Todas estas tablas deben ser accesibles únicamente mediante la API key del servidor. No concedas permisos de lectura/escritura a usuarios finales. Conserva los índices únicos de `cash_accounts(user_id, currency)` y `cash_ledger(idempotency_key)`. El script `python -m scripts.setup_appwrite` los crea y conserva si ya existen.

## Concurrencia y operación segura

- La implementación Appwrite utiliza transacciones TablesDB y un bloqueo de escritura dentro del proceso para serializar operaciones financieras.
- **Ejecuta una sola instancia del bot contra esta base Appwrite.** El bloqueo es local al proceso y no coordina varios servidores o workers. No escales horizontalmente ni ejecutes dos réplicas hasta implementar un bloqueo distribuido o una estrategia de actualización condicional/CAS y probarla con concurrencia real.
- No elimines los índices únicos. Si una operación encuentra cuentas duplicadas o una reserva inconsistente, debe fallar sin completar el cambio.
- Las pruebas automatizadas simulan la serialización dentro de un único proceso; no sustituyen una prueba de concurrencia contra el proyecto Appwrite real.

**Importante:** los importes se guardan como enteros en unidades menores (por ejemplo, centavos), separados por moneda. La verificación administrativa de un depósito acredita el ledger monetario una sola vez. La aprobación de un retiro conserva la reserva; el saldo se descuenta al registrar el pago con referencia bancaria. El ledger monetario permanece separado de los puntos virtuales de apuestas. Los retiros se gestionan como solicitudes y los pagos se realizan externamente por administradores; el bot no ejecuta transferencias bancarias automáticas. Los reembolsos monetarios permanecen deshabilitados hasta vincularlos a la operación original y darles idempotencia propia.
