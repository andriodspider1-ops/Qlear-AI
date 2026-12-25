"""Who may do what to a cheque: the officer prepares, a second person approves."""
from datetime import date, datetime
from typing import List, Tuple

import store
from checks import DECISIONS, FIELDS, HAND_CHECKS, Check, needs_second_person, run_checks
from numbers_pk import format_amount, mask_account, parse_amount, parse_cheque_date


def checks_for(c: dict) -> List[Check]:
    return run_checks(c, store.get_settings(), store.duplicates_of(c), store.notice_for(c), date.today())


def require(user: dict, role: str) -> None:
    if user["role"] != role:
        raise PermissionError(f"Only a {role.lower()} can do this.")


def shown(key: str, value) -> str:
    if key == "amount":
        return format_amount(value) or "blank"
    if key in ("account_number", "micr_line"):
        return mask_account(value) or "blank"
    return str(value or "blank")


def correct(user: dict, cheque_id: int, key: str, typed: str) -> None:
    """Save a corrected detail and log what it was before."""
    require(user, "Officer")
    c = store.cheque(cheque_id)
    typed = " ".join((typed or "").split())
    value = parse_amount(typed) if key == "amount" else (parse_cheque_date(typed)[0] or typed) if key == "cheque_date" else typed
    old = c["fields"].get(key)
    if value == old:
        return
    store.move(user, cheque_id, "check", "check", {"fields": {**c["fields"], key: value}}, "Corrected a detail",
               f"{FIELDS[key].split(' (')[0]}: {shown(key, old)} to {shown(key, value)}")


def mark(user: dict, cheque_id: int, key: str, value: str) -> None:
    """Record what the officer saw for the signature or for changes to the writing."""
    require(user, "Officer")
    c = store.cheque(cheque_id)
    if c[key] != value:
        store.move(user, cheque_id, "check", "check", {key: value}, "Corrected a detail", f"{key}: {c[key]} to {value}")


def decide(user: dict, cheque_id: int, decision: str, reasons: List[str], note: str, hand_checked: bool) -> Tuple[str, List[str]]:
    """The officer's decision. Returns the new status and why a second person is needed."""
    require(user, "Officer")
    c = store.cheque(cheque_id)
    checks = checks_for(c)
    if decision not in DECISIONS[c["direction"]]:
        raise ValueError("Choose a decision.")
    if decision == "accept":
        if any(ch.id == "missing" and ch.level != "ok" for ch in checks):
            raise ValueError("Fill in the missing details first.")
        if any(ch.id == "date" and ch.level == "look" for ch in checks):
            raise ValueError("Correct the date first.")
        if not hand_checked:
            raise ValueError("Tick the box to confirm your own check.")
        if any(ch.level == "stop" for ch in checks) and not note.strip():
            raise ValueError("A check failed. Write a note saying why the cheque is still fine.")
        reasons = []
    elif not reasons:
        raise ValueError("Choose at least one reason.")
    elif "Other, see note" in reasons and not note.strip():
        raise ValueError("Write the reason in the note.")
    why = needs_second_person(c, checks, decision, store.get_settings())
    status = "approve" if why else "done"
    store.move(user, cheque_id, "check", status, {
        "decision": decision, "reasons": reasons, "officer_note": note.strip(), "officer": user["name"], "officer_at": store.now(),
        "hand_checked": bool(hand_checked and decision == "accept"), "checks": [list(ch) for ch in checks], "why_second": why,
        "supervisor": "", "supervisor_at": "", "supervisor_note": "",
    }, "Sent for approval" if why else "Decided", DECISIONS[c["direction"]][decision] + (f": {', '.join(reasons)}" if reasons else ""))
    return status, why


def answer(user: dict, cheque_id: int, approve: bool, note: str) -> None:
    """The second person approves, or sends the cheque back to the officer."""
    require(user, "Supervisor")
    c = store.cheque(cheque_id)
    if user["name"] == c.get("officer"):
        raise PermissionError("The person who prepared a cheque cannot approve it.")
    if not approve and not note.strip():
        raise ValueError("Write a note so the officer knows what to fix.")
    store.move(user, cheque_id, "approve", "done" if approve else "check",
               {"supervisor": user["name"], "supervisor_at": store.now(), "supervisor_note": note.strip()},
               "Approved" if approve else "Sent back", note.strip())


def figures(cheques: List[dict]) -> dict:
    """Numbers for the report, counted from the cheques themselves."""
    done = [c for c in cheques if c["status"] == "done"]
    read = [c for c in done if c["read_seconds"] > 0]  # read by AI, not samples or typed by hand
    kept = total = 0
    for c in read:
        for key in FIELDS:
            total += 1
            kept += c["as_read"].get(key) == c["fields"].get(key)
    minutes = sorted((datetime.fromisoformat(c["supervisor_at"] or c["officer_at"]) - datetime.fromisoformat(c["added_at"])).total_seconds() / 60 for c in done)
    return {
        "added": len(cheques), "done": len(done), "waiting": len(cheques) - len(done),
        "accepted": [c for c in done if c["decision"] == "accept"],
        "refused": [c for c in done if c["decision"] != "accept"],
        "alone": sum(not c["supervisor"] for c in done),
        "minutes": minutes[len(minutes) // 2] if minutes else None,
        "read": len(read), "kept": kept / total if total else None,
    }
