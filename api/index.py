"""Vercel Python Serverless Function entrypoint."""

from pcp.api.server import create_app

app = create_app()
