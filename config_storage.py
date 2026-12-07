import json
import os
from contextlib import contextmanager
from fcntl import LOCK_EX, flock
from pathlib import Path
from tempfile import NamedTemporaryFile


def read_config(path):
    return json.loads(path.read_bytes())


@contextmanager
def configuration_lock(directory):
    # Keep concurrent read-modify-write requests serialized across server processes.
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        flock(descriptor, LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def write_config(path, config, *, create_mode=None):
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(config, file, ensure_ascii=False, indent=4, allow_nan=False)
            file.write("\n")
        try:
            mode = path.stat().st_mode & 0o777
        except FileNotFoundError:
            if create_mode is None:
                raise
            mode = create_mode
        os.chmod(temporary, mode)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
