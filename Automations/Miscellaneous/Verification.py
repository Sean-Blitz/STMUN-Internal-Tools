import time
from collections import Counter

from Infrastructure import DisplayClass; Display = DisplayClass()
from Infrastructure import SheetAPI; SheetsAPI = SheetAPI()
from Infrastructure import DriveAPI; Drive = DriveAPI()
from Infrastructure.invoiceManager import read_invoice_financials
from Infrastructure.utilities import retry_on_http_error
from Infrastructure import MasterSheetManager
from Infrastructure import ServerRequests
from Infrastructure.config import return_env_variable

MASTER_SHEET_ID = return_env_variable("REGISTRATION_SHEET_ID")
ROSTER_SHEET_NAME = "Sheet1"
ATTENDING_FOLDER_ID = return_env_variable("AttendingFolderID")
YEAR_FOLDER_NAME = return_env_variable("YearName")

detected_errors = []

def _split_country_and_committee(assignments: list, school, storage_type) -> list[tuple[str, str]]:
    separated_assignments = []
    for assignment in assignments:
        if "(" not in assignment or ")" not in assignment:
            detected_errors.append(f"Invalid assignment format for school '{school}': '{assignment}'. Check how it is inputted in the {storage_type}")
            continue
        country = assignment.split("(")[0].strip()
        committee = assignment.split("(")[1].replace(")", "").strip()
        separated_assignments.append((country, committee))
    return separated_assignments

def _fetch_assignments_data_from_MUNSTer() -> dict[str, list[tuple[str, str]]]:
    session = ServerRequests.ServerSession()
    assignments = session.get_schools_detail()[0]
    # Match the old Airtable source: only schools with at least one assignment.
    return {school: school_assignments for school, school_assignments in assignments.items() if school_assignments}

def _fetch_data_from_main_google_sheet() -> dict[str, list[tuple[str, str]]]:
    ASSIGNMENT_START_ROW = 3
    schools = SheetsAPI.get_column_odd_cells_data(MASTER_SHEET_ID, "Assignments", "A", ASSIGNMENT_START_ROW)

    formatted_data = {}
    for i, school in enumerate(schools):
        row_num = i + ASSIGNMENT_START_ROW
        if not school or not str(school).strip():
            continue

        school = str(school).strip()
        assignments = SheetsAPI.read_row_from(MASTER_SHEET_ID, "Assignments", row_num, "B") + SheetsAPI.read_row_from(MASTER_SHEET_ID, "Assignments", row_num+1, "B")
        separated_assignments = _split_country_and_committee(assignments, school, "Master Sheet")
        formatted_data[school] = separated_assignments
    return formatted_data

@retry_on_http_error()
def _find_subfolder_id_prefer_exact(parent_folder_id: str, name: str) -> str | None:
    """Returns the ID of a subfolder, preferring an exact name match over a substring match."""
    target = name.strip().lower()
    response = Drive.service.files().list(
        q=f"'{parent_folder_id}' in parents and mimeType='application/vnd.google-apps.folder' and trashed=false",
        fields="files(id, name)",
        pageSize=1000,
    ).execute()

    for folder in response.get("files", []):
        if folder["name"].strip().lower() == target:
            return folder["id"]

    # Fall back to the existing substring lookup for slightly different folder names.
    return Drive.find_subfolder_id(parent_folder_id, name)

def _find_roster_and_invoice_IDs_from_folder(school_name: str) -> tuple[str | None, str | None] | None:
    """
    Searches the school's year folder in Google Drive for the roster and invoice IDs.

    Returns (roster_ID, invoice_ID), where either ID can be None if only that file is
    missing. Returns None only when the school folder or its year folder cannot be found.
    """
    school_folder_ID = _find_subfolder_id_prefer_exact(ATTENDING_FOLDER_ID, school_name)
    if not school_folder_ID:
        return None

    year_folder_ID = _find_subfolder_id_prefer_exact(school_folder_ID, YEAR_FOLDER_NAME)
    if not year_folder_ID:
        return None

    roster_ID = Drive.find_sheet_id_by_name_contains(year_folder_ID, "Roster")
    invoice_ID = Drive.find_sheet_id_by_name_contains(year_folder_ID, "Invoice")

    return roster_ID, invoice_ID

def _fetch_data_from_roster_sheet(school_name: str, roster_ID: str) -> list[tuple[str, str]]:
    assignments = SheetsAPI.get_column_data(roster_ID, ROSTER_SHEET_NAME, "D", 21)

    # Detecting empty cells between assignments in the roster.
    while assignments and (assignments[-1] is None or assignments[-1] == ""):
        assignments.pop()
    blank_cells = [i for i, assignment in enumerate(assignments) if assignment is None or assignment == ""]
    if blank_cells != []:
        detected_errors.append(f"Roster sheet with ID '{roster_ID}' has blank cells in column D at rows: {', '.join(str(i + 21) for i in blank_cells)}. Please fill them in.")

    # Now splitting the assignments into country and committee, then returning them as a list of tuples.
    separated_assignments = _split_country_and_committee(assignments, school_name, f"Roster Sheet with ID '{roster_ID}'")
    return separated_assignments

def _fetch_data_from_invoice(invoice_ID: str) -> dict[str, float]:
    """
    Fetches the financial data from the invoice in Google Drive. Returns a dictionary with keys "Balance", "Payments", and "Refunds", floats as values.

    Note: it does not read the additional data from the invoice, simply the numbers and dates.
    It also only reads from the invoice in the first tab. This should be the most up to date invoice, but it may not be so.
    """
    financials = read_invoice_financials(SheetsAPI, invoice_ID)
    return {
        "Balance": financials["balance"],
        "Payments": financials["payments"],
        "Refunds": financials["refunds"],
    }

def _find_all_schools_from_data_sources(*sources: dict[str, list[tuple[str, str]]]) -> set[str]:
    """
    Takes in multiple dictionaries of school data and returns a set of all unique school names across those sources.
    """
    all_schools = set()
    for source in sources:
        all_schools.update(source.keys())
    return all_schools

def _compare_schools_list(MUNSTer_assignments: dict[str, list[tuple[str, str]]], sheet_assignments: dict[str, list[tuple[str, str]]]):
    """Checks if the same school names exist in both MUNSTer and the Google Sheet. If not, adds an error to detected_errors."""
    # Only schools that actually have at least one assignment are compared here;
    # a school with an empty row on one side is still covered by the per-school
    # missing-data checks below.
    MUNSTer_schools = {school for school, assignments in MUNSTer_assignments.items() if assignments}
    sheet_schools = {school for school, assignments in sheet_assignments.items() if assignments}

    for school in sorted(MUNSTer_schools - sheet_schools):
        detected_errors.append(f"School '{school}' has assigned delegates in MUNSTer but no assignments in the Google Sheet.")
    for school in sorted(sheet_schools - MUNSTer_schools):
        detected_errors.append(f"School '{school}' has assignments in the Google Sheet but no assigned delegates in MUNSTer.")

def _compare_assignment_sources(school: str, source_a_name: str, source_a: list[tuple[str, str]], source_b_name: str, source_b: list[tuple[str, str]]):
    """Compares two assignment lists for one school, counting duplicate assignments."""
    source_a_counts = Counter(source_a)
    source_b_counts = Counter(source_b)

    for (country, committee), count in sorted((source_a_counts - source_b_counts).items()):
        if source_b_counts.get((country, committee), 0) == 0:
            detected_errors.append(f"Assignment '{country} ({committee})' for school '{school}' is in {source_a_name} but not in {source_b_name}.")
        else:
            unit = "time" if count == 1 else "times"
            detected_errors.append(f"Assignment '{country} ({committee})' for school '{school}' occurs {count} more {unit} in {source_a_name} than in {source_b_name}.")

def _fetch_financial_data_from_main_sheet() -> dict[str, dict[str, float]]:
    """
    Returns a dictionary of dictionaries, with data inside "fields" key. Each dictionary has keys "Balance", "Payments", and "Refunds", floats as values.
    """
    return MasterSheetManager.get_all_financial_information(SheetsAPI)

def verify_integrity_of_assignments():
    """
    Looks through the Google Sheet, MUNSTer, and rosters to ensure that all data is consistent and uniform. If not, displays the differences.
    1. Look through MUNSTer for all assignments, returned as a Python object: {school_name: [(country, committee), ...], ...}.
    2. Look through the main Google Sheet for all assignments, returned as a Python object: {school_name: [(country, committee), ...], ...}.
    3. Look through the TodoList for all roster links. Keep them in a list, and be sure to strip the URL to just the ID.
    4. For each school, look through the roster to pull data. Then compare to that from MUNSTer and the main Google Sheet.
        - Display any errors by school. State missing data, not extra data. If all data is consistent, display a success message.
    5. Look through the invoices to ensure that counts are accurate. If not, display the differences.
    """
    detected_errors.clear()
    Display.display("This script will check the integrity of assignments and financial data across MUNSTer, the main Google Sheet, the rosters, and the invoices.")
    Display.display("Any errors found will not stop the script; they will be displayed at the end for you to review.")
    cont = Display.take_text_input("Do you want to continue? (yes/no)")
    if cont.lower().strip() != "yes" and cont.lower().strip() != "y":
        Display.display("Exiting the integrity check.")
        return


    Display.display("Fetching assignments data from MUNSTer...")
    MUNSTer_assignments = _fetch_assignments_data_from_MUNSTer()
    Display.display("Fetching assignments data from the main Google Sheet...")
    sheet_assignments = _fetch_data_from_main_google_sheet()

    Display.display("Fetching roster and invoice data from Google Drive...")
    schools = _find_all_schools_from_data_sources(MUNSTer_assignments, sheet_assignments)
    _compare_schools_list(MUNSTer_assignments, sheet_assignments)

    Display.display("Fetching financial data from Sheets...")
    sheets_financial_data = _fetch_financial_data_from_main_sheet()
    invoices_data = {}
    roster_data = {}
    Display.display("Fetching roster and invoice data from Google Drive (this may take a while)...")
    for school in sorted(schools):
        # roster ID, invoice ID
        try:
            ids = _find_roster_and_invoice_IDs_from_folder(school)
        except Exception as e:
            detected_errors.append(f"Could not look up Google Drive files for school '{school}': {e}")
            continue

        if ids is None:
            detected_errors.append(f"Could not find the school folder or the '{YEAR_FOLDER_NAME}' folder for school '{school}' in Google Drive.")
            continue

        roster_ID, invoice_ID = ids

        if roster_ID is None:
            detected_errors.append(f"Could not find a roster for school '{school}' in its '{YEAR_FOLDER_NAME}' folder.")
        else:
            try:
                roster_data[school] = _fetch_data_from_roster_sheet(school, roster_ID)
            except Exception as e:
                detected_errors.append(f"Could not read the roster for school '{school}' (ID '{roster_ID}'): {e}")

        if invoice_ID is None:
            detected_errors.append(f"Could not find an invoice for school '{school}' in its '{YEAR_FOLDER_NAME}' folder.")
        else:
            try:
                invoices_data[school] = _fetch_data_from_invoice(invoice_ID)
            except Exception as e:
                detected_errors.append(f"Could not read the invoice for school '{school}' (ID '{invoice_ID}'): {e}")

        if roster_ID or invoice_ID:
            time.sleep(2)

    Display.display("Comparing data across all available sources...")
    for school in sorted(schools):
        available_sources = []
        if school in MUNSTer_assignments:
            available_sources.append(("MUNSTer", MUNSTer_assignments[school]))
        if school in sheet_assignments:
            available_sources.append(("Google Sheet", sheet_assignments[school]))
        if school in roster_data:
            available_sources.append(("roster", roster_data[school]))

        # Compare every pair of sources that is available for this school, in both directions.
        for i in range(len(available_sources)):
            for j in range(i + 1, len(available_sources)):
                source_a_name, source_a = available_sources[i]
                source_b_name, source_b = available_sources[j]
                _compare_assignment_sources(school, source_a_name, source_a, source_b_name, source_b)
                _compare_assignment_sources(school, source_b_name, source_b, source_a_name, source_a)

        # Compare financial data. Missing finance data is an error; a missing or
        # unreadable invoice was already recorded during the fetch loop above.
        if school not in sheets_financial_data:
            detected_errors.append(f"School '{school}' has no financial record in the Sheets Finance table.")
            continue
        if school not in invoices_data:
            continue

        sheets_financial = sheets_financial_data[school]
        invoice_financial = invoices_data[school]
        for key in ["Balance", "Payments", "Refunds"]:
            if abs(sheets_financial[key] - invoice_financial[key]) > 0.01:  # Allowing a small margin for floating point errors
                detected_errors.append(f"Financial mismatch for school '{school}': Sheets {key} = {sheets_financial[key]}, Invoice {key} = {invoice_financial[key]}.")
    if detected_errors:
        Display.display(f"\nFound {len(detected_errors)} issue(s):")
        for error in detected_errors:
            Display.display(error)
    else:
        Display.display("All checked data is consistent. No errors found.")
