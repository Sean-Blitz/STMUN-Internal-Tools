import os
import json
import time
import requests
from urllib.parse import quote
from dotenv import load_dotenv

from SG_Automations.DataManager import SchoolDelegates
from Infrastructure import DisplayClass
load_dotenv()
Display = DisplayClass()

"""Talk to the SCVMUN API's admin routes.

Needs `requests`; everything else is the standard library.

Authentication: POST /api/auth/login with `Authorization: Bearer $ADMIN_API_KEY`
returns a short-lived session token, which is then sent as a Bearer token to the
admin routes. No browser / Turnstile step is involved.
"""

BASE_URL = "https://scvmun.esuhsd.org" # deployment root, no trailing slash
# Long-lived admin API key from .env; the server exchanges it for a session token.
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY")
TIMEOUT = 30 # In seconds
LOGIN_PATH = "/api/auth/login"


class ServerAuthError(RuntimeError):
    """Raised when the admin API key is missing or rejected."""


def _error_text(response):
    """The API's own {"message": ...} when it sent JSON, else a trimmed body."""
    try:
        body = json.loads(response.text)
    except ValueError:
        return (response.text or "<empty response>").strip()[:200]
    if isinstance(body, dict) and "message" in body:
        return body["message"]
    return (response.text or "").strip()[:200]


def login_as_admin(api_key=None, base_url=BASE_URL, timeout=TIMEOUT):
    """Exchange the admin API key for a session bearer token."""
    api_key = (api_key if api_key is not None else ADMIN_API_KEY) or ""
    api_key = api_key.strip()
    if not api_key:
        raise ServerAuthError(
            "ADMIN_API_KEY is not set. Add it to .env (see .env.example)."
        )

    login = requests.post(
        f"{base_url.rstrip('/')}{LOGIN_PATH}",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=timeout,
    )
    if login.status_code != 200:
        raise ServerAuthError(
            f"Login failed ({login.status_code}): {_error_text(login)}"
        )

    token = (login.json() or {}).get("token")
    if not token:
        raise ServerAuthError("Login succeeded but the response contained no token.")
    return token


def get_awards(base_url=BASE_URL, timeout=TIMEOUT):
    """Log in as the admin and return every stored award.

    Returns a list of ``{"committee": str, "country": str, "award": str}``, already in the
    API's order: committees alphabetically, countries alphabetically within a committee.

    Raises RuntimeError with the server's message on a non-200, so a script can print it.
    """
    base = base_url.rstrip("/")

    # 1. The admin routes need a bearer token, so log in first.
    token = login_as_admin(None, base_url, timeout)
    # 2. Read the report.
    response = requests.get(
        f"{base}/api/admin/awards",
        headers={"Authorization": f"Bearer {token}"},
        timeout=timeout,
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"GET /api/admin/awards failed ({response.status_code}): {_error_text(response)}"
        )

    # 3. Format: {committees: [{committee, awards: [{country, award}]}]}
    return json.loads(response.text)["committees"]

SCHOOLS_PATH = "/api/admin/schools"
HASHES_PATH = "/api/admin/hashes"
COMMITTEES_PATH = "/api/admin/committees"
# The admin API rate-limits requests, so space out the per-school lookups.
REQUEST_DELAY = 2.0

def _admin_headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

def _post_admin(path, payload, token, base_url=BASE_URL, timeout=TIMEOUT):
    """POST a JSON payload to an admin route and return the decoded response."""
    response = requests.post(
        f"{base_url.rstrip('/')}{path}",
        json=payload,
        headers=_admin_headers(token),
        timeout=timeout,
    )
    if response.status_code not in (200, 201):
        raise RuntimeError(f"POST {path} failed ({response.status_code}): {_error_text(response)}")
    return response.json()

def _school_request_payload(SchoolInfo) -> dict:
    """Build the POST /api/admin/schools payload from the registration data."""
    fields = {
        "school_name": getattr(SchoolInfo, "schoolname", None),
        "school_address": getattr(SchoolInfo, "school_address", None),
        "city": getattr(SchoolInfo, "city", None),
        "state": getattr(SchoolInfo, "state", None),
        "zip_code": getattr(SchoolInfo, "zip_code", None),
        "advisor_name": getattr(SchoolInfo, "advisor_name", None),
        "advisor_phone": getattr(SchoolInfo, "advisor_phone", None),
        "advisor_email": getattr(SchoolInfo, "advisor_email", None),
        "head_delegate_name": getattr(SchoolInfo, "head_del_name", None),
        "head_delegate_email": getattr(SchoolInfo, "head_del_email", None),
        "head_delegate_phone": getattr(SchoolInfo, "head_del_phone", None),
    }
    missing = [name for name, value in fields.items() if value is None or str(value).strip() == ""]
    if missing:
        raise RuntimeError("Missing required school field(s): " + ", ".join(missing))

    payload = {name: str(value).strip() for name, value in fields.items()}
    payload["payment_status"] = getattr(SchoolInfo, "payment_status", None) or "unpaid"
    payload["invoiceURL"] = getattr(SchoolInfo, "invoice_url", None) # type: ignore[assignment]
    return payload

def _final_assignments_payload(Delegates: SchoolDelegates) -> dict[str, list[str]]:
    """The server wants {display_label: [committee, country]}."""
    return {
        str(number): [Delegates.committee[number], Delegates.country[number]]
        for number in Delegates.number
    }

def _hashes_to_dict(payload):
    """Normalize a HashListResponse to {delegate_label: hash}, or return the raw payload."""
    if not isinstance(payload, dict):
        return payload

    entries = payload.get("hashes")
    if entries is None:
        return payload.get("data", payload)  # legacy shape
    if not isinstance(entries, list):
        return entries

    label_keys = ("delegate", "delegate_number", "name", "label", "key", "id", "account_id", "index")
    value_keys = ("hash", "access_code", "value")
    result = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        label = next((entry[key] for key in label_keys if entry.get(key) is not None), None)
        value = next((entry[key] for key in value_keys if entry.get(key) is not None), None)
        if label is not None and value is not None:
            result[str(label)] = value
    return result if result else entries

def create_school(SchoolInfo, token, base_url=BASE_URL, timeout=TIMEOUT) -> dict:
    """POST /api/admin/schools and return the SchoolEntry (includes advisor_hash)."""
    return _post_admin(SCHOOLS_PATH, _school_request_payload(SchoolInfo), token, base_url, timeout)

def create_delegate_hashes(SchoolInfo, Delegates: SchoolDelegates, token, base_url=BASE_URL, timeout=TIMEOUT) -> dict:
    """POST /api/admin/hashes for the delegates of an existing school."""
    payload = {
        "school_name": getattr(SchoolInfo, "schoolname", None),
        "finalAssignments": _final_assignments_payload(Delegates),
    }
    return _post_admin(HASHES_PATH, payload, token, base_url, timeout)

class ServerSession:
    def __init__(self, base_url=BASE_URL, timeout=TIMEOUT):
        self.base_url = base_url
        self.timeout = timeout
        self.token = login_as_admin(None, base_url, timeout)
        # Populated by create_school_and_request_hashes() from the SchoolEntry the
        # server returns; consumed by the roster email draft ({{HASH}} placeholder).
        self.last_advisor_hash = None
        self.last_school = None

    def create_school_and_request_hashes(self, SchoolInfo, Delegates: SchoolDelegates, base_url=BASE_URL, timeout=TIMEOUT,
                                        payment_status=None, invoice_url=None):
        """
        Log in, create the school + advisor account, then mint hashes for its delegates.

        Pass `payment_status` / `invoice_url` to skip the interactive prompts (used by
        bulk loaders that already read those values from a sheet); leave them as None
        to be asked.

        Returns {delegate_label: hash} on success, or None if the server call failed.
        The created SchoolEntry's advisor hash is kept on the session as
        ``last_advisor_hash`` (and the whole entry as ``last_school``).
        """
        self.last_advisor_hash = None
        self.last_school = None
        try:
            if payment_status is None:
                payment_status = (
                    Display.typing_with_pre_fill("Payment status:", "partially paid") or ""
                ).strip() or "partially paid"
            SchoolInfo.payment_status = payment_status

            if invoice_url is None:
                invoice_url = (
                    Display.typing_with_pre_fill("Invoice URL (optional):", "") or ""
                ).strip() or None
            SchoolInfo.invoice_url = invoice_url

            school = create_school(SchoolInfo, self.token, base_url, timeout)
            self.last_school = school

            advisor_hash = school.get("advisor_hash")
            self.last_advisor_hash = advisor_hash
            if advisor_hash:
                Display.display(f"School created. Advisor hash: {advisor_hash}")
            else:
                Display.display(
                    f"School created (id={school.get('id')}, name={school.get('name')}). "
                    "No advisor hash returned."
                )

            hashes_payload = create_delegate_hashes(SchoolInfo, Delegates, self.token, base_url, timeout)
            return _hashes_to_dict(hashes_payload)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            Display.display("Error: No server response. Check that the server is running and reachable.")
            return None
        except requests.exceptions.RequestException as e:
            Display.display(f"Error communicating with server: {e}")
            return None
        except RuntimeError as e:
            Display.display(f"Server error: {e}")
            return None

    def request_hashes_for_new_delegates(self, SchoolInfo, Delegates: SchoolDelegates, base_url=BASE_URL, timeout=TIMEOUT):
        """
        Log in and mint hashes for delegates added to an existing school.

        Returns {delegate_label: hash} on success, or None if the server call failed.
        """
        try:
            hashes_payload = create_delegate_hashes(SchoolInfo, Delegates, self.token, base_url, timeout)
            return _hashes_to_dict(hashes_payload)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            Display.display("Error: No server response. Check that the server is running and reachable.")
            return None
        except requests.exceptions.RequestException as e:
            Display.display(f"Error communicating with server: {e}")
            return None
        except RuntimeError as e:
            Display.display(f"Server error: {e}")
            return None

    def delete_committee_delegate(self, committee_name, account_id, country, base_url=BASE_URL, timeout=TIMEOUT):
        """
        Remove one committee delegate. If `token` is not given, log in first.

        Calls DELETE /api/admin/committees/{committee_name}/delegates/{account_id}
        with confirm set to the delegate's current country. Returns the
        DelegateRemovedResponse dict, or None on failure.
        """

        try:
            account_id = int(account_id)
        except (TypeError, ValueError):
            Display.display(f"Invalid account ID for {committee_name}/{country}: {account_id!r}")
            return None

        try:
            response = requests.delete(
                f"{base_url.rstrip('/')}{COMMITTEES_PATH}/{quote(committee_name, safe='')}/delegates/{account_id}",
                params={"confirm": country},
                headers=_admin_headers(self.token),
                timeout=timeout,
            )
            if response.status_code != 200:
                Display.display(f"Could not delete delegate ({response.status_code}): {_error_text(response)}")
                return None
            return response.json()
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            Display.display("Error: No server response. Check that the server is running and reachable.")
            return None
        except requests.exceptions.RequestException as e:
            Display.display(f"Error communicating with server: {e}")
            return None
    
    @staticmethod    
    def _parse_assignment(assignment):
        """'France (DISEC)' -> ('France', 'DISEC')."""
        if "(" not in assignment or not assignment.rstrip().endswith(")"):
            raise ValueError(f"Expected 'Country (Committee)', got {assignment!r}")
        country, committee = assignment.rsplit(" (", 1)
        return country.strip(), committee[:-1].strip()

    def get_committee_detail(self, committee_name, base_url=BASE_URL, timeout=TIMEOUT) -> dict:
        """GET /api/admin/committees/{committee_name}; returns CommitteeDetailResponse."""
        response = requests.get(
            f"{base_url.rstrip('/')}{COMMITTEES_PATH}/{quote(committee_name, safe='')}",
            headers=_admin_headers(self.token),
            timeout=timeout,
        )
        if response.status_code != 200:
            raise RuntimeError(
                f"GET /api/admin/committees/{committee_name} failed ({response.status_code}): {_error_text(response)}"
            )
        return response.json()

    def drop_delegates_for_school(self, school_name, delegates_to_drop, base_url=BASE_URL, timeout=TIMEOUT):
        """
        Resolve each 'Country (Committee)' assignment to a server delegate and delete it.

        All committee lookups and delegate matches are resolved before the first DELETE,
        so a bad assignment cannot delete half the list. Returns the list of
        DelegateRemovedResponse dicts, or None if anything could not be resolved/deleted.
        """

        committee_cache = {}
        used_account_ids = set()
        resolved = []

        for assignment in delegates_to_drop:
            try:
                country, committee = self._parse_assignment(assignment)
            except ValueError as e:
                Display.display(str(e))
                return None

            if committee not in committee_cache:
                try:
                    committee_cache[committee] = self.get_committee_detail(committee, base_url, timeout)
                except (RuntimeError, requests.exceptions.RequestException) as e:
                    Display.display(f"Could not load committee '{committee}': {e}")
                    return None

            entries = committee_cache[committee].get("delegates") or []
            match = next(
                (
                    entry for entry in entries
                    if entry.get("account_id") is not None
                    and entry["account_id"] not in used_account_ids
                    and str(entry.get("school_name", "")).strip().lower() == school_name.strip().lower()
                    and str(entry.get("country", "")).strip().lower() == country.strip().lower()
                ),
                None,
            )
            if match is None:
                Display.display(f"No server delegate found for '{assignment}' at '{school_name}'.")
                return None

            used_account_ids.add(match["account_id"])
            resolved.append((committee, country, match["account_id"]))

        removed = []
        for committee, country, account_id in resolved:
            result = self.delete_committee_delegate(committee, account_id, country, base_url, timeout)
            if result is None:
                return None
            removed.append(result)
        return removed

    def get_schools_detail(self, base_url=BASE_URL, timeout=TIMEOUT) -> tuple[dict, dict]:
        """Fetch the detail of every school from the admin API.

        GET /api/admin/schools gives the school ids; each id is then fetched from
        GET /api/admin/schools/{school_id}. Requests are spaced out because the
        server enforces a rate limit.

        Returns ``(assignments, school_details)``:

        - ``assignments`` is ``{school_name: [(country, committee), ...]}``, the
          shape Verification.py compares against the Google Sheet and rosters.
        - ``school_details`` is ``{school_name: SchoolDetailResponse}``, keeping the
          rest of each school's information separate (advisor hash, school fields,
          delegates with paper status, ...).
        """
        base = base_url.rstrip("/")

        list_response = requests.get(
            f"{base}{SCHOOLS_PATH}",
            headers=_admin_headers(self.token),
            timeout=timeout,
        )
        if list_response.status_code != 200:
            raise RuntimeError(
                f"GET {SCHOOLS_PATH} failed ({list_response.status_code}): {_error_text(list_response)}"
            )
        schools = (list_response.json() or {}).get("schools") or []

        assignments = {}
        school_details = {}
        for school in schools:
            school_id = school.get("id")
            if school_id is None:
                continue

            # Stay under the server's rate limit between the detail requests.
            time.sleep(REQUEST_DELAY)
            response = requests.get(
                f"{base}{SCHOOLS_PATH}/{school_id}",
                headers=_admin_headers(self.token),
                timeout=timeout,
            )
            if response.status_code != 200:
                raise RuntimeError(
                    f"GET {SCHOOLS_PATH}/{school_id} failed ({response.status_code}): {_error_text(response)}"
                )

            detail = response.json()
            school_name = (
                (detail.get("school") or {}).get("school_name")
                or school.get("name")
                or str(school_id)
            )
            delegates = detail.get("delegates") or []
            assignments[school_name] = [
                (country, committee)
                for delegate in delegates
                if (country := str(delegate.get("country") or "").strip())
                and (committee := str(delegate.get("committee") or "").strip())
            ]
            school_details[school_name] = detail

        return assignments, school_details

    # Singular alias for callers that name the per-school endpoint.
    get_school_detail = get_schools_detail
