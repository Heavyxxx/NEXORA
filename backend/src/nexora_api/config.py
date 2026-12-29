"""Configuración por variables de entorno. Todos los valores tienen un defecto útil en local."""

from __future__ import annotations

import tempfile
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    max_upload_mb: int = 4096
    # A partir de este tamaño, CSV y Parquet se procesan por bloques.
    big_file_mb: int = 60
    max_rows: int = 2_000_000
    max_columns: int = 500
    dataset_ttl_hours: int = 24
    storage_dir: str = str(Path(tempfile.gettempdir()) / "nexora")
    # La interfaz publicada en GitHub Pages usa esta misma API.
    cors_origins: str = "https://heavyxxx.github.io,http://localhost:5173,http://127.0.0.1:5173"
    # Carpeta con la interfaz compilada; si existe, la API también sirve la web.
    web_dir: str = str(Path(__file__).resolve().parents[3] / "frontend" / "dist")


@lru_cache
def get_settings() -> Settings:
    return Settings()
