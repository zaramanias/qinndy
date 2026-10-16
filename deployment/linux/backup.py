"""Portable SQLite snapshots; encrypted production backup/retention CLI.

The legacy backup() Python API is retained for development/migration tests.
Production CLI publishes age-encrypted files only, never a plaintext archive.
"""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import subprocess
import tarfile
from tempfile import TemporaryDirectory, NamedTemporaryFile
import time

DATABASES = ('database.db', 'merchant_memory.db')
MARKER = '.qinndy-backup-directory'
MARKER_CONTENT = b'qinndy-encrypted-backups-v1\n'
ARCHIVE_NAME = re.compile(r'qinndy-\d{8}T\d{12}Z\.tar\.gz\.age')
JUNK = {'.DS_Store', '__pycache__', '.pytest_cache', 'tmp', 'temp', 'cache', 'caches', 'backups'}


def _outside(source, destination):
    if source == destination or source in destination.parents:
        raise ValueError('Backup destination must be outside runtime directory')


def _digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def _snapshot(original, target_path):
    if original.is_symlink():
        raise ValueError('Database symlinks not allowed')
    deadline = time.monotonic() + 60
    def progress(*_):
        if time.monotonic() > deadline:
            raise ValueError('SQLite snapshot timeout')
    with closing(sqlite3.connect(original.as_uri() + '?mode=ro', uri=True, timeout=10)) as src:
        with closing(sqlite3.connect(target_path)) as target:
            src.backup(target, pages=256, progress=progress, sleep=.05)
            target.commit()
            checkpoint = target.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
            if checkpoint[0] != 0 or checkpoint[1] != checkpoint[2]:
                raise ValueError('Staged database checkpoint incomplete')
            if target.execute('PRAGMA journal_mode=DELETE').fetchone()[0].lower() != 'delete':
                raise ValueError('Staged database is not portable')
            if target.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise ValueError('Database integrity check failed')


def _references(database):
    """Only committed receipt images; exclude transient/unreferenced uploads."""
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro', uri=True)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'expenses' not in tables:
            return None  # Legacy/generic SQLite snapshots used by offline tools.
        result = set()
        for uid, filename in conn.execute('SELECT user_id,filename FROM expenses'):
            if not isinstance(filename, str) or Path(filename).suffix.lower() not in ('.jpg','.jpeg','.png','.webp'):
                continue  # Manual expenses have no receipt image.
            if not isinstance(uid, int) or uid < 1 or Path(filename).name != filename or '\\' in filename:
                raise ValueError('Invalid receipt reference')
            result.add(f'storage/users/{uid}/{filename}')
        if 'api_pending_receipts' in tables:
            for uid, relative in conn.execute("SELECT user_id,relative_path FROM api_pending_receipts WHERE state IN ('pending','confirming')"):
                path = PurePosixPath(relative)
                if not isinstance(uid, int) or uid < 1 or path.is_absolute() or '..' in path.parts or '\\' in relative:
                    raise ValueError('Invalid pending reference')
                result.add(str(PurePosixPath('storage/users')/str(uid)/path))
        return result


def _ignore(_folder, names):
    return [n for n in names if n in JUNK or n.endswith(('.tmp','.part','.partial','~','-wal','-shm'))]


def _stage(source, stage, *, production=False):
    if not (source/'database.db').is_file():
        raise ValueError('Runtime database missing')
    # Personal memory first; primary DB afterward. Cross-owner consistency checked below.
    names = ('merchant_memory.db','database.db') if production else ('database.db','merchant_memory.db','merchant_search.db')
    for name in names:
        original = source/name
        if original.is_file():
            _snapshot(original, stage/name)
    external = {}
    if production:
        storage = source/'storage'
        references = _references(stage/'database.db')
        if storage.is_dir():
            if storage.is_symlink():raise ValueError('Storage symlinks not allowed')
            (stage/'storage').mkdir()
        if references is None:
            references = set()
            if storage.exists():
                for original in storage.rglob('*'):
                    parts = original.relative_to(storage).parts
                    if _ignore('', parts):continue
                    if original.is_symlink():raise ValueError('Storage symlinks not allowed')
                    if original.is_file():references.add(str(original.relative_to(source)))
        for relative in sorted(references):
            original = source/relative
            if _ignore('', PurePosixPath(relative).parts):
                raise ValueError('Receipt reference points to transient data')
            if any(p.is_symlink() for p in (original, *original.parents)):
                raise ValueError('Receipt symlinks not allowed')
            if not original.is_file():
                raise ValueError('Referenced receipt image missing; retry a fresh backup')
            external[relative] = original
    elif (source/'storage').is_dir():
        if any(p.is_symlink() for p in (source/'storage').rglob('*')) or (source/'storage').is_symlink():
            raise ValueError('Storage symlinks not allowed')
        shutil.copytree(source/'storage', stage/'storage', ignore=shutil.ignore_patterns('.DS_Store'))
    if any(p.name.endswith(('-wal','-shm')) for p in stage.rglob('*')):
        raise ValueError('Staged backup contains SQLite sidecars')
    return external


def database_summary(path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as conn:
        if conn.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('Database integrity check failed')
        if conn.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('Database foreign key check failed')
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {name:conn.execute('SELECT COUNT(*) FROM "'+name.replace('"','""')+'"').fetchone()[0] for name in names}


def _cross_owners(stage):
    main, memory = stage/'database.db', stage/'merchant_memory.db'
    if not memory.exists():
        return
    with closing(sqlite3.connect(main.as_uri()+'?mode=ro',uri=True)) as a, closing(sqlite3.connect(memory.as_uri()+'?mode=ro',uri=True)) as b:
        if not a.execute("SELECT 1 FROM sqlite_master WHERE name='users'").fetchone() or not b.execute("SELECT 1 FROM sqlite_master WHERE name='merchant_rules'").fetchone():
            return
        owners = {r[0] for r in a.execute('SELECT id FROM users')}
        if any(uid not in owners for (uid,) in b.execute("SELECT DISTINCT user_id FROM merchant_rules WHERE scope='personal'")):
            raise ValueError('Merchant memory ownership mismatch; retry a fresh backup')


def _manifest(stage, external):
    _cross_owners(stage)
    databases = {n:database_summary(stage/n) for n in DATABASES if (stage/n).exists()}
    if not {'users','expenses'} <= set(databases.get('database.db',{})):
        raise ValueError('Expected qinndy main tables missing')
    files = {str(p.relative_to(stage)):{'size':p.stat().st_size,'sha256':_digest(p)}
             for p in sorted(stage.rglob('*')) if p.is_file()}
    files.update({relative:{'size':original.stat().st_size,'sha256':_digest(original)}
                  for relative,original in external.items()})
    result = dict(format='qinndy-encrypted-backup-v1', created_at=datetime.now(timezone.utc).isoformat(),
                  databases=databases, files=files, storage_present=(stage/'storage').is_dir())
    (stage/'backup_manifest.json').write_text(json.dumps(result,sort_keys=True),encoding='utf-8')


def _tar(stage, output, external=None):
    def private(member):
        member.mode = 0o700 if member.isdir() else 0o600
        member.uid = member.gid = 0
        member.uname = member.gname = ''
        return member
    with tarfile.open(fileobj=output,mode='w|gz') as archive:
        for item in sorted(stage.iterdir()):
            archive.add(item,arcname=item.name,filter=private)
        if external:
            expected = json.loads((stage/'backup_manifest.json').read_text())['files']
            class CheckedReader:
                def __init__(self, file):self.file=file;self.digest=hashlib.sha256()
                def read(self, size):
                    data=self.file.read(size);self.digest.update(data);return data
            for relative,original in sorted(external.items()):
                with original.open('rb') as file:
                    stat=os.fstat(file.fileno())
                    if stat.st_size!=expected[relative]['size']:raise ValueError('Receipt changed during backup')
                    member=tarfile.TarInfo(relative);member.size=stat.st_size;member.mtime=stat.st_mtime;member.mode=0o600
                    reader=CheckedReader(file);archive.addfile(member,reader)
                    if reader.digest.hexdigest()!=expected[relative]['sha256']:raise ValueError('Receipt changed during backup')


def _publish(partial, final):
    with partial.open('rb') as file:
        os.fsync(file.fileno())
    # Atomic exclusive publication; never overwrite even on a name collision.
    published=False
    try:
        os.link(partial,final);published=True
        partial.unlink()
        fd = os.open(final.parent,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    except BaseException:
        if published:final.unlink(missing_ok=True)
        raise


def backup(source, destination):
    """Legacy plaintext Python API, not used by the production CLI/service."""
    source, destination = Path(source).resolve(), Path(destination).resolve()
    _outside(source,destination)
    if not (source/'database.db').is_file():
        raise ValueError('Runtime database missing')
    destination.mkdir(parents=True,exist_ok=True,mode=0o700)
    final = destination/(datetime.now(timezone.utc).strftime('qinndy-%Y%m%dT%H%M%S%fZ')+'.tar.gz')
    with TemporaryDirectory(dir=destination) as folder:
        stage=Path(folder);_stage(source,stage)
        with NamedTemporaryFile(dir=destination,prefix='.incomplete-',delete=False) as file:
            partial=Path(file.name)
            try:
                _tar(stage,file);file.flush()
                _publish(partial,final)
            finally:partial.unlink(missing_ok=True)
    return final


def backup_directory(directory, source=None, *, create=False):
    original=Path(directory)
    if original.is_symlink():raise ValueError('Backup directory symlink not allowed')
    directory=original.resolve()
    for forbidden in (Path('/var/lib/qinndy'),Path(os.environ.get('QINNDY_DATA_DIR','/var/lib/qinndy')),Path(source) if source else Path('/var/lib/qinndy')):
        _outside(forbidden.resolve(),directory)
    if create:directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    if not directory.is_dir() or directory.stat().st_mode & 0o077:
        raise ValueError('Backup directory must be private (0700)')
    marker=directory/MARKER
    if not marker.exists() and create:
        if any(directory.iterdir()):raise ValueError('Initialize an empty dedicated backup directory')
        with marker.open('xb') as f:f.write(MARKER_CONTENT)
        marker.chmod(0o600)
    if marker.is_symlink() or not marker.is_file() or marker.read_bytes()!=MARKER_CONTENT:
        raise ValueError('Not a marked qinndy backup directory')
    return directory


@contextmanager
def backup_lock(directory, source=None):
    directory=backup_directory(directory,source,create=True)
    fd=os.open(directory/'.backup.lock',os.O_RDWR|os.O_CREAT|getattr(os,'O_NOFOLLOW',0),0o600)
    with os.fdopen(fd,'a') as file:
        os.fchmod(file.fileno(),0o600)
        try:fcntl.flock(file,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Backup already running') from None
        try:yield directory
        finally:fcntl.flock(file,fcntl.LOCK_UN)


def encrypted_backup(source,destination,recipients,*,age='age',stage_directory=None):
    source=Path(source).resolve();destination=backup_directory(destination,source,create=True)
    recipients=Path(recipients).resolve()
    if not recipients.is_file() or source==recipients or source in recipients.parents:
        raise ValueError('Recipient file must be outside runtime')
    # X25519 public recipients only; no plugins/passphrases/private-key fallback.
    lines=[line.strip() for line in recipients.read_text().splitlines() if line.strip() and not line.strip().startswith('#')]
    if not 1<=len(lines)<=16 or any(not re.fullmatch(r'age1[0-9a-z]{20,100}',line) for line in lines):
        raise ValueError('Invalid public recipient file')
    final=destination/(datetime.now(timezone.utc).strftime('qinndy-%Y%m%dT%H%M%S%fZ')+'.tar.gz.age')
    with TemporaryDirectory(dir=stage_directory or destination,prefix='.snapshot-') as folder:
        stage=Path(folder);external=_stage(source,stage,production=True);_manifest(stage,external)
        with NamedTemporaryFile(dir=destination,prefix='.incomplete-',delete=False) as file:
            partial=Path(file.name)
            process=None
            try:
                process=subprocess.Popen([str(age),'--encrypt','-R',str(recipients)],stdin=subprocess.PIPE,stdout=file,stderr=subprocess.DEVNULL)
                try:_tar(stage,process.stdin,external)
                finally:process.stdin.close()
                if process.wait(timeout=300)!=0:raise ValueError('Age encryption failed')
                file.flush()
                with partial.open('rb') as ciphertext:
                    if ciphertext.read(22)!=b'age-encryption.org/v1\n':raise ValueError('Age ciphertext missing')
                _publish(partial,final)
            except BaseException:
                if process is not None and process.poll() is None:process.kill();process.wait()
                raise
            finally:partial.unlink(missing_ok=True)
    return final


def retain(directory,keep,source=None,*,protected=()):
    directory=backup_directory(directory,source)
    if isinstance(keep,bool) or not isinstance(keep,int) or not 1<=keep<=365:
        raise ValueError('Retention keep must be 1..365')
    archives=[]
    for path in directory.iterdir():
        if ARCHIVE_NAME.fullmatch(path.name):
            if path.is_symlink() or not path.is_file():raise ValueError('Invalid retention archive')
            datetime.strptime(path.name[7:-11],'%Y%m%dT%H%M%S%fZ')
            archives.append(path)
    deleted=[]
    for path in sorted(archives,reverse=True)[keep:]:
        if path.name not in protected:
            path.unlink();deleted.append(path.name)
    return deleted


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    create=sub.add_parser('create');create.add_argument('runtime_directory');create.add_argument('backup_directory');create.add_argument('--recipients-file',required=True);create.add_argument('--stage-directory')
    prune=sub.add_parser('retain');prune.add_argument('backup_directory');prune.add_argument('--keep',type=int,required=True)
    args=parser.parse_args()
    try:
        if args.command=='create':
            with backup_lock(args.backup_directory,args.runtime_directory):
                print(encrypted_backup(args.runtime_directory,args.backup_directory,args.recipients_file,stage_directory=args.stage_directory).name)
        else:
            with backup_lock(args.backup_directory):print('Deleted archives:',len(retain(args.backup_directory,args.keep)))
    except Exception:
        parser.exit(1,'Backup operation failed; no secret details logged.\n')

if __name__=='__main__':main()
