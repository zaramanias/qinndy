"""Local temp-only age roundtrips and failure/retention/restore boundaries."""
from contextlib import closing
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tarfile

import pytest
from deployment.linux import backup as b
from deployment.linux import restore_backup as r
from deployment.linux import backup_job as job


@pytest.fixture
def crypto(tmp_path):
    age=os.environ.get('QINNDY_TEST_AGE') or shutil.which('age')
    if not age:pytest.skip('Real age CLI required: install age or set QINNDY_TEST_AGE')
    keygen=Path(age).with_name('age-keygen')
    if not keygen.exists():pytest.skip('age-keygen required')
    key=tmp_path/'private decrypt key.txt'
    subprocess.run([str(keygen),'-o',str(key)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    key.chmod(0o600)
    recipients=tmp_path/'public recipients.txt'
    recipients.write_bytes(subprocess.check_output([str(keygen),'-y',str(key)],stderr=subprocess.DEVNULL))
    recipients.chmod(0o600)
    return str(age),key,recipients


@pytest.fixture
def runtime(tmp_path):
    source=tmp_path/'runtime with spaces';source.mkdir()
    c=sqlite3.connect(source/'database.db')
    c.execute('PRAGMA journal_mode=WAL');c.execute('PRAGMA wal_autocheckpoint=0');c.execute('PRAGMA foreign_keys=ON')
    c.executescript("""CREATE TABLE users(id INTEGER PRIMARY KEY);
    CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER REFERENCES users(id),filename TEXT,amount TEXT,date TEXT,created_at TEXT);
    CREATE TABLE expense_feedback(id INTEGER PRIMARY KEY,expense_id INTEGER REFERENCES expenses(id));
    INSERT INTO users VALUES(42);
    INSERT INTO expenses VALUES(149,42,'receipt photo.jpg','9.56','2026-10-06','2026-10-07T12:00:00Z');
    INSERT INTO expense_feedback VALUES(1,149);""")
    c.commit()
    images=source/'storage/users/42';images.mkdir(parents=True)
    (images/'receipt photo.jpg').write_bytes(b'original user image untouched')
    for name in ('.DS_Store','temporary.tmp','other-wal','other-shm','unreferenced.jpg'):
        (images/name).write_bytes(b'excluded')
    (images/'cache').mkdir();(images/'cache/image.jpg').write_bytes(b'cache')
    (source/'backups').mkdir();(source/'backups/old.age').write_bytes(b'excluded')
    (source/'.env').write_bytes(b'CANARY_SECRET_NOT_BACKED_UP')
    for name in ('merchant_memory.db','merchant_search.db'):
        with closing(sqlite3.connect(source/name)) as extra:
            extra.execute('CREATE TABLE sample(value TEXT)');extra.execute("INSERT INTO sample VALUES('keep memory, omit cache')");extra.commit()
    yield source,c
    c.close()


def create(runtime,tmp_path,crypto):
    source,_=runtime;age,_,recipients=crypto
    return b.encrypted_backup(source,tmp_path/'encrypted backups',recipients,age=age)


def test_real_age_wal_restore_counts_images_private_atomic(runtime,tmp_path,crypto):
    source,writer=runtime;age,key,_=crypto
    writer.execute("INSERT INTO users VALUES(43)");writer.commit()
    assert (source/'database.db-wal').stat().st_size>0
    archive=create(runtime,tmp_path,crypto)
    assert archive.stat().st_mode & 0o777==0o600
    assert archive.read_bytes().startswith(b'age-encryption.org/v1')
    dest=tmp_path/'verified restored data'
    result=r.restore(archive,dest,key,age=age,runtime_directory=source)
    assert result['status']=='verified' and result['databases']['database.db']['users']==2
    assert result['databases']['database.db']['expenses']==1
    with closing(sqlite3.connect((dest/'database.db').as_uri()+'?mode=ro',uri=True)) as c:
        assert c.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
        assert c.execute('PRAGMA foreign_key_check').fetchall()==[]
        assert c.execute('PRAGMA journal_mode').fetchone()[0]=='delete'
        assert c.execute('SELECT * FROM expenses').fetchone()==(149,42,'receipt photo.jpg','9.56','2026-10-06','2026-10-07T12:00:00Z')
    assert (dest/'storage/users/42/receipt photo.jpg').read_bytes()==(source/'storage/users/42/receipt photo.jpg').read_bytes()
    assert (dest/'merchant_memory.db').is_file() and not (dest/'merchant_search.db').exists()
    assert not any(p.name.endswith(('-wal','-shm','.tmp')) or p.name=='.DS_Store' for p in dest.rglob('*'))
    assert not (dest/'backups').exists() and not (dest/'.env').exists()
    assert not (dest/'storage/users/42/unreferenced.jpg').exists()
    assert not (dest/'storage/users/42/cache').exists()
    assert writer.execute('PRAGMA journal_mode').fetchone()[0]=='wal'
    assert (source/'storage/users/42/.DS_Store').exists()
    assert not any(p.name.startswith(('.incomplete-','.snapshot-')) for p in archive.parent.iterdir())


def test_encryption_failure_no_success_artifact_or_secret_log(runtime,tmp_path,crypto):
    source,_=runtime;_,_,recipients=crypto
    fake=tmp_path/'failing age';fake.write_text('#!/bin/sh\nprintf CANARY_PRIVATE_KEY >&2\nexit 1\n');fake.chmod(0o700)
    with pytest.raises((ValueError,BrokenPipeError)):
        b.encrypted_backup(source,tmp_path/'backups',recipients,age=str(fake))
    assert not list((tmp_path/'backups').glob('*.age'))
    assert not any(p.name.startswith(('.incomplete-','.snapshot-')) for p in (tmp_path/'backups').iterdir())
    command=['python3',str(Path(b.__file__)), 'create',str(source),str(tmp_path/'bad public key backup'),'--recipients-file',str(tmp_path/'private-canary')]
    (tmp_path/'private-canary').write_text('CANARY_SECRET_NOT_LOGGED')
    result=subprocess.run(command,capture_output=True,text=True)
    assert result.returncode and 'CANARY_SECRET' not in result.stdout+result.stderr


def test_corrupt_source_and_integrity_failure_no_artifact(tmp_path,crypto,monkeypatch):
    source=tmp_path/'source';source.mkdir();(source/'database.db').write_bytes(b'not SQLite')
    age,_,recipients=crypto
    with pytest.raises(sqlite3.DatabaseError):b.encrypted_backup(source,tmp_path/'backups',recipients,age=age)
    assert not list((tmp_path/'backups').glob('*.age'))
    (source/'database.db').unlink()
    with closing(sqlite3.connect(source/'database.db')) as c:c.execute('CREATE TABLE t(id INTEGER)');c.commit()
    monkeypatch.setattr(b,'database_summary',lambda p:(_ for _ in ()).throw(ValueError('Database integrity check failed')))
    with pytest.raises(ValueError,match='integrity'):b.encrypted_backup(source,tmp_path/'backups',recipients,age=age)
    assert not list((tmp_path/'backups').glob('*.age'))


def test_image_delete_or_mutation_during_backup_fails_closed(runtime,tmp_path,crypto,monkeypatch):
    source,_=runtime;age,_,recipients=crypto
    tar=b._tar
    def mutate(stage,stream,external=None):
        (source/'storage/users/42/receipt photo.jpg').write_bytes(b'mutated same-length image bytes')
        return tar(stage,stream,external)
    monkeypatch.setattr(b,'_tar',mutate)
    with pytest.raises(ValueError,match='changed'):b.encrypted_backup(source,tmp_path/'backups',recipients,age=age)
    assert not list((tmp_path/'backups').glob('*.age'))


def test_missing_reference_symlink_outside_runtime_rejected(runtime,tmp_path,crypto):
    source,_=runtime;age,_,recipients=crypto
    image=source/'storage/users/42/receipt photo.jpg';image.unlink()
    with pytest.raises(ValueError,match='missing'):b.encrypted_backup(source,tmp_path/'backups',recipients,age=age)
    outside=tmp_path/'private outside';outside.write_bytes(b'private')
    image.symlink_to(outside)
    with pytest.raises(ValueError,match='symlink'):b.encrypted_backup(source,tmp_path/'backups',recipients,age=age)
    assert not list((tmp_path/'backups').glob('*.age'))


def test_retention_confined_marker_symlinks_current_and_partial(tmp_path):
    source=tmp_path/'runtime';source.mkdir()
    dest=b.backup_directory(tmp_path/'backups',source,create=True)
    files=[]
    for day in range(1,11):
        p=dest/f'qinndy-202610{day:02d}T030000000000Z.tar.gz.age';p.write_bytes(b'encrypted');files.append(p)
    partial=dest/'.incomplete-active';partial.write_bytes(b'active')
    unrelated=dest/'braidbot.tar.gz.age';unrelated.write_bytes(b'other product')
    b.retain(dest,7,source,protected=(files[0].name,))
    assert files[0].exists() and len(list(dest.glob('qinndy-*.age')))==8
    assert partial.exists() and unrelated.exists()
    unmarked=tmp_path/'unmarked';unmarked.mkdir(mode=0o700)
    with pytest.raises(ValueError,match='marked'):b.retain(unmarked,7)
    with pytest.raises(ValueError,match='outside'):b.retain(source,7,source)
    linked=tmp_path/'link';linked.symlink_to(dest,target_is_directory=True)
    with pytest.raises(ValueError,match='symlink'):b.retain(linked,7)
    danger=dest/'qinndy-20260101T030000000000Z.tar.gz.age';danger.symlink_to(unrelated)
    with pytest.raises(ValueError,match='Invalid'):b.retain(dest,1)
    assert unrelated.exists() and files[0].exists()


def test_lock_no_overlap_and_recovery(tmp_path):
    dest=tmp_path/'backups'
    with b.backup_lock(dest):
        with pytest.raises(ValueError,match='running'):
            with b.backup_lock(dest):pass
    with b.backup_lock(dest):pass


def test_repeated_encrypted_execution_unique_no_overwrite(runtime,tmp_path,crypto):
    a=create(runtime,tmp_path,crypto);c=create(runtime,tmp_path,crypto)
    assert a!=c and a.is_file() and c.is_file()
    old=a.read_bytes();b.retain(a.parent,1,runtime[0],protected=(c.name,))
    assert not a.exists() and c.exists() and old!=c.read_bytes()


def encrypted_stage(stage,archive,age,recipients):
    data=io.BytesIO();b._tar(stage,data)
    with archive.open('wb') as output:
        subprocess.run([age,'-R',str(recipients)],input=data.getvalue(),stdout=output,stderr=subprocess.DEVNULL,check=True)


@pytest.mark.parametrize('fault',['ciphertext','tar','fk','db','manifest','traversal','symlink'])
def test_corrupt_restore_fails_closed(runtime,tmp_path,crypto,fault):
    source,_=runtime;age,key,recipients=crypto
    archive=create(runtime,tmp_path,crypto)
    if fault=='ciphertext':
        data=bytearray(archive.read_bytes());data[-1]^=1;archive.write_bytes(data)
    elif fault=='tar':
        with archive.open('wb') as out:subprocess.run([age,'-R',str(recipients)],input=b'not tar gzip',stdout=out,stderr=subprocess.DEVNULL,check=True)
    elif fault in ('traversal','symlink'):
        buf=io.BytesIO()
        with tarfile.open(fileobj=buf,mode='w:gz') as tar:
            m=tarfile.TarInfo('../escape' if fault=='traversal' else 'storage/link')
            if fault=='symlink':m.type=tarfile.SYMTYPE;m.linkname='/etc/passwd'
            tar.addfile(m)
        with archive.open('wb') as out:subprocess.run([age,'-R',str(recipients)],input=buf.getvalue(),stdout=out,stderr=subprocess.DEVNULL,check=True)
    else:
        stage=tmp_path/'original restored';r.restore(archive,stage,key,age=age,runtime_directory=source)
        manifest=json.loads((stage/'backup_manifest.json').read_text())
        if fault=='fk':
            with closing(sqlite3.connect(stage/'database.db')) as c:c.execute('UPDATE expenses SET user_id=999');c.commit()
        elif fault=='db':(stage/'database.db').write_bytes(b'corrupted DB')
        else:manifest['databases']['database.db']['users']=999
        if fault in ('fk','db'):
            manifest['files']['database.db']={'size':(stage/'database.db').stat().st_size,'sha256':b._digest(stage/'database.db')}
        (stage/'backup_manifest.json').write_text(json.dumps(manifest))
        encrypted_stage(stage,archive,age,recipients)
    dest=tmp_path/'must not publish'
    with pytest.raises((ValueError,tarfile.TarError,sqlite3.DatabaseError,EOFError)):
        r.restore(archive,dest,key,age=age,runtime_directory=source)
    assert not dest.exists() and not (tmp_path/'escape').exists()
    assert (source/'storage/users/42/receipt photo.jpg').read_bytes()==b'original user image untouched'


def test_restore_cannot_overwrite_runtime_or_existing(runtime,tmp_path,crypto):
    source,_=runtime;age,key,_=crypto;archive=create(runtime,tmp_path,crypto)
    with pytest.raises(ValueError,match='runtime'):r.restore(archive,source/'new',key,age=age,runtime_directory=source)
    existing=tmp_path/'existing';existing.mkdir()
    with pytest.raises(ValueError,match='new'):r.restore(archive,existing,key,age=age,runtime_directory=source)
    key.chmod(0o644)
    with pytest.raises(ValueError,match='private'):r.restore(archive,tmp_path/'new',key,age=age,runtime_directory=source)


def test_offhost_safe_arguments_no_delete_or_shell_and_failure(tmp_path,monkeypatch):
    dest=b.backup_directory(tmp_path/'backup',create=True)
    archive=dest/'qinndy-20261007T030000000000Z.tar.gz.age';archive.write_bytes(b'encrypted')
    key=tmp_path/'upload key with spaces';key.write_bytes(b'CANARY_SECRET');key.chmod(0o600)
    known=tmp_path/'known hosts';known.write_bytes(b'pinned public host')
    commands=[]
    class Result:returncode=0
    def fake(command,**kwargs):commands.append(command);return Result()
    monkeypatch.setattr(job.subprocess,'run',fake)
    job.upload(archive,'qinndy-backups@backup.example.test','.',key,known)
    command=commands[0]
    assert '--delete' not in command and '--inplace' not in command and '--protect-args' not in command
    assert 'CANARY_SECRET' not in repr(command) and 'StrictHostKeyChecking=yes' in command[command.index('-e')+1]
    assert command[-1]=='qinndy-backups@backup.example.test:./'
    with pytest.raises(ValueError):job.upload(archive,'bad;command','.',key,known)
    with pytest.raises(ValueError):job.upload(archive,'qinndy-backups@backup.example.test','../../braidbot',key,known)
    Result.returncode=1
    with pytest.raises(ValueError,match='upload'):job.upload(archive,'qinndy-backups@backup.example.test','.',key,known)


def test_atomic_publication_failure_after_link_removes_final(runtime,tmp_path,crypto,monkeypatch):
    original=b.os.fsync
    calls=0
    def fail_directory(fd):
        nonlocal calls
        calls+=1
        if calls==2:raise OSError('Injected publication sync failure')
        return original(fd)
    monkeypatch.setattr(b.os,'fsync',fail_directory)
    with pytest.raises(OSError):create(runtime,tmp_path,crypto)
    assert not list((tmp_path/'encrypted backups').glob('*.age'))
    assert not list((tmp_path/'encrypted backups').glob('.incomplete-*'))


def test_job_upload_failure_visible_local_retention_bounded(runtime,tmp_path,crypto,monkeypatch,capsys):
    source,_=runtime;age,_,recipients=crypto
    monkeypatch.setenv('PATH',str(Path(age).parent)+os.pathsep+os.environ['PATH'])
    key=tmp_path/'upload key';key.write_bytes(b'private');key.chmod(0o600)
    known=tmp_path/'pinned hosts';known.write_bytes(b'public')
    stage=tmp_path/'runtime stage';stage.mkdir(mode=0o700)
    env=dict(QINNDY_DATA_DIR=str(source),QINNDY_BACKUP_DIR=str(tmp_path/'job backups'),
             QINNDY_BACKUP_RECIPIENTS_FILE=str(recipients),QINNDY_BACKUP_KEEP_LOCAL='1',
             QINNDY_BACKUP_REMOTE_HOST='qinndy-backups@backup.example.test',QINNDY_BACKUP_REMOTE_DIR='.',
             QINNDY_BACKUP_SSH_KEY=str(key),QINNDY_BACKUP_KNOWN_HOSTS=str(known),QINNDY_BACKUP_STAGE_DIR=str(stage))
    monkeypatch.setattr(job,'upload',lambda *a:(_ for _ in ()).throw(ValueError('Off-host upload failed')))
    for _ in range(2):
        with pytest.raises(ValueError,match='upload'):job.run(env)
    assert len(list(Path(env['QINNDY_BACKUP_DIR']).glob('*.age')))==1
    assert not list(stage.iterdir())
    assert 'uploaded' not in capsys.readouterr().out.lower()
    monkeypatch.setattr(job,'upload',lambda *a:None)
    archive=job.run(env)
    assert archive.is_file() and len(list(archive.parent.glob('*.age')))==1
    assert 'uploaded' in capsys.readouterr().out.lower()


def test_backup_service_does_not_restart_api_and_uses_single_env():
    root=Path(__file__).resolve().parents[1]/'deployment/linux'
    unit=(root/'qinndy-backup.service').read_text()
    assert 'EnvironmentFile=/etc/qinndy/.env' in unit
    assert 'User=qinndy' in unit and 'RuntimeDirectory=qinndy-backup' in unit
    assert 'systemctl stop' not in unit and 'systemctl start' not in unit
    timer=(root/'qinndy-backup.timer').read_text()
    assert 'Persistent=true' in timer and '03:00:00 UTC' in timer


def test_wrong_encryption_tool_zero_exit_not_published(runtime,tmp_path,crypto):
    source,_=runtime;_,_,recipients=crypto
    fake=tmp_path/'wrong age';fake.write_text('#!/bin/sh\ncat\nexit 0\n');fake.chmod(0o700)
    with pytest.raises(ValueError,match='ciphertext'):
        b.encrypted_backup(source,tmp_path/'bad encrypted output',recipients,age=str(fake))
    assert not list((tmp_path/'bad encrypted output').glob('*.age'))


def test_independent_memory_cannot_restore_cross_user_orphan(runtime,tmp_path,crypto):
    source,_=runtime;age,_,recipients=crypto
    with closing(sqlite3.connect(source/'merchant_memory.db')) as c:
        c.execute('CREATE TABLE merchant_rules(scope TEXT,user_id INTEGER)')
        c.execute("INSERT INTO merchant_rules VALUES('personal',999)");c.commit()
    with pytest.raises(ValueError,match='ownership'):
        b.encrypted_backup(source,tmp_path/'bad owner backup',recipients,age=age)
    assert not list((tmp_path/'bad owner backup').glob('*.age'))


def test_local_only_job_real_encryption_retains_newest_seven_no_upload(runtime,tmp_path,crypto,monkeypatch,capsys):
    source,_=runtime;age,identity,recipients=crypto
    monkeypatch.setenv('PATH',str(Path(age).parent)+os.pathsep+os.environ['PATH'])
    env=dict(QINNDY_DATA_DIR=str(source),QINNDY_BACKUP_DIR=str(tmp_path/'local job'),
             QINNDY_BACKUP_RECIPIENTS_FILE=str(recipients))
    def forbidden_upload(*args):
        pytest.fail('Local-only must not invoke upload/ssh/rsync')
    monkeypatch.setattr(job,'upload',forbidden_upload)
    real_run=subprocess.run
    def guarded_run(command,*args,**kwargs):
        assert Path(command[0]).name not in ('ssh','rsync')
        return real_run(command,*args,**kwargs)
    monkeypatch.setattr(job.subprocess,'run',guarded_run)
    completed=[job.run(env) for _ in range(9)]
    assert sorted(completed[-1].parent.glob('*.age')) == sorted(completed[-7:])
    restored=r.restore(completed[-1],tmp_path/'local restored',identity,age=age,runtime_directory=source)
    assert restored is not None
    output=capsys.readouterr().out
    assert output.count('Encrypted local backup completed; off-host upload not configured')==9
    assert 'uploaded' not in output.lower()
    # CLI success, not just the Python API returning successfully.
    process_env={k:v for k,v in os.environ.items() if k not in job.REMOTE_SETTINGS}
    process_env.update(env)
    result=real_run([sys.executable,str(Path(job.__file__)),],env=process_env,capture_output=True,text=True)
    assert result.returncode==0 and 'off-host upload not configured' in result.stdout
    assert len(list(completed[-1].parent.glob('*.age')))==7


@pytest.mark.parametrize('settings',[
    {name:'configured' for name in job.REMOTE_SETTINGS if name!=missing}
    for missing in job.REMOTE_SETTINGS
]+[{job.REMOTE_SETTINGS[0]:''},{name:'' for name in job.REMOTE_SETTINGS},
   {name:' ' for name in job.REMOTE_SETTINGS}])
def test_partial_or_empty_remote_config_rejects_before_snapshot(tmp_path,monkeypatch,settings):
    env=dict(QINNDY_DATA_DIR=str(tmp_path/'source'),QINNDY_BACKUP_DIR=str(tmp_path/'dest'),
             QINNDY_BACKUP_RECIPIENTS_FILE=str(tmp_path/'recipient'),**settings)
    monkeypatch.setattr(job,'encrypted_backup',lambda *a,**kw:pytest.fail('Invalid config must not snapshot'))
    with pytest.raises(job.BackupConfigurationError,match='Remote backup configuration incomplete'):
        job.run(env)
    result=subprocess.run([sys.executable,str(Path(job.__file__))],env=env,capture_output=True,text=True)
    assert result.returncode==1 and 'Remote backup configuration incomplete' in result.stderr
    assert 'completed' not in result.stdout
    assert not (tmp_path/'dest').exists()


def test_local_only_encryption_failure_nonzero_no_success(runtime,tmp_path,monkeypatch):
    source,_=runtime
    env=dict(QINNDY_DATA_DIR=str(source),QINNDY_BACKUP_DIR=str(tmp_path/'failure backups'),
             QINNDY_BACKUP_RECIPIENTS_FILE=str(tmp_path/'missing recipient'))
    result=subprocess.run([sys.executable,str(Path(job.__file__))],env=env,capture_output=True,text=True)
    assert result.returncode==1 and 'Backup job failed' in result.stderr
    assert 'completed' not in result.stdout
    assert not list((tmp_path/'failure backups').glob('*.age'))
