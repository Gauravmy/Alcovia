"""Start the service: python -m app  (HOST / PORT env vars override 127.0.0.1:8000)."""

import logging
import os

from .server import create_app

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
create_app().run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")), threaded=True)
