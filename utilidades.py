"""Funciones auxiliares: formato de tiempos, texto seguro y reparto por días."""

import html
import re
import unicodedata
from datetime import timedelta

import ajustes


# --- Duraciones ---

def formatear_duracion(segundos: int) -> str:
    horas = segundos // 3600
    minutos = (segundos % 3600) // 60
    if horas and minutos:
        return f"{horas}h {minutos}min"
    if horas:
        return f"{horas}h"
    return f"{minutos}min"


def duracion_intervalos(segundos: int) -> str:
    horas = segundos // 3600
    minutos = (segundos % 3600) // 60
    txt_horas = f"{horas} hora" if horas == 1 else f"{horas} horas"
    txt_min = f"{minutos} minuto" if minutos == 1 else f"{minutos} minutos"
    if horas and minutos:
        return f"{txt_horas} y {txt_min}"
    if horas:
        return txt_horas
    if minutos:
        return txt_min
    return "menos de 1 minuto"


def repartir_por_dia(inicio, segundos: int, fecha_guardada):
    """Reparte una sesión entre los días que abarcó, según la zona de las admins.
    Devuelve [(fecha, segundos), ...]. Ej.: 11:30 PM a 1:30 AM -> 30 min el
    primer día y 1h 30min el siguiente. Las filas viejas, que no guardaron la
    hora de inicio, se quedan completas en la fecha que ya tenían."""
    segundos = int(segundos)
    if inicio is None or segundos <= 0:
        return [(fecha_guardada, segundos)]

    cursor = inicio.astimezone(ajustes.zona())
    fin = cursor + timedelta(seconds=segundos)
    partes = []
    restante = segundos
    while cursor < fin:
        medianoche = (cursor + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        if medianoche >= fin:
            partes.append((cursor.date(), restante))
            break
        tramo = int(round((medianoche - cursor).total_seconds()))
        partes.append((cursor.date(), tramo))
        restante -= tramo
        cursor = medianoche
    return partes


# --- Texto ---

def es_palabra_sola(palabra: str, texto: str) -> bool:
    """True si el mensaje es solo la palabra (ignora signos y mayúsculas)."""
    return re.fullmatch(rf"\W*{re.escape(palabra)}\W*", texto.strip(), re.IGNORECASE) is not None


def sanitizar_texto_pdf(texto: str) -> str:
    """Quita caracteres que las fuentes estándar del PDF no pueden dibujar."""
    if not texto:
        return texto
    normalizado = unicodedata.normalize("NFKC", texto)
    return normalizado.encode("latin-1", "ignore").decode("latin-1")


def esc(texto) -> str:
    return html.escape(str(texto or ""))


def aislar_nombre(texto) -> str:
    """Evita que nombres con texto de derecha a izquierda rompan el mensaje."""
    return f"\u2068{esc(texto)}\u2069"


def etiqueta_texto(nombre, username) -> str:
    return f"@{username}" if username else (nombre or "alguien")


def mencion_html(user_id, nombre, username) -> str:
    if username:
        return f"@{esc(username)}"
    return f'<a href="tg://user?id={user_id}">{esc(nombre or "alguien")}</a>'


# --- Telegram ---

async def avisar_admins(bot, mensaje: str, html_mode: bool = False, reply_markup=None):
    """Manda un mensaje privado a cada admin (si a alguna no le llega, sigue con las demás)."""
    for admin_id in ajustes.ADMIN_IDS:
        try:
            await bot.send_message(
                chat_id=admin_id, text=mensaje,
                parse_mode="HTML" if html_mode else None,
                reply_markup=reply_markup,
            )
        except Exception:
            pass
