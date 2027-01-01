from dataclasses import dataclass, field
from dateutil import parser
from datetime import datetime

@dataclass(init=False)
class SchoolInfo:
    school_name: str
    registration_date: datetime # type: ignore[assignment]
    _registration_date: datetime = field(init=False, repr=False)
    street_address: str
    city: str
    state: str
    zip_code: str
    advisor_name: str
    advisor_phone: str
    advisor_email: str
    head_delegate_name: str
    head_delegate_phone: str
    head_delegate_email: str
    number_of_delegates: int # type: ignore[assignment]
    _number_of_delegates: int = field(init=False, repr=False)
    preferred_countries: list[str] = field(default_factory=list)
    city_state_zip: str = field(init=False)

    def __init__(
        self,
        school_name: str,
        registration_date: str,
        street_address: str,
        city: str,
        state: str,
        zip_code: str,
        advisor_name: str,
        advisor_phone: str,
        advisor_email: str,
        head_delegate_name: str,
        head_delegate_phone: str,
        head_delegate_email: str,
        number_of_delegates: str | int,
        preferred_countries: list[str] | None = None,
    ):
        self.school_name = school_name
        self.street_address = street_address
        self.city = city
        self.state = state
        self.zip_code = zip_code
        self.advisor_name = advisor_name
        self.advisor_phone = advisor_phone
        self.advisor_email = advisor_email
        self.head_delegate_name = head_delegate_name
        self.head_delegate_phone = head_delegate_phone
        self.head_delegate_email = head_delegate_email
        self.preferred_countries = list(preferred_countries) if preferred_countries is not None else []
        self.registration_date = registration_date
        self.number_of_delegates = number_of_delegates
        self.__post_init__()

    def __post_init__(self):
        self.city_state_zip = f"{self.city}, {self.state} {self.zip_code}"

    @property
    def number_of_delegates(self) -> int:
        return self._number_of_delegates
    
    @number_of_delegates.setter
    def number_of_delegates(self, value: str | int | None) -> None:
        if value is None:
            raise ValueError("Number of delegates cannot be None.")
        if isinstance(value, str):
            if not value.isdigit():
                raise ValueError("Number of delegates must be a digit string.")
            self._number_of_delegates = int(value)
        elif isinstance(value, int):
            self._number_of_delegates = value
        else:
            raise ValueError("Number of delegates must be a string or an integer.")

    @property
    def registration_date(self) -> datetime:
        return self._registration_date

    @registration_date.setter
    def registration_date(self, value: str) -> None:
        try:
            # auto-detects the date format of value and parses it into a datetime object
            parsed_date = parser.parse(value)
            self._registration_date = parsed_date
        except (ValueError, TypeError):
            raise ValueError("Invalid date format. Please provide a valid date string.")
