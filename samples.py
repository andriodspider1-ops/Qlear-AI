"""Made-up cheques for showing the app. Banks, people and account numbers are invented."""
import io
from datetime import date, timedelta
from pathlib import Path
from typing import List

from PIL import Image, ImageDraw, ImageFont

from checks import INWARD, OUTWARD

HAND = Path(__file__).parent / "assets" / "Caveat.ttf"
OURS, OTHER, THIRD = "Sample Bank Limited", "Example Bank Limited", "Demo Commercial Bank"


def make(day: date, bank: str, number: str, branch: str, payee: str, account: str, amount: int, words: str,
         signed: bool = True, tint=(232, 242, 236), tilt: float = 0) -> bytes:
    img = Image.new("RGB", (1500, 680), tint)
    d = ImageDraw.Draw(img)
    printed = lambda size: ImageFont.load_default(size)
    ink = (24, 38, 110)
    hand = lambda size: ImageFont.truetype(str(HAND), size)
    dark, line = (40, 52, 60), (120, 135, 140)
    for y in range(0, 680, 14):
        d.line((0, y, 1500, y + 60), fill=tuple(c - 7 for c in tint))
    d.text((750, 330), "SPECIMEN  NOT A REAL CHEQUE", font=printed(66), fill=tuple(c - 26 for c in tint), anchor="mm")
    d.rectangle((8, 8, 1491, 671), outline=line, width=3)
    d.text((50, 36), bank, font=printed(42), fill=dark)
    d.text((50, 90), "Main Branch, Sample City", font=printed(22), fill=dark)
    d.text((770, 44), f"Cheque No. {number}", font=printed(24), fill=dark)
    d.text((1085, 100), "Date", font=printed(24), fill=dark)
    for i, digit in enumerate(day.strftime("%d%m%Y")):
        x = 1150 + i * 39
        d.rectangle((x, 88, x + 37, 134), outline=line, width=2)
        d.text((x + 18, 110), digit, font=hand(42), fill=ink, anchor="mm")
    d.text((50, 205), "Pay", font=printed(26), fill=dark)
    d.line((120, 236, 1240, 236), fill=line, width=2)
    d.text((140, 180), payee, font=hand(54), fill=ink)
    d.text((1260, 205), "or bearer", font=printed(26), fill=dark)
    d.text((50, 290), "Rupees", font=printed(26), fill=dark)
    d.line((160, 322, 1000, 322), fill=line, width=2)
    d.text((175, 270), words, font=hand(46), fill=ink)
    d.rectangle((1040, 268, 1450, 334), outline=line, width=3)
    d.text((1056, 285), "PKR", font=printed(28), fill=dark)
    d.text((1130, 270), f"{amount:,}/-", font=hand(52), fill=ink)
    d.text((50, 400), f"Account No. {account}", font=printed(28), fill=dark)
    d.text((50, 445), "Account title: Sample Customer", font=printed(22), fill=dark)
    d.line((1060, 520, 1450, 520), fill=line, width=2)
    d.text((1150, 530), "Signature", font=printed(22), fill=dark)
    if signed:
        d.text((1120, 430), "S. Customer", font=hand(72), fill=ink)
        d.line((1110, 505, 1400, 488), fill=ink, width=3)
    d.rectangle((0, 590, 1500, 680), fill=(250, 250, 248))
    d.text((180, 612), f'"{number}"  {branch}:  {account}"  000', font=printed(36), fill=(20, 20, 20))
    if tilt:
        img = img.rotate(tilt, expand=True, fillcolor=(90, 90, 90), resample=Image.BICUBIC)
    buffer = io.BytesIO()
    img.save(buffer, "PNG")
    return buffer.getvalue()


def sample_set(today: date) -> dict:
    recent, old = today - timedelta(days=3), today - timedelta(days=260)
    first = dict(day=recent, bank=OTHER, number="10042317", branch="0910025", payee="Bilal Traders", account="0091000045127730",
                 amount=45_000, words="Forty five thousand only")
    plan = [  # direction, file name, cheque, details that differ from a clean cheque
        (OUTWARD, "sample 1.png", first),
        (OUTWARD, "sample 2.png", dict(day=recent, bank=THIRD, number="20077154", branch="0920101", payee="Noor Stationers", account="0092000031008846",
                                       amount=78_500, words="Seventy five thousand five hundred only", tint=(240, 234, 222))),
        (OUTWARD, "sample 3.png", dict(day=old, bank=OTHER, number="10038890", branch="0910025", payee="Hamza Electronics", account="0091000077120045",
                                       amount=120_000, words="One lac twenty thousand only")),
        (OUTWARD, "sample 4.png", dict(day=recent, bank=THIRD, number="20081263", branch="0920101", payee="Indus Builders", account="0092000055431209",
                                       amount=1_250_000, words="Twelve lac fifty thousand only", tint=(240, 234, 222))),
        (OUTWARD, "sample 5.png", {**first, "tilt": 1.2}),
        (INWARD, "sample 6.png", dict(day=recent, bank=OURS, number="30015520", branch="0930007", payee="Karakoram Foods", account="0093000012340078",
                                      amount=750_000, words="Seven lac fifty thousand only", tint=(228, 236, 248))),
        (INWARD, "sample 7.png", dict(day=recent, bank=OURS, number="30015533", branch="0930007", payee="Fast Cash Agency", account="0093000012340078",
                                      amount=900_000, words="Nine lac only", tint=(228, 236, 248))),
        (INWARD, "sample 8.png", dict(day=recent, bank=OURS, number="30020418", branch="0930007", payee="Zainab Textiles", account="0093000098761234",
                                      amount=62_000, words="Sixty two thousand only", signed=False, tint=(228, 236, 248))),
    ]
    cheques: List[dict] = []
    for direction, name, c in plan:
        cheques.append({
            "direction": direction, "name": name, "image": make(**c),
            "answer": {
                "bank_name": c["bank"], "cheque_number": c["number"], "branch_code": c["branch"], "cheque_date": c["day"].isoformat(),
                "payee_name": c["payee"], "account_number": c["account"], "amount_figures": c["amount"], "amount_words": c["words"],
                "micr_line": f"{c['number']} {c['branch']} {c['account']} 000",
                "signature": "Present" if c.get("signed", True) else "Absent", "alteration": "None seen",
            }})
    notices = [
        {"cheque_number": "30015520", "account_number": "0093000012340078", "payee_name": "Karakoram Foods", "amount": 750_000.0, "cheque_date": recent.isoformat()},
        {"cheque_number": "30015533", "account_number": "0093000012340078", "payee_name": "Faisal Cotton Mills", "amount": 90_000.0, "cheque_date": recent.isoformat()},
    ]
    return {"cheques": cheques, "notices": notices}
