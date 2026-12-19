"""La política de contraseñas (S9.4, docs/auth-spec.md; ASVS 6.1.2, 6.2.1,
6.2.4, 6.2.11, 6.2.12).

Una contraseña nueva tiene de 12 a 128 caracteres y no puede ser:

- una de la lista de contraseñas comunes y filtradas, ni una de ellas con
  dígitos o símbolos alrededor o con letras cambiadas por números
  (`Password2026!`, `p4ssw0rd`);
- una que contenga una palabra del contexto: Faclab, el rubro, el nombre o el
  RUC de la empresa, el usuario, su email o su nombre.

Las contraseñas se comparan normalizadas: sin tildes y en minúsculas. Las que
ya existen siguen valiendo hasta su próximo cambio.
"""

import re
import unicodedata
from collections.abc import Container, Iterable
from enum import StrEnum

from src.shared.domain.exceptions import InvalidValueError

MIN_LENGTH = 12
MAX_LENGTH = 128
# Shorter words (de, sa, cia) would forbid half the passwords
CONTEXT_WORD_MIN_LENGTH = 4
# Numbers only count when they identify someone (a cédula, a RUC), not a year
CONTEXT_NUMBER_MIN_LENGTH = 10
# The platform's own words, part of every context
PLATFORM_WORDS = ("faclab", "ferreteria")

_NOT_LETTERS_AT_ENDS = re.compile(r"^[^a-z]+|[^a-z]+$")
_WORDS = re.compile(r"[a-z]+|[0-9]+")
_LEET = str.maketrans(
    {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "@": "a", "$": "s"}
)


class WeakPasswordReason(StrEnum):
    TOO_SHORT = "too_short"
    TOO_LONG = "too_long"
    COMMON = "common"
    CONTEXT = "context"
    SAME_AS_CURRENT = "same_as_current"


_MESSAGES = {
    WeakPasswordReason.TOO_SHORT: f"password must be at least {MIN_LENGTH} characters",
    WeakPasswordReason.TOO_LONG: f"password must be at most {MAX_LENGTH} characters",
    WeakPasswordReason.COMMON: "password is too common or appeared in a breach",
    WeakPasswordReason.CONTEXT: (
        "password contains the company's, the user's or the platform's name"
    ),
    WeakPasswordReason.SAME_AS_CURRENT: (
        "the new password must be different from the current one"
    ),
}


class WeakPasswordError(InvalidValueError):
    """La política rechazó la contraseña; `reason` dice por qué"""

    error_code = "WEAK_PASSWORD"

    def __init__(self, reason: WeakPasswordReason):
        self.reason = reason
        super().__init__(_MESSAGES[reason], extra={"reason": reason.value})


def normalize(text: str) -> str:
    """Sin tildes y en minúsculas: `Contraseña` y `contrasena` son la misma"""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def context_words(*texts: str | None) -> set[str]:
    """Las palabras de esos textos que cuentan como contexto: las de 4 letras
    o más (`Ferretería El Tornillo S.A.` → ferreteria, tornillo) y los números
    de 10 dígitos o más (una cédula, un RUC)"""
    words: set[str] = set()
    for text in texts:
        if not text:
            continue
        for word in _WORDS.findall(normalize(text)):
            minimum = (
                CONTEXT_NUMBER_MIN_LENGTH if word.isdigit() else CONTEXT_WORD_MIN_LENGTH
            )
            if len(word) >= minimum:
                words.add(word)
    return words


def ensure_length(password: str) -> None:
    if len(password) < MIN_LENGTH:
        raise WeakPasswordError(WeakPasswordReason.TOO_SHORT)
    if len(password) > MAX_LENGTH:
        raise WeakPasswordError(WeakPasswordReason.TOO_LONG)


def ensure_strong(
    password: str, *, common: Container[str], context: Iterable[str]
) -> None:
    """Raises `WeakPasswordError` unless the password follows the policy.

    `common` holds the normalized common passwords; `context` the normalized
    words a password may not contain (`context_words`)."""
    ensure_length(password)
    normalized = normalize(password)
    readable = normalized.translate(_LEET)
    if any(candidate in common for candidate in _candidates(normalized)):
        raise WeakPasswordError(WeakPasswordReason.COMMON)
    for word in set(context) | set(PLATFORM_WORDS):
        if word in normalized or word in readable:
            raise WeakPasswordError(WeakPasswordReason.CONTEXT)


def _candidates(normalized: str) -> set[str]:
    """The password, and its core without the digits and symbols around it,
    as typed and with numbers read as letters (`P4ssw0rd2026` → password)"""
    candidates = {normalized, normalized.translate(_LEET)}
    core = _NOT_LETTERS_AT_ENDS.sub("", normalized)
    if len(core) >= CONTEXT_WORD_MIN_LENGTH:
        candidates |= {core, core.translate(_LEET)}
    return candidates
