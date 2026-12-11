"""
Bulk-create schools and mint delegate hashes straight from Google Sheets.

School details come from one tab of a spreadsheet (a row per school). Each
school's delegate list lives in its own spreadsheet; the URL for that
spreadsheet is looked up per school in the "To-Do List" tab (column A = school
name, column D = URL). Inside each delegate spreadsheet, the first tab holds one
"Country (Committee)" assignment per row, read downwards from a fixed row, and
delegate numbers are assigned 1..N in that order.

The invoice URL is read from the same To-Do List row, out of two configurable
columns (one may be blank while the other holds the link).

Schools with no URL in the To-Do List are skipped. Everything is previewed and
confirmed before any call to create_school_and_request_hashes().

All locations are controlled by the block below; set ASK_AT_RUNTIME to override
them interactively before the run starts.
"""

import os
import re
import sys
import json
from pathlib import Path

# Locate the root 'Automations' directory relative to this script file.
AUTOMATIONS_DIR = Path(__file__).resolve().parent.parent
SG_DIR = Path(__file__).resolve().parent
for _path in (str(AUTOMATIONS_DIR), str(SG_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from dotenv import load_dotenv; load_dotenv()
from Infrastructure import DisplayClass, SheetAPI
from DataManager import SchoolDelegates, SchoolInformation
from SG_Automations.ServerRequests import ServerSession
server = ServerSession()

Display = DisplayClass()

# ============================== CONTROLS ==============================
# Where the school info lives. Leave SOURCE_SHEET_ID blank to use the
# REGISTRATION_SHEET_ID from .env.
SOURCE_SHEET_ID = ""
SCHOOLS_TAB = "Responses"
START_ROW = 2  # first data row of SCHOOLS_TAB (1-indexed)

# One column letter per school field. Blank ("") means "send nothing for this
# field"; fields the server requires must be filled in something.
COL_SCHOOL_NAME = "C"
COL_SCHOOL_ADDRESS = "D"
COL_CITY = "E"
COL_STATE = "F"
COL_ZIP_CODE = "G"
COL_ADVISOR_NAME = "I"
COL_ADVISOR_PHONE = "J"
COL_ADVISOR_EMAIL = "K"
COL_HEAD_DEL_NAME = "M"
COL_HEAD_DEL_PHONE = "N"
COL_HEAD_DEL_EMAIL = "O"
COL_PAYMENT_STATUS = ""   # optional; DEFAULT_PAYMENT_STATUS is used when blank

# Tab in the same spreadsheet that maps school name -> delegate sheet URL.
TODO_TAB = "To-Do List"
TODO_NAME_COLUMN = "A"
TODO_URL_COLUMN = "D"
# The invoice URL lives on the school's To-Do List row, in one of these two
# columns (the same row that holds the roster link). One may be blank while the
# other holds the link; the first non-empty one wins. Set both to "" to send none.
TODO_INVOICE_URL_COLUMNS = ["F", "H"]
TODO_START_ROW = 2

# Inside each delegate spreadsheet:
DELEGATE_TAB = "Sheet1"              # "" = first tab (or the URL's gid tab, if PREFER_URL_TAB)
DELEGATE_ASSIGNMENT_COLUMN = "D"
DELEGATE_START_ROW = 21
PREFER_URL_TAB = True          # honour "#gid=" in a URL over "first tab"

# Behaviour:
DEFAULT_PAYMENT_STATUS = "paid"
DRY_RUN = False                # True = preview only, never call the server
ASK_AT_RUNTIME = False         # True = prompt for the locations above before running
RESULTS_JSON_PATH = ""         # e.g. "school_hashes.json" to save the minted hashes
CONFIRM_EACH_SCHOOL = True     # ask yes/no per school (no/all/quit also accepted)
# ======================================================================

SPREADSHEET_ID_RE = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]+)")
GID_RE = re.compile(r"[#&?]gid=(\d+)")
# Grid cells carry smart chips / inserted links that values.get flattens to text.
GRID_FIELDS = "sheets(data(startRow,startColumn,rowData(values(chipRuns,hyperlink))))"


# ----------------------------------------------------------------------
# Configuration helpers
# ----------------------------------------------------------------------
def _resolve_controls():
    """Turns the module-level controls into a dict, prompting when needed."""
    controls = {
        "source_sheet_id": SOURCE_SHEET_ID or os.getenv("REGISTRATION_SHEET_ID", ""),
        "schools_tab": SCHOOLS_TAB,
        "start_row": START_ROW,
        "todo_tab": TODO_TAB,
        "todo_name_column": TODO_NAME_COLUMN,
        "todo_url_column": TODO_URL_COLUMN,
        "todo_invoice_columns": ", ".join(TODO_INVOICE_URL_COLUMNS),
        "todo_start_row": TODO_START_ROW,
        "delegate_tab": DELEGATE_TAB,
        "delegate_column": DELEGATE_ASSIGNMENT_COLUMN,
        "delegate_start_row": DELEGATE_START_ROW,
    }

    if ASK_AT_RUNTIME:
        Display.display("\nPress Enter to keep the value shown; type to override.\n")
        for key in ("source_sheet_id", "schools_tab", "start_row", "todo_tab",
                    "todo_name_column", "todo_url_column", "todo_invoice_columns",
                    "todo_start_row", "delegate_tab", "delegate_column",
                    "delegate_start_row"):
            answer = Display.typing_with_pre_fill(f"{key}:", str(controls[key]))
            if answer is not None and answer.strip() != "":
                controls[key] = answer.strip()

    if not controls["source_sheet_id"]:
        controls["source_sheet_id"] = Display.take_text_input(
            "Spreadsheet ID holding the school rows: "
        ).strip()

    for key in ("start_row", "todo_start_row", "delegate_start_row"):
        try:
            controls[key] = int(controls[key])
        except (TypeError, ValueError):
            raise SystemExit(f"Control '{key}' must be a number, got {controls[key]!r}.")

    for key in ("schools_tab", "todo_tab", "todo_name_column", "todo_url_column",
                "delegate_column"):
        controls[key] = str(controls[key] or "").strip()
        if not controls[key]:
            raise SystemExit(f"Control '{key}' may not be empty.")

    controls["todo_name_column"] = controls["todo_name_column"].upper()
    controls["todo_url_column"] = controls["todo_url_column"].upper()
    controls["delegate_column"] = controls["delegate_column"].upper()
    # Accept "P, Q" / "P Q" / "PQ" and drop blanks; order is the lookup order.
    raw_invoice_columns = controls["todo_invoice_columns"]
    if isinstance(raw_invoice_columns, (list, tuple)):
        raw_invoice_columns = ",".join(raw_invoice_columns)
    controls["todo_invoice_columns"] = [
        part.strip().upper()
        for part in re.split(r"[,\s]+", str(raw_invoice_columns or ""))
        if part.strip()
    ]
    return controls


def extract_spreadsheet_id(url_or_id):
    """'https://docs.google.com/spreadsheets/d/ABC123/edit#gid=0' -> 'ABC123'."""
    if not url_or_id:
        return None
    text = str(url_or_id).strip()
    match = SPREADSHEET_ID_RE.search(text)
    if match:
        return match.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{20,}", text):
        return text  # already a bare ID
    return None


def extract_gid(url):
    match = GID_RE.search(str(url or ""))
    return match.group(1) if match else None


# ----------------------------------------------------------------------
# Sheet reading
# ----------------------------------------------------------------------
def _read_block(sheets, spreadsheet_id, tab, start_row):
    """Reads tab columns A..ZZ from start_row down; returns raw rows."""
    range_name = f"{tab}!A{start_row}:ZZ"
    result = sheets.service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id,
        range=range_name,
        valueRenderOption="FORMATTED_VALUE",
    ).execute()
    return result.get("values", [])


def _cell_uri(cell):
    """The URL behind a smart chip (rich link) or an inserted hyperlink, if any."""
    for run in cell.get("chipRuns") or []:
        rich_link = (run.get("chip") or {}).get("richLinkProperties") or {}
        uri = str(rich_link.get("uri") or "").strip()
        if uri:
            return uri
    return str(cell.get("hyperlink") or "").strip() or None


def _read_block_with_links(sheets, spreadsheet_id, tab, start_row):
    """Like _read_block, but replaces chipped/linked cells with their URL.

    values.get() returns only the chip's display text ("Roster"), so the grid
    data is fetched as well and any chip/hyperlink URL is substituted in place.
    """
    rows = [list(row) for row in _read_block(sheets, spreadsheet_id, tab, start_row)]
    if not rows:
        return rows

    try:
        response = sheets.service.spreadsheets().get(
            spreadsheetId=spreadsheet_id,
            ranges=[f"{tab}!A{start_row}:ZZ"],
            includeGridData=True,
            fields=GRID_FIELDS,
        ).execute()
    except Exception as exc:
        Display.display(
            f"Warning: could not read smart chips/links from '{tab}' ({exc}); "
            "falling back to plain cell text."
        )
        return rows

    # (1-based row, 0-based column) -> URL
    link_cells = {}
    for sheet in response.get("sheets", []):
        for grid in sheet.get("data", []):
            first_row = grid.get("startRow", 0)
            first_column = grid.get("startColumn", 0)
            for row_offset, row_data in enumerate(grid.get("rowData", []) or []):
                for column_offset, cell in enumerate(row_data.get("values", []) or []):
                    uri = _cell_uri(cell)
                    if uri:
                        link_cells[(first_row + row_offset + 1, first_column + column_offset)] = uri

    last_row = start_row + len(rows) - 1
    for (row_number, column_index), uri in link_cells.items():
        if start_row <= row_number <= last_row:
            row = rows[row_number - start_row]
            while len(row) <= column_index:
                row.append("")
            row[column_index] = uri
    return rows


def _column_index(sheets, column_letter):
    """'A' -> 0, 'B' -> 1, ... 'AA' -> 26."""
    _, col = sheets.a1_to_rowcol(f"{column_letter.upper()}1")
    return col


def _cell(row, index):
    if index >= len(row):
        return ""
    value = row[index]
    return "" if value is None else str(value).strip()


def read_school_rows(sheets, spreadsheet_id, controls):
    """Returns a list of {field: value} dicts, one per non-empty school row."""
    columns = {
        "school_name": COL_SCHOOL_NAME,
        "school_address": COL_SCHOOL_ADDRESS,
        "city": COL_CITY,
        "state": COL_STATE,
        "zip_code": COL_ZIP_CODE,
        "advisor_name": COL_ADVISOR_NAME,
        "advisor_phone": COL_ADVISOR_PHONE,
        "advisor_email": COL_ADVISOR_EMAIL,
        "head_del_name": COL_HEAD_DEL_NAME,
        "head_del_phone": COL_HEAD_DEL_PHONE,
        "head_del_email": COL_HEAD_DEL_EMAIL,
        "payment_status": COL_PAYMENT_STATUS,
    }
    index_for = {
        field: (_column_index(sheets, letter) if letter else None)
        for field, letter in columns.items()
    }

    rows = _read_block(sheets, spreadsheet_id, controls["schools_tab"], controls["start_row"])
    schools = []
    for offset, raw_row in enumerate(rows):
        row_number = controls["start_row"] + offset
        name = _cell(raw_row, index_for["school_name"]) if index_for["school_name"] is not None else ""
        if not name:
            continue
        record = {"_row": row_number}
        for field, index in index_for.items():
            record[field] = _cell(raw_row, index) if index is not None else ""
        record["school_name"] = name
        schools.append(record)

    if not schools:
        raise SystemExit(
            f"No school names found in '{controls['schools_tab']}' column "
            f"{COL_SCHOOL_NAME} from row {controls['start_row']} down."
        )
    return schools


def _invoice_url_from_row(raw_row, invoice_indexes):
    """First non-empty invoice cell, checking both configured columns."""
    found = []
    for index in invoice_indexes:
        value = _cell(raw_row, index)
        if value:
            found.append(value)
    if len(found) > 1 and len(set(found)) > 1:
        Display.display(
            f"Warning: two different invoice URLs on one To-Do List row "
            f"({found[0]!r} vs {found[1]!r}); using the first column."
        )
    return found[0] if found else None


def read_todo_map(sheets, spreadsheet_id, controls):
    """{normalized school name: {"url", "spreadsheet_id", "invoice_url"}}."""
    name_index = _column_index(sheets, controls["todo_name_column"])
    url_index = _column_index(sheets, controls["todo_url_column"])
    invoice_indexes = [
        _column_index(sheets, letter) for letter in controls["todo_invoice_columns"]
    ]
    rows = _read_block_with_links(
        sheets, spreadsheet_id, controls["todo_tab"], controls["todo_start_row"]
    )

    todo_map = {}
    for raw_row in rows:
        name = _cell(raw_row, name_index)
        if not name:
            continue
        raw_url = _cell(raw_row, url_index)
        spreadsheet_id_from_url = extract_spreadsheet_id(raw_url)
        if spreadsheet_id_from_url is None:
            continue  # no URL for this school: safely skipped later
        todo_map[name.casefold()] = {
            "url": raw_url,
            "spreadsheet_id": spreadsheet_id_from_url,
            "invoice_url": _invoice_url_from_row(raw_row, invoice_indexes),
        }
    return todo_map


def resolve_delegate_tab(sheets, spreadsheet_id, url, controls):
    """The tab to read inside a delegate spreadsheet."""
    available = sheets.get_sheet_names(spreadsheet_id)
    if not available:
        raise RuntimeError(f"Spreadsheet {spreadsheet_id} has no tabs.")

    if controls["delegate_tab"]:
        if controls["delegate_tab"] not in available:
            raise RuntimeError(
                f"Tab '{controls['delegate_tab']}' not found in {spreadsheet_id}; "
                f"tabs are: {', '.join(available)}"
            )
        return controls["delegate_tab"]

    gid = extract_gid(url)
    if PREFER_URL_TAB and gid is not None:
        metadata = sheets.service.spreadsheets().get(
            spreadsheetId=spreadsheet_id, fields="sheets.properties"
        ).execute()
        for sheet in metadata.get("sheets", []):
            props = sheet.get("properties", {})
            if str(props.get("sheetId")) == gid:
                return props["title"]

    return available[0]


def read_delegate_assignments(sheets, spreadsheet_id, tab, controls):
    """Reads 'Country (Committee)' strings down one column until the first blank."""
    values_column = sheets._read_column(
        spreadsheet_id, tab, controls["delegate_column"], controls["delegate_start_row"]
    )
    assignments = []
    for raw in values_column:
        value = raw[0].strip() if raw and raw[0] is not None else ""
        if not value:
            break
        assignments.append(value)
    return assignments


# ----------------------------------------------------------------------
# Building the server payloads
# ----------------------------------------------------------------------
def parse_assignment(text):
    """'France (DISEC)' -> ('France', 'DISEC')."""
    if "(" not in text or not text.rstrip().endswith(")"):
        raise ValueError(f"expected 'Country (Committee)', got {text!r}")
    country, committee = text.rsplit(" (", 1)
    country, committee = country.strip(), committee[:-1].strip()
    if not country or not committee:
        raise ValueError(f"expected 'Country (Committee)', got {text!r}")
    return country, committee


def build_delegates(assignments):
    """SchoolDelegates numbered 1..N in the order the sheet lists them."""
    delegates = SchoolDelegates()
    parsed = [parse_assignment(assignment) for assignment in assignments]
    for number, (country, committee) in enumerate(parsed, start=1):
        delegates.add_delegate(committee, "", country, number)
    return delegates


def build_school_info(record, delegate_count, invoice_url=None):
    info = SchoolInformation()
    info.add_school(
        advisor_email=record.get("advisor_email", ""),
        head_del_email=record.get("head_del_email", ""),
        schoolname=record["school_name"],
        country_preferences=[],
        region_bloc="",
        security_council_preference=False,
        numdels=delegate_count,
        school_address=record.get("school_address", ""),
        city=record.get("city", ""),
        state=record.get("state", ""),
        zip_code=record.get("zip_code", ""),
        school_phone="",
        advisor_name=record.get("advisor_name", ""),
        advisor_phone=record.get("advisor_phone", ""),
        head_del_name=record.get("head_del_name", ""),
        head_del_phone=record.get("head_del_phone", ""),
        payment_status=record.get("payment_status") or DEFAULT_PAYMENT_STATUS,
        invoice_url=invoice_url or None,
    )
    return info


def missing_school_fields(record):
    """Fields the server requires that the configured columns did not supply."""
    required = (
        "school_name", "school_address", "city", "state", "zip_code",
        "advisor_name", "advisor_phone", "advisor_email",
        "head_del_name", "head_del_email", "head_del_phone",
    )
    return [field for field in required if not str(record.get(field) or "").strip()]


# ----------------------------------------------------------------------
# Preview + push
# ----------------------------------------------------------------------
def preview(label, record, assignments, delegates, invoice_url=None):
    Display.display("\n" + "=" * 70)
    Display.display(f"{label}: {record['school_name']}  (sheet row {record['_row']})")
    Display.display("=" * 70)
    Display.display(
        f"  advisor: {record.get('advisor_name') or '<missing>'} "
        f"<{record.get('advisor_email') or '<missing>'}>"
    )
    Display.display(
        f"  head delegate: {record.get('head_del_name') or '<missing>'} "
        f"<{record.get('head_del_email') or '<missing>'}>"
    )
    Display.display(
        f"  payment status: {record.get('payment_status') or DEFAULT_PAYMENT_STATUS}"
        f"   invoice: {invoice_url or '<none>'}"
    )
    Display.display(f"  delegates ({len(assignments)}):")
    for number in delegates.number:
        Display.display(f"    {number:>2}. {delegates.country[number]} ({delegates.committee[number]})")


def confirm_school(label):
    """Returns 'yes', 'no', 'all', or 'quit'."""
    while True:
        answer = (Display.take_text_input("Push this school? (yes/no/all/quit): ") or "").strip().lower()
        if answer in {"y", "yes", "n", "no", "a", "all", "q", "quit"}:
            return {"y": "yes", "n": "no", "a": "all", "q": "quit"}.get(answer, answer)
        Display.display("Please answer yes, no, all, or quit.")


def main():
    controls = _resolve_controls()
    sheets = SheetAPI()

    Display.display("Reading school rows...")
    school_rows = read_school_rows(sheets, controls["source_sheet_id"], controls)

    Display.display("Reading the To-Do List URL + invoice columns...")
    todo_map = read_todo_map(sheets, controls["source_sheet_id"], controls)
    Display.display(
        f"Found {len(school_rows)} school row(s) and {len(todo_map)} delegate URL(s)."
    )

    results = {}
    pushed = skipped = failed = 0
    push_all = False

    for position, record in enumerate(school_rows, start=1):
        label = f"[{position}/{len(school_rows)}]"
        missing = missing_school_fields(record)
        if missing:
            Display.display(
                f"\n{label} Skipping {record['school_name']}: missing required "
                f"field(s) {', '.join(missing)}. Check the column controls."
            )
            skipped += 1
            continue

        name_key = record["school_name"].casefold()
        entry = todo_map.get(name_key)
        if entry is None:
            Display.display(
                f"\n{label} Skipping {record['school_name']}: no delegate sheet URL "
                f"in '{controls['todo_tab']}' column {controls['todo_url_column']}."
            )
            skipped += 1
            continue

        raw_url = entry["url"]
        delegate_sheet_id = entry["spreadsheet_id"]
        invoice_url = entry.get("invoice_url")
        try:
            tab = resolve_delegate_tab(sheets, delegate_sheet_id, raw_url, controls)
            assignments = read_delegate_assignments(sheets, delegate_sheet_id, tab, controls)
        except Exception as exc:
            Display.display(f"\n{label} Could not read delegates for {record['school_name']}: {exc}")
            failed += 1
            continue

        if not assignments:
            Display.display(
                f"\n{label} Skipping {record['school_name']}: no assignments found in "
                f"'{tab}' column {controls['delegate_column']} from row {controls['delegate_start_row']}."
            )
            skipped += 1
            continue

        try:
            delegates = build_delegates(assignments)
        except ValueError as exc:
            Display.display(f"\n{label} Skipping {record['school_name']}: {exc}")
            failed += 1
            continue

        school_info = build_school_info(record, len(assignments), invoice_url)
        preview(label, record, assignments, delegates, invoice_url)

        if DRY_RUN:
            Display.display("DRY_RUN is on: previewed only, nothing was pushed.")
            skipped += 1
            continue

        if not CONFIRM_EACH_SCHOOL or push_all:
            decision = "yes"
        else:
            decision = confirm_school(label)

        if decision == "quit":
            Display.display("Stopping at user request.")
            break
        if decision == "all":
            push_all = True
            decision = "yes"
        if decision == "no":
            skipped += 1
            continue

        Display.display("Pushing to the server...")
        hashes = server.create_school_and_request_hashes(
            school_info,
            delegates,
            payment_status=school_info.payment_status,
            invoice_url=school_info.invoice_url,
        )
        if hashes is None:
            failed += 1
            continue

        pushed += 1
        results[record["school_name"]] = hashes
        Display.display(f"Hashes for {record['school_name']}:")
        for delegate_label, access_hash in (hashes.items() if isinstance(hashes, dict) else []):
            Display.display(f"    {delegate_label}: {access_hash}")

    Display.display("\n" + "-" * 70)
    Display.display(f"Done. {pushed} pushed, {skipped} skipped, {failed} failed.")

    if RESULTS_JSON_PATH and results:
        path = Path(RESULTS_JSON_PATH)
        path.write_text(json.dumps(results, indent=2), encoding="utf-8")
        Display.display(f"Saved hashes to {path.resolve()}")


if __name__ == "__main__":
    main()
