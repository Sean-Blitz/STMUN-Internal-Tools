"""
Mail merge: fill a Google Doc template from a Google Sheet and create one Gmail
draft per row, with a CLI to review and send.

The sheet's first row (HEADER_ROW) holds the exact placeholder text used in the
Doc — usually ``{{name}}``-style tokens. Every later row is one email: each column
value is substituted for its header's placeholder. One column must hold the
recipient address; it is auto-detected by header text unless RECIPIENT_COLUMN
names it.

Flow per email: create the draft, show it (to / subject / body), then choose
send, keep as draft, send all remaining, or quit.

With SEND_HTML on, the template is exported from Drive as HTML so bold, italics,
colors, lists, tables and links survive into the email; a plain-text part is
built from the Doc's text for clients that cannot render HTML.

All locations and behaviours are controlled by the block below.
"""

import html
import re
import sys
import time
from pathlib import Path

# Locate the root 'Automations' directory relative to this script file.
AUTOMATIONS_DIR = Path(__file__).resolve().parent.parent
SG_DIR = Path(__file__).resolve().parent
for _path in (str(AUTOMATIONS_DIR), str(SG_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from dotenv import load_dotenv; load_dotenv()
from Infrastructure import DisplayClass, SheetAPI, DocAPI, DriveAPI, GmailAPI

Display = DisplayClass()

# ============================== CONTROLS ==============================
# Where the values live:
SHEET_ID = ""
SHEET_TAB = "Sheet1"
HEADER_ROW = 1          # row holding the placeholder texts
DATA_START_ROW = 2      # first row that is a real email

# Which column holds the recipient address. Either the column letter ("C") or
# the header text ("{{email}}", "Email"). Blank = auto-detect the first header
# whose text contains "email".
RECIPIENT_COLUMN = ""

# The Google Doc whose text is the email template:
DOC_ID = ""

# Subject line; placeholders work here too. Blank = the Doc's title.
SUBJECT_TEMPLATE = ""

# Behaviour:
SEND_HTML = True           # keep the Doc's formatting (bold, lists, links, tables)
EXPAND_TO_FULL_WIDTH = True  # strip the Doc export's 468pt max-width / 72pt padding
DRY_RUN = False            # True = preview everything, create/send nothing
PREVIEW_BODY_LINES = 0     # 0 = show the whole body
SEND_DELAY_SECONDS = 0.0   # pause between sends in "send all"
# ======================================================================

PLACEHOLDER_RE = re.compile(r"\{\{[^{}]+\}\}")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _resolve_controls():
    controls = {
        "sheet_id": SHEET_ID,
        "sheet_tab": SHEET_TAB,
        "header_row": HEADER_ROW,
        "data_start_row": DATA_START_ROW,
        "recipient_column": RECIPIENT_COLUMN,
        "doc_id": DOC_ID,
        "subject_template": SUBJECT_TEMPLATE,
    }
    if not controls["sheet_id"]:
        controls["sheet_id"] = Display.take_text_input("Spreadsheet ID: ").strip()
    if not controls["doc_id"]:
        controls["doc_id"] = Display.take_text_input("Google Doc ID (the template): ").strip()
    if not controls["sheet_id"] or not controls["doc_id"]:
        raise SystemExit("Both a spreadsheet ID and a Google Doc ID are required.")

    for key in ("header_row", "data_start_row"):
        controls[key] = int(controls[key])
    controls["recipient_column"] = str(controls["recipient_column"] or "").strip()
    return controls


# ----------------------------------------------------------------------
# Sheet reading
# ----------------------------------------------------------------------
def read_headers(sheets, controls):
    """The first row's placeholder texts, trimmed at the last non-empty cell."""
    result = sheets.service.spreadsheets().values().get(
        spreadsheetId=controls["sheet_id"],
        range=f"{controls['sheet_tab']}!A{controls['header_row']}:ZZ",
        valueRenderOption="FORMATTED_VALUE",
    ).execute()
    rows = result.get("values", [])
    raw = rows[0] if rows else []

    last_filled = -1
    for index, value in enumerate(raw):
        if str(value or "").strip():
            last_filled = index
    if last_filled < 0:
        raise SystemExit(
            f"Row {controls['header_row']} of '{controls['sheet_tab']}' is empty; "
            "it must contain the placeholder texts."
        )
    return [str(value or "").strip() for value in raw[: last_filled + 1]]


def read_rows(sheets, controls, column_count):
    """Data rows as lists of cell values, one list per non-empty row."""
    last_column = sheets.sheets_alphabet(column_count - 1)
    range_name = f"{controls['sheet_tab']}!A{controls['data_start_row']}:{last_column}"
    result = sheets.service.spreadsheets().values().get(
        spreadsheetId=controls["sheet_id"],
        range=range_name,
        valueRenderOption="FORMATTED_VALUE",
    ).execute()

    rows = []
    for offset, raw_row in enumerate(result.get("values", [])):
        values = [str(value or "").strip() for value in raw_row[:column_count]]
        values += [""] * (column_count - len(values))
        if not any(values):
            continue  # blank row
        rows.append((controls["data_start_row"] + offset, values))
    return rows


def resolve_recipient_index(headers, recipient_column, sheets):
    if recipient_column:
        if re.fullmatch(r"[A-Za-z]{1,3}", recipient_column):
            _, index = sheets.a1_to_rowcol(f"{recipient_column.upper()}1")
            if index >= len(headers):
                raise SystemExit(
                    f"RECIPIENT_COLUMN {recipient_column!r} is past the last header column."
                )
            return index
        for index, header in enumerate(headers):
            if header.casefold() == recipient_column.casefold():
                return index
        for index, header in enumerate(headers):
            if recipient_column.casefold() in header.casefold():
                return index
        raise SystemExit(f"No header matching RECIPIENT_COLUMN {recipient_column!r}.")

    for index, header in enumerate(headers):
        if "email" in header.casefold():
            return index
    raise SystemExit(
        "Could not find the recipient email column: no header contains 'email'. "
        "Set RECIPIENT_COLUMN to its letter or header text."
    )


# ----------------------------------------------------------------------
# Template rendering
# ----------------------------------------------------------------------
def render(text, values):
    for placeholder, value in values.items():
        if placeholder:
            text = text.replace(placeholder, value)
    return text


DOC_EXPORT_WIDTH_PT = 468.0  # Google Docs' default page width, baked into the export


def widen_html(html_text):
    """Undoes the Doc export's page formatting so the email spans the whole width.

    Drive's HTML export uses <body style="max-width:468pt;padding:72pt ...">, which
    Gmail honours, making the message look like a narrow page. Fixed-pt table
    widths are converted to the same proportions in percent.
    """
    def fix_body(match):
        tag = match.group(0)
        tag = re.sub(r"max-width:\s*[\d.]+pt", "max-width:none", tag)
        tag = re.sub(r"padding:\s*72pt( 72pt){3}", "padding:0", tag)
        if "width:100%" not in tag:
            tag = tag.replace("<body", '<body style="width:100%"', 1) if 'style="' not in tag else tag.replace('style="', 'style="width:100%;', 1)
        return tag

    html_text = re.sub(r"<body\b[^>]*>", fix_body, html_text, count=1)

    def fix_style(match):
        style = match.group(0)
        return re.sub(
            r"width:\s*([\d.]+)pt",
            lambda m: f"width:{float(m.group(1)) / DOC_EXPORT_WIDTH_PT * 100:.2f}%",
            style,
        )

    return re.sub(r'style="[^"]*"', fix_style, html_text)


def escape_values(values):
    """HTML-escapes each sheet value and keeps its line breaks."""
    return {
        placeholder: html.escape(value).replace("\n", "<br>")
        for placeholder, value in values.items()
        if placeholder
    }


def build_emails(headers, rows, recipient_index, document, subject_template,
                 html_template=None):
    """One dict per sendable row; invalid recipient rows are skipped with a warning."""
    template_text = document["text"]
    base_subject = subject_template or document.get("title") or ""
    emails, skipped = [], 0

    for row_number, values in rows:
        fields = {header: value for header, value in zip(headers, values) if header}
        to = values[recipient_index].strip()
        if not EMAIL_RE.match(to):
            Display.display(f"Skipping row {row_number}: invalid or empty email {to!r}.")
            skipped += 1
            continue

        body = render(template_text, fields)
        html_body = render(html_template, escape_values(fields)) if html_template else None
        subject = render(base_subject, fields).strip() or "(no subject)"
        leftover = sorted(set(PLACEHOLDER_RE.findall(body)))
        if leftover:
            Display.display(
                f"Warning: row {row_number} still has placeholder(s) with no column: "
                f"{', '.join(leftover)}"
            )
        emails.append({
            "row": row_number, "to": to, "subject": subject,
            "body": body, "html": html_body,
        })

    return emails, skipped


# ----------------------------------------------------------------------
# Review + send
# ----------------------------------------------------------------------
def preview(email, position, total):
    Display.display("\n" + "=" * 70)
    Display.display(f"[{position}/{total}] Sheet row {email['row']}")
    Display.display("=" * 70)
    Display.display(f"To:      {email['to']}")
    Display.display(f"Subject: {email['subject']}")
    Display.display("-" * 70)
    lines = email["body"].splitlines() or [""]
    if PREVIEW_BODY_LINES and len(lines) > PREVIEW_BODY_LINES:
        Display.display("\n".join(lines[:PREVIEW_BODY_LINES]))
        Display.display(f"... ({len(lines) - PREVIEW_BODY_LINES} more lines)")
    else:
        Display.display(email["body"])


def ask_action():
    """Returns 'send', 'keep', 'all', or 'quit'."""
    choices = {"s": "send", "send": "send", "k": "keep", "keep": "keep",
               "a": "all", "all": "all", "q": "quit", "quit": "quit"}
    while True:
        answer = (Display.take_text_input(
            "Send / keep as draft / send all remaining / quit  [s/k/a/q]: "
        ) or "").strip().lower()
        if answer in choices:
            return choices[answer]
        Display.display("Please answer s, k, a, or q.")


def create_draft(gmail, email):
    draft = gmail.create_draft(
        email["to"], email["subject"], email["body"], html_body=email.get("html")
    )
    email["draft_id"] = draft.get("id")
    Display.display(f"Draft created (id={email['draft_id']}).")
    return email["draft_id"] is not None


def main():
    controls = _resolve_controls()
    sheets = SheetAPI()

    headers = read_headers(sheets, controls)
    rows = read_rows(sheets, controls, len(headers))
    recipient_index = resolve_recipient_index(
        headers, controls["recipient_column"], sheets
    )
    Document = DocAPI()
    document = Document.get_document_content(controls["doc_id"])

    html_template = None
    if SEND_HTML:
        try:
            html_template = DriveAPI().export_document_as_html(controls["doc_id"])
            if EXPAND_TO_FULL_WIDTH:
                html_template = widen_html(html_template)
            Display.display("Template exported as HTML; formatting will be preserved.")
        except Exception as exc:
            Display.display(
                f"Warning: could not export the Doc as HTML ({exc}); "
                "falling back to a plain-text email."
            )

    Display.display(
        f"Read {len(rows)} data row(s); placeholders: "
        f"{', '.join(header for header in headers if header) or '<none>'}"
    )
    Display.display(f"Recipient column: {headers[recipient_index]!r}")

    emails, skipped = build_emails(
        headers, rows, recipient_index, document, controls["subject_template"],
        html_template=html_template,
    )
    if not emails:
        raise SystemExit("No sendable rows found (all recipients were empty or invalid).")

    Gmail = GmailAPI()
    sent = kept = failed = 0

    for position, email in enumerate(emails, start=1):
        preview(email, position, len(emails))

        if DRY_RUN:
            Display.display("DRY_RUN is on: nothing created or sent.")
            continue

        try:
            if not create_draft(Gmail, email):
                failed += 1
                continue
        except Exception as exc:
            Display.display(f"Could not create the draft for row {email['row']}: {exc}")
            failed += 1
            continue

        action = ask_action()
        if action == "quit":
            kept += 1  # the draft just created for this row stays in Gmail
            Display.display("Stopping at user request. Remaining rows were not drafted.")
            break

        if action == "keep":
            kept += 1
            continue

        if action == "all":
            # Draft every remaining row, then send this one and all of those.
            pending = [email]
            for later in emails[position:]:
                try:
                    if create_draft(Gmail, later):
                        pending.append(later)
                    else:
                        failed += 1
                except Exception as exc:
                    Display.display(f"Could not draft row {later['row']}: {exc}")
                    failed += 1

            for target in pending:
                try:
                    Gmail.send_draft(target["draft_id"])
                    sent += 1
                    Display.display(f"Sent row {target['row']} to {target['to']}.")
                    if SEND_DELAY_SECONDS:
                        time.sleep(SEND_DELAY_SECONDS)
                except Exception as exc:
                    Display.display(f"Could not send row {target['row']}: {exc}")
                    failed += 1
            break

        try:
            Gmail.send_draft(email["draft_id"])
            sent += 1
            Display.display(f"Sent row {email['row']} to {email['to']}.")
            if SEND_DELAY_SECONDS:
                time.sleep(SEND_DELAY_SECONDS)
        except Exception as exc:
            Display.display(f"Could not send the draft for row {email['row']}: {exc}")
            failed += 1

    Display.display("\n" + "-" * 70)
    if DRY_RUN:
        Display.display(f"Done (DRY_RUN). {len(emails)} email(s) previewed, {skipped} skipped.")
    else:
        Display.display(f"Done. {sent} sent, {kept} kept as draft, {failed} failed, {skipped} skipped.")


if __name__ == "__main__":
    main()
