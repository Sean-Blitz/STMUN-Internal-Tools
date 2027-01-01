import os
from dotenv import load_dotenv;
from pathlib import Path
dotenv_path = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=dotenv_path / ".env")

_MISSING = object()

def return_env_variable(variable_name: str) -> str:
    """
    Returns the value of the specified environment variable.
    Raises a KeyError if the variable is not found and no default is given.
    """
    try:
        return os.environ[variable_name]
    except KeyError:
        raise KeyError(f"Environment variable '{variable_name}' not found.")
