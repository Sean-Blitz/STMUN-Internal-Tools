from .GoogleAPIs.DriveAPIManager import DriveAPI
from .GoogleAPIs.SheetsAPIManager import SheetAPI
from .Display.DisplayManager import DisplayClass
from .invoiceManager import payment_status_from_financials, read_invoice_financials
from dotenv import load_dotenv; load_dotenv()
import re

Display = DisplayClass()

todolist_sheetname = "To-Do List"
school_name_column_name = "School Name"
assignments_made = "Assignments"
roster_link = "Roster"
roster_sent = "Roster Sent"
invoice_column_name = "Invoice"
countries_assigned_col_name = "Countries Assigned"
todo_data_start_row = 2  # first data row; row 1 is the header

SPREADSHEET_ID_RE = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]+)")
# Grid cells carry smart chips / inserted links that values.get flattens to text.
GRID_FIELDS = "sheets(data(startRow,startColumn,rowData(values(chipRuns,hyperlink))))"


def _cell(row, index):
    if index >= len(row):
        return ""
    value = row[index]
    return "" if value is None else str(value).strip()


def _cell_uri(cell):
    """The URL behind a smart chip (rich link) or an inserted hyperlink, if any."""
    for run in cell.get("chipRuns") or []:
        rich_link = (run.get("chip") or {}).get("richLinkProperties") or {}
        uri = str(rich_link.get("uri") or "").strip()
        if uri:
            return uri
    return str(cell.get("hyperlink") or "").strip() or None


def _read_block_with_links(sheets, spreadsheet_id, tab, start_row):
    """Reads rows from start_row down, replacing smart chips/links with their URL."""
    result = sheets.service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id,
        range=f"{tab}!A{start_row}:ZZ",
        valueRenderOption="FORMATTED_VALUE",
    ).execute()
    rows = [list(row) for row in result.get("values", [])]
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


def _spreadsheet_id_from_url(url_or_id):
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


def read_todo_map(sheets, spreadsheet_id):
    """Reads the To-Do List into {school name casefolded: {"url", "spreadsheet_id", "invoice_url"}}.

    Columns are found by header name so callers never depend on column letters or order.
    """
    headers = sheets.read_headers_until_blank(spreadsheet_id, todolist_sheetname)

    def column_index(header_name):
        try:
            return headers.index(header_name)
        except ValueError:
            raise ValueError(
                f"To-Do List header '{header_name}' not found. Headers are: {headers}"
            )

    name_index = column_index(school_name_column_name)
    roster_index = column_index(roster_link)
    invoice_index = column_index(invoice_column_name)
    rows = _read_block_with_links(sheets, spreadsheet_id, todolist_sheetname, todo_data_start_row)

    todo_map = {}
    for raw_row in rows:
        name = _cell(raw_row, name_index)
        if not name:
            continue
        roster_url = _cell(raw_row, roster_index)
        roster_sheet_id = _spreadsheet_id_from_url(roster_url)
        if roster_sheet_id is None:
            continue  # no roster link for this school: safely skipped later
        todo_map[name.casefold()] = {
            "url": roster_url,
            "spreadsheet_id": roster_sheet_id,
            "invoice_url": _cell(raw_row, invoice_index) or None,
        }
    return todo_map


class TodoList():
    def __init__(self):
        self.drive = DriveAPI()
        self.sheet = SheetAPI()
        self.todolist_sheet_id = "1XNjgYkJc57aOl0QUSuX5Vt-otWIj2CHeKMKKLApqM48"
        self.headers = self.__get_header_columns_list()

    def __get_header_columns_list(self):
        """Pre-condition: header row must have no blanks before the last header."""
        return self.sheet.read_headers_until_blank(self.todolist_sheet_id, todolist_sheetname)

    def __get_header_column(self, header_name):
        """Pre-condition: header row must have no blanks before the last header."""
        index = self.headers.index(header_name)
        return self.sheet.sheets_alphabet(index)

    def read_todo_map(self, spreadsheet_id=None):
        """Reads the To-Do List rows; see module-level read_todo_map()."""
        return read_todo_map(self.sheet, spreadsheet_id or self.todolist_sheet_id)

    def __place_value_in_cell(self, row, column, value):
        """Places a value in a specific cell in the to-do list."""
        cell_address = f"{todolist_sheetname}!{column}{row}"
        cell_value_map = {cell_address: value}
        self.sheet.write_values_to_sheet_from_dict(spreadsheet_id=self.todolist_sheet_id, cell_value_map=cell_value_map)

    def __mark_or_unmark_to_do(self, school_row, col_number, todo=True):
        """Marks a school as to do in the to-do list."""
        # Find column letter for to_do header
        cell = f"{col_number}{school_row}"
        row, col = self.sheet.a1_to_rowcol(cell) # returns 0 indexed int conversions
        if todo == True:
            self.sheet.set_cell_background_color(self.todolist_sheet_id, todolist_sheetname, row, col, 1.0, 1.0, 0.0)  # Yellow color
        elif todo == False:
            self.sheet.set_cell_background_color(self.todolist_sheet_id, todolist_sheetname, row, col, 1.0, 1.0, 1.0)  # White color
        else:
            raise ValueError("Invalid value for variable 'todo'. Must be True or False.")

    def flag_assignments_made_and_place_roster_link(self, school_name, link):
        """Flags that assignments have been made for a school in the sheet to-do list."""
        # Find column letters for both headers
        school_row = self.sheet.find_row_by_string(self.todolist_sheet_id, todolist_sheetname, "A", school_name)
        if school_row is None:
            raise ValueError(f"School '{school_name}' not found in the to-do list column.")
        assignments_col = self.__get_header_column(assignments_made)
        roster_link_col = self.__get_header_column(roster_link)
        roster_sent_col = self.__get_header_column(roster_sent)

        # Construct A1 notation cell references using school_row
        assignments_cell = f"{todolist_sheetname}!{assignments_col}{school_row}"
        roster_link_cell = f"{todolist_sheetname}!{roster_link_col}{school_row}"

        # Map cell addresses to their new values (True checks the checkbox in Sheets)
        cell_value_map = {assignments_cell: True,roster_link_cell: link}

        # Write both updates to the spreadsheet in a single API call
        self.sheet.write_values_to_sheet_from_dict(spreadsheet_id=self.todolist_sheet_id,cell_value_map=cell_value_map)
        self.__mark_or_unmark_to_do(school_row, assignments_col, todo=False)  # Unmark the to-do for assignments made
        self.__mark_or_unmark_to_do(school_row, roster_sent_col, todo=True) # Mark the to-do for roster sent
        return school_row

    def flag_roster_sent(self, school_row):
        """Flags that the roster has been sent for a school in the sheet to-do list."""
        if school_row is None:
            raise ValueError("Cannot flag the roster as sent: no to-do list row was provided.")
        # Find column letter for roster_sent header
        roster_sent_col = self.__get_header_column(roster_sent)

        self.__place_value_in_cell(school_row, roster_sent_col, True)
        self.__mark_or_unmark_to_do(school_row, roster_sent_col, todo=False) # Unmark the to-do for roster sent

    def place_invoice_link_in_todolist(self, school_name, link):
        """Places the current invoice link in the to-do list for a specific school."""
        school_row = self.sheet.find_row_by_string(self.todolist_sheet_id, todolist_sheetname, "A", school_name)
        if school_row is None:
            raise ValueError(f"School '{school_name}' not found in the to-do list column.")
        # Find column letter for roster_link header, based on invoice number
        invoice_link_col = self.__get_header_column(invoice_column_name)

        self.__place_value_in_cell(school_row, invoice_link_col, link)

    def place_countries_assigned_in_todolist(self, school_name, countries: set):
        """Places the countries assigned in the to-do list for a specific school."""
        school_row = self.sheet.find_row_by_string(self.todolist_sheet_id, todolist_sheetname, "A", school_name)
        # Find column letter for roster_link header
        country_col = self.__get_header_column(countries_assigned_col_name)

        # Convert set of countries to a comma-separated string
        countries_str = ", ".join(sorted(countries))

        self.__place_value_in_cell(school_row, country_col, countries_str)

    def read_invoice_url_and_payment_status(self, school_name):
        """Reads the school's invoice URL and payment status from the to-do list."""
        school_row = self.sheet.find_row_by_string(self.todolist_sheet_id, todolist_sheetname, "A", school_name)
        if school_row is None:
            raise ValueError(f"School '{school_name}' not found in the to-do list column.")
        # Find column letter for invoice header
        invoice_col = self.__get_header_column(invoice_column_name)

        # Read the invoice URL from the cell
        invoice_url_cell = f"{todolist_sheetname}!{invoice_col}{school_row}"
        invoice_url = self.sheet.read_single_cell(self.todolist_sheet_id, invoice_url_cell)

        invoice_id = _spreadsheet_id_from_url(invoice_url)
        if invoice_id is None:
            raise ValueError(f"No invoice URL found for school '{school_name}' in the to-do list.")
        # Now read the invoice to classify its payment status
        financials = read_invoice_financials(self.sheet, invoice_id)
        return invoice_url, payment_status_from_financials(financials)

    def find_all_schools_requiring_invoice(self):
        """Finds all schools in the to-do list that have no invoice URL.
        Note: this method relies on the school name column being immediately populated with school names upon registration.
        """
        todo_map = self.read_todo_map()
        schools_requiring_invoice = []
        for school_name, data in todo_map.items():
            if not data.get("invoice_url"):
                schools_requiring_invoice.append(school_name)
        return schools_requiring_invoice