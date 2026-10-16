"""Decrypt and verify into a NEW private directory, never production/runtime."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path, PurePosixPath
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

if __package__:
    from .backup import DATABASES, _digest, _references, _cross_owners, database_summary
else:
    from backup import DATABASES, _digest, _references, _cross_owners, database_summary


def restore(archive, destination, identity, *, age='age', runtime_directory=None, max_bytes=50*1024**3, max_files=200000):
    archive, destination, identity=Path(archive).resolve(),Path(destination).resolve(),Path(identity)
    for forbidden in (Path('/var/lib/qinndy'),Path(runtime_directory or os.environ.get('QINNDY_DATA_DIR','/var/lib/qinndy'))):
        if destination==forbidden.resolve() or forbidden.resolve() in destination.parents:
            raise ValueError('Restore destination cannot be runtime')
    if destination.exists():raise ValueError('Restore destination must be new')
    if not destination.parent.is_dir() or destination.parent.stat().st_mode & 0o022:
        raise ValueError('Restore parent must be private, not group/world writable')
    if identity.is_symlink() or not identity.is_file() or identity.stat().st_mode & 0o077:
        raise ValueError('Identity file must be private (0600)')
    import tarfile
    with TemporaryDirectory(dir=destination.parent,prefix='.restore-') as folder:
        stage=Path(folder)/'data';stage.mkdir(mode=0o700)
        process=None
        try:
            process=subprocess.Popen([str(age),'--decrypt','-i',str(identity),str(archive)],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            seen=set();total=0
            with tarfile.open(fileobj=process.stdout,mode='r|gz') as tar:
                for member in tar:
                    path=PurePosixPath(member.name)
                    if path.is_absolute() or '..' in path.parts or '\\' in member.name or not path.parts:
                        raise ValueError('Unsafe archive path')
                    name=str(path)
                    if name in seen or not (member.isdir() or member.isfile()):raise ValueError('Unsafe archive member')
                    if path.parts[0] not in (*DATABASES,'storage','backup_manifest.json'):
                        raise ValueError('Unexpected archive content')
                    if path.parts[0]!='storage' and len(path.parts)!=1:raise ValueError('Invalid archive root')
                    if len(seen)>=max_files or member.size<0 or total+member.size>max_bytes:raise ValueError('Restore size limit exceeded')
                    seen.add(name);total+=member.size
                    target=stage/name
                    if member.isdir():
                        target.mkdir(parents=True,exist_ok=True,mode=0o700)
                    else:
                        target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
                        with target.open('xb') as output, tar.extractfile(member) as source:
                            os.chmod(target,0o600)
                            while True:
                                chunk=source.read(1024*1024)
                                if not chunk:break
                                output.write(chunk)
            # Drain to EOF so age authenticates the final chunk even after tar EOF.
            while process.stdout.read(1024*1024):pass
            process.stdout.close()
            if process.wait(timeout=300)!=0:raise ValueError('Age decryption/authentication failed')
            manifest_path=stage/'backup_manifest.json'
            if not manifest_path.is_file() or manifest_path.stat().st_size>32*1024**2:
                raise ValueError('Backup manifest missing or oversized')
            manifest=json.loads(manifest_path.read_text())
            if manifest.get('format')!='qinndy-encrypted-backup-v1':raise ValueError('Unknown backup format')
            actual={str(p.relative_to(stage)) for p in stage.rglob('*') if p.is_file()}-{'backup_manifest.json'}
            if actual!=set(manifest['files']) or 'database.db' not in actual:raise ValueError('Manifest file set mismatch')
            for name in actual:
                file=stage/name; expected=manifest['files'][name]
                if file.stat().st_size!=expected['size'] or _digest(file)!=expected['sha256']:
                    raise ValueError('Backup file digest mismatch')
                if file.name.endswith(('-wal','-shm')):raise ValueError('Nonportable SQLite sidecar')
            databases={name:database_summary(stage/name) for name in DATABASES if (stage/name).exists()}
            if not {'users','expenses'}<=set(databases.get('database.db',{})):raise ValueError('Expected qinndy tables missing')
            if databases!=manifest['databases']:raise ValueError('Database row counts mismatch')
            for name in databases:
                with closing(sqlite3.connect((stage/name).as_uri()+'?mode=ro',uri=True)) as conn:
                    if conn.execute('PRAGMA journal_mode').fetchone()[0]!='delete':raise ValueError('Nonportable journal mode')
            _cross_owners(stage)
            references=_references(stage/'database.db')
            if references is not None and not references<=actual:raise ValueError('Receipt storage coverage mismatch')
            if (stage/'storage').is_dir()!=manifest['storage_present']:raise ValueError('Receipt storage missing')
            if destination.exists():raise ValueError('Restore destination appeared during verification')
            stage.rename(destination)
            return {'status':'verified','databases':databases,'files':len(actual),'storage_present':manifest['storage_present']}
        except BaseException:
            if process is not None and process.poll() is None:process.kill();process.wait()
            raise


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive');p.add_argument('destination');p.add_argument('--identity-file',required=True)
    args=p.parse_args()
    try:print(json.dumps(restore(args.archive,args.destination,args.identity_file),sort_keys=True))
    except Exception:p.exit(1,'Restore verification failed; no destination published or secret details logged.\n')

if __name__=='__main__':main()
