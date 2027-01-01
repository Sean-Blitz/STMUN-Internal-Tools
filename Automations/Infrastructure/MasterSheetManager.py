import os
from GoogleAPIs.SheetsAPIManager import SheetAPI
from pathlib import Path
from dotenv import load_dotenv
from ..Domain.Schools import SchoolInfo

env_path = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=env_path / ".env")

MASTER_SHEET_ID = os.environ["REGISTRATION_SHEET_ID"]
SCHOOL_INFO_TAB_NAME = os.environ["SCHOOL_INFO_TAB_NAME"]

# For your convenience, this is a mapping of the columns in the Google Sheet.
data_columns = {"A": "registration_date",
                "C": "school_name", 
                "D": "street_address", 
                "E": "city", 
                "F": "state",
                "G": "zip_code",
                "I": "advisor_name",
                "J": "advisor_phone",
                "K": "advisor_email",
                "M": "head_delegate_name",
                "N": "head_delegate_phone",
                "O": "head_delegate_email",
                "Q": "number_of_delegates",
                "S": "first_preferred_country",
                "T": "second_preferred_country",
                "U": "third_preferred_country",
                "V": "fourth_preferred_country",
                "W": "fifth_preferred_country",}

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
    row_data = sheet.read_cells(spreadsheet_id=MASTER_SHEET_ID, cell_list=[f"{tab}!{x}{row_number}" for x in data_columns.keys()])
    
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