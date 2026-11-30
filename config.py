import os

_DEFAULT_CAPACITY = 50
_MAX_CAPACITY_UPPER = 100_000


def get_max_capacity() -> int:
    raw = os.getenv("MAX_CAPACITY")
    if raw is None:
        return _DEFAULT_CAPACITY
    try:
        value = int(raw)
        if 1 <= value <= _MAX_CAPACITY_UPPER:
            return value
    except ValueError:
        pass
    return _DEFAULT_CAPACITY
