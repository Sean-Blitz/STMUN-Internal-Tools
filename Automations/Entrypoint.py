import sys
from pathlib import Path

# Locate the root 'Automations' directory relative to this script file
# main.py is in Automations/main_app/main.py, so parent.parent points to Automations/
AUTOMATIONS_DIR = Path(__file__).resolve().parent.parent

# Inject the path into sys.path if it isn't already present
if str(AUTOMATIONS_DIR) not in sys.path:
    sys.path.insert(0, str(AUTOMATIONS_DIR))
from SG_Automations import Assignments
from SG_Automations.Assignments import Display
from Infrastructure import TodoList
from SG_Automations import Awards
from SG_Automations import LoadSchoolsFromSheets
from Miscellaneous import Verification
from Finances_Automations import generate_new_invoices, move_invoices
Todo = TodoList()

def main():
    options = ["Assignments", "Awards", "Storage", "Finance", "Exit"]
    menu_action = Display.select_option_with_pointer(options, "Welcome to the SCVMUN Board Command Line Interface! Please select an option.", "SCVMUN CLI")

    if menu_action == "Assignments":
        options = ["Assign New Schools", "Load Schools from Sheets", "Add Delegates to a School", "Drop Delegates from a School"]
        action = Display.select_option_with_pointer(options, "Great! Select the specific option.", "SCVMUN CLI - Assignments Menu")
        if action == "Assign New Schools":
            Assignments.assign_new_schools()
        elif action == "Load Schools from Sheets":
            # Bulk-create schools + delegate hashes from the school sheet and each
            # school's delegate sheet. Previews every school before pushing.
            LoadSchoolsFromSheets.main()
        elif action == "Add Delegates to a School":
            Assignments.add_delegates()
        elif action == "Drop Delegates from a School":
            Assignments.drop_delegates()

    elif menu_action == "Awards":
        options = ["Generate all submitted awards", "View committee award submission status"]
        action = Display.select_option_with_pointer(options, "Great! Select the specific option.", "SCVMUN CLI - Awards Menu")

        if action == "Generate all submitted awards":
            Awards.generate_all_awards_by_committee()
            # Function to request awards, run script with the function's output to generate awards in Google Slides. Separate ST Delegates!
        elif action == "View committee award submission status":
            Awards.view_committee_award_submission_status()
            # Function to request awards, and display which committees have submitted awards and which have not.

    elif menu_action == "Storage":
        options = ["Check storage integrity"]
        action = Display.select_option_with_pointer(options, "Great! Select the specific option.", "SCVMUN CLI - Storage Menu")

        if action == "Check Storage Integrity":
            # Function to check if all data in distributed system is uniform and consistent. If not, display differences.
            Verification.verify_integrity_of_assignments()

    elif menu_action == "Finance":
        options = ["Generate new invoices", "Move invoices"]
        action = Display.select_option_with_pointer(options, "Great! Select the specific option.", "SCVMUN CLI - Finance Menu")

        if action == "Generate new invoices":
            generate_new_invoices()
        elif action == "Move invoices":
            move_invoices()

    elif menu_action == "Exit":
        Display.display("Exiting the SCVMUN CLI. Goodbye!")
        sys.exit()

    else:
        Display.display("Invalid option selected. Exiting.")
        sys.exit()

if __name__ == "__main__":
    main()