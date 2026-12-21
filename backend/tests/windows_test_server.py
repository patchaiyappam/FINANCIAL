"""Disposable Windows PostgreSQL for test_a01_concurrency. No hosted DB support."""
import pathlib
import secrets
import socket
import subprocess
from contextlib import contextmanager, closing
from urllib.parse import urlsplit
import pg8000.dbapi


@contextmanager
def connect(uri, *, autocommit):
    url = urlsplit(uri)
    with closing(pg8000.dbapi.connect(host=url.hostname, port=url.port, user=url.username,
                                      password=url.password, database='postgres', timeout=30)) as db:
        db.autocommit = autocommit
        with closing(db.cursor()) as cursor:
            yield cursor

BIN = (pathlib.Path(__file__).resolve().parents[2] / '.test-runtime/native-pg'
       / 'node_modules/@embedded-postgres/windows-x64/native/bin')


class WindowsTestServer:
    def __init__(self, tmp):
        root = pathlib.Path(tmp)
        datadir = root / 'pg'
        password = secrets.token_hex(24)
        password_file = root / 'init.pw'
        password_file.write_text(password, encoding='ascii')
        try:
            subprocess.run([BIN / 'initdb.exe', '-D', datadir, '-U', 'postgres',
                            '--locale=C', '-E', 'UTF8', '--auth=scram-sha-256',
                            '--pwfile', password_file], check=True, stdout=subprocess.DEVNULL)
        finally:
            password_file.unlink(missing_ok=True)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        self.uri = f'postgresql://postgres:{password}@127.0.0.1:{port}/postgres'
        self.cmd = [BIN / 'pg_ctl.exe', '-D', datadir, '-w']
        subprocess.run(self.cmd + ['-l', root / 'postgres.log', '-o',
                                   f'-h 127.0.0.1 -p {port} -c max_connections=120', 'start'],
                       check=True, timeout=70)

    def get_uri(self):
        return self.uri

    def cleanup(self):
        subprocess.run(self.cmd + ['-m', 'fast', 'stop'], check=True, timeout=70)
