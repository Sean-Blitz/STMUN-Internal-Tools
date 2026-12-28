# STMUN-Internal-Tools

## Overview
**Status: still a collection of scripts, will rewrite after SCVMUN LVI**

Hello! Welcome to the STMUN Backend Code repository. The files here are designed to help us run the conference and manage our club day-to-day.
They are sorted into folders based on who uses it, which contain programs inside. Below is a list of features included in this codebase.

### <ins>Finance</ins>
***FinancesAutomation:*** a script for generating invoices. Auto-detects schools missing an invoice through the To-Do List, creates an invoice for them, fills out the To-Do List for you, and makes an email draft for you to share with the SG.\
***CopyingInvoices:*** designed to help you migrate sheet invoices into a new tab and auto-updates values if not paid. The system will ask you to handle some trickier cases. Remember to manually adjust schools that have been given extensions.

### <ins>Public Relations</ins>
***Badges:*** takes from our database system of assignments (currently Airtable, will migrate soon) and fills out pre-designed Google Slides templates for each school.\
***Placards:*** same pattern as Badges, except this time for batch printing placards.

### <ins>Secretary General</ins>
Note: these scripts should be accessed through Entrypoint.py inside the SG_Automations folder.

***Assignments:*** A walk-through process where you give a selected school assignments, with suggestions based on the school's wishes and past performance. Finishes with automatic syncing to our remote systems and integrity checks, including with MUNSTer, Airtable, and the Sheets.\
***Awards:*** Takes the stored awards information from MUNSTer and fills out pre-designed Google Slides with appropriate committee name, award name, and delegate name.

### <ins>Individual Sheets</ins>
***Mappings:*** A script to be run through cron tab or another scheduler at least once a day, which auto-generates and updates individual sheets for every member in the club using the Attendance/Points sheet as reference. This sheet contains per-conference points, attendance, and club financial information. All sheets will be in the same folder based off a template in that folder.\
### <ins>Miscellaneous</ins>
***BulkMailMerge:*** Using a Google Docs email template and a Google Sheet where top row is placeholder text (must match Google Docs placeholders exactly), makes HTML emails for all recipients listed in the Sheet. Send after manual review or batch send all.\
***Verification:*** Verifies that all financial data and assignments are aligned for schools in Airtable, the Sheets, and Rosters + Invoices. All non-aligned information is displayed clearly at the end.

## Structure of files
`````
STMUN-Backend-Code
|-- Finances Automations
   |-- CopyingInvoices.py
   |-- FinancesAutomation.py
   |-- InvoiceFinalData.py
   |-- .env
|-- PR Automations
   |-- Badges.py
   |-- CopyPlacards.py
|-- SG Automations
   |-- Entrypoint.py
   |-- Assignments.py
   |-- Assignments_Sheets_Adapter.py
   |-- AssignmentsFunctions.py
   |-- generateSuggestions.py
   |-- RosterConnector.py
   |-- ServerRequests.py
   |-- .env
   |-- Individual_Sheets
      |-- .env
      |-- mappings.py
      |-- IndividualSheets.py
|-- Infrastructure
   |-- Airtable
      |-- AirtableAPIManager.py
      |-- .env
   |-- CSV
      |-- CSVManager.py
   |-- Display
      |-- DisplayManager.py
   |-- GoogleAPIs
      |-- AppScriptAPIManager.py
      |-- DocsAPIManager.py
      |-- DriveAPIManager.py
      |-- GmailAPIManager.py
      |-- GoogleAPIsManager.py
      |-- SheetsAPIManager.py
      |-- SlidesAPIManager.py
      |-- credentials.json
      |-- tokens.json
   |-- todolistManager.py
   |-- utilities.py
|-- Individual_Sheets
   |-- cron.log
   |-- mappings.py
|-- Miscellaneous
   |-- BulkMailMerge.py
   |-- Verification.py
`````
## Setup
Our automations heavily relies on Google APIs. This relies on **credentials.json** and temporary **token.json** files for now, which will be solved later due to their unreliability.

**Here is my recommended setup process:**
1. Download Github Desktop (search it up and get it from Github).
2. Go to the Github page for this repository. If you already see this on Github, you are already on it.
3. Click the Clone button on the top right (green button), and select Github Desktop. It should now automatically create a Github folder and download the files onto your computer.
4. Now go into Automations/Infrastructure/GoogleAPIs and place the credentials.json file there.
   - If you wish for Finances to use a different account, place that account's credentials.json into Finances_Automations
5. Copy .env.example into a file named .env inside every folder where .env.example exists. Fill out all information as instructed.

Now you can develop and run all scripts using a Python Interpreter. 

## Contributing
*This section is only for those with technical experience.*

The Internal Tools repository follows a strict separation-of-concerns pattern. Here's a run-down:
- Folders inside Infrastructure contains vendor-specific logic, mainly used to handle API calls.
- Files directly inside Infrastructure are aware of our tool structures (i.e. how our invoices are formatted) and act as a "translation layer".
- Script files handle orchestration.
- Other Python files contain deeper business logic and algorithms, such as choosing assignments to suggest.

For now, this is a collection of scripts, so all commits to main will be reflected on every machine that runs "git pull".


*Note: much of the above README is subject to change. This repository is slated to be rewritten heavily.*