"""Tarea de fondo que corre cada minuto: '¿Aún estás ahí?', pendientes y autoguardado."""

import asyncio
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

import ajustes
import basedatos as db
from utilidades import avisar_admins, duracion_intervalos, esc, etiqueta_texto, formatear_duracion, mencion_html


async def _preguntar_presencia(bot):
    """Pregunta '¿aún estás ahí?' a quienes ya les toca el chequeo."""
    for user_id, nombre, username, chat_id in await asyncio.to_thread(db.reclamar_sesiones_por_preguntar):
        try:
            teclado = InlineKeyboardMarkup([[
                InlineKeyboardButton("Sí, sigo aquí", callback_data=f"aqui:{user_id}")
            ]])
            mensaje = await bot.send_message(
                chat_id=chat_id,
                text=f"{mencion_html(user_id, nombre, username)}, ¿aún estás ahí? 👀\n",
                parse_mode="HTML",
                reply_markup=teclado,
            )
            await asyncio.to_thread(db.guardar_msg_id, user_id, mensaje.message_id)
        except Exception:
            logging.exception("No pude enviar el '¿Aún estás ahí?'")


async def _avisar_vencidas(bot):
    """A quienes no respondieron a tiempo: se les cierra el chequeo y se pregunta a las admins qué hacer."""
    espera = duracion_intervalos(int(ajustes.ESPERA_RESPUESTA.total_seconds()))

    for v in await asyncio.to_thread(db.pasar_vencidas_a_pendiente):
        etiqueta = etiqueta_texto(v["nombre"], v["username"])

        if v["chat_id"] and v["msg_id"]:
            try:
                await bot.edit_message_text(
                    chat_id=v["chat_id"], message_id=v["msg_id"],
                    text=f"⏰ {etiqueta} no respondió al chequeo.",
                )
            except Exception:
                pass

        teclado = InlineKeyboardMarkup([[
            InlineKeyboardButton(f"Guardar {formatear_duracion(v['segundos'])}", callback_data=f"pok:{v['pid']}"),
            InlineKeyboardButton("Definir los segundos", callback_data=f"pdef:{v['pid']}"),
        ]])
        sin_user = "" if v["username"] else f" (sin @usuario, ID <code>{v['user_id']}</code>)"
        aviso = (
            f"⚠️ <b>{esc(etiqueta)}</b>{sin_user} no respondió al «¿Aún estás ahí?» en {espera}.\n"
            f"Descontando el tiempo de espera para su respuesta, estuvo activa(o) <b>{formatear_duracion(v['segundos'])}</b>.\n\n"
            f"¿Qué hago? Si decides no configurar el tiempo correcto de su activación, guardaré ese tiempo automáticamente.\n"
        )
        await avisar_admins(bot, aviso, html_mode=True, reply_markup=teclado)


async def _autoguardar_viejos(bot):
    """Si las admins no decidieron a tiempo, se guarda el tiempo calculado y se les avisa."""
    for nombre, seg in await asyncio.to_thread(db.autoguardar_pendientes_viejos):
        await avisar_admins(
            bot,
            f"No se registró ninguna respuesta, por lo tanto, se registró automáticamente {formatear_duracion(seg)} para {nombre}.",
        )


async def _revisar_sesiones(bot):
    await _preguntar_presencia(bot)
    await _avisar_vencidas(bot)
    await _autoguardar_viejos(bot)


async def _vigilante(app):
    while True:
        try:
            await _revisar_sesiones(app.bot)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("Fallo en el vigilante de sesiones")
        await asyncio.sleep(60)


def _lanzar_vigilante(app):
    tarea = asyncio.create_task(_vigilante(app))
    app.bot_data["vigilante"] = tarea

    def _si_muere(t):
        # Si la tarea termina sola (no por cancelación), se vuelve a lanzar.
        if not t.cancelled():
            logging.error("El vigilante terminó inesperadamente (%r); relanzando", t.exception())
            try:
                _lanzar_vigilante(app)
            except Exception:
                logging.exception("No pude relanzar el vigilante")

    tarea.add_done_callback(_si_muere)


async def post_init(app):
    _lanzar_vigilante(app)


async def post_shutdown(app):
    """Al apagar el bot, cancela el vigilante limpiamente (evita el aviso 'Task was destroyed')."""
    tarea = app.bot_data.get("vigilante")
    if tarea and not tarea.done():
        tarea.cancel()
        await asyncio.gather(tarea, return_exceptions=True)
