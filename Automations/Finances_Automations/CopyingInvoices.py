import os
import sys
from dotenv import load_dotenv; load_dotenv()
from pathlib import Path
if __name__ == "__main__":
    AUTOMATIONS_DIR = Path(__file__).resolve().parent.parent
    if str(AUTOMATIONS_DIR) not in sys.path:
        sys.path.insert(0, str(AUTOMATIONS_DIR))
from Infrastructure import DriveAPI; CloudStorageAPI = DriveAPI()
from Infrastructure import SheetAPI; Sheets = SheetAPI()
from Infrastructure import DisplayClass; Display = DisplayClass()
from Infrastructure.invoiceManager import (FINAL_INVOICE_TAB, final_invoice_exists,
    finalize_invoice, invoice_tab_exists, invoice_tab_name, rollover_invoice)

#--------------------- Controls ------------------------
AttendingFolderID = os.getenv("AttendingFolderID")  
YearText = os.getenv("YearText")
fullyPaidInvoiceFolderID = os.getenv("fullyPaidInvoiceFolderID")
partiallyPaidInvoiceFolderID = os.getenv("partiallyPaidInvoiceFolderID")
unpaidInvoiceFolderID = os.getenv("unpaidInvoiceFolderID")
if fullyPaidInvoiceFolderID is None or partiallyPaidInvoiceFolderID is None or unpaidInvoiceFolderID is None:
    raise EnvironmentError("One or more of the folder IDs for final invoices (fullyPaidInvoiceFolderID, partiallyPaidInvoiceFolderID, unpaidInvoiceFolderID) are not set in the environment variables. Please set them in your .env file.")
#-------------------------------------------------------

def inputcheck(input_text, valid):
    input_text = input_text.strip().lower()
    while input_text not in valid:
        input_text = Display.take_text_input("Invalid input. " + "Continue? y/n").strip().lower()
    return input_text

def move_invoices():
    Final = inputcheck(Display.take_text_input("Are you copying to final invoices? y/n"), ["y", "n"])

    FolderIDs = CloudStorageAPI.get_subfolders_as_dict(AttendingFolderID)
    names = list(FolderIDs.keys())
    toeditsheets = {}
    paidschoolsheets = {}

    # original function assumed school name always exists
    # the new function should prevent any possible keyerror
    def find_year_folder_id(school_name): 
        if school_name not in FolderIDs:
            Display.display(f"School folder not found: {school_name}")
            return None

        yearfolder = CloudStorageAPI.find_subfolder_id(FolderIDs[school_name], YearText)

        if yearfolder is None:
            Display.display(f"Year folder not found for {school_name}. Please check the folder structure.")

        return yearfolder

    def display_sheets_needing_edits():
        Display.display("You should manually edit these sheets due to partial payment/decisions you need to make:")
        for school_name, sheet_id in toeditsheets.items():
            Display.display(f"{school_name} - https://docs.google.com/spreadsheets/d/{sheet_id}")

    if Final == "n":
        try:
            From = int(Display.take_text_input("Copying from which invoice? (1 or 2)"))
            To = int(Display.take_text_input("Copying to which invoice? (2 or 3)"))
        except ValueError:
            Display.display("Input error: invoice numbers must be whole numbers.")
            sys.exit()
        if From == To or From < 1 or From > 2 or To < 2 or To > 3:
            Display.display ("Input error.")
            sys.exit()

        cont = Display.take_text_input(f"The pre-condition for this is that Invoice {From} tabs are created for all schools. Ensure this and press y to continue. Continue? y/n")
        if cont.strip().lower() != "y":
            Display.display("Exiting...")
            sys.exit()
        for school_name in names:
            yearfolder = find_year_folder_id(school_name)
            if yearfolder is None:
                continue

            if inputcheck(Display.take_text_input(f"Processing {school_name}... Continue? y/n"), ["y", "n"]) == "n":
                continue
            fromsheetID = CloudStorageAPI.find_sheet_id_by_name_contains(yearfolder, f"Invoice - {school_name}")
            if fromsheetID is None:
                Display.display(f"Could not find source sheet for {school_name}.")
                continue

            from_tab = invoice_tab_name(From)
            to_tab = invoice_tab_name(To)
            if not invoice_tab_exists(Sheets, fromsheetID, From):
                Display.display(f"{school_name}: skipped because {from_tab} is missing. Added to the manual-edit list.")
                toeditsheets[school_name] = fromsheetID
                continue
            if invoice_tab_exists(Sheets, fromsheetID, To):
                Display.display(f"{school_name}: skipped because {to_tab} already exists. Added to the manual-edit list.")
                continue

            try:
                financials = rollover_invoice(Sheets, fromsheetID, From, To)
                payments, balance = financials["payments"], financials["balance"]
            except Exception as e:
                Display.display(f"Error rolling over {from_tab} to {to_tab} for {school_name}: {e}")
                Display.display(f"Skipping {school_name}; check that {from_tab} exists and its amounts are numeric.")
                continue

            if payments != 0 and balance != 0: #partially paid.
                toeditsheets[school_name] = fromsheetID
            elif payments != 0 and balance == 0: #fully paid
                paidschoolsheets[school_name] = fromsheetID
            Display.display(f"Here is the invoice: https://docs.google.com/spreadsheets/d/{fromsheetID}")


        display_sheets_needing_edits()

        Display.display() #for readability
        Display.display("These schools have paid in full:")
        for school_name, sheet_id in paidschoolsheets.items():
            Display.display(f"{school_name} - {sheet_id}")

    elif Final == "y":
        cont = Display.take_text_input(f"The pre-condition for this is that {invoice_tab_name(3)} is created for all schools. Ensure this and press y to continue. Continue? y/n").strip().lower()
        if cont == "y":
            Display.display("Continuing...")
        else:
            Display.display("Exiting...")
            sys.exit()
        for school_name in names:
            if school_name == "Santa Teresa High School":
                continue
            yearfolder = find_year_folder_id(school_name)
            if yearfolder is None: continue
            Display.display(f"Processing final invoice for {school_name}...")

            fromsheetID = CloudStorageAPI.find_sheet_id_by_name_contains(yearfolder, f"Invoice - {school_name}")
            if fromsheetID is None:
                Display.display(f"Could not find source sheet for {school_name}.")
                continue

            if not invoice_tab_exists(Sheets, fromsheetID, 3) or final_invoice_exists(Sheets, fromsheetID):
                Display.display(f"{school_name}: skipped because {invoice_tab_name(3)} is missing or {FINAL_INVOICE_TAB} already exists. Added to the manual-edit list.")
                toeditsheets[school_name] = fromsheetID
                continue

            try:
                financials = finalize_invoice(Sheets, fromsheetID)
                payments, balance = financials["payments"], financials["balance"]
            except Exception as e:
                Display.display(f"Error creating {FINAL_INVOICE_TAB} for {school_name}: {e}")
                Display.display(f"Skipping {school_name}; check that {invoice_tab_name(3)} exists.")
                continue

            if payments != 0 and balance == 0:
                CloudStorageAPI.copy_drive_file(fromsheetID, fullyPaidInvoiceFolderID, f"{FINAL_INVOICE_TAB} - {school_name}")
                Display.display("Paid")
            elif payments != 0 and balance != 0:
                CloudStorageAPI.copy_drive_file(fromsheetID, partiallyPaidInvoiceFolderID, f"{FINAL_INVOICE_TAB} - {school_name}")
                Display.display("Partially Paid")
            elif payments == 0 and balance >= 0:
                CloudStorageAPI.copy_drive_file(fromsheetID, unpaidInvoiceFolderID, f"{FINAL_INVOICE_TAB} - {school_name}")
                Display.display("Unpaid")

        display_sheets_needing_edits()

if __name__ == "__main__":
    move_invoices()