"""Explicit offline production source closure; no runtime graph or git mutations."""
import hashlib
from pathlib import Path
import subprocess

from .contracts import SourceIdentity, PreprocessingIdentity
from .hashing import content_sha256

ROOT = Path(__file__).resolve().parents[2]
PARSER_FILES = (
    'mobile_ocr.py', 'ocr_layout.py', 'receipt_context.py', 'receipt_models.py',
    'receipt_parser.py', 'merchant_parser.py', 'categories.py',
    'category_rules/__init__.py', 'category_rules/common.py', 'category_rules/es.py',
    'category_rules/en.py', 'category_rules/ru.py', 'receipt_items.py',
    'receipt_item_services.py', 'receipt_item_structure.py', 'receipt_item_finance.py',
    'receipt_weight_relationship.py',
    'assistant_foundation/__init__.py',
    'assistant_foundation/geometry_columns.py', 'assistant_foundation/geometry_grouping.py',
)
# Logo selection calls merchant/category rules, so these also affect preprocessing.
PREPROCESSING_FILES = (
    'mobile_ocr.py', 'ocr_layout.py', 'merchant_parser.py',
    'category_rules/__init__.py', 'category_rules/common.py', 'category_rules/es.py',
    'category_rules/en.py', 'category_rules/ru.py',
)


def bundle_hash(root=ROOT, files=PARSER_FILES):
    mapping = {name: hashlib.sha256((Path(root) / name).read_bytes()).hexdigest()
               for name in sorted(set(files))}
    return content_sha256(mapping)


def collect_source_identity():
    head, dirty = None, True  # unavailable git: conservatively not a clean checkout
    try:
        def git(*args):
            return subprocess.run(['git', '-C', str(ROOT), *args], check=True,
                                  capture_output=True, text=True, timeout=5).stdout.strip()
        head = git('rev-parse', 'HEAD')
        dirty = bool(git('status', '--porcelain', '--untracked-files=normal'))
    except (OSError, subprocess.SubprocessError):
        head, dirty = None, True
    return SourceIdentity(git_head=head, dirty=dirty, bundle_sha256=bundle_hash())


def collect_preprocessing_identity():
    return PreprocessingIdentity(identifier='MobileOCR.receipt_lines/ocr_layout-v1',
                                 bundle_sha256=bundle_hash(files=PREPROCESSING_FILES))
