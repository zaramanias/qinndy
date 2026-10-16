"""Keep historical private evaluation out of ordinary, hermetic pytest collection."""
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]
PRIVATE=[s for s in (Path(__file__).parent/'private_corpus_tests.txt').read_text().splitlines() if s and not s.startswith('#')]

def pytest_addoption(parser):
    parser.addoption('--private-corpus',metavar='PATH',help='Explicit opt-in to historical local evidence evaluation; never required by ordinary tests.')

def pytest_ignore_collect(collection_path,config):
    if collection_path.name not in PRIVATE and collection_path.name!='private_evaluation':return None
    corpus=config.getoption('--private-corpus')
    if not corpus:return True
    # Historical scripts have fixed local paths; do not silently substitute GOLD.
    if Path(corpus).resolve()!=ROOT/'diagnostics' or not Path(corpus).is_dir():
        raise pytest.UsageError('Historical evaluation requires explicit existing repository diagnostics corpus path')
    return False
