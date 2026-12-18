# Robot Arena — Bot de Telegram

Primera versión gratuita del bot para organizar competencias de robots virtuales en videojuegos. Los administradores publican combates, transmisiones y resultados manualmente.

## Qué incluye

- Registro automático de usuarios de Telegram.
- Consulta de competencias abiertas, combates, transmisiones y resultados.
- Registro de robots por usuario e inscripción en competencias.
- Lista pública de robots participantes.
- Asociación de combates a competencias y consulta de enfrentamientos por torneo.
- Perfil básico.
- Comandos administrativos protegidos por una lista de IDs.
- Base de datos SQLite local: no requiere Supabase, Appwrite ni tarjeta de crédito.
- Registro de resultados con historial básico.
- Billetera virtual: 1.000 puntos iniciales y recarga de 500 puntos cada 20 minutos cuando el saldo llega a cero.
- Apuestas virtuales 1 contra 1, emparejadas por importe y orden de llegada.
- Premio del 95 % del fondo emparejado; comisión virtual del 5 %.

> Esta versión utiliza exclusivamente puntos virtuales. No incluye depósitos, pagos ni manejo de dinero real.

## Requisitos

- Windows 10/11 (también funciona en otros sistemas).
- Python 3.10 o superior.
- Una cuenta de Telegram.

## Instalación en Windows

1. Descarga e instala Python desde https://www.python.org/downloads/. Durante la instalación, marca **Add Python to PATH**.
2. Abre PowerShell o CMD.
3. Clona este repositorio:

   ```powershell
   git clone https://github.com/YoePC/BotTelegram.git
   cd BotTelegram
   ```

   Si no tienes Git, puedes descargar el repositorio como ZIP desde GitHub y extraerlo.

4. Crea y activa un entorno virtual:

   ```powershell
   py -m venv .venv
   .venv\Scripts\activate
   ```

5. Instala las dependencias:

   ```powershell
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

6. Crea tu archivo de configuración:

   ```powershell
   Copy-Item .env.example .env
   ```

7. Abre el archivo `.env` con el Bloc de notas y completa:
   - `BOT_TOKEN`: token que te entrega **@BotFather** en Telegram.
   - `ADMIN_IDS`: tu ID numérico de Telegram. Puedes iniciar el bot y enviarle `/id` para conocerlo; luego detén el bot, coloca el ID en `.env` y vuelve a iniciarlo.

   Ejemplo de formato: `ADMIN_IDS=123456789,987654321`

8. Inicia el bot:

   ```powershell
   python -m bot.main
   ```

Mantén esa ventana abierta mientras quieras que el bot esté funcionando. Si apagas la computadora, el bot se desconecta. La base de datos se crea automáticamente en la carpeta `data`.

## Crear el bot en Telegram

1. Abre Telegram y busca **@BotFather**.
2. Envía `/newbot` y sigue las instrucciones.
3. Copia el token y guárdalo únicamente en tu archivo local `.env`.
4. Nunca publiques el token ni lo envíes por chats o repositorios.

## Comandos públicos

- `/start` — iniciar el bot.
- `/ayuda` — ver ayuda.
- `/id` — mostrar tu ID numérico de Telegram.
- `/competencias` — competencias abiertas y activas.
- `/competencia ID` — detalles de una competencia.
- `/registrar_robot Nombre | Descripción` — registrar tu robot.
- `/mis_robots` — ver tus robots registrados.
- `/robot ID` — consultar perfil, estadísticas e historial de un robot.
- `/inscribir_robot ID_COMPETENCIA | ID_ROBOT` — inscribir un robot.
- `/participantes ID_COMPETENCIA` — ver los robots inscritos.
- `/clasificacion ID_COMPETENCIA` — ver la tabla de posiciones de una competencia.
- `/ranking` — ranking global de todos los robots, sumando sus resultados en todas las competencias y combates sin competencia.
- `/combates` — próximos combates y combates en curso.
- `/combates_competencia ID` — consultar los combates de una competencia.
- `/transmisiones` — enlaces de transmisiones publicados.
- `/resultados` — resultados publicados.
- `/perfil` — ver tu perfil.
- `/saldo` — consultar puntos disponibles.
- `/recargar` — reclamar 500 puntos cuando el saldo esté en cero y hayan pasado 20 minutos.
- `/mercado ID_COMBATE` — ver cantidades esperando rival.
- `/apostar ID_COMBATE | A/B | PUNTOS` — apostar por el primer (A) o segundo (B) robot.
- `/mis_apuestas` — consultar el estado de tus apuestas.

## Apuestas virtuales

Cada usuario recibe 1.000 puntos al registrarse. Cuando el saldo llega a cero y no tiene apuestas pendientes, puede usar `/recargar` para recibir 500 puntos; la recarga se habilita tras 20 minutos.

Para apostar se usa `/apostar ID_COMBATE | A/B | PUNTOS`. A representa el primer robot del título del combate y B el segundo. La apuesta mínima es 10 puntos y debe ser múltiplo de 10. Cada usuario solo puede apostar una vez por combate.

El bot descuenta los puntos al registrar la apuesta y busca la apuesta contraria más antigua del mismo importe. Si no encuentra rival, queda esperando. Cuando se emparejan, ambos importes quedan bloqueados. Al iniciar el combate, las apuestas sin rival se reembolsan y las apuestas emparejadas quedan cerradas. El resultado oficial liquida cada pareja: el ganador recibe el 95 % del fondo (por ejemplo, 190 puntos en una pareja de 100 contra 100) y el 5 % restante se registra como comisión virtual. Si hay empate o cancelación, se reembolsan las apuestas.

## Clasificación de competencias

La clasificación de cada torneo se consulta con `/clasificacion ID_COMPETENCIA`. Cada victoria suma 3 puntos y cada derrota 0. Solo se cuentan combates finalizados cuyo título tenga el formato `Nombre del robot A vs Nombre del robot B`, donde ambos robots estén inscritos en esa competencia y el ganador coincida con el nombre registrado (sin distinguir mayúsculas/minúsculas). Los robots inscritos aparecen aunque todavía no tengan resultados.

El ranking global se consulta con `/ranking`. Suma los resultados válidos de todas las competencias y de los combates que no estén asociados a una competencia. Ordena por puntos, victorias, efectividad y combates disputados.

## Comandos de administrador

Configura tu ID en `ADMIN_IDS` antes de usarlos.

- `/nueva_competencia Nombre | Descripción | Fecha de inicio | Fecha de fin`
- `/estado_competencia ID | abierta/activa/finalizada/cancelada`
- `/nuevo_combate Robot Rojo vs Robot Azul | Juego | 2026-12-20 19:00` (sin competencia).
- `/nuevo_combate ID_COMPETENCIA | Robot Rojo vs Robot Azul | Juego | 2026-12-20 19:00` (asociado a una competencia).
- `/transmision ID_COMBATE | YouTube | https://...`
- `/iniciar_combate ID_COMBATE` — marcar el combate en vivo y cerrar apuestas.
- `/comisiones` — consultar la comisión virtual acumulada (solo administradores).
- `/resultado ID_COMBATE | Robot ganador | Detalles opcionales` — publica el resultado y liquida las apuestas.

El ID del combate aparece en las listas del bot. Para registrar un resultado, el combate debe existir.

## Datos y copias de seguridad

La base de datos se guarda en `data/robot_arena.db`. Para hacer una copia de seguridad, detén el bot y copia ese archivo a otro lugar seguro. No subas la base de datos ni el archivo `.env` a GitHub.

## Próximas mejoras

- Panel administrativo web.
- Edición y cancelación de combates.
- Panel administrativo web.
- Publicación automática de avisos.
- Copias de seguridad guiadas.

## Aviso

Este proyecto es una herramienta de organización y publicación de resultados. Antes de añadir apuestas, premios financiados por participantes, depósitos o pagos, revisa la normativa aplicable y consulta asesoría legal cualificada.
