"""Детерминированные проверки значений карточки."""

_INN10_WEIGHTS = (2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN11_WEIGHTS = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN12_WEIGHTS = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)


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
