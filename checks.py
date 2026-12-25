"""The checks run on every cheque before a person decides.

Nothing here decides for the bank: each check says "ok", "look" (a person must look)
or "stop" (a usual ground for return), and a person records the decision.
"""
import re
from datetime import date
from typing import List, NamedTuple, Optional

from numbers_pk import format_amount, parse_cheque_date, words_to_number_pk

OUTWARD, INWARD = "outward", "inward"
DIRECTIONS = {
    OUTWARD: "Deposited with us, drawn on another bank",
    INWARD: "Drawn on us, presented by another bank",
}
FIELDS = {
    "bank_name": "Bank",
    "cheque_number": "Cheque number",
    "branch_code": "Bank and branch code",
    "cheque_date": "Date (YYYY-MM-DD)",
    "payee_name": "Payee",
    "account_number": "Account number",
    "amount": "Amount in figures (PKR)",
    "amount_words": "Amount in words",
    "micr_line": "MICR line",
}
REQUIRED = ("bank_name", "cheque_number", "branch_code", "cheque_date", "payee_name", "account_number", "amount", "amount_words")
DEFAULTS = {
    "stale_months": 6,           # the bank sets its own rule
    "approval_limit": 500_000,   # from this amount a second person approves
    "notice_limit": 500_000,     # above this amount a customer notice is expected
}


class Check(NamedTuple):
    id: str
    level: str   # ok, look, stop
    title: str
    detail: str


def digits(text) -> str:
    return re.sub(r"\D", "", str(text or ""))


def same_number(a, b) -> bool:
    """Equal cheque or account numbers, ignoring spaces, dashes and leading zeros."""
    a, b = digits(a).lstrip("0"), digits(b).lstrip("0")
    return bool(a) and a == b


def same_account(a, b) -> bool:
    """Equal accounts, also when one is written as an IBAN that ends with the other."""
    a, b = digits(a).lstrip("0"), digits(b).lstrip("0")
    if not a or not b:
        return False
    short, long = sorted((a, b), key=len)
    return a == b or (len(short) >= 8 and long.endswith(short))


def same_name(a, b) -> bool:
    def words(text):
        return [w for w in re.findall(r"\w+", (text or "").lower())
                if w not in {"m", "s", "mr", "mrs", "ms", "miss", "messrs", "the"}]
    return bool(words(a)) and words(a) == words(b)


def months_before(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 - months
    year, month = divmod(index, 12)
    for d in range(day.day, 27, -1):
        try:
            return date(year, month + 1, d)
        except ValueError:
            continue
    return date(year, month + 1, min(day.day, 28))


def run_checks(cheque: dict, settings: dict, duplicates: List[str], notice: Optional[dict], today: date) -> List[Check]:
    f = cheque["fields"]
    out: List[Check] = []

    if cheque.get("image_ok", True):
        out.append(Check("image", "ok", "Image is clear", ""))
    else:
        out.append(Check("image", "look", "Image may be unclear", cheque.get("image_note") or "Compare it with extra care."))

    blank = [FIELDS[k].split(" (")[0] for k in REQUIRED if f.get(k) in (None, "", 0)]
    out.append(Check("missing", "look", "Something could not be read", "Fill in from the cheque: " + ", ".join(blank) + ".")
               if blank else Check("missing", "ok", "All needed details are filled in", ""))

    iso, problem = parse_cheque_date(f.get("cheque_date", ""))
    if not iso:
        out.append(Check("date", "look", "Date is not clear", problem))
    else:
        day = date.fromisoformat(iso)
        if day > today:
            out.append(Check("date", "stop", "Post-dated cheque", f"Dated {iso}, which has not come yet."))
        elif day < months_before(today, settings["stale_months"]):
            out.append(Check("date", "stop", "Stale cheque", f"Dated {iso}, older than {settings['stale_months']} months."))
        else:
            out.append(Check("date", "ok", "Date is valid today", iso))

    amount, words = f.get("amount"), words_to_number_pk(f.get("amount_words", ""))
    if not amount or not (f.get("amount_words") or "").strip():
        out.append(Check("amount", "look", "Amounts could not be compared", "One of the two amounts is missing."))
    elif words is None:
        out.append(Check("amount", "look", "Amount in words was not understood", "Compare the words with the figures yourself."))
    elif abs(words - amount) >= 0.01:
        out.append(Check("amount", "stop", "Words and figures differ",
                         f"Figures say PKR {format_amount(amount)}, words say PKR {format_amount(words)}."))
    else:
        out.append(Check("amount", "ok", "Words and figures agree", f"PKR {format_amount(amount)}"))

    signature = cheque.get("signature", "Uncertain")
    out.append({
        "Present": Check("signature", "ok", "A signature is there", "Not compared with the bank's record."),
        "Absent": Check("signature", "stop", "No signature found", "The signature space looks empty."),
    }.get(signature, Check("signature", "look", "Signature is not clear", "Look at the signature space.")))

    alteration = cheque.get("alteration", "Uncertain")
    if alteration == "None seen":
        out.append(Check("alteration", "ok", "No visible change seen", "A look at the picture only, not a fraud test."))
    else:
        out.append(Check("alteration", "look", "Possible change to the writing" if alteration == "Possible" else "Could not tell if the writing was changed",
                         cheque.get("alteration_note") or "Look for overwriting or erased parts."))

    micr = digits(f.get("micr_line"))
    number, branch = digits(f.get("cheque_number")), digits(f.get("branch_code"))
    if not micr:
        out.append(Check("micr", "look", "MICR line was not read", "Compare the number at the bottom of the cheque."))
    else:
        off = [name for name, value in (("cheque number", number), ("branch code", branch)) if value and value not in micr]
        out.append(Check("micr", "look", "MICR line does not match", f"The {' and '.join(off)} above is not in the MICR line.")
                   if off else Check("micr", "ok", "MICR line matches the cheque", ""))

    out.append(Check("duplicate", "stop", "Same cheque seen before", "Same cheque number and account as " + ", ".join(duplicates) + ".")
               if duplicates else Check("duplicate", "ok", "Not seen before", ""))

    if cheque["direction"] == INWARD:
        out.append(check_notice(f, iso, notice, settings))
    return out


def check_notice(f: dict, iso: Optional[str], notice: Optional[dict], settings: dict) -> Check:
    """Compare with what the customer told the bank before the cheque arrived."""
    if notice is None:
        if (f.get("amount") or 0) > settings["notice_limit"]:
            return Check("notice", "look", "No customer notice", f"Above PKR {format_amount(settings['notice_limit'])} and the customer has not sent the details.")
        return Check("notice", "ok", "No customer notice needed", f"Not above PKR {format_amount(settings['notice_limit'])}.")
    wrong = []
    if abs((f.get("amount") or 0) - notice["amount"]) >= 0.01:
        wrong.append(f"amount (customer said PKR {format_amount(notice['amount'])})")
    if not same_name(f.get("payee_name"), notice["payee_name"]):
        wrong.append(f"payee (customer said {notice['payee_name']})")
    if iso != notice["cheque_date"]:
        wrong.append(f"date (customer said {notice['cheque_date']})")
    if wrong:
        return Check("notice", "stop", "Does not match the customer's notice", "Different: " + ", ".join(wrong) + ".")
    return Check("notice", "ok", "Matches the customer's notice", "Amount, payee and date agree.")


def needs_second_person(cheque: dict, checks: List[Check], decision: str, settings: dict) -> List[str]:
    """Why a supervisor has to approve. Empty when the officer can finish alone."""
    why = []
    if (cheque["fields"].get("amount") or 0) >= settings["approval_limit"]:
        why.append(f"Amount is PKR {format_amount(settings['approval_limit'])} or more")
    if any(c.level != "ok" for c in checks):
        why.append("A check needs attention")
    if decision != "accept":
        why.append("The cheque is not being accepted")
    return why


DECISIONS = {
    OUTWARD: {"accept": "Ready to present", "return": "Return to customer"},
    INWARD: {"accept": "Recommend paying", "return": "Return unpaid", "original": "Ask for the original cheque"},
}
# Plain wording. The clearing house's own reason codes are agreed with members and are not public.
RETURN_REASONS = [
    "Words and figures differ", "Stale cheque", "Post-dated cheque", "Date missing or not valid",
    "Signature missing", "Signature differs from the bank's record", "Payee name missing or wrong", "Writing changed without the drawer's signature",
    "Presented before", "Does not match the customer's notice", "Not enough balance", "Payment stopped by the customer",
    "Account closed or blocked", "Cheque damaged or not genuine", "Other, see note",
]
# SBP allows asking for the original only on narrow grounds, not to gain time.
ORIGINAL_REASONS = ["Image not clear enough to check", "Writing may have been changed", "Signature cannot be checked from the image"]
SUGGESTED = {  # check id and title -> reason offered first
    "Words and figures differ": "Words and figures differ", "Stale cheque": "Stale cheque", "Post-dated cheque": "Post-dated cheque",
    "No signature found": "Signature missing", "Same cheque seen before": "Presented before",
    "Does not match the customer's notice": "Does not match the customer's notice",
}
HAND_CHECKS = {
    OUTWARD: "I checked the paper cheque by hand: genuine paper under UV light, not a colour copy, not torn or changed",
    INWARD: "I checked the signature, balance and any stop instruction in the bank's own system",
}
