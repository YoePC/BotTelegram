# Runbook de migración controlada a Convex

Estado: **preparación solamente**. Este documento no ejecuta exportaciones, importaciones ni cambios de backend.

## 1. Condiciones de entrada

No iniciar un ensayo de importación hasta cumplir todo lo siguiente:

- La rama `convexMigration` está actualizada y las suites Python/Convex están verdes.
- Se conoce cuál es la fuente real de producción: SQLite o Appwrite. No mezclar registros de ambas fuentes.
- Se dispone de un deployment Convex de desarrollo separado del deployment que pudiera recibir tráfico real.
- Se verificó el esquema desplegado con `npx convex dev` y `npm run typecheck`.
- Se dispone de acceso de lectura a la fuente y permisos de escritura únicamente al deployment de desarrollo.
- Se confirmó que `PAYMENT_DATA_ENCRYPTION_KEY` actual seguirá protegida y disponible en el entorno Python autorizado. No copiar la clave al deployment Convex.
- Se identificó al responsable del corte y una ventana donde puedan detenerse todas las escrituras.

**Bloqueos inmediatos:** duplicados en IDs heredados, usuarios, wallets, cuentas por usuario/moneda o claves de idempotencia; importes fuera del rango entero seguro; relaciones huérfanas; estados financieros imposibles; diferencias de ledger; o ausencia de respaldo restaurable.

## 2. Respaldo y congelación de la fuente

### SQLite

1. Detener ambos procesos del bot y cualquier tarea que escriba en la base.
2. Crear una copia consistente usando la API de backup de SQLite o `VACUUM INTO`; no copiar a ciegas un archivo mientras SQLite está escribiendo.
3. Guardar el respaldo fuera del repositorio, cifrado y con acceso restringido.
4. Calcular SHA-256 del archivo y guardar tamaño, fecha UTC y versión/commit del código.
5. Probar la restauración en una ruta temporal y ejecutar comprobaciones de integridad (`PRAGMA integrity_check` y `PRAGMA foreign_key_check`, cuando aplique).
6. Mantener el original intacto. No ejecutar importadores sobre la única copia.

### Appwrite

1. Detener todos los escritores, no solo el proceso local.
2. Exportar cada tabla completa mediante paginación, incluyendo todas las columnas necesarias y los IDs numéricos heredados.
3. Conservar metadatos de paginación, conteos y fecha de extracción.
4. Guardar exportación cifrada fuera del repositorio y calcular SHA-256.
5. Verificar que no haya páginas omitidas ni truncadas. No considerar una consulta limitada por defecto como exportación completa.
6. No exportar API keys, tokens de Telegram ni secretos de entorno. Los campos Fernet cifrados se conservan como ciphertext, sin descifrar.

No borrar, truncar ni modificar la fuente después de respaldarla.

## 3. Orden de extracción e importación

El importador futuro debe declarar explícitamente el orden y las dependencias. Orden recomendado:

1. `users`
2. `competitions`
3. `robots`
4. `matches`
5. `competition_robots`
6. `streams` y `results`
7. `wallets`
8. `bets`, `wallet_transactions` y `bet_commissions`
9. `payment_methods`
10. `deposit_requests`
11. `payout_destinations`
12. `cash_accounts`
13. `payout_requests`
14. `cash_ledger`
15. `audit_logs`

La implementación debe confirmar las dependencias reales antes de fijar el orden. Las tablas de relación sin ID propio (`competition_robots`) deben deduplicarse por su clave compuesta. Las wallets se identifican por `telegram_id`; no inventar un ID heredado para ellas.

## 4. Reglas del importador

El importador debe ser una herramienta separada del bot y cumplir:

- Modo `--dry-run` por defecto; escribir requiere una opción explícita y un deployment de desarrollo confirmado.
- Leer exclusivamente desde un snapshot inmutable, nunca desde una base que recibe escrituras.
- Validar esquema, tipos, campos obligatorios, fechas, importes y relaciones antes de insertar.
- Preservar cada ID numérico heredado en el campo `id` correspondiente. Convex `_id` es una identidad física nueva y no sustituye el ID heredado.
- Mantener un mapa por tabla de `(tabla, id heredado) -> _id Convex` solo si una función realmente necesita traducir referencias. Las relaciones de dominio actuales deben seguir usando los IDs heredados donde así lo hacen las funciones del bot.
- Normalizar valores opcionales `None` como campos ausentes cuando el validador Convex espera `v.optional`; nunca convertirlos arbitrariamente a cadenas vacías.
- No recalcular balances ni recrear movimientos financieros. Importar tanto snapshots de cuentas como ledger histórico y compararlos después.
- Conservar ciphertext Fernet exactamente, incluidos `recipient_details`, `payout_destinations.details` y `destination_snapshot`. No cambiar la clave de cifrado.
- Procesar lotes limitados y registrar progreso por tabla, último ID y checksum de lote.
- Ser reanudable e idempotente: antes de insertar, consultar el ID heredado; si existe, comparar contenido y omitir solo cuando sea idéntico. Si difiere, detenerse; no sobrescribir silenciosamente.
- No usar una mutation por fila sin límite. Definir tamaño de lote según límites reales de Convex y probarlo con el volumen de datos del snapshot.
- No importar archivos binarios de prueba de pago si no existe una política explícita para esos archivos; `proof_file_id` puede referenciar un archivo Appwrite que no estará disponible en Convex.

## 5. Validaciones antes y después de importar

Generar un informe de solo lectura con conteos por tabla, IDs mínimos/máximos, IDs duplicados, huérfanos, nulos incompatibles, campos fuera de rango y hashes por lote.

Comparar origen y destino por:

- Conteo de filas y conjunto de IDs heredados en cada tabla.
- Unicidad de `users.telegram_id`, `wallets.telegram_id`, `cash_accounts(user_id,currency)` y `cash_ledger.idempotency_key`.
- Relaciones: robots/usuarios, combates/competencias/robots, apuestas/combates/usuarios, movimientos/apuestas, depósitos/métodos/usuarios y retiros/destinos/cuentas.
- Estado de cada apuesta, su contraparte, liquidación y comisiones.
- Valores y timestamps de cada registro financiero.
- Integridad del ledger por usuario y moneda:
  - `balance_minor = SUM(deposit_credit.amount_minor) + SUM(payout_paid.amount_minor)`
  - `reserved_minor = -SUM(payout_reserve.amount_minor) - SUM(payout_release.amount_minor) + SUM(payout_paid.amount_minor)` (los movimientos `payout_paid` son negativos y reducen la reserva).
  - `available_minor = balance_minor - reserved_minor`
- Coherencia de estados: cada depósito verificado debe tener exactamente un crédito; cada retiro reservado debe tener la transición ledger esperada; ningún pago puede estar confirmado dos veces.
- Cifrado: comprobar que los campos cifrados se copiaron byte por byte, sin mostrar ni registrar su contenido.

El informe debe terminar con PASS/FAIL y detalle de diferencias. Cualquier diferencia financiera bloquea el corte; no se permite autocorregirla.


## 5.1 Preflight implementado (solo lectura)

La primera herramienta de inspección está disponible en
`scripts/preflight_convex_migration.py`. Ejecutar desde la raíz del proyecto:

```powershell
python -m scripts.preflight_convex_migration --source sqlite
python -m scripts.preflight_convex_migration --source appwrite
python -m scripts.preflight_convex_migration --compare
```

Para guardar un informe JSON fuera del repositorio:

```powershell
python -m scripts.preflight_convex_migration --source sqlite --report "$env:TEMP\\gallofight-preflight.json"
```

El comando SQLite abre la base con `mode=ro` y `PRAGMA query_only=ON`, ejecuta
integrity_check y foreign_key_check. Appwrite utiliza exclusivamente list_rows
paginado. Ninguna fuente se modifica. Los informes contienen conteos y códigos
de hallazgos, no datos de pago ni ciphertext.

Para Appwrite, el preflight normaliza IDs numéricos devueltos como texto y recupera claves de negocio desde el ID técnico de fila cuando la columna no viene en la respuesta. Esta normalización solo afecta el informe en memoria; no actualiza Appwrite. Las diferencias de conteos entre fuentes deben investigarse como posible divergencia de datos, no corregirse automáticamente. El modo `--compare` lee ambas fuentes y compara claves de negocio y contenido fila por fila. Informa conteos ausentes por origen, registros modificados, nombres de campos diferentes y duplicados; no muestra valores, nombres, detalles ni IDs originales. Las muestras de claves son prefijos SHA-256 para facilitar el diagnóstico sin exponer identificadores directos. Un resultado FAIL bloquea cualquier importación; no se fusionan fuentes ni se elige automáticamente una fuente ganadora.\n\nLos hallazgos iniciales cubren claves duplicadas, referencias huérfanas,
valores monetarios fuera del entero seguro, monedas inválidas, cuentas
duplicadas, claves de idempotencia y referencias de depósitos repetidas,
conciliación de cash_accounts contra cash_ledger y correspondencia de estados
de depósitos/retiros con sus movimientos. El preflight es una primera barrera,
no sustituye la reconciliación posterior ni demuestra que el origen esté
congelado. No usar `--report` dentro de una carpeta pública o sincronizada.

Pruebas:
```powershell
python -m py_compile scripts/preflight_convex_migration.py tests/test_preflight_convex_migration.py
python -m unittest tests.test_preflight_convex_migration -v
```

## 6. Ensayos obligatorios en desarrollo

- Importar dos veces el mismo snapshot: la segunda ejecución no crea duplicados y confirma igualdad de contenido.
- Interrumpir un lote a mitad y reanudar sin filas parciales o inconsistentes.
- Probar una referencia a una fila inexistente y confirmar que el preflight la rechaza antes de escribir.
- Restaurar el respaldo SQLite/Appwrite en un entorno aislado y repetir la extracción.
- Comparar consultas del bot sobre fixtures equivalentes en backend antiguo y Convex.
- Probar flujos concurrentes de apuestas y finanzas ya cubiertos por la suite, y añadir casos de importación por lotes.
- Validar límites de tamaño de documentos y lotes con datos representativos, sin datos reales sensibles.

## 7. Corte y reversión

Solo después de aprobar todos los ensayos:

1. Anunciar ventana de mantenimiento y detener todos los escritores de SQLite/Appwrite.
2. Tomar respaldo final y exportación final inmutable.
3. Ejecutar importación delta o importación completa determinista en Convex.
4. Ejecutar informe de reconciliación completo; conservar logs sin secretos ni datos bancarios.
5. Mantener el backend anterior congelado e intacto.
6. Activar Convex mediante un cambio de despliegue revisado, no por una edición manual improvisada de variables.
7. Hacer smoke tests de lectura y operaciones no financieras controladas antes de reabrir escrituras.
8. Reabrir tráfico solo con aprobación explícita y monitorizar errores, latencia, conteos y ledger.

### Reversión

Si hay cualquier error de integridad, autorización o conciliación:
- Detener inmediatamente escrituras en Convex.
- No intentar sincronización bidireccional.
- Volver al backend anterior solo si permaneció congelado desde el respaldo final.
- Si ya hubo escrituras nuevas en Convex, exportarlas y reconciliarlas manualmente antes de reabrir el backend anterior; nunca descartarlas sin análisis.
- Conservar snapshots, checksums, logs y reportes para auditoría.

## 8. Estado actual y arranque limpio

Los registros SQLite y Appwrite disponibles son datos de prueba y no se importarán. El camino acordado es iniciar el deployment Convex de desarrollo con tablas vacías y registrar desde el bot únicamente información nueva. No ejecutar el importador ni usar `--compare` como condición de entrada para este camino.

- `bot/main.py` admite `sqlite`, `appwrite` y `convex`; SQLite sigue siendo el valor predeterminado.
- Convex requiere `CONVEX_SITE_URL` (URL HTTPS terminada en `.convex.site`), `BOT_API_SECRET` y al menos un ID positivo en `BOT_ADMIN_IDS`. La misma clave y la allowlist deben estar configuradas en el deployment Convex.
- Convex solo se selecciona al establecer explícitamente `STORAGE_BACKEND=convex`; no se activa automáticamente.
- Mantener SQLite y Appwrite intactos como respaldo temporal. No borrar tablas, truncar datos ni ejecutar operaciones de limpieza remota.
- Antes de habilitar Convex, verificar en el dashboard que el deployment de desarrollo es el correcto y sus tablas están vacías; ejecutar todas las pruebas Python y Convex; comprobar cifrado local y los flujos de apuestas, administración y finanzas.
- No ejecutar `npx convex deploy` ni cambiar un entorno de producción como parte de esta fase.

### Configuración de prueba (solo después de aprobar las suites)

En una copia privada de `.env`, completar `CONVEX_SITE_URL`, `BOT_API_SECRET` y `BOT_ADMIN_IDS`. Mantener `STORAGE_BACKEND=sqlite` hasta confirmar el deployment vacío y la aprobación explícita para la prueba controlada. Para volver atrás, establecer `STORAGE_BACKEND=sqlite`; no se modifica ni elimina la base SQLite.
