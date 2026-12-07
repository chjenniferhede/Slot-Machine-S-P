"""Voter registration by Election Admins.

A voter is identified by full name plus date of birth (PDF §5.3). Names are
compared after trimming, collapsing spaces and ignoring case, so
"ada  LOVELACE" and "Ada Lovelace" born on the same day are the same voter.

Known limitation: two different people who share both name and date of birth
cannot both register. The spec gives us only these two fields.
"""

import unicodedata
from datetime import date, datetime
from sqlite3 import Connection

from evote.errors import RejectedAction
from evote.models import AccountId, Principal, Role, SessionToken, VoterRegistration
from evote.services import audit, security
from evote.store import accounts

MAX_NAME_LENGTH = 100
EARLIEST_BIRTH_DATE = date(1900, 1, 1)


def _invalid(message: str) -> RejectedAction:
    return RejectedAction(message, "invalid_registration")


def _normalized_name(value: object) -> str:
    if not isinstance(value, str):
        raise _invalid("The voter's full name must be text.")
    name = " ".join(unicodedata.normalize("NFC", value).split())
    if not name:
        raise _invalid("The voter's full name cannot be empty.")
    if len(name) > MAX_NAME_LENGTH:
        raise _invalid(f"The voter's full name is too long (maximum {MAX_NAME_LENGTH} characters).")
    if any(unicodedata.category(character).startswith("C") for character in name):
        raise _invalid("The voter's full name contains characters that are not allowed.")
    return name


def _checked_birth_date(value: object) -> date:
    # datetime is a subclass of date, so exclude it explicitly.
    if not isinstance(value, date) or isinstance(value, datetime):
        raise _invalid("The date of birth is not a valid date.")
    if value > date.today():
        raise _invalid("The date of birth cannot be in the future.")
    if value < EARLIEST_BIRTH_DATE:
        raise _invalid("The date of birth is too far in the past.")
    return value


def voter_identity(registration: VoterRegistration) -> str:
    # Calls and callers: register_voter calls this to produce the identity key passed to
    # accounts.insert_voter, whose UNIQUE constraint rejects duplicates.
    # OWASP 2025: A06, A08
    name = _normalized_name(registration.full_name)
    birth_date = _checked_birth_date(registration.date_of_birth)
    return f"{name.casefold()}|{birth_date.isoformat()}"


def register_voter(db: Connection, token: SessionToken, registration: VoterRegistration, initial_password: str) -> AccountId:
    # Calls and callers: Admin menu calls this.
    # OWASP 2025: A01, A04, A06, A07, A09, A10
    # The audit event records only that a registration happened and by whom. The
    # voter's name and date of birth never enter the log.
    def operation(tx: Connection, _: Principal) -> AccountId:
        if not isinstance(registration, VoterRegistration):
            raise _invalid("The registration is malformed.")
        identity_key = voter_identity(registration)  # Validates name and date first.
        cleaned = VoterRegistration(
            full_name=_normalized_name(registration.full_name),
            date_of_birth=registration.date_of_birth,
            username=security.normalize_username(registration.username),
        )
        if not isinstance(initial_password, str):
            raise RejectedAction("Invalid password.", "invalid_password")
        password_hash = security.hash_password(initial_password)  # Enforces the length rules.
        # Duplicate username or duplicate voter raises RejectedAction; run_action's
        # savepoint then removes the half-created account.
        return accounts.insert_voter(tx, cleaned, identity_key, password_hash)

    return audit.run_action(db, token, Role.ADMIN, audit.Action.REGISTER_VOTER, operation)
