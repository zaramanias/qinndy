"""One bounded encrypted backup + optional off-host upload + local retention job."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

if __package__:
    from .backup import backup_lock, encrypted_backup, retain, ARCHIVE_NAME, MARKER
else:
    from backup import backup_lock, encrypted_backup, retain, ARCHIVE_NAME, MARKER


def upload(archive, host, remote_directory, ssh_key, known_hosts, *, rsync='rsync'):
    archive=Path(archive)
    if not ARCHIVE_NAME.fullmatch(archive.name) or archive.is_symlink() or not archive.is_file():raise ValueError('Invalid upload archive')
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9_.-]*',host):raise ValueError('Invalid backup host')
    # Relative to a restricted rrsync root, never arbitrary shell/path syntax.
    if not re.fullmatch(r'\.|[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*',remote_directory):raise ValueError('Invalid remote directory')
    ssh_key, known_hosts=Path(ssh_key),Path(known_hosts)
    if ssh_key.is_symlink() or not ssh_key.is_file() or ssh_key.stat().st_mode & 0o077:
        raise ValueError('Upload key must be private (0600)')
    if not known_hosts.is_file():raise ValueError('Pinned host keys required')
    ssh=shlex.join(['ssh','-F','/dev/null','-o','BatchMode=yes','-o','IdentitiesOnly=yes',
        '-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=15','-o',f'UserKnownHostsFile={known_hosts}',
        '-i',str(ssh_key)])
    # No delete/inplace/append/partial options. rsync receiver publishes by rename.
    command=[str(rsync),'--times','--checksum','--ignore-existing','--chmod=F600,D700',
             '-e',ssh,str(archive),str(archive.parent/MARKER),f'{host}:{remote_directory}/']
    result=subprocess.run(command,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=600)
    if result.returncode:raise ValueError('Off-host upload failed')


REMOTE_SETTINGS = (
    "QINNDY_BACKUP_REMOTE_HOST", "QINNDY_BACKUP_REMOTE_DIR",
    "QINNDY_BACKUP_SSH_KEY", "QINNDY_BACKUP_KNOWN_HOSTS",
)


class BackupConfigurationError(ValueError):
    """Safe configuration message; never includes environment values."""


def run(env=None):
    env=os.environ if env is None else env
    required=['QINNDY_DATA_DIR','QINNDY_BACKUP_DIR','QINNDY_BACKUP_RECIPIENTS_FILE']
    if any(not env.get(name) for name in required):
        raise BackupConfigurationError('Local backup configuration incomplete')
    remote_configured = any(name in env for name in REMOTE_SETTINGS)
    if remote_configured and any(not env.get(name, '').strip() for name in REMOTE_SETTINGS):
        raise BackupConfigurationError(
            'Remote backup configuration incomplete: set all four remote settings or remove all four')
    keep=int(env.get('QINNDY_BACKUP_KEEP_LOCAL','7'))
    if not 1<=keep<=365:raise ValueError('Invalid local retention')
    with backup_lock(env['QINNDY_BACKUP_DIR'],env['QINNDY_DATA_DIR']):
        archive=encrypted_backup(env['QINNDY_DATA_DIR'],env['QINNDY_BACKUP_DIR'],env['QINNDY_BACKUP_RECIPIENTS_FILE'],
                                 stage_directory=env.get('QINNDY_BACKUP_STAGE_DIR'))
        try:
            if remote_configured:
                upload(archive,env['QINNDY_BACKUP_REMOTE_HOST'],env['QINNDY_BACKUP_REMOTE_DIR'],env['QINNDY_BACKUP_SSH_KEY'],env['QINNDY_BACKUP_KNOWN_HOSTS'])
        finally:
            # Bound local disk even during remote outages; current verified archive survives.
            retain(archive.parent,keep,env['QINNDY_DATA_DIR'],protected=(archive.name,))
        if remote_configured:
            print('Encrypted backup uploaded:',archive.name)
        else:
            print('Encrypted local backup completed; off-host upload not configured:',archive.name)
        return archive

if __name__=='__main__':
    try:run()
    except BackupConfigurationError as exc:
        print(str(exc),file=sys.stderr)
        sys.exit(1)
    except Exception:
        print('Backup job failed; inspect configuration/storage, no secret details logged.',file=sys.stderr)
        sys.exit(1)
