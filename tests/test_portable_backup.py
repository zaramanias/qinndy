"""Portable WAL snapshots on temporary DBs only, never production files."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tarfile
import pytest
from deployment.linux import backup as module


@pytest.mark.parametrize('optional_dbs',[False,True])
def test_wal_snapshot_is_self_contained_and_images_unchanged(tmp_path,optional_dbs):
    runtime=tmp_path/'runtime';runtime.mkdir()
    names=['database.db']+(['merchant_memory.db','merchant_search.db'] if optional_dbs else [])
    sources=[]
    try:
        for name in names:
            source=sqlite3.connect(runtime/name);sources.append(source)
            assert source.execute('PRAGMA journal_mode=WAL').fetchone()[0]=='wal'
            source.execute('PRAGMA wal_autocheckpoint=0')
            source.execute('CREATE TABLE samples(id INTEGER PRIMARY KEY,value TEXT,amount TEXT)')
            source.commit()
            # Subsequent commit lives in WAL, keep writer connections open.
            source.execute("INSERT INTO samples VALUES(42,'written-through-WAL','21.98')")
            source.commit()
            assert Path(str(runtime/name)+'-wal').stat().st_size>0
        images=runtime/'storage'/'users'/'1';images.mkdir(parents=True)
        image=b'original-receipt-image-bytes'
        (images/'receipt.jpg').write_bytes(image)
        (runtime/'storage'/'.DS_Store').write_bytes(b'metadata')
        (images/'.DS_Store').write_bytes(b'metadata')
        (runtime/'.env').write_bytes(b'not to archive')
        archive=module.backup(runtime,tmp_path/'backups')
        assert archive.stat().st_mode & 0o777==0o600
        with tarfile.open(archive) as tar:
            members=tar.getnames()
            assert {Path(x).parts[0] for x in members}==set(names)|{'storage'}
            assert not any(x.endswith(('-wal','-shm')) for x in members)
            assert not any('.DS_Store' in Path(x).parts for x in members)
            tar.extractall(tmp_path/'restore',filter='data')
        for name,source in zip(names,sources):
            with closing(sqlite3.connect((tmp_path/'restore'/name).as_uri()+'?mode=ro',uri=True)) as restored:
                assert restored.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
                assert restored.execute('PRAGMA journal_mode').fetchone()[0]=='delete'
                assert restored.execute('SELECT * FROM samples').fetchall()==[(42,'written-through-WAL','21.98')]
            assert source.execute('PRAGMA journal_mode').fetchone()[0]=='wal'
            assert source.execute('SELECT * FROM samples').fetchall()==[(42,'written-through-WAL','21.98')]
        assert (tmp_path/'restore'/'storage'/'users'/'1'/'receipt.jpg').read_bytes()==image
        assert (images/'receipt.jpg').read_bytes()==image
        assert (images/'.DS_Store').exists()  # source files weren't cleaned/changed
        assert not any(p.name.endswith(('-wal','-shm')) for p in (tmp_path/'restore').rglob('*'))
    finally:
        for source in sources:source.close()


@pytest.mark.parametrize('sidecar',['leftover.db-wal','leftover.db-shm','other-wal','other-shm'])
def test_sidecar_fail_closed_before_creating_archive(tmp_path,monkeypatch,sidecar):
    runtime=tmp_path/'runtime';runtime.mkdir()
    with closing(sqlite3.connect(runtime/'database.db')) as c:
        c.execute('CREATE TABLE samples(id INTEGER)');c.commit()
    (runtime/'storage').mkdir()
    original=module.shutil.copytree
    def introduce_sidecar(src,dst,**kwargs):
        result=original(src,dst,**kwargs)
        (Path(dst).parent/sidecar).write_bytes(b'unsafe staged state')
        return result
    monkeypatch.setattr(module.shutil,'copytree',introduce_sidecar)
    with pytest.raises(ValueError,match='sidecars'):module.backup(runtime,tmp_path/'backups')
    assert list((tmp_path/'backups').iterdir())==[]


@pytest.mark.parametrize('destination',['same','nested'])
def test_destination_must_be_outside_runtime(tmp_path,destination):
    runtime=tmp_path/'runtime';runtime.mkdir()
    with pytest.raises(ValueError,match='outside'):
        module.backup(runtime,runtime if destination=='same' else runtime/'backups')


def test_symlink_into_runtime_not_allowed(tmp_path):
    runtime=tmp_path/'runtime';runtime.mkdir()
    nested=runtime/'inside';nested.mkdir()
    link=tmp_path/'link';link.symlink_to(nested,target_is_directory=True)
    with pytest.raises(ValueError,match='outside'):module.backup(runtime,link)
