"""Pure JSON content identity. No file, git, clock, OCR or parser operations."""
import hashlib
import json


def canonical_json(value) -> bytes:
    """JSON-native values only; no lossy default=str or non-finite numbers."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')


def content_sha256(value) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()
