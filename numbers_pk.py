"""Reading of dates, amounts and account numbers as they appear on Pakistani cheques."""
import re
from datetime import date
from typing import Optional, Tuple

ONES = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
SCALES = {
    "hundred": 100,
    "thousand": 1_000,
    "lac": 100_000,
    "lakh": 100_000,
    "million": 1_000_000,
    "crore": 10_000_000,
}


SPELLINGS = {"fourty": "forty", "ninty": "ninety", "lakhs": "lakh", "lacs": "lac", "crores": "crore",
             "thousands": "thousand", "hundreds": "hundred", "millions": "million", "eightteen": "eighteen"}
FILLER = {"rupees", "rupee", "pkr", "rs", "only", "and", "pakistani", "pak", "a", "of", "sum"}


def words_to_number_pk(text: str) -> Optional[float]:
    """Amount written in English words. None when any word is not understood, so nothing is guessed."""
    lowered = re.sub(r"\b(paisas?|paise)\b", "paisa", (text or "").lower())
    paisa = 0.0
    if "paisa" in lowered:
        before, _, after = lowered.partition("paisa")
        head, _, tail = before.rpartition(" and ")
        if not head:
            return None
        cents = words_to_number_pk(tail or after)
        if cents is None or cents >= 100:
            return None
        lowered, paisa = head, cents / 100
    total = current = 0.0
    matched = False
    for token in re.findall(r"[a-z]+", lowered):
        token = SPELLINGS.get(token, token)
        if token in FILLER:
            continue
        if token in ONES:
            current += ONES[token]
        elif token in TENS:
            current += TENS[token]
        elif token == "hundred":
            current = (current or 1) * 100
        elif token in SCALES:
            total += (current or 1) * SCALES[token]
            current = 0.0
        else:
            return None
        matched = True
    total += current
    return total + paisa if matched and total > 0 else None


MONTHS = {
    name: num
    for num, names in enumerate(
        [
            ("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
            ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
            ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"), ("dec", "december"),
        ],
        start=1,
    )
    for name in names
}


def _make_date(year: str, month: int, day: str) -> Optional[date]:
    """Build a real calendar date, or None. Two-digit years are read as 20xx."""
    y = int(year) + (2000 if len(year) == 2 else 0)
    if not 2000 <= y <= 2099:
        return None
    try:
        return date(y, month, int(day))
    except ValueError:
        return None


def parse_cheque_date(text: str) -> Tuple[Optional[str], str]:
    """Return (normalized YYYY-MM-DD, "") or (None, warning).

    A date is normalized only when exactly one calendar date fits. A date such as
    03/04/2026 fits both 3 April and 4 March, so it is flagged instead of guessed.
    """
    raw = (text or "").strip()
    if not raw:
        return None, "Missing Cheque Date."
    unreadable = f"Invalid Cheque Date: '{raw}' could not be read as a full date."

    cleaned = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", raw.lower())
    words = [w for w in re.findall(r"[^\W\d_]+", cleaned) if w not in ("date", "dated", "of")]
    nums = re.findall(r"\d+", cleaned)
    # Cheque date boxes can be read digit by digit, e.g. "2 0 1 2 2 0 2 6".
    if len(nums) > 3 and len("".join(nums)) == 8:
        nums = ["".join(nums)]

    if words:
        if len(words) != 1 or words[0] not in MONTHS or len(nums) != 2:
            return None, unreadable
        month = MONTHS[words[0]]
        day, year = (nums[1], nums[0]) if len(nums[0]) == 4 else (nums[0], nums[1])
        if len(day) > 2 or len(year) not in (2, 4):
            return None, unreadable
        candidates = [_make_date(year, month, day)]
    elif len(nums) == 1 and len(nums[0]) == 8:
        n = nums[0]
        candidates = [
            _make_date(n[4:], int(n[2:4]), n[:2]),   # DDMMYYYY
            _make_date(n[4:], int(n[:2]), n[2:4]),   # MMDDYYYY
            _make_date(n[:4], int(n[4:6]), n[6:]),   # YYYYMMDD
        ]
    elif len(nums) == 3 and len(nums[0]) == 4 and max(len(nums[1]), len(nums[2])) <= 2:
        candidates = [_make_date(nums[0], int(nums[1]), nums[2])]
    elif len(nums) == 3 and max(len(nums[0]), len(nums[1])) <= 2 and len(nums[2]) in (2, 4):
        candidates = [
            _make_date(nums[2], int(nums[1]), nums[0]),   # day first
            _make_date(nums[2], int(nums[0]), nums[1]),   # month first
        ]
    else:
        return None, unreadable

    found = list(dict.fromkeys(c for c in candidates if c))
    if not found:
        return None, f"Invalid Cheque Date: '{raw}' is not a valid calendar date."
    if len(found) > 1:
        options = " or ".join(f"{d.isoformat()} ({d.day} {d:%B})" for d in found)
        return None, f"Ambiguous Cheque Date: '{raw}' could be {options}. Enter the correct one as YYYY-MM-DD."
    return found[0].isoformat(), ""


def parse_amount(value) -> Optional[float]:
    """Read an amount such as 45000, "45,000/-" or "Rs. 45,000.50"."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"\d[\d,]*(?:\.\d+)?", re.sub(r"\s", "", str(value)))
    return float(match.group(0).replace(",", "")) if match else None


def format_amount(value: Optional[float]) -> str:
    if value is None:
        return ""
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


def mask_account(acc: str) -> str:
    acc = (acc or "").strip()
    if len(acc) <= 4:
        return acc
    return "•" * (len(acc) - 4) + acc[-4:]


def sanitize_csv_cell(val):
    """Prevent spreadsheet formula injection while preserving text."""
    if isinstance(val, str) and val.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + val
    return val
