"""All knowledge of the invoice spreadsheet layout lives here.

Callers refer to invoice numbers and domain values (balance, payments, delegate
counts, school details). They should never need to know tab names or cells.
"""

import datetime

PURCHASE_ORDER_TAB = "Purchase order"
FINAL_INVOICE_TAB = "Final Invoice"

TITLE_CELL = "A10"
BALANCE_CELL = "H36"       # invoice total due
PAYMENTS_CELL = "H33"      # amount paid
REFUNDS_CELL = "H31"       # refunds

ACTIVE_INVOICE_CELLS = {1: "B25", 2: "B26", 3: "B27"}
DELEGATE_COUNT_CELLS = {1: "B28", 2: "B29", 3: "B30"}
EARLY_DELEGATE_CELL = "B28"
REGULAR_DELEGATE_CELL = "B29"

DETAIL_CELLS = {
    "school_name": "C16",
    "advisor_name": "C17",
    "advisor_email": "C18",
    "advisor_phone": "C19",
    "school_address": "C20",
    "city_state_zip": "C21",
    "date": "C22",
}

FINAL_SUMMARY_CELLS = {
    "balance": BALANCE_CELL,
    "comments": "C38",
    "name": DETAIL_CELLS["school_name"],
}


def invoice_tab_name(invoice_number):
    """Invoice 1 -> 'Invoice 1'."""
    return f"Invoice {invoice_number}"


def invoice_tab_exists(sheets, spreadsheet_id, invoice_number):
    return invoice_tab_name(invoice_number) in sheets.get_sheet_names(spreadsheet_id)


def final_invoice_exists(sheets, spreadsheet_id):
    return FINAL_INVOICE_TAB in sheets.get_sheet_names(spreadsheet_id)


def _to_number(value):
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return 0.0
    negative = text.startswith("(") and text.endswith(")")
    cleaned = text.replace("$", "").replace(",", "").replace(" ", "")
    if negative:
        cleaned = "-" + cleaned.strip("()")
    try:
        return float(cleaned)
    except ValueError:
        raise ValueError(f"Could not parse invoice numeric value {value!r}.")


def _cell(tab, cell):
    return cell if tab is None else f"{tab}!{cell}"


def read_invoice_financials(sheets, spreadsheet_id, invoice_number=None):
    """Returns {'balance', 'payments', 'refunds'} for an invoice tab.

    When invoice_number is omitted, the spreadsheet's first tab is used (the most
    recent invoice for most files).
    """
    tab = None if invoice_number is None else invoice_tab_name(invoice_number)
    balance, payments, refunds = sheets.read_cells(
        spreadsheet_id,
        [
            _cell(tab, BALANCE_CELL),
            _cell(tab, PAYMENTS_CELL),
            _cell(tab, REFUNDS_CELL),
        ],
        value_render_option="UNFORMATTED_VALUE",
    )
    return {
        "balance": _to_number(balance),
        "payments": _to_number(payments),
        "refunds": _to_number(refunds),
    }


def payment_status_from_financials(financials):
    """Maps invoice financials to the payment status strings used by the server."""
    if financials["payments"] == 0:
        return "unpaid"
    if financials["balance"] > 0:
        return "partially paid"
    return "paid"


def read_final_invoice_summary(sheets, spreadsheet_id):
    """Returns {'balance', 'comments', 'name'} from Final Invoice, or None if it is missing."""
    if not final_invoice_exists(sheets, spreadsheet_id):
        return None
    values = sheets.read_cells(
        spreadsheet_id,
        [f"{FINAL_INVOICE_TAB}!{cell}" for cell in FINAL_SUMMARY_CELLS.values()],
    )
    return dict(zip(FINAL_SUMMARY_CELLS.keys(), values))

def read_invoice_information(sheets, spreadsheet_id, invoice_number):
    """Returns {'school_name', 'advisor_name', 'advisor_email', 'advisor_phone', 'school_address', 'city_state_zip', 'date'} from an invoice tab."""
    tab = invoice_tab_name(invoice_number)
    values = sheets.read_cells(
        spreadsheet_id,
        [f"{tab}!{cell}" for cell in DETAIL_CELLS.values()],
    )
    return dict(zip(DETAIL_CELLS.keys(), values))

def prepare_invoice(
    sheets,
    spreadsheet_id,
    invoice_number,
    *,
    school_name,
    advisor_name,
    advisor_email,
    advisor_phone,
    school_address,
    city_state_zip,
    delegate_count,
    invoice_date=None,
):
    """Turns the template tab into the school's invoice and fills in its details."""
    tab = invoice_tab_name(invoice_number)
    sheets.rename_sheet_tab(spreadsheet_id, PURCHASE_ORDER_TAB, tab)

    details = {
        "school_name": school_name,
        "advisor_name": advisor_name,
        "advisor_email": advisor_email,
        "advisor_phone": advisor_phone,
        "school_address": school_address,
        "city_state_zip": city_state_zip,
        "date": invoice_date or datetime.date.today().strftime("%m/%d/%Y"),
    }
    updates = {_cell(tab, DETAIL_CELLS[key]): value for key, value in details.items()}
    updates[_cell(tab, ACTIVE_INVOICE_CELLS[invoice_number])] = "true"
    updates[_cell(tab, DELEGATE_COUNT_CELLS[invoice_number])] = delegate_count

    sheets.write_values_to_sheet_from_dict(spreadsheet_id, updates)


def _read_int_cell(sheets, spreadsheet_id, tab, cell, default=None):
    value = sheets.read_single_cell(spreadsheet_id, _cell(tab, cell))
    if value is None:
        return default
    return int(value)


def rollover_invoice(sheets, spreadsheet_id, from_number, to_number):
    """Copies Invoice N to Invoice M and carries over unpaid delegate counts.

    Returns the source invoice's financials so the caller can classify it.
    """
    financials = read_invoice_financials(sheets, spreadsheet_id, from_number)
    source_tab = invoice_tab_name(from_number)
    target_tab = invoice_tab_name(to_number)
    sheets.copy_sheet_tab_to_front(spreadsheet_id, source_tab, target_tab)

    updates = {}
    if financials["payments"] == 0:
        if from_number == 1 and to_number == 2:
            early_delegates = _read_int_cell(
                sheets, spreadsheet_id, source_tab, EARLY_DELEGATE_CELL
            )
            updates = {
                _cell(target_tab, TITLE_CELL): target_tab,
                _cell(target_tab, DETAIL_CELLS["date"]): datetime.date.today().strftime("%m/%d/%Y"),
                _cell(target_tab, DELEGATE_COUNT_CELLS[to_number]): early_delegates,
                _cell(target_tab, DELEGATE_COUNT_CELLS[from_number]): "0",
            }
        elif from_number == 2 and to_number == 3:
            early_delegates = _read_int_cell(
                sheets, spreadsheet_id, source_tab, EARLY_DELEGATE_CELL, default=0
            )
            regular_delegates = _read_int_cell(
                sheets, spreadsheet_id, source_tab, REGULAR_DELEGATE_CELL, default=0
            )
            updates = {
                _cell(target_tab, TITLE_CELL): target_tab,
                _cell(target_tab, DETAIL_CELLS["date"]): datetime.date.today().strftime("%m/%d/%Y"),
                _cell(target_tab, DELEGATE_COUNT_CELLS[to_number]): regular_delegates + early_delegates,
                _cell(target_tab, EARLY_DELEGATE_CELL): "0",
                _cell(target_tab, REGULAR_DELEGATE_CELL): "0",
            }
    else:
        updates = {
            _cell(target_tab, TITLE_CELL): target_tab,
            _cell(target_tab, DETAIL_CELLS["date"]): datetime.date.today().strftime("%m/%d/%Y"),
        }

    if updates:
        sheets.write_values_to_sheet_from_dict(spreadsheet_id, updates)
    return financials


def finalize_invoice(sheets, spreadsheet_id):
    """Copies Invoice 3 to a Final Invoice tab and returns Invoice 3's financials."""
    financials = read_invoice_financials(sheets, spreadsheet_id, 3)
    sheets.copy_sheet_tab_to_front(
        spreadsheet_id, invoice_tab_name(3), FINAL_INVOICE_TAB
    )
    sheets.write_values_to_sheet_from_dict(
        spreadsheet_id, {_cell(FINAL_INVOICE_TAB, TITLE_CELL): "FINAL INVOICE"}
    )
    return financials
