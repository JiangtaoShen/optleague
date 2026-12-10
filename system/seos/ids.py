"""Entry IDs with an ISO 7064 MOD 37,36 check character (spec section 4)."""
import re

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
PATTERN = re.compile(r"^(PRB|ALG)-([A-Z]{2})-([A-Z0-9]+)-(\d{6})-([0-9A-Z])$")


def check_char(body: str) -> str:
    p = 36
    for c in body.replace("-", ""):
        s = (p + ALPHABET.index(c)) % 36 or 36
        p = (s * 2) % 37
    return ALPHABET[(37 - p) % 36]


def make_id(prefix: str, class_code: str, number: int) -> str:
    family, code = class_code.split(".")
    body = f"{prefix}-{family}-{code}-{number:06d}"
    return f"{body}-{check_char(body)}"


def is_valid(entry_id) -> bool:
    if not isinstance(entry_id, str) or not PATTERN.match(entry_id):
        return False
    body, check = entry_id.rsplit("-", 1)
    return check_char(body) == check


def class_of(entry_id: str) -> str:
    m = PATTERN.match(entry_id)
    return f"{m.group(2)}.{m.group(3)}"
