"""Read-only operational readiness; no raw receipts, secrets, writes or startup jobs."""
import json
import os
import sqlite3
from pathlib import Path
from assistant_foundation import migrations, identity_integration
from assistant_foundation.writer import enabled


def status(conn):
    a=identity_integration.authority()
    writer=enabled(conn)
    return {'schema_installed':migrations.ready(conn), 'writer_enabled':writer,
            'identity_flag_enabled':os.environ.get('QINNDY_PRODUCT_IDENTITY_ENABLED')=='1',
            'identity_persistence_enabled':writer and os.environ.get('QINNDY_PRODUCT_IDENTITY_ENABLED')=='1' and a is not None,
            'configured_authority_hash':identity_integration.EXPECTED_MANIFEST_HASH,
            'loaded_authority_hash':a.manifest_hash if a else None,
            'authority_version':a.version if a else None,
            'authority_aliases':len(a.entries) if a else 0}


if __name__=='__main__':
    import argparse
    from dotenv import load_dotenv
    p=argparse.ArgumentParser();p.add_argument('--db',required=True);args=p.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1]/'.env')
    c=sqlite3.connect(Path(args.db).resolve().as_uri()+'?mode=ro',uri=True)
    c.execute('PRAGMA query_only=ON');c.execute('PRAGMA foreign_keys=ON')
    try: print(json.dumps(status(c),indent=2))
    finally: c.close()
