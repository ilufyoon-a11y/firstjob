"""Punto de entrada: `python main.py`"""

import asyncio
import logging
import time

from telegram import Update
from telegram.ext import ApplicationBuilder, CallbackQueryHandler, CommandHandler, MessageHandler, filters
from telegram.request import HTTPXRequest

import ajustes
import basedatos as db
import handlers as h
from vigilante import post_init, post_shutdown
from web import iniciar_servidor_web

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)

COMANDOS = [
    ("inicio", h.ayuda),
    ("help", h.ayuda),
    ("top", h.top),
    ("bitacora", h.bitacora),
    ("reporte", h.reporte),
    ("reset", h.reset),
    ("export", h.export_cmd),
    ("restore", h.restore),
    ("setkeyword", h.setkeyword),
    ("zona", h.zona),
    ("trabaja", h.trabaja),
    ("definir", h.definir),
]


def construir_aplicacion(token: str):
    # Timeouts holgados: Render a veces tarda en tener red lista o en responder
    request = HTTPXRequest(
        connection_pool_size=20,
        connect_timeout=30, read_timeout=30, write_timeout=30, pool_timeout=30,
    )
    # Para getUpdates (long polling) el read_timeout debe ser mayor que el timeout de polling (10s por defecto)
    updates_request = HTTPXRequest(
        connection_pool_size=2,
        connect_timeout=30, read_timeout=40, write_timeout=30, pool_timeout=30,
    )
    app = (
        ApplicationBuilder()
        .token(token)
        .request(request)
        .get_updates_request(updates_request)
        .concurrent_updates(True)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    for nombre, funcion in COMANDOS:
        app.add_handler(CommandHandler(nombre, funcion))

    # /restore escrito como pie de foto al adjuntar el archivo
    app.add_handler(MessageHandler(filters.Document.ALL & filters.CaptionRegex(r"^/restore"), h.restore))

    # Botones
    app.add_handler(CallbackQueryHandler(h.confirmar_presencia, pattern=r"^aqui:"))
    app.add_handler(CallbackQueryHandler(h.decision_admin, pattern=r"^(pok|pdef):\d+$"))

    # Palabras de entrada y salida
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, h.monitor))

    app.add_error_handler(h.error_handler)
    return app


def preparar_base_de_datos():
    print("🗄️ Verificando base de datos...")
    db.con_reintentos(db.iniciar_db)
    datos = db.con_reintentos(db.cargar_config)

    zona_horas = datos.pop("zona_horas")
    ajustes.valores.update(datos)
    if zona_horas is not None:
        ajustes.fijar_zona(int(zona_horas))


def main():
    if not ajustes.TOKEN:
        raise ValueError("No configuraste bien el TOKEN hijita, porfavor")
    if not ajustes.DATABASE_URL:
        raise ValueError("No configuraste bien el DATABASE_URL hijita, porfavor")

    iniciar_servidor_web()  # primero, para que Render detecte el puerto enseguida
    preparar_base_de_datos()

    # Supervisor: si el bot se cae por red/Telegram/lo que sea, se levanta solo en vez de morir.
    espera = 5
    while True:
        inicio = time.monotonic()
        try:
            print("🤖 Iniciando bot de Telegram con run_polling...")
            asyncio.set_event_loop(asyncio.new_event_loop())  # run_polling cierra el loop al terminar
            construir_aplicacion(ajustes.TOKEN).run_polling(
                allowed_updates=Update.ALL_TYPES,
                drop_pending_updates=True,
                bootstrap_retries=-1,  # si Telegram no responde al arrancar, sigue intentando
            )
            break  # parada limpia (SIGTERM/SIGINT de Render)
        except Exception:
            logging.exception("El bot se cayó")
        if time.monotonic() - inicio > 600:
            espera = 5  # estuvo estable un buen rato: reinicia el backoff
        logging.info("Reiniciando el bot en %ss...", espera)
        time.sleep(espera)
        espera = min(espera * 2, 120)


if __name__ == "__main__":
    main()
