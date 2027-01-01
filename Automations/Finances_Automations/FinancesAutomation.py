#If the code outputs nothing, check if there are any emails in the Finances Automation label.
import random
import sys
from dataclasses import dataclass
from datetime import date
from enum import Enum
from pathlib import Path

if __name__ == "__main__":
    AUTOMATIONS_DIR = Path(__file__).resolve().parent.parent
    if str(AUTOMATIONS_DIR) not in sys.path:
        sys.path.insert(0, str(AUTOMATIONS_DIR))

from Infrastructure import MasterSheetManager
from Infrastructure import DriveAPI
from Infrastructure import SheetAPI
from Infrastructure import DocAPI
from Infrastructure import TodoList
from Infrastructure import DisplayClass
from Infrastructure.config import return_env_variable
from Infrastructure.invoiceManager import prepare_invoice, read_invoice_information, invoice_tab_exists
BASE_DIR = Path(__file__).resolve().parent
CREDENTIALS_FILE = str(BASE_DIR / "credentials.json")
TOKEN_FILE = str(BASE_DIR / "token.json")

CloudStorageAPI = DriveAPI(CREDENTIALS_FILE=CREDENTIALS_FILE, TOKEN_FILE=TOKEN_FILE)
Sheets = SheetAPI(CREDENTIALS_FILE=CREDENTIALS_FILE, TOKEN_FILE=TOKEN_FILE)
Document = DocAPI(CREDENTIALS_FILE=CREDENTIALS_FILE, TOKEN_FILE=TOKEN_FILE)
Todo = TodoList()
Display = DisplayClass()

# ----------------------- Controls -----------------------
EARLY_REGISTRATION_START_DATE = date.fromisoformat(return_env_variable("EARLY_REGISTRATION_START_DATE")) # type: ignore[assignment]
REGULAR_REGISTRATION_START_DATE = date.fromisoformat(return_env_variable("REGULAR_REGISTRATION_START_DATE")) # type: ignore[assignment]
LATE_REGISTRATION_START_DATE = date.fromisoformat(return_env_variable("LATE_REGISTRATION_START_DATE")) # type: ignore[assignment]
REGISTRATION_END_DATE = date.fromisoformat(return_env_variable("REGISTRATION_END_DATE")) # type: ignore[assignment]
table_name = "Form Response"
AttendingFolderID = return_env_variable("AttendingFolderID")
NotAttendingFolderID = return_env_variable("NotAttendingFolderID")
template1_independent = return_env_variable("template1_independent_invoice_ID")
template2_independent = return_env_variable("template2_independent_invoice_ID")
template3_independent = return_env_variable("template3_independent_invoice_ID")
template1_school = return_env_variable("template1_school_invoice_ID")
template2_school = return_env_variable("template2_school_invoice_ID")
template3_school = return_env_variable("template3_school_invoice_ID")
emailtemplate = return_env_variable("emailtemplateID")
emailfolderID = return_env_variable("emailfolderID")
YearText = return_env_variable("YearText")
# -------------------------------------------------------

class InvoiceFolderStatus(Enum):
    INVOICE_EXISTS = "invoice_exists"
    YEAR_FOLDER_WITHOUT_INVOICE = "year_folder_without_invoice"
    SCHOOL_FOLDER_WITHOUT_YEAR = "school_folder_without_year"
    SCHOOL_FOLDER_MISSING = "school_folder_missing"


@dataclass(frozen=True)
class InvoiceFolderCheck:
    status: InvoiceFolderStatus
    school_folder_id: str | None = None
    year_folder_id: str | None = None
    invoice_id: str | None = None

def statename(state):
    statetempstore = state
    stateabbreviation = {"Alabama": "AL","Alaska": "AK","Arizona": "AZ","Arkansas": "AR","California": "CA","Colorado": "CO","Connecticut": "CT","Delaware": "DE","Florida": "FL","Georgia": "GA",
        "Hawaii": "HI","Idaho": "ID","Illinois": "IL","Indiana": "IN","Iowa": "IA","Kansas": "KS","Kentucky": "KY","Louisiana": "LA","Maine": "ME","Maryland": "MD","Massachusetts": "MA","Michigan": "MI",
        "Minnesota": "MN","Mississippi": "MS","Missouri": "MO","Montana": "MT","Nebraska": "NE","Nevada": "NV","New Hampshire": "NH","New Jersey": "NJ","New Mexico": "NM","New York": "NY",
        "North Carolina": "NC","North Dakota": "ND","Ohio": "OH","Oklahoma": "OK","Oregon": "OR","Pennsylvania": "PA","Rhode Island": "RI","South Carolina": "SC","South Dakota": "SD","Tennessee": "TN","Texas": "TX","Utah": "UT",
        "Vermont": "VT","Virginia": "VA","Washington": "WA","West Virginia": "WV","Wisconsin": "WI","Wyoming": "WY","District of Columbia": "DC"}
    
    state = stateabbreviation.get(state)
    if state == None:
        Display.display("Not a US state in address. Manually check the invoice to edit address.")
        state = statetempstore
    return state

def confirm_invoice_not_already_made(school_name: str) -> InvoiceFolderCheck:
    """Confirms that the folder does not already exist in the Attending folder.
    If it does, checks if the invoice has already been generated. If invoice is generated, put invoice in To-Do List and inform user.
    """
    check_attending = CloudStorageAPI.find_subfolder_id(
        parent_folder_id=AttendingFolderID,
        search_string=school_name.replace("High School","").replace("School","").strip()
    )

    if check_attending != None: # folder already exists in Attending
        check_year_folder = CloudStorageAPI.find_subfolder_id(
            parent_folder_id=check_attending,
            search_string=YearText
        )
        if check_year_folder != None: # year folder already exists
            invoice_ID = CloudStorageAPI.find_sheet_id_by_name_contains(
                folder_id=check_year_folder,
                name_contains="Invoice")
            if invoice_ID:
                Todo.place_invoice_link_in_todolist(school_name, f"https://docs.google.com/spreadsheets/d/{invoice_ID}")
                Display.display(f"Invoice already exists for {school_name}. Link placed in To-Do List.")
                return InvoiceFolderCheck(
                    status=InvoiceFolderStatus.INVOICE_EXISTS,
                    school_folder_id=check_attending,
                    year_folder_id=check_year_folder,
                    invoice_id=invoice_ID,
                )
            else: # year folder exists but no invoice found
                Display.display(f"Folder for {school_name} already exists in Attending folder, but no invoice found in year folder.")
                return InvoiceFolderCheck(
                    status=InvoiceFolderStatus.YEAR_FOLDER_WITHOUT_INVOICE,
                    school_folder_id=check_attending,
                    year_folder_id=check_year_folder,
                )
        else: # year folder does not exist
            Display.display(f"Folder for {school_name} already exists in Attending folder, but no year folder found.")
            return InvoiceFolderCheck(
                status=InvoiceFolderStatus.SCHOOL_FOLDER_WITHOUT_YEAR,
                school_folder_id=check_attending,
            )
    return InvoiceFolderCheck(status=InvoiceFolderStatus.SCHOOL_FOLDER_MISSING)

def find_random_scvmun_folder(folder_id: str) -> dict | None:
    """Lists all subfolders of a folder and returns a random one with SCVMUN in its name."""
    subfolders = CloudStorageAPI.list_subfolders(folder_id)
    scvmun_folders = [folder for folder in subfolders if "SCVMUN" in folder["name"].upper()]
    if not scvmun_folders:
        return None

    return random.choice(scvmun_folders)

def normalize_city_state_zip(value) -> str:
    """Normalizes city, state, zip text for comparison."""
    return " ".join(str(value).replace(",", " ").lower().split())

def read_previous_invoice_info(invoice_ID: str) -> dict | None:
    """Reads the latest numbered invoice tab that has city, state, zip (C21)."""
    for invoice_number in [3, 2, 1]:
        if invoice_tab_exists(Sheets, invoice_ID, invoice_number):
            invoice_info = read_invoice_information(Sheets, invoice_ID, invoice_number)
            if invoice_info["city_state_zip"]:
                return invoice_info
    return None

def fuzzy_find_folder(school_name: str, city_state_zip: str | None = None) -> str | None:
    """Attempts to find a folder in the Not Attending folder that matches the school name using fuzzy matching."""
    from thefuzz import process

    not_attending_folders = CloudStorageAPI.get_subfolders_as_dict(NotAttendingFolderID)
    folder_names = list(not_attending_folders.keys())
    if not folder_names:
        raise ValueError("No folders found in Not Attending folder. Please check the folder structure.")

    match_name = school_name.replace("High School","").replace("School","").strip()
    match_folder_names = [name.replace("High School","").replace("School","").strip() for name in folder_names]

    fuzzy_dictionary = dict(zip(match_folder_names, folder_names))  # Map cleaned names back to original names

    best_match, score = process.extractOne(match_name, match_folder_names) # type: ignore

    if score >= 80:  # Adjust the threshold as needed
        Display.display(f"Fuzzy match found for {school_name}: {best_match} (Score: {score}). Checking contents...")
        best_match_ID = not_attending_folders[fuzzy_dictionary[best_match]]
        # Now going into the folder to check if it contains the correct information
        any_year_folder = find_random_scvmun_folder(best_match_ID)
        if any_year_folder is None:
            Display.display(f"No SCVMUN folder found in {fuzzy_dictionary[best_match]} for {school_name}. Please check manually.")
            return None
        Display.display(f"Checking previous folder: {any_year_folder['name']}.")
        invoice_ID = CloudStorageAPI.find_sheet_id_by_name_contains(
            folder_id=any_year_folder["id"],
            name_contains="Invoice")
        if invoice_ID is None:
            Display.display(f"No previous invoice found in {any_year_folder['name']} for {school_name}. Please check manually.")
            return None
        Display.display(f"Checking previous invoice: https://docs.google.com/spreadsheets/d/{invoice_ID}")
        previous_invoice_info = read_previous_invoice_info(invoice_ID)
        if previous_invoice_info is None:
            Display.display(f"No city, state, zip (C21) found in the previous invoice for {school_name}. Cannot confirm this is the same school; please check manually.")
            return None

        previous_city_state_zip = str(previous_invoice_info["city_state_zip"]).strip()
        Display.display(f"Previous invoice is for {previous_invoice_info['school_name']} with city, state, zip: {previous_city_state_zip}.")
        if city_state_zip is not None:
            if normalize_city_state_zip(previous_city_state_zip) != normalize_city_state_zip(city_state_zip):
                Display.display(f"City, state, zip in the previous invoice ({previous_city_state_zip}) does not match the current registration ({city_state_zip}). Not assuming this is the same school; please check manually.")
                return None
            Display.display(f"Assumption: {fuzzy_dictionary[best_match]} is the same school as {school_name}, based on matching city, state, zip (C21) in the previous invoice: {previous_city_state_zip}. Please verify.")
        else:
            Display.display(f"Assumption: {fuzzy_dictionary[best_match]} is the same school as {school_name}, based on the available city, state, zip (C21) in the previous invoice: {previous_city_state_zip}. Current registration city, state, zip was not provided for comparison. Please verify.")
        return best_match_ID
    else:
        Display.display(f"No suitable fuzzy match found for {school_name}.")
        return None

def folderfinding(sName, attending_ID = None, city_state_zip = None) -> str | None:
    yearfolder = None

    if attending_ID is not None:
        yearfolder = CloudStorageAPI.create_drive_folder(
            name=YearText,
            mime_type='application/vnd.google-apps.folder',
            parent_id=attending_ID
        )
        return yearfolder
    findfolder = CloudStorageAPI.find_subfolder_id(
            parent_folder_id= NotAttendingFolderID,
            search_string= sName.replace("High School","").replace("School","").strip()
        )
    if findfolder is None: # attempts to fuzzy find
        findfolder = fuzzy_find_folder(sName, city_state_zip)

    if findfolder != None: # folder already exists in Not Attending
        movedfolder = CloudStorageAPI.move_drive_folder(
            folder_id=findfolder,
            new_parent_folder_id= AttendingFolderID
        )
        CloudStorageAPI.rename_drive_folder(
            folder_id=movedfolder,
            new_name=sName
        )
        Display.display("Folder moved and renamed successfully. Check name regardless.")
        yearfolder = CloudStorageAPI.create_drive_folder(
            name=YearText,
            mime_type='application/vnd.google-apps.folder',
            parent_id=movedfolder
        )

    elif findfolder == None: # folder does not exist in Not Attending
        createdfolder = CloudStorageAPI.create_drive_folder(
            name= sName,
            mime_type='application/vnd.google-apps.folder',
            parent_id=AttendingFolderID
        )
        Display.display("Folder created successfully. Check name regardless.")
        yearfolder = CloudStorageAPI.create_drive_folder(
            name=YearText, 
            mime_type='application/vnd.google-apps.folder',
            parent_id=createdfolder
        )
    else:
        Display.display("Error in finding folder.")
        tryagain = Display.take_text_input("Try again? y/n").lower().strip()
        while not tryagain in ["y", "n"]:
            tryagain = Display.take_text_input("Invalid input. Try again? y/n").lower().strip()
        if tryagain == "y":
            folderfinding(sName, city_state_zip=city_state_zip)
        else:            
            Display.display("Process cancelled.")
            raise RuntimeError("Folder lookup cancelled by user.")
    
    return yearfolder

def keepgoing():
    keepgoing = Display.take_text_input("Share? y/n")
    while not keepgoing in ["y", "n"]:
        keepgoing = Display.take_text_input("Invalid input. Continue? y/n")
    if keepgoing != "y":
        Display.display("Process cancelled.")
        raise RuntimeError("Invoice processing cancelled by user before sharing.")

def generate_new_invoices():
    schools_requiring_invoices: list[str] = Todo.find_all_schools_requiring_invoice()

    for school in schools_requiring_invoices:

        try:
            school_info = MasterSheetManager.get_school_information(Sheets, school)
        except ValueError as e:
            Display.display(f"Error occurred while fetching school information: {e}")
            continue
        # Invoices use the state abbreviation, as the pre-migration flow did.
        school_info.state = statename(school_info.state)
        school_info.city_state_zip = f"{school_info.city}, {school_info.state} {school_info.zip_code}"

        print(f"Processing school: {school_info.school_name}. Delegate count: {school_info.number_of_delegates}.")
        independent = input("Independent registration? y/n. Exit to stop.").lower().strip()
        if independent == "exit":
            Display.display("Process cancelled.")
            continue
        while not independent in ["y", "n", "exit"]:
            independent = Display.take_text_input("Invalid input. Independent registration? y/n. Exit to stop.")
        if independent == "exit":
            Display.display("Process cancelled for this school.")
            continue

        folder_check = confirm_invoice_not_already_made(school_info.school_name)
        if folder_check.status is InvoiceFolderStatus.INVOICE_EXISTS:
            continue
        elif folder_check.status is InvoiceFolderStatus.SCHOOL_FOLDER_MISSING:
            yearfolder = folderfinding(school_info.school_name, city_state_zip=school_info.city_state_zip)
        elif folder_check.status is InvoiceFolderStatus.YEAR_FOLDER_WITHOUT_INVOICE:
            assert folder_check.year_folder_id is not None
            yearfolder = folder_check.year_folder_id
        elif folder_check.status is InvoiceFolderStatus.SCHOOL_FOLDER_WITHOUT_YEAR:
            assert folder_check.school_folder_id is not None
            yearfolder = folderfinding(school_info.school_name, attending_ID=folder_check.school_folder_id)

        CreateInvoice = lambda templateID, independent: CloudStorageAPI.copy_drive_file(
                    file_id=templateID,
                    destination_folder_id=yearfolder,
                    new_name=f"Invoice - {school_info.school_name}" + (" - Independent" if independent == "y" else ""))

        registration_date = school_info.registration_date.date()
        if registration_date < EARLY_REGISTRATION_START_DATE:
            raise ValueError(f"Registration date {school_info.registration_date} is before the early registration period. Check environment configurations!")
        elif registration_date < REGULAR_REGISTRATION_START_DATE:
            newInvoice = CreateInvoice(template1_independent if independent == "y" else template1_school, independent)
            invoiceNumber = 1
        elif registration_date < LATE_REGISTRATION_START_DATE:
            newInvoice = CreateInvoice(template2_independent if independent == "y" else template2_school, independent)
            invoiceNumber = 2
        elif registration_date <= REGISTRATION_END_DATE:
            newInvoice = CreateInvoice(template3_independent if independent == "y" else template3_school, independent)
            invoiceNumber = 3
        else:
            Display.display("Today's date error for delegate fee.")
            raise ValueError(f"No invoice period for date {school_info.registration_date}. Check environment configurations!")

        prepare_invoice(
            Sheets,
            newInvoice,
            invoiceNumber,
            school_name=school_info.school_name,
            advisor_name=school_info.advisor_name,
            advisor_email=school_info.advisor_email,
            advisor_phone=school_info.advisor_phone,
            school_address=school_info.street_address,
            city_state_zip=school_info.city_state_zip,
            delegate_count=school_info.number_of_delegates,
        )

        sheeturl = "https://docs.google.com/spreadsheets/d/" + newInvoice
        Display.display(sheeturl)
        try:
            Todo.place_invoice_link_in_todolist(school_info.school_name, sheeturl)
        except Exception as e:
            Display.display(f"Error placing invoice link in todo list: {e}")

        docID = CloudStorageAPI.copy_drive_file(
            file_id=emailtemplate,
            destination_folder_id=emailfolderID,
            new_name=f"{school_info.school_name} Email"
        )

        Document.fill_doc_placeholders(document_id=docID,aEmail = school_info.advisor_email,schoolName = school_info.school_name,sheeturl = sheeturl, headDelegateEmail = school_info.head_delegate_email)

        Display.display("Email draft created.")
        keepgoing()
        CloudStorageAPI.share_doc_with_user(document_id=docID,email="sg@scvmun.com",role="writer")

        Display.display("Shared.")
        Display.display("https://docs.google.com/document/d/" + docID)

if __name__ == "__main__":
    generate_new_invoices()
