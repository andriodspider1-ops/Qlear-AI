"""Qlear AI for banks: reads cheques, checks them, and records who decided what."""
import hmac
import html
import io
import time
from datetime import date

import pandas as pd
import streamlit as st
from PIL import Image
from streamlit import config as st_config

import samples
import store
import workflow
from checks import (DECISIONS, DIRECTIONS, FIELDS, HAND_CHECKS, INWARD, ORIGINAL_REASONS, OUTWARD, RETURN_REASONS,
                    SUGGESTED, digits)
from numbers_pk import format_amount, mask_account, parse_amount, parse_cheque_date
from pictures import LOGO_FULL, LOGO_ICON, LOGO_SHORT
from reader import (NotRead, blank_body, body_from, current_reader, file_setting, image_quality, online, open_image,
                    read_cheque, setting)

# The light look, set here so the app needs no settings folder.
LIGHT = {"base": "light", "primaryColor": "#0B63CE", "backgroundColor": "#F3F8FD",
         "secondaryBackgroundColor": "#FFFFFF", "textColor": "#0A1E40"}
st.set_page_config(page_title="Qlear AI for banks", page_icon=Image.open(io.BytesIO(LOGO_ICON)), layout="wide",
                   initial_sidebar_state="collapsed")

if "look_set" not in st.session_state and any(st_config.get_option(f"theme.{name}") != value for name, value in LIGHT.items()):
    st.session_state.look_set = True  # once per visitor, so this can never loop
    for name, value in LIGHT.items():
        st_config.set_option(f"theme.{name}", value)
    st.rerun()  # the look is sent when a run starts, so the first visitor needs a second run

st.markdown("""
<style>
:root { --ink:#0A1E40; --muted:#4C5F7D; --line:#CFDCEB; --accent:#0B63CE; color-scheme:light; }
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="stExpandSidebarButton"], #MainMenu, footer { display:none; }
[data-testid="stHeader"], [data-testid="stHeader"] * { background:transparent; pointer-events:none; }
.block-container { max-width:1240px; padding:1.2rem 1.5rem 3rem; }
.stApp h1 { font-size:2rem; font-weight:700; letter-spacing:-.02em; padding:0; color:var(--ink); }
.stApp h2 { font-size:1.2rem; font-weight:600; padding:0; color:var(--ink); }
.stApp button { min-height:44px; border-radius:10px; }
.stApp button p { font-weight:600; }
.st-key-top { border-bottom:1px solid var(--line); padding-bottom:.6rem; margin-bottom:.8rem; }
[class*="st-key-nav_"] button { border:0; background:transparent; border-radius:0; padding:0 8px; }
[class*="st-key-nav_on"] button { box-shadow:inset 0 -3px 0 var(--accent); }
.lead { color:var(--muted); font-size:1.05rem; margin:0; }
.fine { color:var(--muted); font-size:.9rem; line-height:1.5; margin:0; }
.note { padding:11px 14px; border-radius:10px; font-size:.94rem; line-height:1.45; background:#E1EFFD; color:#0A3A75; }
.note.warn { background:#FFF0D9; color:#7A4200; }
.checks { background:#fff; border:1px solid var(--line); border-radius:12px; padding:2px 16px; }
.checks > div { display:grid; grid-template-columns:104px 1fr; gap:12px; align-items:start; padding:9px 0; border-top:1px solid #E1EAF4; }
.checks > div:first-child { border-top:0; }
.checks b { font-weight:600; } .checks small { display:block; color:var(--muted); font-size:.88rem; }
.tag { padding:3px 9px; border-radius:6px; font-size:.8rem; font-weight:600; text-align:center; white-space:nowrap; }
.tag.ok { background:#D9F7EA; color:#07563B; } .tag.look { background:#FFF0D9; color:#7A4200; } .tag.stop { background:#FBE0DA; color:#8C2413; }
[class*="st-key-pic"] [data-testid="stImage"] img { border:1px solid var(--line); border-radius:6px; }
</style>""", unsafe_allow_html=True)

store.setup()
ss = st.session_state
ss.setdefault("user", None)
ss.setdefault("page", None)
ss.setdefault("flash", "")
ss.setdefault("uploads", 0)
ss.setdefault("not_read", [])

# Demo accounts. A bank replaces this screen with its own staff sign-in.
PEOPLE = [
    {"name": "Officer 1", "role": "Officer", "about": "Adds cheques, corrects details and decides"},
    {"name": "Supervisor 1", "role": "Supervisor", "about": "Approves large or doubtful cheques, sets the rules"},
    {"name": "Auditor 1", "role": "Auditor", "about": "Sees reports and the activity log, changes nothing"},
]
PAGES = {
    "Officer": ["Add", "Check", "Customer notices", "Reports"],
    "Supervisor": ["Approve", "Reports", "Rules", "Activity log"],
    "Auditor": ["Reports", "Activity log"],
}
TAG = {"ok": "Passed", "look": "Look at this", "stop": "Problem"}


def say(content: str, cls: str = "fine") -> None:
    st.markdown(f'<div class="{cls}">{content}</div>', unsafe_allow_html=True)


def show_checks(checks) -> None:
    order = {"stop": 0, "look": 1, "ok": 2}
    rows = "".join(
        f'<div><span class="tag {level}">{TAG[level]}</span><span><b>{html.escape(title)}</b>'
        + (f"<small>{html.escape(detail)}</small>" if detail and level != "ok" else "") + "</span></div>"
        for _, level, title, detail in sorted(checks, key=lambda c: order[c[1]]))
    say(rows, "checks")


def table(rows, **kwargs) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", **kwargs)


def safe(value):
    """Keeps a spreadsheet from running text that starts like a formula."""
    return "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


def excel(sheets: dict) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, rows in sheets.items():
            frame = pd.DataFrame([{k: safe(v) for k, v in r.items()} for r in rows] or [{"": "Nothing to list"}])
            frame.to_excel(writer, sheet_name=name, index=False)
            sheet = writer.sheets[name]
            for column in sheet.columns:
                sheet.column_dimensions[column[0].column_letter].width = min(48, 3 + max(len(str(cell.value or "")) for cell in column))
    return buffer.getvalue()


# --- password ---------------------------------------------------------------
PASSWORD = setting("APP_PASSWORD")
if PASSWORD and not ss.get("entered"):
    _, middle, _ = st.columns([1, 2, 1])
    with middle:
        st.image(LOGO_FULL, width=340)
        with st.form("password"):
            typed = st.text_input("Password", type="password")
            if st.form_submit_button("Open", type="primary"):
                if hmac.compare_digest(typed.encode(), PASSWORD.encode()):
                    ss.entered = True
                    st.rerun()
                time.sleep(1)
                st.error("That password is not right.")
    st.stop()

# --- sign in ----------------------------------------------------------------
if ss.user is None:
    _, middle, _ = st.columns([1, 3, 1])
    with middle:
        st.image(LOGO_FULL, width=340)
        st.title("Cheque checking for banks")
        say("Reads a cheque, runs the usual checks, and records who decided what.", "lead")
        st.subheader("Demo: choose who you are")
        for person in PEOPLE:
            left, right = st.columns([1, 2.4], vertical_alignment="center")
            if left.button(person["name"], key=person["name"], width="stretch", type="primary" if person["role"] == "Officer" else "secondary"):
                ss.user, ss.page = person, PAGES[person["role"]][0]
                store.log(person, "Signed in")
                st.rerun()
            with right:
                say(person["about"])
        say("This is a demonstration version. There are no passwords here: a bank connects its own staff sign-in. "
            "It is not connected to NIFT, the State Bank or any bank, it does not clear cheques, and it does not verify signatures.")
    st.stop()

user = ss.user
everything = store.cheques()
waiting = {"Check": sum(c["status"] == "check" for c in everything), "Approve": sum(c["status"] == "approve" for c in everything)}

with st.container(key="top"):
    logo, menu = st.columns([1, 4], vertical_alignment="center")
    logo.image(LOGO_SHORT, width=170)
    with menu, st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        for name in PAGES[user["role"]]:
            count = f" ({waiting[name]})" if waiting.get(name) else ""
            if st.button(name + count, key=f"nav_{'on' if ss.page == name else 'off'}_{name}"):
                ss.page = name
                st.rerun()
        if st.button(f"{user['name']}: sign out", key="out", type="tertiary"):
            store.log(user, "Signed out")
            ss.user = None
            st.rerun()
if ss.flash:
    st.toast(ss.flash)
    ss.flash = ""


def done(message: str) -> None:
    ss.flash = message
    st.rerun()


def attempt(action, *args):
    """Run a step and show its refusal in plain words. Returns (worked, result)."""
    try:
        return True, action(*args)
    except (ValueError, PermissionError, store.Stale) as exc:
        st.error(str(exc))
        return False, None


# --- add --------------------------------------------------------------------
def page_add() -> None:
    st.title("Add cheques")
    reader = current_reader()
    if online():
        say("This app is online. Everyone who opens it sees the same cheques, and they can disappear when it restarts. "
            "<b>Use made-up cheques only.</b>", "note warn")
        if file_setting("GROQ_API_KEY"):
            say("There is a key in AI SETTINGS.txt, and that file is on GitHub. Delete that key at Groq, make a new one, "
                "and put it in the app's Secrets instead.", "note warn")
    locked = online() and reader is not None and not PASSWORD
    if locked:
        reader = None  # otherwise anyone with the link could use the key and see the uploads
    direction = st.radio("Which cheques are these?", list(DIRECTIONS), format_func=DIRECTIONS.get, horizontal=True)
    if locked:
        say("Reading your own images is off until the app has a password. Add APP_PASSWORD in the app's Secrets. "
            "The sample cheques work without it.", "note warn")
    elif reader is None:
        say("AI reading is not set up yet, so the app shows its own sample cheques. "
            "To read your own images, see <b>READ ME FIRST.txt</b>.", "note")
    elif reader.own_server and reader.private:
        say(f"Images are read by a model on this computer or private network ({html.escape(reader.url)}). They are not sent to an outside service.", "note")
    elif reader.own_server:
        say(f"Images are sent only to the reading server set up by the bank ({html.escape(reader.url)}).", "note")
    else:
        say("Images are sent to Groq, an outside service. <b>Use made-up cheques only.</b> "
            "A bank would run the reading model on its own server instead.", "note warn")

    files = st.file_uploader("Cheque images (JPG or PNG)", type=["jpg", "jpeg", "png"], accept_multiple_files=True,
                             key=f"files_{ss.uploads}", disabled=reader is None)
    if files and reader and st.button(f"Read {len(files)} image{'s' if len(files) > 1 else ''}", type="primary"):
        progress, added, repeated, ss.not_read = st.progress(0.0), 0, 0, []
        for n, f in enumerate(files):
            progress.progress(n / len(files), text=f"Reading {n + 1} of {len(files)}: {f.name}")
            data = f.getvalue()
            if store.have_image(direction, data):
                repeated += 1
                continue
            try:
                store.add_cheque(user, direction, f.name, data, read_cheque(reader, data))
                added += 1
            except NotRead as exc:
                ss.not_read.append({"name": f.name, "data": data, "direction": direction, "why": str(exc)})
        ss.uploads += 1
        if added and not ss.not_read:
            ss.page = "Check"
        done(f"{added} added" + (f", {repeated} already here and skipped" if repeated else "") + ".")

    for i, f in enumerate(list(ss.not_read)):
        left, right = st.columns([4, 1], vertical_alignment="center")
        with left:
            say(f"<b>{html.escape(f['name'])}</b> was not read. {html.escape(f['why'])}", "note warn")
        if right.button("Type it by hand", key=f"hand_{i}"):
            try:
                store.add_cheque(user, f["direction"], f["name"], f["data"], blank_body(f["data"]))
            except NotRead:
                ss.not_read.pop(i)
                done("That file is not a picture, so it was left out.")
            ss.not_read.pop(i)
            ss.page = "Check"
            st.rerun()

    st.divider()
    st.subheader("Try it with sample cheques")
    if any(c["sample"] for c in everything):
        say("The sample cheques are loaded. Remove them to start the demo again. The activity log keeps its entries.")
        if st.button("Remove sample cheques"):
            store.clear_samples(user)
            done("Sample cheques removed.")
        return
    say("Eight made-up cheques, some with problems, and two customer notices.")
    live = reader is not None and st.toggle("Let the AI read them now", value=False,
                                            help="Off: the app uses answers prepared in advance, so nothing is sent anywhere.")
    if st.button("Load sample cheques", type="secondary" if reader else "primary"):
        pack = samples.sample_set(date.today())
        failed = []
        with st.spinner("Loading the samples"):
            for s in pack["cheques"]:
                try:
                    body = read_cheque(reader, s["image"]) if live else body_from(
                        s["answer"], image_quality(open_image(s["image"])), "prepared sample answer, not AI", 0)
                    store.add_cheque(user, s["direction"], s["name"], s["image"], body, sample=True)
                except NotRead as exc:
                    failed.append({"name": s["name"], "data": s["image"], "direction": s["direction"], "why": str(exc)})
            store.add_notices(user, pack["notices"], sample=True)
        ss.not_read = failed
        if not failed:
            ss.page = "Check"
        done(f"{len(pack['cheques']) - len(failed)} sample cheques loaded.")


# --- check ------------------------------------------------------------------
def save_field(cheque_id: int, key: str, widget: str) -> None:
    try:
        workflow.correct(user, cheque_id, key, ss[widget])
    except store.Stale as exc:
        ss.flash = str(exc)


def save_mark(cheque_id: int, key: str, widget: str) -> None:
    try:
        workflow.mark(user, cheque_id, key, ss[widget])
    except store.Stale as exc:
        ss.flash = str(exc)


def pick(queue, key: str) -> dict:
    """Choose a cheque from the queue; the first one is open until another is chosen."""
    by_id = {c["id"]: c for c in queue}
    if ss.get(key) not in by_id:
        ss[key] = queue[0]["id"]

    def label(i):
        c = by_id[i]
        return f"{c['ref']}  |  {c['fields'].get('payee_name') or 'payee not read'}  |  PKR {format_amount(c['fields'].get('amount')) or 'not read'}"
    chosen = st.selectbox(f"{len(queue)} waiting", list(by_id), format_func=label, key=key)
    return by_id[chosen]


def picture(c: dict) -> None:
    with st.container(key="pic"):
        st.image(store.image(c["id"]), width="stretch")
    say(f"{DIRECTIONS[c['direction']]}. {html.escape(c['file_name'])}. Read by: {html.escape(c['read_by'])}.")
    if c.get("note"):
        say(f"Reader's remark: {html.escape(c['note'])}")


def page_check() -> None:
    st.title("Check cheques")
    queue = [c for c in everything if c["status"] == "check"]
    if not queue:
        say("Nothing to check. Add cheques, or see the results in Reports.", "lead")
        return
    c = pick(queue, "check_id")
    checks = workflow.checks_for(c)
    left, right = st.columns([1.2, 1], gap="large")
    with left:
        picture(c)
        if c.get("supervisor_note"):
            say(f"<b>Sent back by {html.escape(c['supervisor'])}:</b> {html.escape(c['supervisor_note'])}", "note warn")
        show_checks(checks)
    with right:
        st.subheader("Correct anything that was read wrongly")
        for pair in [("bank_name", "branch_code"), ("cheque_number", "cheque_date"), ("payee_name", "account_number"),
                     ("amount", "amount_words"), ("micr_line",)]:
            for column, key in zip(st.columns(len(pair)), pair):
                value = c["fields"].get(key)
                value = format_amount(value) if key == "amount" else value or ""
                widget = f"f_{c['id']}_{key}_{value}"
                column.text_input(FIELDS[key], value=value, key=widget, on_change=save_field, args=(c["id"], key, widget))
        one, two = st.columns(2)
        for column, key, label, options in ((one, "signature", "Signature", ["Present", "Absent", "Uncertain"]),
                                            (two, "alteration", "Changes to the writing", ["None seen", "Possible", "Uncertain"])):
            widget = f"m_{c['id']}_{key}_{c[key]}"
            column.selectbox(label, options, index=options.index(c[key]), key=widget, on_change=save_mark, args=(c["id"], key, widget))

        st.subheader("Your decision")
        names = DECISIONS[c["direction"]]
        problem = any(ch.level == "stop" for ch in checks)
        decision = st.radio("Decision", list(names), format_func=names.get, index=1 if problem else 0,
                            key=f"d_{c['id']}_{problem}", label_visibility="collapsed")
        reasons, hand = [], False
        if decision == "accept":
            say(HAND_CHECKS[c["direction"]] + ".")
            hand = st.checkbox("Yes, I checked this", key=f"h_{c['id']}")
        else:
            offered = RETURN_REASONS if decision == "return" else ORIGINAL_REASONS
            suggested = [SUGGESTED[ch.title] for ch in checks if SUGGESTED.get(ch.title) in offered]
            reasons = st.multiselect("Reasons", offered, default=suggested, key=f"r_{c['id']}_{decision}_{suggested}")
        note = st.text_input("Note", key=f"n_{c['id']}")
        why = workflow.needs_second_person(c, checks, decision, store.get_settings())
        if why:
            say("A supervisor will approve this. " + ". ".join(why) + ".")
        if st.button("Send for approval" if why else "Finish", type="primary", width="stretch", key="decide"):
            worked, result = attempt(workflow.decide, user, c["id"], decision, reasons, note, hand)
            if worked:
                done(f"{c['ref']} sent to a supervisor." if result[0] == "approve" else f"{c['ref']} finished.")


# --- approve ----------------------------------------------------------------
def page_approve() -> None:
    st.title("Approve")
    queue = [c for c in everything if c["status"] == "approve"]
    if not queue:
        say("Nothing is waiting for you.", "lead")
        return
    c = pick(queue, "approve_id")
    left, right = st.columns([1.2, 1], gap="large")
    with left:
        picture(c)
        show_checks(c["checks"])
    with right:
        st.subheader(f"{c['officer']} says: {DECISIONS[c['direction']][c['decision']]}")
        if c["reasons"]:
            say("Reasons: " + html.escape(", ".join(c["reasons"])) + ".", "lead")
        if c["officer_note"]:
            say("Note: " + html.escape(c["officer_note"]), "lead")
        say("Why you are asked: " + html.escape(". ".join(c["why_second"])) + ".")
        rows = []
        for key, label in FIELDS.items():
            final, first = c["fields"].get(key), c["as_read"].get(key)
            rows.append({"Detail": label.split(" (")[0], "Now": format_amount(final) if key == "amount" else final or "",
                         "Was read as": "" if final == first else (format_amount(first) if key == "amount" else first) or "blank"})
        table(rows)
        note = st.text_input("Note", key=f"an_{c['id']}")
        yes, no = st.columns(2)
        if yes.button("Approve", type="primary", width="stretch", key="yes") and attempt(workflow.answer, user, c["id"], True, note)[0]:
            done(f"{c['ref']} approved.")
        if no.button("Send back", width="stretch", key="no") and attempt(workflow.answer, user, c["id"], False, note)[0]:
            done(f"{c['ref']} sent back.")


# --- customer notices -------------------------------------------------------
NOTICE_COLUMNS = ["cheque_number", "account_number", "payee_name", "amount", "cheque_date"]


def clean_notice(row: dict) -> dict:
    iso = parse_cheque_date(str(row["cheque_date"]))[0]
    amount = parse_amount(row["amount"])
    if not digits(row["cheque_number"]) or not digits(row["account_number"]) or not str(row["payee_name"]).strip() or not amount or not iso:
        raise ValueError("Every notice needs a cheque number, account, payee, amount and a clear date (YYYY-MM-DD).")
    return {"cheque_number": str(row["cheque_number"]).strip(), "account_number": str(row["account_number"]).strip(),
            "payee_name": " ".join(str(row["payee_name"]).split()), "amount": amount, "cheque_date": iso}


def page_notices() -> None:
    st.title("Customer notices")
    say("A customer tells the bank about a cheque they wrote. When it arrives, the app compares the two. "
        "In a bank these would come from its mobile app; here you type them or upload a file.", "lead")
    with st.form("notice", clear_on_submit=True):
        a, b, c_ = st.columns(3)
        row = {"cheque_number": a.text_input("Cheque number"), "account_number": b.text_input("Account number"), "payee_name": c_.text_input("Payee"),
               "amount": a.text_input("Amount (PKR)"), "cheque_date": b.text_input("Date (YYYY-MM-DD)")}
        if st.form_submit_button("Add notice", type="primary"):
            worked, clean = attempt(clean_notice, row)
            if worked and attempt(store.add_notices, user, [clean])[0]:
                done("Notice added.")
    with st.expander("Upload many at once (CSV)"):
        say("Columns: " + ", ".join(NOTICE_COLUMNS))
        upload = st.file_uploader("CSV file", type=["csv"], key=f"csv_{ss.uploads}")
        if upload and st.button("Add these notices"):
            try:
                frame = pd.read_csv(upload, dtype=str, keep_default_na=False)
                if missing := [col for col in NOTICE_COLUMNS if col not in frame.columns]:
                    raise ValueError("Missing columns: " + ", ".join(missing))
                rows = [clean_notice(r) for r in frame.to_dict("records")]
            except (ValueError, UnicodeDecodeError) as exc:
                st.error(str(exc))
            else:
                store.add_notices(user, rows)
                ss.uploads += 1
                done(f"{len(rows)} notices added.")
    if known := store.notices():
        table([{"Cheque number": n["cheque_number"], "Account": mask_account(n["account_number"]), "Payee": n["payee_name"],
                "Amount (PKR)": format_amount(n["amount"]), "Date": n["cheque_date"], "Added": n["added_at"]} for n in known])


# --- reports ----------------------------------------------------------------
def export_row(c: dict) -> dict:
    f = c["fields"]
    return {"Reference": c["ref"], "Bank": f["bank_name"], "Branch code": f["branch_code"], "Cheque number": f["cheque_number"],
            "Account number": f["account_number"], "Payee": f["payee_name"], "Amount (PKR)": f["amount"], "Cheque date": f["cheque_date"],
            "Decision": DECISIONS[c["direction"]][c["decision"]], "Reasons": ", ".join(c["reasons"]),
            "Decided by": c["officer"], "Approved by": c["supervisor"], "Finished": c["supervisor_at"] or c["officer_at"],
            "Sample": "Yes" if c["sample"] else ""}


def page_reports() -> None:
    st.title("Reports")
    n = workflow.figures(everything)
    if not n["added"]:
        say("No cheques yet.", "lead")
        return
    value = sum(c["fields"].get("amount") or 0 for c in n["accepted"])
    table([
        {"Measure": "Cheques added", "Result": str(n["added"])},
        {"Measure": "Finished", "Result": str(n["done"])},
        {"Measure": "Still waiting", "Result": str(n["waiting"])},
        {"Measure": "Accepted", "Result": f"{len(n['accepted'])}, worth PKR {format_amount(value) or 0}"},
        {"Measure": "Returned, or original asked for", "Result": str(len(n["refused"]))},
        {"Measure": "Finished without needing a supervisor", "Result": str(n["alone"])},
        {"Measure": "Middle time from adding to final decision", "Result": f"{n['minutes']:.1f} minutes" if n["minutes"] is not None else "No finished cheques yet"},
        {"Measure": "Details the AI read that staff left unchanged",
         "Result": f"{n['kept']:.0%} on {n['read']} cheques" if n["kept"] is not None else "No AI-read cheques finished yet"},
    ])
    say("The last line shows how often staff agreed with the AI. It is not an independent accuracy test. "
        "Prepared sample answers are left out of it.")
    counts = {}
    for c in n["refused"]:
        for r in c["reasons"]:
            counts[r] = counts.get(r, 0) + 1
    if counts:
        st.subheader("Why cheques were not accepted")
        table([{"Reason": r, "Cheques": k} for r, k in sorted(counts.items(), key=lambda x: -x[1])])

    finished = [c for c in everything if c["status"] == "done"]
    if finished:
        st.subheader("Finished cheques")
        rows = [export_row(c) for c in finished]
        table([{**r, "Account number": mask_account(r["Account number"]), "Amount (PKR)": format_amount(r["Amount (PKR)"])} for r in rows])
        if user["role"] != "Auditor":
            pick_ = lambda direction, ok: [export_row(c) for c in finished if c["direction"] == direction and (c["decision"] == "accept") == ok]
            st.download_button("Download Excel lists", excel({
                "Ready to present": pick_(OUTWARD, True), "Return to customer": pick_(OUTWARD, False),
                "Recommend paying": pick_(INWARD, True), "Return or ask original": pick_(INWARD, False),
            }), f"qlear_cheques_{date.today()}.xlsx", type="primary", on_click=lambda: store.log(user, "Downloaded the Excel lists", "", f"{len(finished)} cheques"))
            say("The file has full account numbers. The column layout is ours: each bank's own system will need its own format.")


# --- rules ------------------------------------------------------------------
def page_rules() -> None:
    st.title("Rules")
    say("Set these to the bank's own policy.", "lead")
    now = store.get_settings()
    with st.form("rules"):
        limit = st.number_input("A supervisor approves every cheque from this amount (PKR). Use 0 for every cheque.", 0, None, now["approval_limit"], 50_000)
        notice = st.number_input("Expect a customer notice above this amount (PKR)", 0, None, now["notice_limit"], 50_000)
        stale = st.number_input("A cheque is stale after this many months", 1, 24, now["stale_months"])
        if st.form_submit_button("Save", type="primary"):
            store.save_settings(user, {"approval_limit": int(limit), "notice_limit": int(notice), "stale_months": int(stale)})
            done("Rules saved.")
    say("Cheques with a problem, and cheques that are not accepted, always go to a supervisor.")


# --- activity log -----------------------------------------------------------
def page_log() -> None:
    st.title("Activity log")
    broken = store.broken_log_entry()
    if broken is None:
        say("Every entry is linked to the one before it, and all links are intact.", "note")
    else:
        say(f"Entry {broken} does not match its link. Someone may have changed or removed entries in the file.", "note warn")
    rows = [{"No.": r["id"], "Time": r["at"], "Who": r["who"], "Role": r["role"], "Cheque": r["cheque"], "What": r["action"], "Details": r["detail"]}
            for r in store.read_log()]
    table(rows)
    st.download_button("Download the log", excel({"Activity log": rows}), f"qlear_log_{date.today()}.xlsx",
                       on_click=lambda: store.log(user, "Downloaded the activity log"))


{"Add": page_add, "Check": page_check, "Customer notices": page_notices, "Reports": page_reports,
 "Approve": page_approve, "Rules": page_rules, "Activity log": page_log}[ss.page]()
