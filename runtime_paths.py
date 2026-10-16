"""Runtime persistence paths; dev defaults remain compatible with existing data."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def data_dir():
    return Path(os.environ.get('QINNDY_DATA_DIR', str(ROOT))).expanduser().resolve()


def database_path():
    return data_dir() / 'database.db'


def receipt_storage_root():
    return data_dir() / 'storage' / 'users'
