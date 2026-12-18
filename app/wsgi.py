"""WSGI entry point for production servers: gunicorn "app.wsgi:app".

Run a single worker process (threads are fine): the store keeps the working
sessions in memory and serialises calls with an in-process lock, so several
worker processes would not see each other's changes.
"""

from .server import create_app

app = create_app()
