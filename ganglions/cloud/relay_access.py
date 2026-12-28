"""Local-only control of credentials for a single relay instance."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import time


def fingerprint(secret):
    return sha256(secret.encode()).hexdigest()


class RelayAccess:
    def __init__(self, path, credentials=None):
        self.path = Path(path).absolute()
        if credentials is not None:
            fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            os.close(fd)
            with self.transaction() as db:
                db.execute('CREATE TABLE IF NOT EXISTS revoked (digest TEXT PRIMARY KEY, at INTEGER NOT NULL)')
                db.execute('CREATE TABLE IF NOT EXISTS roles (role TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL)')
                db.execute('DELETE FROM roles')
                db.executemany('INSERT INTO roles VALUES (?,?)',
                               [(role, fingerprint(secret)) for role, secret in credentials.items()])

    @contextmanager
    def transaction(self, write=True):
        # Never silently recreate a missing database on a request.
        mode = 'rw' if write else 'ro'
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=' + mode, uri=True, timeout=2)) as db:
            with db:
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db

    def status(self):
        with self.transaction(False) as db:
            return [dict(role=role, fingerprint=digest, revoked_at=at) for role, digest, at in
                    db.execute('SELECT role,digest,at FROM roles LEFT JOIN revoked USING(digest) ORDER BY role')]

    def revoke(self, role, expected):
        with self.transaction() as db:
            row = db.execute('SELECT digest FROM roles WHERE role=?', (role,)).fetchone()
            if not row or row[0] != expected:
                raise ValueError('凭据已变更，请重新读取')
            db.execute('INSERT OR IGNORE INTO revoked VALUES (?,?)', (expected, int(time.time())))

    def allowed(self, secret):
        try:
            with self.transaction(False) as db:
                return bool(db.execute('SELECT 1 FROM roles LEFT JOIN revoked USING(digest) '
                                       'WHERE digest=? AND at IS NULL', (fingerprint(secret),)).fetchone())
        except sqlite3.Error:
            return False


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('--revoke', nargs=2, metavar=('ROLE', 'EXPECTED_SHA256'))
    args = parser.parse_args()
    access = RelayAccess(args.database)
    if args.revoke:
        access.revoke(*args.revoke)
    print(json.dumps(access.status(), indent=2))
