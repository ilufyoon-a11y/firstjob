"""Constantes, configuración y estado compartido del bot."""

import os
from datetime import timedelta, timezone

# --- Variables de entorno (variables a usar en render) ---

TOKEN = os.environ.get("TOKEN")
DATABASE_URL = os.environ.get("DATABASE_URL")
PORT = int(os.environ.get("PORT", 8080))

# --- Admins ---
ADMIN_IDS = (6905064136, 7740467368)

# --- Tiempos del "¿Aún estás ahí?" ---

AVISO_CADA = timedelta(hours=3)            # cada cuánto se pregunta
ESPERA_RESPUESTA = timedelta(minutes=30)   # cuánto tiene la persona para responder
ESPERA_ADMIN = timedelta(hours=6)          # cuánto esperan los admins antes del autoguardado

# --- Textos de fechas ---
DIAS_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
MESES_ES = ["", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
            "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]

# --- Valores editables en caliente (se guardan en la tabla `config`) ---

valores = {
    "keyword": "compte",
    "keyword_salida": "salgo",
    "reset_mes": None,
    "reset_anio": None,
}

# --- Zona horaria de Min (México, UTC-6, por defecto; se cambia con /zona) ---

_zona = timezone(timedelta(hours=-6))


def zona() -> timezone:
    return _zona


def horas_zona() -> int:
    return int(_zona.utcoffset(None).total_seconds() // 3600)


def fijar_zona(horas: int) -> None:
    global _zona
    _zona = timezone(timedelta(hours=horas))
