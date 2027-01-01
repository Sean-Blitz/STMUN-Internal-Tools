import os
from .GoogleAPIs.SheetsAPIManager import SheetAPI
from pathlib import Path
from dotenv import load_dotenv
try:
    from ..Domain.Schools import SchoolInfo
except ImportError:  # imported as the top-level `Infrastructure` package
    from Domain.Schools import SchoolInfo

env_path = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=env_path / ".env")

MASTER_SHEET_ID = os.environ["REGISTRATION_SHEET_ID"]
SCHOOL_INFO_TAB_NAME = os.environ["SCHOOL_INFO_TAB_NAME"]
FINANCIAL_INFO_TAB_NAME = os.environ["FINANCIAL_INFO_TAB_NAME"]

# For your convenience, this is a mapping of the columns in the Google Sheet.
# Keep the column names the same, as later code depends on the naming being exact.
school_data_columns = {"registration_date": "A",
                "school_name": "C", 
                "street_address": "D", 
                "city": "E", 
                "state": "F",
                "zip_code": "G",
                "advisor_name": "I",
                "advisor_phone": "J",
                "advisor_email": "K",
                "head_delegate_name": "M",
                "head_delegate_phone": "N",
                "head_delegate_email": "O",
                "number_of_delegates": "Q",
                "first_preferred_country": "S",
                "second_preferred_country": "T",
                "third_preferred_country": "U",
                "fourth_preferred_country": "V",
                "fifth_preferred_country": "W",}

def get_school_information(sheet: SheetAPI, school_name: str) -> SchoolInfo:
    """
    Retrieves school information from the Google Sheet based on the school name.
    Returns a SchoolInfo object if found, otherwise returns None.
    """
    # Assuming the sheet has a method to find a row by school name
    row_number = sheet.find_row_by_string(spreadsheet_id=MASTER_SHEET_ID, 
                                          sheet_name=SCHOOL_INFO_TAB_NAME, 
                                          column_letter="C",
                                          search_string=school_name)
    
    if row_number is None:
        raise ValueError(f"School '{school_name}' not found in the sheet.")

    tab = SCHOOL_INFO_TAB_NAME
    row_data = sheet.read_cells(spreadsheet_id=MASTER_SHEET_ID, cell_list=[f"{tab}!{x}{row_number}" for x in school_data_columns.values()])
    
    return SchoolInfo(
        registration_date=row_data[0],
        school_name=row_data[1],
        street_address=row_data[2],
        city=row_data[3],
        state = row_data[4],
        zip_code = row_data[5],
        advisor_name=row_data[6],
        advisor_phone=row_data[7],
        advisor_email=row_data[8],
        head_delegate_name=row_data[9],
        head_delegate_phone=row_data[10],
        head_delegate_email=row_data[11],
        number_of_delegates=row_data[12],
        preferred_countries=[row_data[13], row_data[14], row_data[15], row_data[16], row_data[17]]
    )

financial_data_columns = {"school_name": "A",
                          "balance": "N",
                          "payments": "I",
                          "refunds": "L"}

def _to_float(value) -> float:
    """Converts a numeric Sheets value to a float, treating blanks as 0."""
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

    return float(cleaned)

def get_all_financial_information(sheet: SheetAPI, school_name: str | None = None) -> dict[str, dict[str, float]]:
    """
    Retrieves financial information for all schools from the Google Sheet finances tab.
    If school name is passed, returns only that school's financial information.
    """
    if school_name is None:
        # Read each column from row 2 down. read_cells() only returns the first
        # cell of each range, so it cannot be used for whole columns.
        columns = {
            field: sheet.get_column_data(
                MASTER_SHEET_ID, FINANCIAL_INFO_TAB_NAME, column_letter, 2
            )
            for field, column_letter in financial_data_columns.items()
        }
        financial_info = {}
        for index, raw_school_name in enumerate(columns["school_name"]):
            if raw_school_name is None or not str(raw_school_name).strip():
                continue
            name = str(raw_school_name).strip()
            financial_info[name] = {
                "Balance": _to_float(_column_value(columns, "balance", index)),
                "Payments": _to_float(_column_value(columns, "payments", index)),
                "Refunds": _to_float(_column_value(columns, "refunds", index)),
            }
        return financial_info
    else:
        # Fetch only the row for the specified school
        row_number = sheet.find_row_by_string(spreadsheet_id=MASTER_SHEET_ID, 
                                              sheet_name=FINANCIAL_INFO_TAB_NAME, 
                                              column_letter=financial_data_columns["school_name"],
                                              search_string=school_name)
        if row_number is None:
            raise ValueError(f"School '{school_name}' not found in the financial tab.")
        
        row_data = sheet.read_cells(spreadsheet_id=MASTER_SHEET_ID, cell_list=[f"{FINANCIAL_INFO_TAB_NAME}!{x}{row_number}" for x in financial_data_columns.values()])
        
        return {
            school_name: {
                "Balance": _to_float(row_data[1]),
                "Payments": _to_float(row_data[2]),
                "Refunds": _to_float(row_data[3])
            }
        }

def _column_value(columns: dict[str, list], field: str, index: int):
    """Returns a column's value at a row, or None when that column ended earlier."""
    values = columns[field]
    return values[index] if index < len(values) else None
