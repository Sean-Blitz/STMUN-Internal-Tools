from dataclasses import dataclass, field
from dateutil import parser

@dataclass()
class SchoolInfo:
    school_name: str
    registration_date: str # type: ignore[assignment]
    _registration_date: str = field(init=False, repr=False)
    street_address: str | None
    city: str | None
    state: str | None
    zip_code: str | None
    advisor_name: str | None
    advisor_phone: str | None
    advisor_email: str | None
    head_delegate_name: str | None
    head_delegate_phone: str | None
    head_delegate_email: str | None
    number_of_delegates: int # type: ignore[assignment]
    _number_of_delegates: int = field(init=False, repr=False)
    preferred_countries: list[str] = field(default_factory=list)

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
    def registration_date(self) -> str:
        return self._registration_date

    @registration_date.setter
    def registration_date(self, value: str) -> None:
        try:
            parsed_date = parser.parse(value)
            self._registration_date = parsed_date.strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            raise ValueError("Invalid date format. Please provide a valid date string.")