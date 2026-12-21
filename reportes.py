"""Comandos, monitor de mensajes, botones y manejador global de errores."""

import asyncio
import json
import logging
import random
import re
import time
from datetime import datetime, timezone
from functools import wraps

from telegram import ReactionTypeCustomEmoji, ReactionTypeEmoji, Update
from telegram.error import Conflict, NetworkError
from telegram.ext import ContextTypes

import ajustes
import basedatos as db
from ajustes import ADMIN_IDS, DIAS_ES, MESES_ES, valores
from reportes import generar_pdf_general
from utilidades import (
    aislar_nombre, avisar_admins, duracion_intervalos, es_palabra_sola, esc,
    etiqueta_texto, formatear_duracion, mencion_html,
)

FRASES_TRABAJA = [
    "Menos drama y más pala, {objetivo}. El puesto de arriba no se gana siendo un flojo.",
    "A ver si así como chismeas, chambearas, {objetivo}.",
    "Oh, nena… menos carita bonita y más cartera llena, {objetivo}.",
    "Oh, nena {objetivo}… muy icónica, pero poco productiva.",
    "Admin y fantasma no es el mismo puesto, actívate {objetivo}.",
    "¿Qué tal si en vez de estar aquí chismeando, {objetivo}, te pones a chambear?",
    "Menos ghosteo y más movimiento, {objetivo}",
    "Amorcito {objetivo}, tú muy presente… espiritualmente, porque en el cc no.",
]

# Frases pendientes de salir: no se repite ninguna hasta que salgan todas
_bolsa_frases = []
_ultima_frase = None


def _siguiente_frase() -> str:
    global _ultima_frase
    if not _bolsa_frases:
        _bolsa_frases.extend(random.sample(FRASES_TRABAJA, len(FRASES_TRABAJA)))
        # Al empezar otra vuelta, que no repita la última que salió
        if _bolsa_frases[-1] == _ultima_frase:
            _bolsa_frases[0], _bolsa_frases[-1] = _bolsa_frases[-1], _bolsa_frases[0]
    _ultima_frase = _bolsa_frases.pop()
    return _ultima_frase


# Reacción al "compte" ya registrado (confirma que el bot está vivo y que contó la activación)
REACCION_EMOJI = "✍"                          # reacción al activar (y respaldo del premium)
REACCION_PREMIUM_ID = "4960851921695934137"   # emoji premium de Min, guardado para cuando tenga Premium


async def _reaccionar(update: Update):
    """Reacciona al mensaje. Si falla (reacción no permitida, red...), no afecta al registro."""
    intentos = []
    if REACCION_PREMIUM_ID:
        intentos.append(ReactionTypeCustomEmoji(REACCION_PREMIUM_ID))
    intentos.append(ReactionTypeEmoji(REACCION_EMOJI))

    for reaccion in intentos:
        try:
            await update.message.set_reaction(reaccion)
            return
        except Exception:
            logging.warning("No pude reaccionar con %r", reaccion, exc_info=True)


def solo_admin(mensaje_rechazo: str):
    """Decorador: si quien escribe no es admin, responde `mensaje_rechazo` y no ejecuta el comando."""
    def decorador(func):
        @wraps(func)
        async def envoltura(update: Update, context: ContextTypes.DEFAULT_TYPE):
            if update.effective_user.id not in ADMIN_IDS:
                await update.message.reply_text(mensaje_rechazo)
                return
            await func(update, context)
        return envoltura
    return decorador


# =====================================================================
# COMANDOS PARA TODAS
# =====================================================================

async def ayuda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    menu = (
        "<b>Manual de Operaciones (Comandos)</b>\n\n"
        "<code>/top</code> → 𝖬𝗎𝖾𝗌𝗍𝗋𝖺 𝖾𝗅 𝗍𝗈𝗉 𝖽𝖾 𝖺𝖼𝗍𝗂𝗏𝗂𝖽𝖺𝖽.\n"
        "<code>/reset</code> → 𝖱𝖾𝗂𝗇𝗂𝖼𝗂𝖺 𝖾𝗅 𝖼𝗈𝗇𝗍𝖺𝖽𝗈𝗋 𝖽𝖾 𝗆𝖾𝗇𝗌𝖺𝗃𝖾𝗌.\n"
        "<code>/setkeyword &lt;palabra&gt;</code> → 𝖢𝖺𝗆𝖻𝗂𝖺 𝗅𝖺 𝗉𝖺𝗅𝖺𝖻𝗋𝖺 𝖽𝖾 𝗏𝗂𝗀𝗂𝗅𝖺𝗇𝖼𝗂𝖺.\n"
        "<code>/trabaja [@usuario]</code> → 𝖬𝖾𝗇𝗌𝖺𝗃𝖾 𝖽𝖾 𝗌𝗈𝖻𝗋𝖾𝖾𝗑𝗉𝗅𝗈𝗍𝖺𝖼𝗂ó𝗇 𝖼𝗋𝖾𝖺𝗍𝗂𝗏𝖺.\n"
        "<code>/help</code> → 𝖬𝗎𝖾𝗌𝗍𝗋𝖺 𝖾𝗌𝗍𝖾 𝗆𝖾𝗇𝗌𝖺𝗃𝖾."
    )
    await update.message.reply_text(menu, parse_mode="HTML")


async def top(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ranking = await asyncio.to_thread(db.obtener_top, 10)
    if not ranking:
        await update.message.reply_text(" No hay datos aún. ¡A trabajar!")
        return

    mensaje = "🏆 <b>TOP DE COMPTES</b>\n\n"
    for i, (nombre, puntos) in enumerate(ranking, 1):
        puesto = {1: "🥇", 2: "🥈", 3: "🥉"}.get(i, f"{i}.")
        mensaje += f"{puesto} <b>{aislar_nombre(nombre)}</b>: {puntos} {'vez' if puntos == 1 else 'veces'}\n"
    await update.message.reply_text(mensaje, parse_mode="HTML")


async def bitacora(update: Update, context: ContextTypes.DEFAULT_TYPE):
    solicitante_id = update.effective_user.id

    if context.args:
        if solicitante_id not in ADMIN_IDS:
            await update.message.reply_text(" Solo el admin puede ver el historial de otra persona.")
            return
        objetivo_id = await asyncio.to_thread(db.resolver_user_id_por_username, context.args[0])
        if not objetivo_id:
            await update.message.reply_text(" Aun no hay actividad registrada por parte de esta(e) admin...")
            return
    else:
        objetivo_id = str(solicitante_id)

    filas = await asyncio.to_thread(db.obtener_historial, objetivo_id, 14)
    if not filas:
        await update.message.reply_text(" Aun no hay actividad registrada por parte de esta(e) admin...")
        return

    mensaje = f" <b>Historial de {esc(filas[0][2])}</b>\n\n"
    for fecha, total_segundos, _nombre in filas:
        mensaje += f"─ {DIAS_ES[fecha.weekday()]} {fecha.strftime('%d/%m')} → {formatear_duracion(int(total_segundos))}\n"
    await update.message.reply_text(mensaje, parse_mode="HTML")


async def trabaja(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mensaje = update.effective_message
    respondido = mensaje.reply_to_message
    objetivo = None

    if context.args:
        objetivo = esc(" ".join(context.args))
    # En grupos con temas, un mensaje normal "responde" a la creación del tema
    elif respondido and not respondido.forum_topic_created and respondido.from_user:
        autor = respondido.from_user
        objetivo = mencion_html(autor.id, autor.first_name, autor.username)

    frase = _siguiente_frase()
    if objetivo:
        frase = frase.replace("{objetivo}", objetivo)
    else:
        # Quita el hueco junto con la coma o el espacio que lo precede
        frase = re.sub(r",?\s*\{objetivo\}", "", frase)

    await mensaje.reply_text(frase, parse_mode="HTML")


# =====================================================================
# COMANDOS SOLO ADMIN
# =====================================================================

@solo_admin(" Solo el admin puede ver el reporte general.")
async def reporte(update: Update, context: ContextTypes.DEFAULT_TYPE):
    filas = await asyncio.to_thread(db.obtener_historial_periodo)
    if not filas:
        await update.message.reply_text(" No hay actividad registrada desde el último reset.")
        return

    await update.message.reply_text("Generando el reporte del periodo actual, esto tardará unos segundos...")

    mes = MESES_ES[int(valores["reset_mes"])]
    pdf = await asyncio.to_thread(generar_pdf_general, filas)
    await update.message.reply_document(
        document=pdf,
        filename=f"reporte_{mes.lower()}.pdf",
        caption=f" Reporte de actividad — {mes}",
    )


async def _enviar_respaldo(bot, chat_id: int, data: dict, caption: str) -> bool:
    """Manda el respaldo en JSON por privado. Devuelve False si no se pudo (p. ej. no inició al bot)."""
    contenido = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    try:
        await bot.send_document(chat_id=chat_id, document=contenido, filename="respaldo.json", caption=caption)
        return True
    except Exception:
        logging.warning("No se pudo enviar el respaldo por privado", exc_info=True)
        return False


@solo_admin(" Solo el admin puede reiniciar el contador.")
async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = await asyncio.to_thread(db.exportar_backup)
    if data["sesiones"] or data["stats"]:
        enviado = await _enviar_respaldo(
            context.bot, update.effective_user.id, data,
            "Si reseteaste los datos sin querer, responde a este archivo con /restore para restaurar el historial.",
        )
        if not enviado:
            await update.message.reply_text(
                " No se pudo mandar el archivo de respaldo por privado. Inicia primero al bot y vuelve a intentar /reset."
            )
            return

    await asyncio.to_thread(db.reset_datos)

    ahora = datetime.now(ajustes.zona())
    valores["reset_mes"] = str(ahora.month)
    valores["reset_anio"] = str(ahora.year)
    await asyncio.to_thread(db.guardar_config, "reset_mes", valores["reset_mes"])
    await asyncio.to_thread(db.guardar_config, "reset_anio", valores["reset_anio"])

    await update.message.reply_text(" Contador y registros reiniciados a cero.")


@solo_admin(" Solo el admin puede cargar el respaldo.")
async def export_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = await asyncio.to_thread(db.exportar_backup)
    if not data["sesiones"] and not data["stats"]:
        await update.message.reply_text(" No hay datos guardados todavía para respaldar.")
        return

    enviado = await _enviar_respaldo(
        context.bot, update.effective_user.id, data,
        " Archivo de respaldo generado con exito.\n\nResponde a este archivo con /restore para restaurarlo cuando quieras.",
    )
    if not enviado:
        await update.message.reply_text(
            " No se pudo enviar el backup por privado. Inicia primero al bot y vuelve a intentar /export."
        )


@solo_admin(" Solo el admin puede restaurar la base de datos.")
async def restore(update: Update, context: ContextTypes.DEFAULT_TYPE):
    documento = update.message.document
    if not documento and update.message.reply_to_message:
        documento = update.message.reply_to_message.document

    if not documento:
        await update.message.reply_text(" Adjunta el archivo backup.json (o responde a el) usando /restore.")
        return

    try:
        archivo_tg = await context.bot.get_file(documento.file_id)
        contenido = await archivo_tg.download_as_bytearray()
        data = json.loads(bytes(contenido).decode("utf-8"))
    except Exception:
        await update.message.reply_text(" Este archivo debe ser un .json.")
        return

    total_sesiones, total_stats = await asyncio.to_thread(db.importar_backup, data)
    await update.message.reply_text(
        f"Base de datos restaurada: {total_sesiones} sesiones y {total_stats} registros de puntos recuperados."
    )


@solo_admin(" Solo el admin puede cambiar la zona horaria.")
async def zona(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(
            f" Zona actual: UTC{ajustes.horas_zona():+d}\nUso: /zona <horas>  (ej. /zona -6 México, /zona -5 Perú)"
        )
        return

    try:
        horas = int(context.args[0])
        if not -12 <= horas <= 14:
            raise ValueError
    except ValueError:
        await update.message.reply_text(" Pon un número entero de horas, por ejemplo /zona -6")
        return

    ajustes.fijar_zona(horas)
    await asyncio.to_thread(db.guardar_config, "zona_horas", str(horas))
    await update.message.reply_text(
        f" Zona horaria cambiada a UTC{horas:+d}. Los reportes de las sesiones nuevas ya usan esta zona."
    )


@solo_admin(" Solo el admin puede cambiar la palabra clave.")
async def setkeyword(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Uso: <code>/setkeyword &lt;nueva_palabra&gt;</code>", parse_mode="HTML")
        return

    nueva_palabra = context.args[0].lower()
    valores["keyword"] = nueva_palabra
    await asyncio.to_thread(db.guardar_config, "keyword", nueva_palabra)
    await update.message.reply_text(f" Palabra clave cambiada a: <b>{esc(nueva_palabra)}</b>", parse_mode="HTML")


@solo_admin("Solo el admin puede definir el tiempo.")
async def definir(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private":
        await update.message.reply_text("Este comando solo funciona por privado conmigo.")
        return
    if len(context.args) != 2 or not context.args[1].isdigit():
        await update.message.reply_text("Uso: <code>/definir &lt;@usuario&gt; &lt;segundos&gt;</code>", parse_mode="HTML")
        return

    ids = await asyncio.to_thread(db.pendientes_por_username, context.args[0])
    if not ids:
        await update.message.reply_text("Esta(e) admin no tiene sesiones pendientes.")
        return

    resultado = await asyncio.to_thread(db.finalizar_pendiente, ids[0], int(context.args[1]))
    if not resultado:
        await update.message.reply_text("La sesión pendiente ya fue resuelta.")
        return

    nombre, seg = resultado
    restantes = len(ids) - 1
    extra = f"\nLe quedan {restantes} pendiente(s) más." if restantes else ""
    await update.message.reply_text(f"Se registró {formatear_duracion(seg)} ({seg} s) para {nombre}.{extra}")


# =====================================================================
# MONITOR DE MENSAJES (palabra de entrada / salida)
# =====================================================================

async def _responder_segundos_pendiente(update: Update, context: ContextTypes.DEFAULT_TYPE, texto: str) -> bool:
    """Si una admin eligió 'Definir los segundos' y ahora manda el número, lo registra.
    Devuelve True si el mensaje era esa respuesta."""
    pid = context.user_data.get("definiendo")
    if not (pid and update.effective_chat.type == "private" and texto.strip().isdigit()):
        return False

    context.user_data.pop("definiendo", None)
    resultado = await asyncio.to_thread(db.finalizar_pendiente, pid, int(texto.strip()))
    if resultado:
        nombre, seg = resultado
        await update.message.reply_text(f"Se registró {formatear_duracion(seg)} ({seg} s) para {nombre}.")
    else:
        await update.message.reply_text("La sesión pendiente ya fue resuelta.")
    return True


async def _registrar_entrada(update: Update, context: ContextTypes.DEFAULT_TYPE):
    usuario = update.effective_user
    try:
        fue_nueva, inicio = await asyncio.to_thread(
            db.registrar_entrada, str(usuario.id), usuario.first_name, usuario.username, update.effective_chat.id
        )
    except Exception as error:
        logging.exception("Fallo guardando el registro de entrada")
        await avisar_admins(
            context.bot,
            f"No se pudo registrar la entrada de {etiqueta_texto(usuario.first_name, usuario.username)} (falló la base de datos): {error}",
        )
        return

    if fue_nueva:
        logging.info("Registro: %s dijo %s", usuario.first_name, valores["keyword"])
        await _reaccionar(update)
    else:
        llevas = int((datetime.now(timezone.utc) - inicio).total_seconds())
        await update.message.reply_text(
            f"<b>{esc(usuario.first_name)}</b>, ya tienes una sesión activa (de {formatear_duracion(llevas)}). Sigo contando 😉",
            parse_mode="HTML",
        )


async def _registrar_salida(update: Update, context: ContextTypes.DEFAULT_TYPE):
    usuario = update.effective_user
    try:
        segundos = await asyncio.to_thread(db.cerrar_sesion, str(usuario.id), usuario.first_name, usuario.username)
    except Exception as error:
        logging.exception("Fallo el registro de salida")
        await avisar_admins(
            context.bot,
            f"No se pudo registrar la salida de {etiqueta_texto(usuario.first_name, usuario.username)} (falló la base de datos): {error}",
        )
        return

    if segundos is not None:
        horas, minutos = segundos // 3600, (segundos % 3600) // 60
        if horas:
            articulo = "la" if horas == 1 else "las"
        else:
            articulo = "el" if minutos == 1 else "los"

        if segundos < 60:
            texto = "Se ha registrado con éxito tu actividad de menos de 1 minuto"
        else:
            texto = f"Se ha registrado con éxito {articulo} {duracion_intervalos(segundos)} que estuviste activa(o)"

        await update.message.reply_text(
            f"<b>{texto}</b>",
            parse_mode="HTML",
        )
        logging.info("Salida: %s estuvo activo %s", usuario.first_name, formatear_duracion(segundos))


async def monitor(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    texto = update.message.text.lower()

    if await _responder_segundos_pendiente(update, context, texto):
        return
    if es_palabra_sola(valores["keyword"], texto):
        await _registrar_entrada(update, context)
    elif es_palabra_sola(valores["keyword_salida"], texto):
        await _registrar_salida(update, context)


# =====================================================================
# BOTONES
# =====================================================================

async def confirmar_presencia(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Botón 'Sí, sigo aquí' del '¿Aún estás ahí?'."""
    q = update.callback_query
    uid = q.data.split(":", 1)[1]
    if str(q.from_user.id) != uid:
        await q.answer("Este botón es solo para quien activó el compte!!", show_alert=True)
        return

    await q.answer()
    nombre = await asyncio.to_thread(db.confirmar_presencia, uid)
    if nombre:
        await q.edit_message_text(
            f"Muchas gracias por responder, <b>{esc(nombre)}</b>, sigo contando tu tiempo de activación.",
            parse_mode="HTML",
        )
    else:
        await q.edit_message_text(
            "Esta sesión ya no está activa (se agotó el tiempo de espera o ya registraste tu salida)."
        )


async def decision_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Botones de la admin sobre una sesión pendiente: guardar lo calculado o definir los segundos."""
    q = update.callback_query
    if q.from_user.id not in ADMIN_IDS:
        await q.answer("Solo el admin puede decidir esto.", show_alert=True)
        return

    await q.answer()
    accion, pid = q.data.split(":")
    pid = int(pid)

    if accion == "pok":
        resultado = await asyncio.to_thread(db.finalizar_pendiente, pid, None)
        if not resultado:
            await q.edit_message_text("Esta sesión pendiente ya fue resuelta.")
            return
        nombre, seg = resultado
        await q.edit_message_text(
            f"Tiempo registrado para <b>{esc(nombre)}</b>: {formatear_duracion(seg)}.", parse_mode="HTML"
        )
    else:  # "pdef"
        if not await asyncio.to_thread(db.existe_pendiente, pid):
            await q.edit_message_text("Esta sesión pendiente ya fue resuelta.")
            return
        context.user_data["definiendo"] = pid
        await q.edit_message_text(
            "Para poder realizar el registro responde con los <b>segundos</b> que estuvo activa(o) (solo el número, ej. 5400 = 1h 30min).\n\n"
            "También puedes usar <code>/definir @usuario &lt;segundos&gt;</code>.",
            parse_mode="HTML",
        )


# =====================================================================
# ERRORES
# =====================================================================

_ultimo_aviso_error = 0.0


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    global _ultimo_aviso_error
    error = context.error

    # Fallos de red con Telegram: la librería reintenta sola. Un aviso corto, sin traceback.
    if isinstance(error, (NetworkError, Conflict)):
        logging.warning("Telegram: %s: %s (se reintenta solo)", type(error).__name__, error)
        return

    logging.error("Error en un handler", exc_info=error)

    # Máximo un aviso a las admins cada 5 minutos
    ahora = time.monotonic()
    if ahora - _ultimo_aviso_error < 300:
        return
    _ultimo_aviso_error = ahora

    detalle = f"{type(error).__name__}: {error}"
    detalle = re.sub(r"bot\d+:[\w-]+", "bot***", detalle)[:500]  # nunca mostrar el token
    await avisar_admins(context.bot, f"⚠️ Error en el bot de asistencia:\n{detalle}")
