import base64
from email.message import EmailMessage
from .GoogleAPIsManager import GoogleAPIs
from googleapiclient.discovery import build
from ..utilities import retry_on_http_error

class GmailAPI(GoogleAPIs):
    def __init__(self, SCOPES = None, CREDENTIALS_FILE = None, TOKEN_FILE = None):
        if SCOPES is None:
            super().__init__(CREDENTIALS_FILE=CREDENTIALS_FILE, TOKEN_FILE=TOKEN_FILE)
            # As defined in the parent class, if Credentials or Token file is none, it will default to the standard locations.
        elif SCOPES is not None:
            super().__init__(SCOPES=SCOPES, CREDENTIALS_FILE=CREDENTIALS_FILE, TOKEN_FILE=TOKEN_FILE)
        else:
            raise ValueError("SCOPES must be a list of scopes or None.")
        creds = self.authenticate()
        self.service = build('gmail', 'v1', credentials=creds)

    @retry_on_http_error()
    def create_draft(self, to: str, subject: str, body: str, cc: str | None = None, bcc: str | None = None, html_body: str | None = None) -> dict:
        """
        Creates a Gmail draft and returns the Draft resource.

        `body` is the plain-text part. Pass `html_body` to also include a rich
        HTML part; clients that support HTML show it, others fall back to `body`.
        Use the returned draft's "id" with send_draft() to send it.
        """
        message = EmailMessage()
        message["To"] = to
        message["Subject"] = subject
        if cc:
            message["Cc"] = cc
        if bcc:
            message["Bcc"] = bcc
        message.set_content(body)
        if html_body:
            message.add_alternative(html_body, subtype="html")

        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        return self.service.users().drafts().create(
            userId="me", body={"message": {"raw": raw}}
        ).execute()

    @retry_on_http_error()
    def send_draft(self, draft_id: str) -> dict:
        """Sends an existing draft (which removes it from the drafts folder)."""
        return self.service.users().drafts().send(
            userId="me", body={"id": draft_id}
        ).execute()
