"""Development-only Apple Vision portable ZIP ingestion; no OCR execution."""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import os
import stat
import tempfile
from typing import Literal
from zipfile import ZipFile, BadZipFile

from pydantic import StrictStr, field_validator, model_validator
from mobile_ocr import MobileOCR
from .contracts import Contract, FrozenOCRSnapshot, SHA256
from .store import EXTENSIONS, IntegrityError, import_images, store_ocr_snapshot, list_ocr_snapshots

# Bounded disk preflight, one artifact streamed at a time. Never extractall.
MAX_FILE = 128 * 1024 * 1024
MAX_TOTAL = 8 * 1024 * 1024 * 1024
MAX_ITEMS = 1000
ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}')


def safe_id(value):
    if not ID.fullmatch(value):
        raise ValueError('Unsafe bundle/capture ID')
    return value


def basename(value):
    if not value or value in ('.', '..') or any(c in value for c in ('/', '\\', '\x00')):
        raise ValueError('Expected filename basename')
    if Path(value).suffix.lower() not in EXTENSIONS:
        raise ValueError('Unsupported image filename extension')
    return value


class BundleItem(Contract):
    capture_id: StrictStr
    captured_at: datetime
    original_filename: StrictStr
    source_file: StrictStr
    source_sha256: SHA256
    processed_file: StrictStr
    processed_sha256: SHA256
    ocr_file: StrictStr
    ocr_payload_sha256: SHA256

    _id = field_validator('capture_id')(safe_id)
    _filename = field_validator('original_filename')(basename)

    @field_validator('captured_at')
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('Timezone required')
        return value

    @model_validator(mode='after')
    def paths(self):
        prefix = f'items/{self.capture_id}/'
        suffix = self.source_file.removeprefix(prefix + 'source')
        if suffix not in EXTENSIONS or self.source_file != prefix + 'source' + suffix:
            raise ValueError('Invalid source path')
        if self.processed_file != prefix + 'processed.bin' or self.ocr_file != prefix + 'ocr.json':
            raise ValueError('Invalid artifact path')
        if Path(self.original_filename).suffix.lower() != suffix:
            raise ValueError('Source/filename extension mismatch')
        return self


class BundleManifest(Contract):
    schema_version: Literal[1]
    bundle_type: Literal['qinndy_receipt_ocr_export']
    bundle_id: StrictStr
    created_at: datetime
    engine: Literal['apple-vision']
    platform: Literal['ios']
    items: list[BundleItem]

    _id = field_validator('bundle_id')(safe_id)

    @model_validator(mode='after')
    def shape(self):
        if self.created_at.tzinfo is None:
            raise ValueError('Timezone required')
        if not 1 <= len(self.items) <= MAX_ITEMS:
            raise ValueError('Expected 1..1000 successful captures')
        if len({i.capture_id for i in self.items}) != len(self.items):
            raise ValueError('Duplicate capture IDs')
        return self


def _json(data):
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result:
                raise IntegrityError('Duplicate JSON key')
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(IntegrityError('Nonfinite JSON')))


@contextmanager
def _item_error(capture_id):
    try:
        yield
    except (ValueError, OSError, BadZipFile) as exc:
        raise IntegrityError(f'{capture_id}: {exc}') from exc


def import_mobile_ocr_bundle(dataset_root, bundle_path):
    """Validate the entire bundle before RH-2 writes. Store remains single-writer."""
    try:
        with ZipFile(bundle_path) as archive, tempfile.TemporaryDirectory(prefix='qinndy-import-') as tmp:
            infos = archive.infolist()
            names = [i.filename for i in infos]
            if len(names) != len(set(names)) or len(names) > 1 + 5 * MAX_ITEMS:
                raise IntegrityError('Duplicate or excessive ZIP entries')
            total = 0
            for info in infos:
                name = info.filename
                parts = name.rstrip('/').split('/')
                if not name or name.startswith('/') or '\\' in name or any(p in ('', '.', '..') for p in parts):
                    raise IntegrityError('Unsafe ZIP path')
                mode = info.external_attr >> 16
                if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise IntegrityError('ZIP links/special files forbidden')
                if info.flag_bits & 1 or info.file_size > MAX_FILE:
                    raise IntegrityError('Encrypted/oversized ZIP entry')
                total += info.file_size
            if total > MAX_TOTAL:
                raise IntegrityError('Oversized bundle')
            if 'manifest.json' not in names or archive.getinfo('manifest.json').file_size > 2 * 1024 * 1024:
                raise IntegrityError('Missing/oversized manifest')
            manifest = BundleManifest.model_validate(_json(archive.read('manifest.json')))
            expected = {'manifest.json'}
            directories = {'items/'}
            for item in manifest.items:
                declared = (item.source_file, item.processed_file, item.ocr_file)
                if any(path not in names for path in declared):
                    raise IntegrityError(f'{item.capture_id}: missing declared artifact')
                expected.update(declared)
                directories.add(f'items/{item.capture_id}/')
            if set(n for n in names if not n.endswith('/')) != expected or any(n not in directories for n in names if n.endswith('/')):
                raise IntegrityError('Unexpected/missing bundle artifacts')
            staged = []
            for item in manifest.items:
                with _item_error(item.capture_id):
                    directory = Path(tmp) / item.capture_id
                    directory.mkdir(mode=0o700)
                    files = []
                    for relative, filename, digest in (
                        (item.source_file, item.original_filename, item.source_sha256),
                        (item.processed_file, 'processed.bin', item.processed_sha256),
                        (item.ocr_file, 'ocr.json', item.ocr_payload_sha256),
                    ):
                        target = directory / filename
                        # Avoid filename collisions with the two fixed internal artifacts.
                        if target.exists(): raise IntegrityError('Artifact filename collision')
                        hasher = hashlib.sha256()
                        with archive.open(relative) as source, os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as output:
                            while chunk := source.read(1024 * 1024):
                                hasher.update(chunk)
                                output.write(chunk)
                        if hasher.hexdigest() != digest:
                            raise IntegrityError(f'Artifact hash mismatch: {relative}')
                        files.append(target)
                    if files[2].stat().st_size > 512 * 1024:
                        raise IntegrityError('Oversized OCR payload')
                    _json(files[2].read_bytes())  # Reject duplicate keys before production DTO validation.
                    ocr = MobileOCR.model_validate_json(files[2].read_bytes())
                    if ocr.engine != 'apple-vision' or ocr.platform != 'ios':
                        raise IntegrityError('Expected Apple Vision iOS DTO')
                    # Validate snapshot construction before any dataset publication.
                    FrozenOCRSnapshot.create(receipt_id='r_000001', source_image_sha256=item.source_sha256,
                        processed_image_sha256=item.processed_sha256, ocr=ocr, created_at=item.captured_at)
                    staged.append((item, files))
            results = []
            new_snapshots = 0
            for item, files in staged:
                with _item_error(item.capture_id):
                    imported = import_images(dataset_root, [files[0]])[0]
                    ocr = MobileOCR.model_validate_json(files[2].read_bytes())
                    snapshot = FrozenOCRSnapshot.create(receipt_id=imported.receipt_id,
                        source_image_sha256=item.source_sha256, processed_image_sha256=item.processed_sha256,
                        ocr=ocr, created_at=item.captured_at)
                    existing = any(s.snapshot_id == snapshot.snapshot_id for s in list_ocr_snapshots(dataset_root, imported.receipt_id))
                    stored = store_ocr_snapshot(dataset_root, snapshot, files[1])
                    new_snapshots += not existing
                    results.append(dict(capture_id=item.capture_id, receipt_id=imported.receipt_id,
                        duplicate=imported.duplicate, snapshot_id=stored.snapshot_id, snapshot_existing=existing))
            return dict(bundle_id=manifest.bundle_id, item_count=len(results),
                new_receipts=sum(not r['duplicate'] for r in results),
                existing_receipts=sum(r['duplicate'] for r in results),
                new_ocr_snapshots=new_snapshots, existing_snapshots=len(results)-new_snapshots,
                failed=0, items=results)
    except (BadZipFile, KeyError, RuntimeError) as exc:
        raise IntegrityError(f'Invalid bundle: {exc}') from exc
