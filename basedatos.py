"""Todo el acceso a Postgres (Supabase). Cada función abre su propia transacción."""

import logging
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import psycopg2

import ajustes
from utilidades import etiqueta_texto, repartir_por_dia


# =====================================================================
# CONEXIÓN
# =====================================================================

def conectar():
    """Conecta a Postgres con keepalive y 3 intentos (Supabase corta conexiones ociosas)."""
    ultimo = None
    for intento in range(3):
        try:
            return psycopg2.connect(
                ajustes.DATABASE_URL,
                connect_timeout=10,
                keepalives=1,
                keepalives_idle=30,
                keepalives_interval=10,
                keepalives_count=5,
            )
        except psycopg2.OperationalError as e:
            ultimo = e
            logging.warning("DB: fallo de conexión (intento %d/3): %s", intento + 1, e)
            time.sleep(2 * (intento + 1))
    raise ultimo


@contextmanager
def transaccion():
    """Entrega un cursor. Al salir: commit si todo fue bien, rollback si hubo error, y cierra."""
    conn = conectar()
    try:
        with conn:
            with conn.cursor() as cur:
                yield cur
    finally:
        conn.close()


def con_reintentos(fn, *args, **kwargs):
    """Para el arranque: reintenta sin rendirse hasta que la BD responda."""
    espera = 3
    while True:
        try:
            return fn(*args, **kwargs)
        except Exception:
            logging.exception("Falló %s, reintento en %ss", getattr(fn, "__name__", fn), espera)
            time.sleep(espera)
            espera = min(espera * 2, 60)


# =====================================================================
# ESQUEMA
# =====================================================================

TABLAS = (
    """CREATE TABLE IF NOT EXISTS stats (
        user_id TEXT PRIMARY KEY,
        nombre TEXT NOT NULL,
        username TEXT,
        puntos INTEGER NOT NULL DEFAULT 0
    );""",
    """CREATE TABLE IF NOT EXISTS sesiones_activas (
        user_id TEXT PRIMARY KEY,
        nombre TEXT NOT NULL,
        username TEXT,
        inicio TIMESTAMPTZ NOT NULL
    );""",
    """CREATE TABLE IF NOT EXISTS sesiones (
        id SERIAL PRIMARY KEY,
        user_id TEXT NOT NULL,
        nombre TEXT NOT NULL,
        username TEXT,
        fecha DATE NOT NULL,
        duracion_segundos INTEGER NOT NULL
    );""",
    """CREATE TABLE IF NOT EXISTS config (
        clave TEXT PRIMARY KEY,
        valor TEXT NOT NULL
    );""",
    # Sesiones que la persona no confirmó y esperan decisión de las admins
    """CREATE TABLE IF NOT EXISTS pendientes (
        id SERIAL PRIMARY KEY,
        user_id TEXT NOT NULL,
        nombre TEXT NOT NULL,
        username TEXT,
        fecha DATE NOT NULL,
        segundos_calculados INTEGER NOT NULL,
        creado TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );""",
)

# Columnas agregadas con el tiempo (para bases que ya existían)
MIGRACIONES = (
    "ALTER TABLE stats ADD COLUMN IF NOT EXISTS username TEXT;",
    "ALTER TABLE sesiones_activas ADD COLUMN IF NOT EXISTS username TEXT;",
    "ALTER TABLE sesiones ADD COLUMN IF NOT EXISTS username TEXT;",
    "ALTER TABLE sesiones_activas ADD COLUMN IF NOT EXISTS chat_id BIGINT;",
    "ALTER TABLE sesiones_activas ADD COLUMN IF NOT EXISTS chequeo_en TIMESTAMPTZ;",
    "ALTER TABLE sesiones_activas ADD COLUMN IF NOT EXISTS pregunta_en TIMESTAMPTZ;",
    "ALTER TABLE sesiones_activas ADD COLUMN IF NOT EXISTS pregunta_msg_id BIGINT;",
    "ALTER TABLE sesiones ADD COLUMN IF NOT EXISTS inicio TIMESTAMPTZ;",
    "ALTER TABLE pendientes ADD COLUMN IF NOT EXISTS inicio TIMESTAMPTZ;",
)


def iniciar_db():
    """Crea las tablas si no existen y aplica las migraciones."""
    with transaccion() as cur:
        for sentencia in TABLAS + MIGRACIONES:
            cur.execute(sentencia)


# =====================================================================
# CONFIGURACIÓN GUARDADA
# =====================================================================

def guardar_config(clave: str, valor: str):
    with transaccion() as cur:
        cur.execute("""
            INSERT INTO config (clave, valor) VALUES (%s, %s)
            ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor;
        """, (clave, valor))


def cargar_config() -> dict:
    with transaccion() as cur:
        cur.execute("SELECT clave, valor FROM config;")
        filas = dict(cur.fetchall())

    ahora = datetime.now(ajustes.zona())
    resultado = {
        "keyword": filas.get("keyword", "compte"),
        "keyword_salida": filas.get("keyword_salida", "salgo"),
        "reset_mes": filas.get("reset_mes", str(ahora.month)),
        "reset_anio": filas.get("reset_anio", str(ahora.year)),
        "zona_horas": filas.get("zona_horas"),
    }
    for clave in ("keyword", "keyword_salida", "reset_mes", "reset_anio"):
        if clave not in filas:
            guardar_config(clave, resultado[clave])
    return resultado


# =====================================================================
# PUNTOS, RESET Y RESPALDO
# =====================================================================

def sumar_punto(user_id: str, nombre: str, username: str = None):
    with transaccion() as cur:
        cur.execute("""
            INSERT INTO stats (user_id, nombre, username, puntos)
            VALUES (%s, %s, %s, 1)
            ON CONFLICT (user_id)
            DO UPDATE SET puntos = stats.puntos + 1, nombre = EXCLUDED.nombre, username = EXCLUDED.username;
        """, (user_id, nombre, username))


def obtener_top(limite: int = 10):
    with transaccion() as cur:
        cur.execute("SELECT nombre, puntos FROM stats ORDER BY puntos DESC LIMIT %s;", (limite,))
        return cur.fetchall()


def reset_datos():
    with transaccion() as cur:
        for tabla in ("stats", "sesiones", "sesiones_activas", "pendientes"):
            cur.execute(f"DELETE FROM {tabla};")


def exportar_backup() -> dict:
    with transaccion() as cur:
        cur.execute("SELECT user_id, nombre, username, fecha, duracion_segundos, inicio FROM sesiones ORDER BY id;")
        sesiones = [
            {
                "user_id": f[0],
                "nombre": f[1],
                "username": f[2],
                "fecha": f[3].isoformat(),
                "duracion_segundos": f[4],
                "inicio": f[5].isoformat() if f[5] else None,
            }
            for f in cur.fetchall()
        ]
        cur.execute("SELECT user_id, nombre, username, puntos FROM stats;")
        stats = [
            {"user_id": f[0], "nombre": f[1], "username": f[2], "puntos": f[3]}
            for f in cur.fetchall()
        ]
    return {"sesiones": sesiones, "stats": stats}


def importar_backup(data: dict) -> tuple:
    sesiones = data.get("sesiones", [])
    stats = data.get("stats", [])
    with transaccion() as cur:
        for f in sesiones:
            cur.execute("""
                INSERT INTO sesiones (user_id, nombre, username, fecha, duracion_segundos, inicio)
                VALUES (%s, %s, %s, %s, %s, %s);
            """, (f["user_id"], f["nombre"], f.get("username"), f["fecha"], f["duracion_segundos"], f.get("inicio")))
        for f in stats:
            cur.execute("""
                INSERT INTO stats (user_id, nombre, username, puntos)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (user_id)
                DO UPDATE SET puntos = stats.puntos + EXCLUDED.puntos, nombre = EXCLUDED.nombre, username = EXCLUDED.username;
            """, (f["user_id"], f["nombre"], f.get("username"), f["puntos"]))
    return len(sesiones), len(stats)


# =====================================================================
# SESIONES (una por persona, identificada por user_id)
# =====================================================================

def iniciar_sesion(user_id: str, nombre: str, username: str, chat_id: int):
    """Devuelve (fue_nueva, inicio). Si ya había una sesión activa, no crea otra."""
    with transaccion() as cur:
        cur.execute("""
            INSERT INTO sesiones_activas (user_id, nombre, username, inicio, chat_id, chequeo_en)
            VALUES (%s, %s, %s, NOW(), %s, NOW() + %s)
            ON CONFLICT (user_id) DO NOTHING
            RETURNING inicio;
        """, (user_id, nombre, username, chat_id, ajustes.AVISO_CADA))
        fila = cur.fetchone()
        if fila:
            return True, fila[0]

        cur.execute("""
            UPDATE sesiones_activas
            SET nombre = %s, username = %s,
                chat_id = COALESCE(chat_id, %s),
                chequeo_en = COALESCE(chequeo_en, inicio + %s)
            WHERE user_id = %s
            RETURNING inicio;
        """, (nombre, username, chat_id, ajustes.AVISO_CADA, user_id))
        return False, cur.fetchone()[0]


def registrar_entrada(user_id: str, nombre: str, username: str, chat_id: int):
    """Abre la sesión y, si es nueva, suma un punto al ranking."""
    fue_nueva, inicio = iniciar_sesion(user_id, nombre, username, chat_id)
    if fue_nueva:
        sumar_punto(user_id, nombre, username)
    return fue_nueva, inicio


def cerrar_sesion(user_id: str, nombre: str, username: str = None):
    """Cierra la sesión y la guarda. Devuelve los segundos, o None si no había sesión."""
    with transaccion() as cur:
        cur.execute("DELETE FROM sesiones_activas WHERE user_id = %s RETURNING inicio;", (user_id,))
        fila = cur.fetchone()
        if not fila:
            return None

        inicio = fila[0]
        duracion_segundos = int((datetime.now(timezone.utc) - inicio).total_seconds())
        fecha_local = inicio.astimezone(ajustes.zona()).date()
        cur.execute("""
            INSERT INTO sesiones (user_id, nombre, username, fecha, duracion_segundos, inicio)
            VALUES (%s, %s, %s, %s, %s, %s);
        """, (user_id, nombre, username, fecha_local, duracion_segundos, inicio))
        return duracion_segundos


# =====================================================================
# CHEQUEO "¿AÚN ESTÁS AHÍ?"
# =====================================================================

def reclamar_sesiones_por_preguntar():
    """Marca como 'preguntadas' las sesiones que ya toca chequear y las devuelve."""
    with transaccion() as cur:
        cur.execute("""
            UPDATE sesiones_activas SET pregunta_en = NOW()
            WHERE chat_id IS NOT NULL AND pregunta_en IS NULL AND chequeo_en <= NOW()
            RETURNING user_id, nombre, username, chat_id;
        """)
        return cur.fetchall()


def guardar_msg_id(user_id: str, msg_id):
    with transaccion() as cur:
        cur.execute("""
            UPDATE sesiones_activas SET pregunta_msg_id = %s
            WHERE user_id = %s AND pregunta_en IS NOT NULL;
        """, (msg_id, user_id))


def confirmar_presencia(user_id: str):
    """La persona pulsó 'Sí, sigo aquí'. Devuelve su nombre, o None si ya no aplica."""
    with transaccion() as cur:
        cur.execute("""
            UPDATE sesiones_activas
            SET chequeo_en = NOW() + %s, pregunta_en = NULL, pregunta_msg_id = NULL
            WHERE user_id = %s AND pregunta_en IS NOT NULL
              AND pregunta_en + %s > NOW()
            RETURNING nombre;
        """, (ajustes.AVISO_CADA, user_id, ajustes.ESPERA_RESPUESTA))
        fila = cur.fetchone()
        return fila[0] if fila else None


def pasar_vencidas_a_pendiente():
    """Las sesiones que no respondieron a tiempo pasan a 'pendientes' para que decida una admin."""
    vencidas = []
    with transaccion() as cur:
        cur.execute("""
            SELECT user_id FROM sesiones_activas
            WHERE pregunta_en IS NOT NULL AND pregunta_en + %s <= NOW();
        """, (ajustes.ESPERA_RESPUESTA,))
        ids = [f[0] for f in cur.fetchall()]

        for uid in ids:
            cur.execute("""
                DELETE FROM sesiones_activas WHERE user_id = %s
                RETURNING nombre, username, inicio, pregunta_en, chat_id, pregunta_msg_id;
            """, (uid,))
            fila = cur.fetchone()
            if not fila:
                continue
            nombre, username, inicio, pregunta_en, chat_id, msg_id = fila
            segundos = max(0, int((pregunta_en - inicio).total_seconds()))
            fecha = inicio.astimezone(ajustes.zona()).date()
            cur.execute("""
                INSERT INTO pendientes (user_id, nombre, username, fecha, segundos_calculados, inicio)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING id;
            """, (uid, nombre, username, fecha, segundos, inicio))
            vencidas.append({
                "pid": cur.fetchone()[0], "user_id": uid, "nombre": nombre, "username": username,
                "segundos": segundos, "chat_id": chat_id, "msg_id": msg_id,
            })
    return vencidas


# =====================================================================
# PENDIENTES
# =====================================================================

def finalizar_pendiente(pid: int, segundos: int = None):
    """Guarda un pendiente como sesión (con `segundos` si se indican, o con lo calculado).
    Devuelve (etiqueta, segundos_finales), o None si ya estaba resuelto."""
    with transaccion() as cur:
        cur.execute("""
            DELETE FROM pendientes WHERE id = %s
            RETURNING user_id, nombre, username, fecha, segundos_calculados, inicio;
        """, (pid,))
        fila = cur.fetchone()
        if not fila:
            return None

        user_id, nombre, username, fecha, calculados, inicio = fila
        final = calculados if segundos is None else max(0, int(segundos))
        cur.execute("""
            INSERT INTO sesiones (user_id, nombre, username, fecha, duracion_segundos, inicio)
            VALUES (%s, %s, %s, %s, %s, %s);
        """, (user_id, nombre, username, fecha, final, inicio))
    return etiqueta_texto(nombre, username), final


def existe_pendiente(pid: int) -> bool:
    with transaccion() as cur:
        cur.execute("SELECT 1 FROM pendientes WHERE id = %s;", (pid,))
        return cur.fetchone() is not None


def pendientes_por_username(username: str):
    username = username.lstrip("@").lower()
    with transaccion() as cur:
        cur.execute("SELECT id FROM pendientes WHERE LOWER(username) = %s ORDER BY creado ASC;", (username,))
        return [f[0] for f in cur.fetchall()]


def autoguardar_pendientes_viejos():
    """Si ninguna admin decidió a tiempo, se guarda el tiempo calculado."""
    with transaccion() as cur:
        cur.execute("SELECT id FROM pendientes WHERE creado + %s <= NOW();", (ajustes.ESPERA_ADMIN,))
        ids = [f[0] for f in cur.fetchall()]

    guardados = []
    for pid in ids:
        resultado = finalizar_pendiente(pid, None)
        if resultado:
            guardados.append(resultado)
    return guardados


# =====================================================================
# CONSULTAS PARA /bitacora Y /reporte
# =====================================================================

def resolver_user_id_por_username(username: str):
    username = username.lstrip("@").lower()
    with transaccion() as cur:
        cur.execute("""
            SELECT user_id FROM sesiones WHERE LOWER(username) = %s
            UNION
            SELECT user_id FROM stats WHERE LOWER(username) = %s
            LIMIT 1;
        """, (username, username))
        fila = cur.fetchone()
        return fila[0] if fila else None


def obtener_historial_periodo():
    """Devuelve [(fecha, nombre, username, total_segundos)] con las horas repartidas
    por día (una sesión que cruza la medianoche se parte en dos)."""
    with transaccion() as cur:
        cur.execute("SELECT fecha, nombre, username, duracion_segundos, inicio FROM sesiones;")
        filas = cur.fetchall()

    totales = {}
    usernames = {}
    for fecha, nombre, username, segundos, inicio in filas:
        for dia, seg in repartir_por_dia(inicio, segundos, fecha):
            clave = (dia, nombre)
            totales[clave] = totales.get(clave, 0) + seg
            if username and (clave not in usernames or username > usernames[clave]):
                usernames[clave] = username

    resultados = [
        (dia, nombre, usernames.get((dia, nombre)), total)
        for (dia, nombre), total in totales.items()
    ]
    resultados.sort(key=lambda r: (r[0], -r[3]))
    return resultados


def obtener_historial(user_id: str, dias: int = 14):
    """Devuelve [(fecha, total_segundos, nombre)] de una persona, del día más
    reciente al más antiguo, con las horas repartidas por día."""
    with transaccion() as cur:
        cur.execute("""
            SELECT fecha, nombre, duracion_segundos, inicio
            FROM sesiones WHERE user_id = %s;
        """, (user_id,))
        filas = cur.fetchall()

    desde = datetime.now(ajustes.zona()).date() - timedelta(days=dias)
    totales = {}
    nombres = {}
    for fecha, nombre, segundos, inicio in filas:
        for dia, seg in repartir_por_dia(inicio, segundos, fecha):
            if dia < desde:
                continue
            totales[dia] = totales.get(dia, 0) + seg
            if nombre and (dia not in nombres or nombre > nombres[dia]):
                nombres[dia] = nombre

    return [(dia, totales[dia], nombres.get(dia)) for dia in sorted(totales, reverse=True)]
