"""WSGI entry point for a dedicated portal service."""

from portal import create_app

app = create_app()
