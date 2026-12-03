"""Generate stand-specific credentials once on private Compose volumes."""
import os
import secrets
from pathlib import Path


def provision(path: Path, mode: int):
    if path.exists():
        if len(path.read_text().strip()) != 64:
            raise RuntimeError(f"Invalid presentation credential file: {path}")
        return
    tmp = path.with_suffix(".tmp")
    tmp.write_text(secrets.token_hex(32), encoding="ascii")
    tmp.chmod(mode)
    os.replace(tmp, path)


if __name__ == "__main__":
    os.umask(0o077)
    # The PostgreSQL entrypoint reads its own isolated volume as the postgres UID.
    provision(Path("/secrets/db/password"), 0o444)
    provision(Path("/secrets/signing/key"), 0o400)
    provision(Path("/secrets/presenter/password"), 0o400)
