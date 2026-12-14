"""Private per-user files shared by configuration and monitoring."""

import fcntl
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


def atomic_write(path: Path, text: str) -> None:
    """Publish one complete file at a time, even on a busy Conky refresh."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                            prefix=f".{path.name}.", delete=False) as temporary:
        try:
            temporary.write(text)
            temporary.close()
            os.replace(temporary.name, path)
        finally:
            Path(temporary.name).unlink(missing_ok=True)


@contextmanager
def writer_lock(directory: Path):
    """Prevent a foreground process and the service writing the same cache."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise OSError("another OctoECon monitor is using this cache") from None
        yield
    finally:
        os.close(fd)
