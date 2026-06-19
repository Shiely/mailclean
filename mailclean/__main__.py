"""Allow running as `python -m mailclean`."""

from .cli import app

if __name__ == "__main__":
    app()
