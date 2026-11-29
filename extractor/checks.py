"""Детерминированные проверки значений карточки."""

import re

_INN10_WEIGHTS = (2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN11_WEIGHTS = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN12_WEIGHTS = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)

_EMAIL_FORMAT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

# Модели заменяют типографские символы на «простые» и наоборот,
# поэтому цитаты сравниваются после приведения к одному виду.
_MATCH_CHARS = str.maketrans(
    {
        **{c: '"' for c in "«»„“”‟″"},
        **{c: "'" for c in "‘’‚‛′`"},
        **{c: "-" for c in "‐‑‒–—―−"},
        "ё": "е",
        "Ё": "Е",
        "…": "...",
        "\u00ad": None,
    }
)


def _check_digit(digits: list[int], weights: tuple[int, ...]) -> int:
    return sum(d * w for d, w in zip(digits, weights)) % 11 % 10


def is_valid_inn(inn: str) -> bool:
    """ИНН организации (10 цифр) или ИП (12 цифр) с верной контрольной суммой."""
    if not (inn.isascii() and inn.isdigit()) or len(inn) not in (10, 12):
        return False
    digits = [int(c) for c in inn]
    if len(digits) == 10:
        return _check_digit(digits, _INN10_WEIGHTS) == digits[9]
    return (
        _check_digit(digits, _INN11_WEIGHTS) == digits[10]
        and _check_digit(digits, _INN12_WEIGHTS) == digits[11]
    )


def is_valid_email(address: str) -> bool:
    return _EMAIL_FORMAT.fullmatch(address) is not None


def normalize_for_match(text: str) -> str:
    """Текст без различий в пробелах, переносах, кавычках, тире, «ё» и регистре."""
    return " ".join(text.translate(_MATCH_CHARS).casefold().split())
