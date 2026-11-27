from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP


ZERO = Decimal("0.00")


def amount(value: object) -> Decimal:
    """Parse rupee values without binary floating point."""
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    text = str(value).replace("₹", "").strip()
    # Handle OCR dot vs comma thousands separator like 350.000 or 100.000
    if re.search(r"\d+\.\d{3}$", text) or re.search(r"\d+\.\d{3}\b", text):
        text = text.replace(".", "")
    else:
        text = text.replace(",", "")
    return Decimal(text).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def money_json(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def indian_grouping(value: Decimal | str | int) -> str:
    whole = int(amount(value))
    sign = "-" if whole < 0 else ""
    digits = str(abs(whole))
    if len(digits) <= 3:
        grouped = digits
    else:
        tail = digits[-3:]
        head = digits[:-3]
        parts: list[str] = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        grouped = ",".join(parts + [tail])
    return f"{sign}₹{grouped}"


_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _under_thousand(number: int) -> str:
    words: list[str] = []
    if number >= 100:
        words.extend((_ONES[number // 100], "hundred"))
        number %= 100
    if 10 <= number < 20:
        words.append(_TEENS[number - 10])
    else:
        if number >= 20:
            words.append(_TENS[number // 10])
        if number % 10 or not words:
            words.append(_ONES[number % 10])
    return " ".join(words)


def rupees_in_words(value: Decimal | str | int) -> str:
    number = int(amount(value))
    if number == 0:
        return "zero rupees"
    groups = ((10000000, "crore"), (100000, "lakh"), (1000, "thousand"), (1, ""))
    remaining = number
    words: list[str] = []
    for factor, label in groups:
        count, remaining = divmod(remaining, factor)
        if count:
            if factor == 1:
                words.append(_under_thousand(count))
            else:
                words.extend((_under_thousand(count), label))
    return " ".join(words) + " rupees"
