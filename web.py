"""Mini servidor web: Render lo necesita para detectar el puerto y el cron lo usa para mantener despierto el servicio."""

import logging
import time
from threading import Thread

from flask import Flask

import ajustes

web_app = Flask(__name__)
logging.getLogger("werkzeug").setLevel(logging.WARNING)  # menos ruido por los pings del cron


@web_app.route("/")
def home():
    return "Esta vivo, tu puedes amor"


@web_app.route("/health")
def health():
    return "ok", 200


def _servidor_forever():
    """Mantiene Flask vivo: si se cae por cualquier motivo, lo levanta de nuevo."""
    while True:
        try:
            web_app.run(host="0.0.0.0", port=ajustes.PORT, threaded=True, use_reloader=False)
        except Exception:
            logging.exception("Flask se cayó, reiniciando en 5s")
        time.sleep(5)


def iniciar_servidor_web():
    Thread(target=_servidor_forever, daemon=True).start()
