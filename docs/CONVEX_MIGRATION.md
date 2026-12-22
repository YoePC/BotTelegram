# Preparación de migración a Convex

Rama de trabajo: `convexMigration` (creada desde `integratedPagos`).

## Estado

Esta rama prepara el backend destino, pero **todavía no cambia el almacenamiento del bot**:
- SQLite y Appwrite siguen siendo los backends activos existentes.
- No se han copiado datos a Convex.
- No se debe configurar `STORAGE_BACKEND=convex` todavía.
- `convex/schema.ts` es el esquema inicial de destino; debe validarse con Convex CLI antes de cualquier importación.
- `convex/health.ts` ofrece una consulta pública no sensible para comprobar el despliegue.
- `convex/users.ts`, `convex/robots.ts` y `convex/competitions.ts` contienen operaciones internas de dominio.
- `convex/http.ts` expone rutas HTTP privadas para el bot; todas exigen `Authorization: Bearer <BOT_API_SECRET>`.
- Las rutas administrativas también validan `admin_id` contra `BOT_ADMIN_IDS`, configurado como variable del deployment Convex.

## Runbook de corte y reversión

El procedimiento operativo detallado para respaldos, congelación de escrituras, importación idempotente, reconciliación, corte y reversión está en [docs/CONVEX_CUTOVER_RUNBOOK.md](./CONVEX_CUTOVER_RUNBOOK.md). Es una guía, no un importador ejecutable. No se ha aprobado ni ejecutado la migración de datos reales.

## Arquitectura objetivo

El bot Telegram continúa en Python/aiogram. El backend de datos será Convex:
- Las funciones de servidor (queries, mutations y actions) se implementan en TypeScript dentro de `convex/`.
- El bot Python se comunicará con las rutas HTTP Actions privadas de Convex mediante `CONVEX_SITE_URL` y `BOT_API_SECRET`; las funciones de dominio permanecen internas y no son invocables directamente desde clientes públicos.
- La capa Python futura será un adaptador asíncrono HTTP que preserve la interfaz que hoy consume `bot/main.py`.
- Las operaciones que deban ser atómicas (apuestas, saldo virtual, verificación de depósitos, reserva/liberación/pago de retiros) se implementan como **una sola mutation** por transición. No se deben hacer secuencias de lecturas y escrituras independientes desde Python.

Las HTTP Actions son la puerta de entrada del servicio Python y pueden invocar funciones internas mediante `ctx.runQuery` y `ctx.runMutation`. Referencia oficial: https://docs.convex.dev/functions/http-actions.

## Esquema y compatibilidad

El esquema incluye las 18 tablas lógicas que hoy existen en el proyecto:
`users`, `matches`, `streams`, `results`, `audit_logs`, `competitions`, `robots`, `competition_robots`, `wallets`, `bets`, `wallet_transactions`, `bet_commissions`, `payment_methods`, `deposit_requests`, `payout_destinations`, `cash_accounts`, `cash_ledger` y `payout_requests`.

Criterios de migración:
1. Mantener temporalmente los IDs numéricos heredados como campo `id`; Convex asigna su propio `_id` de documento.
2. Construir índices Convex para los patrones de consulta, no trasladar SQL ni filtros Appwrite literalmente.
3. Convertir campos opcionales nulos a campos ausentes cuando se inserten documentos; validar expresamente esta normalización en el importador.
4. Preservar las fechas y cantidades en unidades menores enteras.
5. Mantener separadas las tablas `wallets`/apuestas (puntos virtuales) y `cash_accounts`/`cash_ledger` (ledger monetario).
6. Preservar los valores cifrados Fernet de `recipient_details`, `payout_destinations.details` y `destination_snapshot`; la clave actual `PAYMENT_DATA_ENCRYPTION_KEY` no debe cambiar durante la migración.

Convex no declara índices únicos como restricción de esquema. Las mutations deberán aplicar unicidad consultando el índice y escribiendo dentro de la misma transacción. En particular:
- `users.telegram_id`
- `cash_accounts(user_id, currency)`
- `cash_ledger.idempotency_key`
- IDs heredados de cada tabla.

## Fases obligatorias

### Fase 1 — Preparar y validar esquema
- Instalar Node.js LTS y dependencias npm.
- Ejecutar `npx convex dev`, iniciar sesión y crear el proyecto de desarrollo.
- Revisar el esquema que muestra Convex y corregir cualquier incompatibilidad antes de importar datos.
- Ejecutar `npm run typecheck`.

### Fase 2 — Implementar funciones de dominio

#### Primera entrega: usuarios y robots

#### Segunda entrega: competencias e inscripciones

Se añadieron operaciones para crear competencias, consultar/listar competencias, cambiar estado con auditoría, inscribir robots propios y listar robots inscritos. Los estados compatibles con el bot actual son `registration`, `active`, `finished` y `cancelled`. La inscripción solo se admite mientras la competencia esté en `registration` y el robot pertenezca al usuario.

#### Tercera entrega: combates, transmisiones y resultados

Se añadieron `convex/matches.ts` y rutas privadas para crear/listar combates, consultar el estado para apuestas, listar combates de una competencia, iniciar combates, añadir/listar transmisiones y publicar resultados. Crear, iniciar, agregar transmisión y publicar resultado exige administrador configurado en `BOT_ADMIN_IDS`. Al iniciar un combate, las apuestas sin rival se reembolsan y se cierran. Publicar resultado valida el ganador contra el título "A vs B", devuelve apuestas sin rival o todas las apuestas en empate/cancelación, liquida parejas emparejadas con la regla existente (premio 1.9x y comisión 0.1x), actualiza los estados y registra resultado/auditoría dentro de una sola mutation. Un resultado ya publicado no puede aplicarse otra vez.

Se añadieron estas rutas privadas (todas requieren `Authorization: Bearer <BOT_API_SECRET>`):

| Método | Ruta | Operación |
|---|---|---|
| POST | `/bot/users/register` | Registra/actualiza perfil y crea wallet virtual inicial una sola vez |
| GET | `/bot/users/get?telegram_id=...` | Consulta perfil |
| POST | `/bot/users/display-name` | Cambia nombre público |
| POST | `/bot/admin/users/ban` | Bloquea/desbloquea; valida `admin_id` contra `BOT_ADMIN_IDS` y escribe auditoría |
| POST | `/bot/robots/create` | Crea robot; impide nombre duplicado por propietario |
| GET | `/bot/competitions/list?include_finished=false` | Lista competencias visibles; con `true` incluye finalizadas/canceladas |
| GET | `/bot/competitions/get?competition_id=...` | Consulta competencia |
| POST | `/bot/admin/competitions/create` | Crea competencia en estado `registration`; exige administrador configurado |
| POST | `/bot/admin/competitions/status` | Cambia estado con auditoría; exige administrador configurado |
| POST | `/bot/competitions/register-robot` | Inscribe un robot propio mientras hay registro abierto |
| GET | `/bot/competitions/robots?competition_id=...` | Lista robots inscritos con datos públicos del propietario |
| POST | `/bot/admin/matches/create` | Crea combate programado; exige administrador configurado |
| GET | `/bot/matches/list?limit=10&include_all=false` | Lista combates; por defecto solo programados y en vivo |
| GET | `/bot/competitions/matches?competition_id=...` | Lista combates de una competencia con resultado |
| GET | `/bot/matches/get-for-betting?match_id=...` | Consulta estado/fecha del combate y estado de competencia |
| POST | `/bot/admin/matches/start` | Inicia combate y reembolsa apuestas sin rival; exige administrador |
| POST | `/bot/admin/matches/result` | Publica y liquida resultado de forma atómica; exige administrador |
| POST | `/bot/admin/matches/streams/add` | Añade transmisión HTTP(S); exige administrador |
| GET | `/bot/matches/streams?limit=10` | Lista transmisiones con título del combate |
| GET | `/bot/robots/list?owner_telegram_id=...` | Lista robots del propietario |
| GET | `/bot/robots/get?robot_id=...` | Consulta robot por ID heredado |

Las funciones de dominio son `internalQuery`/`internalMutation`; el secreto compartido se valida en la capa HTTP. `BOT_API_SECRET` debe existir tanto en el entorno privado del bot como en Convex. `BOT_ADMIN_IDS` debe configurarse en Convex con los IDs de administradores separados por coma. No colocar valores reales en GitHub ni compartirlos en el chat.

Orden recomendado:
1. Estado de salud, usuarios, robots y competencias.
2. Combates, resultados, transmisiones y rankings.
3. Wallet virtual, apuestas, emparejamientos y comisiones.
4. Métodos de pago y solicitudes de depósitos.
5. Ledger monetario, destinos y retiros, con idempotencia y auditoría.

Las funciones públicas deben validar todos los argumentos y la identidad del usuario. Las funciones administrativas sensibles deben ser internas o exigir una autorización verificada en el servidor. No confiar en un `admin_id` enviado por el cliente Python sin validar que esté autorizado.


#### Cuarta entrega: billetera virtual y mercado de apuestas

Se añadió `convex/bets.ts` con mutations transaccionales para crear apuestas pendientes, aumentarlas y aceptar una apuesta concreta por el mismo importe y el lado opuesto. No existe emparejamiento automático: la apuesta permanece en espera hasta que otro usuario la acepta. También se añadieron consultas para listar apuestas abiertas, agrupar el mercado por lado/importe, consultar las apuestas de un usuario, consultar su billetera y obtener las comisiones acumuladas.

Las operaciones de apuesta:
- Exigen que el combate siga programado y que la fecha no haya llegado; las fechas sin zona horaria se interpretan en `America/Havana`, igual que el backend Python.
- Exigen que la competencia asociada continúe en inscripción.
- Validan importe mínimo de 10 puntos y múltiplos de 10.
- Impiden que un usuario apueste dos veces en el mismo combate o acepte su propia apuesta.
- Descuentan saldo y registran el movimiento en el mismo commit que crea/acepta/aumenta la apuesta.
- Rechazan usuarios bloqueados y no crean saldos nuevos al apostar.

Nuevas rutas privadas:

| Método | Ruta | Operación |
|---|---|---|
| GET | `/bot/wallet/get?telegram_id=...` | Consulta saldo y fecha de agotamiento |
| POST | `/bot/wallet/recharge` | Solicita recarga gratuita de 500 puntos tras 20 minutos sin apuestas activas |
| POST | `/bot/bets/place` | Crea apuesta pendiente y descuenta puntos |
| POST | `/bot/bets/raise` | Aumenta una apuesta pendiente |
| GET | `/bot/bets/open?match_id=...` | Lista apuestas esperando rival |
| POST | `/bot/bets/accept` | Acepta una apuesta existente por el mismo importe |
| GET | `/bot/bets/market?match_id=...` | Agrupa apuestas abiertas por lado e importe |
| GET | `/bot/bets/user?user_id=...&limit=20` | Historial de apuestas del usuario |
| GET | `/bot/admin/bets/commissions?admin_id=...` | Total de comisiones; exige administrador configurado |

Esta entrega aún no activa el adaptador Convex en Python. Antes de migrar hay que probar mutations con datos aislados y comparar cada transición con SQLite/Appwrite, especialmente aceptación concurrente, doble aceptación, saldo agotado, reembolso de apuesta sin rival, empate/cancelación y liquidación de parejas. No cambiar `STORAGE_BACKEND` ni importar saldos todavía.

### Fase 3 — Importador y reconciliación
- Crear exportaciones de solo lectura desde SQLite/Appwrite.
- Importar primero a un deployment Convex de desarrollo.
- Conservar IDs heredados y crear un mapa `tabla + id heredado -> _id Convex`.
- No migrar secretos de Appwrite ni credenciales de Telegram.
- Comparar recuentos por tabla, relaciones, estados y saldos.
- Reconciliar por usuario y moneda: `balance_minor`, `reserved_minor`, suma de ledger e idempotency keys.
- Verificar que no existan claves de idempotencia duplicadas ni reservas sin solicitud correspondiente.
- Hacer ensayos repetibles; nunca importar dos veces sin un mecanismo de deduplicación.

### Fase 4 — Pruebas y corte
- Ejecutar la suite actual contra SQLite y pruebas nuevas de las mutations Convex.
- Probar dos verificaciones simultáneas del mismo depósito, dos retiros simultáneos y doble confirmación de pago.
- Probar restauración desde exportación antes del corte.
- Durante el corte, detener escrituras en el backend antiguo, realizar exportación final, importar delta y reconciliar.
- Cambiar el adaptador del bot a Convex solo después de aprobar todas las verificaciones.
- Mantener Appwrite y su exportación de respaldo en modo solo lectura durante el periodo de observación.

## Seguridad y pagos

- Guardar la URL de despliegue en `CONVEX_URL`; nunca subir claves de despliegue ni tokens al repositorio.
- La clave de despliegue con privilegios administrativos solo puede residir en el servidor. No usarla en mensajes, logs ni cliente público.
- No almacenar CVV, PIN, contraseñas ni códigos de autenticación.
- No descifrar ni exponer datos bancarios salvo en las funciones administrativas autorizadas; auditar cada acceso.
- No activar pagos o transferencias automáticas por el mero hecho de completar la migración.
- Mantener los retiros como flujos con revisión humana y liquidación externa hasta implementar y verificar un proveedor autorizado.
- La migración técnica no sustituye controles legales, de edad, geografía, AML/KYC ni juego responsable.

## Preparar el entorno local

Desde la raíz del proyecto:

```powershell
npm install
npx convex dev
```

En otra terminal, dentro del entorno Python:

```powershell
pip install -r requirements.txt
```

Convex CLI solicitará autenticación y vinculará el proyecto. `CONVEX_URL` identifica el deployment y `CONVEX_SITE_URL` la base HTTP Actions; ambos se generan durante `npx convex dev`. Configura `BOT_API_SECRET` con el mismo valor en el entorno privado del bot y en Convex, y configura `BOT_ADMIN_IDS` en Convex. No pegues aquí tokens ni claves.

Después de añadir o modificar funciones, deja `npx convex dev` activo para que publique los cambios y ejecuta `npm run typecheck` en otra terminal. **No cambies todavía `STORAGE_BACKEND` ni ejecutes un importador.**


### Pruebas automatizadas de Convex

Se incorporó Vitest con `convex-test` para ejecutar las mutations y queries sobre una base en memoria, sin tocar el deployment ni los datos reales. La primera suite cubre:
- Descuento de saldo al apostar y aceptación manual por el lado opuesto.
- Liquidación del ganador, comisión e idempotencia al intentar publicar dos veces el resultado.
- Rechazo de importes inválidos sin modificar el saldo.
- Reembolso de apuestas pendientes sin rival al iniciar el combate.
- Recarga virtual después del periodo de espera.

Después de actualizar la rama, ejecutar:

```powershell
npm install
npm run test:convex
npm run typecheck
python -m unittest discover -s tests -v
```

Estas pruebas en memoria validan la lógica de las funciones, pero no sustituyen una prueba manual controlada en un deployment de desarrollo. Si alguna falla, no conectar todavía el bot ni cambiar el backend activo.


### Quinta entrega: cliente HTTP Python aislado

Se añadió `bot/convex_client.py`, un cliente asíncrono para consumir las HTTP Actions privadas ya implementadas. Usa `CONVEX_SITE_URL` y `BOT_API_SECRET`, envía el secreto mediante Bearer y ejecuta el transporte bloqueante fuera del event loop. Incluye métodos para usuarios, robots, competencias, combates, billetera virtual y apuestas.

También se añadió `tests/test_convex_client.py` para comprobar el mapeo de rutas/payloads, la validación de rutas privadas y la configuración HTTPS.

**Límite deliberado de esta entrega:** el cliente es una capa de transporte, no un reemplazo completo de `Database` ni `AppwriteDatabase`. Todavía faltan las operaciones de administración, rankings completos y, especialmente, los métodos de pagos, depósitos, ledger monetario y retiros. Por eso:
- No se añadió `convex` como opción válida de `STORAGE_BACKEND`.
- `bot/main.py` sigue seleccionando exclusivamente SQLite o Appwrite.
- No cambies `STORAGE_BACKEND` a `convex`.
- No se han enviado datos ni escrituras a Convex desde el bot.

Para validar el cliente localmente:

```powershell
git pull origin convexMigration
python -m unittest discover -s tests -p test_convex_client.py -v
python -m unittest discover -s tests -v
npm run test:convex
npm run typecheck
```

El siguiente trabajo es completar las funciones Convex de pagos/finanzas y luego implementar un adaptador que satisfaga toda la interfaz usada por ambos bots antes de habilitar cualquier selección de backend.


### Sexta entrega: primera capa financiera en Convex

Se añadieron convex/finance.ts, convex/finance.test.ts y rutas HTTP privadas para:
- Crear/listar/activar métodos de pago.
- Registrar depósitos pendientes y revisarlos como verificados/rechazados.
- Crear/listar/desactivar destinos bancarios o Zelle.
- Consultar saldo monetario disponible.
- Crear retiros con reserva atómica, aprobarlos, rechazarlos liberando la reserva y marcarlos pagados con referencia externa.
- Registrar auditoría administrativa al revisar depósitos/retiros y al consultar el snapshot de un retiro.

Los importes se mantienen como enteros en unidades menores. El ledger utiliza claves de idempotencia por depósito/retiro. Las tablas de puntos virtuales y dinero real siguen separadas.

**Protección de datos:** las rutas de Convex reciben los campos sensibles ya cifrados por la capa Python con el formato Fernet existente (PAYMENT_DATA_ENCRYPTION_KEY). Convex conserva el texto cifrado y no tiene la clave. Los listados normales de destinos eliminan el campo cifrado y muestran únicamente masked_details. La ruta administrativa de detalle de retiro devuelve el snapshot cifrado para que el servicio Python autorizado lo descifre después de registrar auditoría. No enviar datos bancarios en claro a estas rutas.

Rutas nuevas:
| Método | Ruta | Uso |
|---|---|---|
| GET | /bot/payment-methods/list?active_only=true | Métodos disponibles sin material cifrado |
| POST | /bot/admin/payment-methods/create | Crea método; exige administrador |
| POST | /bot/admin/payment-methods/toggle | Activa/desactiva método; exige administrador |
| POST | /bot/deposits/create | Registra depósito pendiente |
| GET | /bot/admin/deposits/list?admin_id=... | Lista depósitos; exige administrador |
| POST | /bot/admin/deposits/review | Verifica/rechaza depósito; exige administrador |
| POST | /bot/payout-destinations/create | Guarda destino con datos cifrados |
| GET | /bot/payout-destinations/list?user_id=... | Lista destinos propios enmascarados |
| POST | /bot/payout-destinations/deactivate | Desactiva destino propio sin retiros pendientes |
| GET | /bot/cash/balance?user_id=...&currency=USD | Consulta balance, reservado y disponible |
| POST | /bot/payouts/create | Solicita retiro y reserva saldo |
| GET | /bot/admin/payouts/list?admin_id=... | Lista retiros; exige administrador |
| GET | /bot/admin/payouts/get?admin_id=...&request_id=... | Consulta snapshot cifrado y registra acceso |
| POST | /bot/admin/payouts/review | Aprueba/rechaza/confirma pago externo; exige administrador |

El cliente Python tiene ahora métodos de transporte para estas rutas, pero no se ha conectado al bot. La capa financiera aún no constituye un adaptador completo: faltan historial financiero, búsqueda administrativa, listado administrativo de destinos con datos descifrados bajo auditoría y reconciliación de todas las operaciones contra SQLite/Appwrite. Tampoco se debe considerar terminado el manejo de cifrado hasta validar que el adaptador Python aplique encrypt_payment_details/decrypt_payment_details correctamente en cada flujo.

Pruebas añadidas:
- Verificación de depósito acredita una sola vez y rechaza referencias duplicadas.
- Retiro reserva saldo; no se puede marcar pagado sin aprobación; el pago confirmado descuenta saldo y reserva una sola vez.
- Rechazar retiro libera la reserva.
- Los listados de destinos no revelan el campo cifrado ni datos de otros usuarios.

Ejecutar localmente:

```powershell
git pull origin convexMigration
npm run test:convex
npm run typecheck
python -m unittest discover -s tests -v
```

No cambiar STORAGE_BACKEND, no ejecutar importaciones y no probar con dinero real. Esta entrega requiere validar primero las pruebas automáticas y luego completar las operaciones financieras restantes.


### Séptima entrega: consulta segura de métodos de pago

Se añadió `GET /bot/payment-methods/get?method_id=...`, protegido por el secreto Bearer del servicio. Devuelve el registro de un método activo, incluido el ciphertext Fernet, únicamente al backend Python; el cliente `ConvexHTTPClient.get_payment_method` lo descifra localmente con `PAYMENT_DATA_ENCRYPTION_KEY`. El bot debe mostrar al usuario solo el resultado descifrado necesario para realizar la transferencia, nunca el ciphertext ni la respuesta HTTP cruda.

Además, `listPayoutRequests` elimina `destination_snapshot` de los resultados. Los detalles del destino permanecen disponibles solo mediante la ruta de detalle individual, que registra auditoría antes de responder. Se añadieron pruebas para ambas protecciones.

Esta entrega amplía el transporte y la protección de datos, pero no conecta todavía los handlers del bot con Convex ni completa el adaptador de almacenamiento. Mantén SQLite/Appwrite activo.


### Destinos de retiro: consulta privada y snapshot cifrado

- La ruta privada `GET /bot/payout-destinations/get` exige Bearer y comprueba conjuntamente `user_id`, `destination_id` y que el destino siga activo.
- La ruta solo devuelve el ciphertext Fernet al servicio privado Python. Las listas de destinos continúan mostrando únicamente datos enmascarados.
- `ConvexHTTPClient.get_user_payout_destination` descifra localmente y `create_payout_request_from_destination` genera el snapshot con los datos recuperados del destino propio, lo cifra localmente y recién entonces crea la solicitud.
- Para nuevos flujos de retiro del backend Convex, usar `create_payout_request_from_destination`; no construir ni aceptar snapshots en texto claro desde handlers de Telegram.
- La identidad del usuario debe proceder del contexto autenticado del bot, no de un `user_id` arbitrario enviado por el cliente Telegram. La ruta es exclusivamente para el servicio privado con `BOT_API_SECRET`.
- Esta entrega no activa Convex ni modifica el backend SQLite/Appwrite actualmente utilizado.


### Octava entrega: cifrado local y consultas de historial financiero

El cliente Python ahora cifra localmente los datos de métodos de pago y destinos bancarios/Zelle antes de enviarlos a Convex. Para crear destinos se reciben campos estructurados, se validan y se genera un valor enmascarado; nunca se envían los datos bancarios en claro en el JSON HTTP. El método de pago también cifra `recipient_details` antes de llamar a la ruta administrativa. Se mantiene la clave Fernet únicamente en el servicio Python.

Se añadieron consultas privadas:
- `GET /bot/financial-history/list`: historial propio combinado de depósitos y retiros, con filtros de tipo, estado y moneda, paginación por offset y una fila adicional para detectar si hay más resultados.
- `GET /bot/financial-history/get`: detalle de una solicitud únicamente si pertenece al usuario indicado.
- `GET /bot/admin/financial-history/search`: búsqueda administrativa por identificador `D<id>`, `R<id>` o ID de usuario; exige administrador configurado.

Las respuestas del historial omiten siempre `destination_snapshot`; los datos bancarios descifrados continúan reservados al flujo administrativo auditado de detalle de retiro. La ruta administrativa de búsqueda no devuelve datos secretos.

Pruebas nuevas cubren cifrado previo al transporte, enmascaramiento Zelle, rechazo de cuenta bancaria inválida antes de hacer una petición, filtros y autorización por propietario en historial, y ausencia de snapshots cifrados en las respuestas. Esta entrega no activa ni conecta Convex al bot.


### Séptima entrega: consultas administrativas de usuarios

Se añadieron consultas internas para listar usuarios con paginación, filtrar bloqueados/activos, buscar por ID de Telegram, nombre público, nombre o username y contar usuarios. Las rutas HTTP correspondientes exigen tanto el secreto Bearer como un `admin_id` incluido en `BOT_ADMIN_IDS`. Las respuestas eliminan los metadatos internos de documentos Convex. Se añadieron pruebas de orden, paginación, filtros, búsqueda y conteos.

Rutas:
- `GET /bot/admin/users/list?admin_id=...&limit=10&offset=0&banned_only=true|false`
- `GET /bot/admin/users/search?admin_id=...&term=...&limit=10`
- `GET /bot/admin/users/count?admin_id=...&banned_only=true|false`

El cliente HTTP Python expone `list_users(admin_id, ...)`, `search_users(admin_id, ...)` y `count_users(admin_id, ...)`. Estas operaciones son administrativas y no se deben llamar sin el ID de administrador configurado. Todavía no se habilita Convex como backend del bot.


### Novena entrega: estadísticas individuales y resultados

Se añadieron dos consultas de solo lectura para completar la consulta del historial de apuestas:

- `GET /bot/bets/user/stats?user_id=...`: devuelve el total de apuestas, victorias, derrotas, reembolsos, apuestas abiertas, importe apostado por estado y porcentaje de victorias sobre apuestas liquidadas. Los estados cancelados no se cuentan.
- `GET /bot/results/list?limit=10`: devuelve los resultados más recientes junto al título y juego del combate, con límite entre 1 y 100.

El cliente Python incorpora `get_user_bet_stats(user_id)` y `list_results(limit=10)`. La consulta `list_user_bets` también omite apuestas canceladas para mantener la misma semántica que SQLite.

Las estadísticas no estiman ganancias netas ni ROI: los movimientos de billetera incluyen bloqueos, premios, reembolsos y recargas, por lo que no se debe presentar una cifra de beneficio sin definir y verificar una fórmula equivalente en SQLite y Appwrite. Tampoco se fija todavía una clasificación global; primero debe acordarse su criterio de ordenamiento.

Pruebas añadidas: agregación de estados, exclusión de canceladas, porcentaje de victorias, unión de resultados con título/juego y rutas del cliente Python.

Validación local:

```powershell
git pull origin convexMigration
npx convex dev
npm run typecheck
npm run test:convex
python -m py_compile bot/convex_client.py tests/test_convex_client.py
python -m unittest tests.test_convex_client -v
python -m unittest discover -s tests -v
```

Esta entrega continúa siendo una capa de consultas del cliente HTTP. No conecta Convex al bot ni cambia `STORAGE_BACKEND`; SQLite y Appwrite permanecen como backends operativos.


### Décima entrega: clasificación y estadísticas de competencias

Se añadieron consultas privadas de solo lectura:

- `GET /bot/leaderboards/users?limit=10`: clasificación por victorias. Solo considera apuestas liquidadas (`won` y `lost`), excluye usuarios bloqueados y devuelve victorias, derrotas, total liquidado y porcentaje de victorias. Orden determinista: más victorias, mayor porcentaje, menos derrotas y finalmente ID de usuario.
- `GET /bot/competitions/stats?competition_id=...`: devuelve estado de la competencia, robots inscritos, combates totales, finalizados, en vivo, programados y resultados registrados.

El cliente Python incorpora `get_user_leaderboard(limit=10)` y `get_competition_stats(competition_id)`.

**Clasificación de robots por victorias pendiente:** el esquema actual relaciona robots con inscripciones de competencia, pero los combates solo guardan un título textual y no guardan los IDs de los dos robots participantes. Por eso no es posible atribuir victorias de forma fiable. La solución correcta será añadir relaciones explícitas `robot_a_id` y `robot_b_id` a los combates y completar una migración compatible antes de publicar ese ranking. No se infieren IDs a partir de nombres.

Validación local:

```powershell
git pull origin convexMigration
npx convex dev
npm run typecheck
npm run test:convex
python -m py_compile bot/convex_client.py tests/test_convex_client.py
python -m unittest tests.test_convex_client -v
python -m unittest discover -s tests -v
```

Esta entrega no conecta Convex al bot ni cambia `STORAGE_BACKEND`.


### Undécima entrega: clasificación de robots y participantes explícitos

Se añadieron referencias opcionales en Convex para identificar a los participantes reales de cada combate:
- `matches.robot_a_id` y `matches.robot_b_id`: IDs heredados de los robots que ocupan los lados A y B.
- `matches.winner_robot_id` y `results.winner_robot_id`: ID del ganador cuando el resultado es decisivo.

Al crear un combate se deben indicar ambos participantes o ninguno. El lado A corresponde a `robot_a_id` y el lado B a `robot_b_id`; la consulta de combate para apuestas también devuelve esos IDs. Los IDs deben existir, ser distintos y, si el combate pertenece a una competencia, ambos robots deben estar inscritos en ella. La creación sin IDs sigue permitida para los combates heredados y los casos que todavía no tengan participantes vinculados.

Al publicar un resultado de un combate con participantes identificados:
- Un resultado decisivo exige `winner_robot_id` y solo acepta uno de los dos participantes.
- El nombre del ganador, si se envía, debe coincidir con el nombre del robot asociado al ID.
- Empate o cancelación no asignan ganador y reembolsan las apuestas según el flujo existente.
- La liquidación de apuestas determina el lado ganador mediante los IDs A/B, no por el texto del título.

Para los combates antiguos sin IDs se conserva el mecanismo anterior basado en el título y el texto del ganador en las vistas/historiales compatibles. Los rankings global y por competencia solo contabilizan combates con `robot_a_id`, `robot_b_id` y ganador explícito válido; así se evita atribuir estadísticas por coincidencias de nombres o duplicar registros históricos. No se escriben ni infieren IDs retrospectivamente. Tampoco se cuentan combates programados, pendientes, empates, cancelaciones ni resultados sin ganador inequívoco.

Nuevas consultas privadas:
- `GET /bot/leaderboards/robots?limit=10`: ranking general; incluye robots con cero combates.
- `GET /bot/competitions/leaderboard?competition_id=...&limit=10`: ranking de robots inscritos en esa competencia; devuelve 404 si la competencia no existe.

Ambos rankings muestran victorias, derrotas, combates disputados y porcentaje de victorias. Orden determinista: más victorias, mayor porcentaje, más combates disputados, menos derrotas y menor ID de robot. El cliente Python incorpora `get_robot_leaderboard()` y `get_competition_robot_leaderboard()`, además de `create_match()` y `publish_match_result()` para enviar los IDs explícitos.

**Alcance y compatibilidad:** los campos nuevos son opcionales, por lo que los documentos Convex existentes siguen siendo válidos sin backfill. Esta entrega no modifica las tablas SQLite/Appwrite, no conecta Convex como backend del bot y no cambia `STORAGE_BACKEND`. Antes de usar estos endpoints desde los handlers Telegram, habrá que actualizar ese flujo para seleccionar los dos robots y guardar sus IDs. No rellenar los IDs históricos mediante inferencias.

Validación local después del pull:

```powershell
git pull origin convexMigration
npx convex dev
npm run typecheck
npm run test:convex
python -m py_compile bot/convex_client.py tests/test_convex_client.py
python -m unittest tests.test_convex_client -v
python -m unittest discover -s tests -v
```

No activar Convex como backend ni ejecutar una migración de datos como parte de esta entrega.


## Duodécima entrega: participantes explícitos en administración de Telegram

- El asistente administrativo permite elegir Robot A y Robot B desde los robots registrados. Si el tope pertenece a una competencia, solo aparecen robots inscritos en ella.
- Se impide seleccionar el mismo robot en ambos lados. El título del combate se construye con los nombres elegidos y se guardan los IDs.
- La publicación desde los botones administrativos identifica al ganador mediante el ID del robot. Empate y cancelación son resultados separados y mantienen el reembolso correspondiente.
- Los combates antiguos sin IDs conservan el flujo compatible basado en el título. También existe una vía de creación histórica sin IDs cuando no hay robots disponibles.
- SQLite agrega automáticamente las columnas opcionales `matches.robot_a_id`, `matches.robot_b_id` y `results.winner_robot_id` durante `initialize()`.
- El script idempotente `python -m scripts.setup_appwrite` ahora agrega `robot_a_id` y `robot_b_id` como columnas BigInt opcionales en `matches`, y `winner_robot_id` como columna BigInt opcional en `results`. Ejecutarlo si Appwrite es el backend seleccionado; conserva tablas/columnas existentes y no migra datos.
- Las operaciones de Appwrite sin IDs siguen omitiendo esos atributos para mantener compatibilidad con esquemas antiguos.
- Esta entrega no activa Convex como backend ni migra datos.
## Decimotercera entrega: adaptador Convex y compatibilidad de almacenamiento

Se completó una capa `bot/convex_database.py` que implementa los métodos públicos usados por `Database` y `AppwriteDatabase`, reutilizando el transporte privado de `ConvexHTTPClient`.

Cobertura de la interfaz:
- Usuarios: registro, consulta, alias, bloqueo, listados, búsqueda y conteo administrativo.
- Robots: creación, listados, perfil, historial y ranking global.
- Competencias: creación, consulta, inscripción, participantes, clasificación y cambios de estado.
- Combates: creación con IDs A/B, consulta, streams, inicio, publicación de resultados y resultados históricos.
- Apuestas y cartera virtual: operaciones existentes del cliente Convex, con normalización de retornos para la interfaz del bot.
- Finanzas: métodos de pago, depósitos, destinos de retiro, saldos, historial, solicitudes y revisión administrativa.
- Consultas de destinos administrativos: el ciphertext viaja únicamente por la conexión privada del bot; el descifrado permanece en Python. La consulta de detalles y su auditoría siguen siendo operaciones separadas, como en los handlers actuales.

Se añadieron rutas privadas para perfil de robot, ranking global, comisiones y consulta/auditoría administrativa de destinos. Los perfiles e historiales pueden seguir mostrando combates antiguos mediante sus datos textuales; las clasificaciones solo contabilizan combates con IDs explícitos de ambos participantes y del ganador, sin generar IDs retrospectivamente.

**Compatibilidad de despliegue:** `bot/main.py` no se modifica y no selecciona `ConvexDatabase`. `initialize()` del adaptador es intencionalmente una operación vacía: no migra datos, no crea ni altera tablas y no conmuta el backend. No configurar `STORAGE_BACKEND=convex` todavía.

Validación local:

```powershell
git pull origin convexMigration
npx convex dev
npm run typecheck
npm run test:convex
python -m py_compile bot/convex_client.py bot/convex_database.py tests/test_convex_client.py tests/test_convex_database.py
python -m unittest tests.test_convex_client tests.test_convex_database -v
python -m unittest discover -s tests -v
```

La compatibilidad está implementada y cubierta por pruebas unitarias nuevas; debe considerarse validada solo después de ejecutar estos comandos en el entorno local y revisar sus resultados.


### Decimocuarta entrega: integridad y recuperación del ledger

Se endurecieron las validaciones monetarias para mantener el mismo rango entero seguro en Python y Convex (máximo `9,007,199,254,740,991` unidades menores):
- Las consultas de saldo rechazan cuentas con importes fuera del rango, negativos, reservas negativas o reservas superiores al balance. También detectan más de una cuenta para el mismo usuario/moneda.
- Verificar depósitos comprueba el saldo actual y el resultado de la suma antes de acreditar. Si la suma no es segura, la transacción falla completa: el depósito permanece pendiente y no se agrega movimiento al ledger.
- Crear retiros valida balance, reserva y suma de la nueva reserva antes de escribir.
- Revisar retiros valida la integridad de la cuenta antes de aprobar, liberar o confirmar el pago.
- SQLite y Appwrite rechazan importes nuevos fuera del rango compatible con Convex.

#### Convención contable del ledger

Para cada usuario y moneda, la conciliación esperada se calcula por tipo de movimiento:
- `balance_minor = SUM(deposit_credit.amount_minor) + SUM(payout_paid.amount_minor)`. Los pagos confirmados ya se guardan con importe negativo.
- `reserved_minor = -SUM(payout_reserve.amount_minor) - SUM(payout_release.amount_minor) - SUM(payout_paid.amount_minor)`. La reserva se crea con importe negativo; liberaciones son positivas y pagos confirmados negativos.
- `available_minor = balance_minor - reserved_minor`.

Los movimientos `payout_reserve` y `payout_release` no cambian el balance principal. No se debe reconstruir ni corregir automáticamente una cuenta en producción: primero hay que comparar ledger, cuentas y estados de solicitudes, investigar cualquier diferencia y aprobar una reparación explícita con auditoría.

#### Garantías y límites

- SQLite mantiene la creación de cuenta única por usuario/moneda, la clave de idempotencia única y las operaciones financieras dentro de transacciones de escritura.
- Appwrite tiene índices únicos para cuenta y clave de idempotencia, y las operaciones compuestas usan transacciones. El bloqueo del adaptador es local al proceso; mantener una sola instancia escritora del bot. La detección de referencias de depósitos se hace dentro de esa transacción, pero el esquema actual no tiene un índice único compuesto para referencias. Si se despliegan varios escritores, antes debe limpiarse cualquier duplicado histórico y añadirse esa restricción en Appwrite.
- Convex no ofrece índices únicos declarativos. Las mutations consultan las cuentas y claves de idempotencia dentro de la misma mutation; sus escrituras son atómicas y concurrentes se reintentan según el control de concurrencia de Convex. Los índices del esquema permiten comprobar y detectar duplicados.
- Una mutation/transaction evita estados parciales cuando falla el proceso durante una operación: se confirman conjuntamente la solicitud, la cuenta, el ledger y la auditoría. No se debe dividir una transición financiera en llamadas independientes.
- Los tests nuevos cubren balances fuera de rango, rechazo de crédito que excedería la precisión segura y rollback sin cambio de estado ni movimiento parcial.

Validación local después de actualizar:

```powershell
git pull origin convexMigration
npx convex dev
npm run typecheck
npm run test:convex
python -m py_compile bot/database.py bot/appwrite_database.py tests/test_deposit_requests.py tests/test_appwrite_database.py
python -m unittest tests.test_deposit_requests tests.test_appwrite_database -v
python -m unittest discover -s tests -v
```

Esta entrega no ejecuta conciliaciones contra datos reales, no repara saldos, no migra datos y no activa Convex. Mantener el backend actual hasta revisar todos los resultados.
