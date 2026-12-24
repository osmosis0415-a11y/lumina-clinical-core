"""Entry point for the web server: uvicorn lumina.serve:app"""
from .api import create_app

app = create_app()
