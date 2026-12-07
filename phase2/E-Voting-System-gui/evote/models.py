from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import NewType

ElectionId = NewType("ElectionId", int)
PositionId = NewType("PositionId", int)
CandidateId = NewType("CandidateId", int)
AccountId = NewType("AccountId", int)
SessionToken = NewType("SessionToken", str)


class Role(str, Enum):
    ADMIN = "admin"
    OFFICIAL = "official"
    VOTER = "voter"


class ElectionState(str, Enum):
    DRAFT = "draft"
    OPEN = "open"
    CLOSED = "closed"


@dataclass(frozen=True)
class Principal:
    account_id: AccountId
    role: Role


@dataclass(frozen=True)
class Session:
    token: SessionToken
    role: Role
    expires_at: datetime


@dataclass(frozen=True)
class CandidateDraft:
    name: str
    party: str


@dataclass(frozen=True)
class PositionDraft:
    title: str
    candidates: tuple[CandidateDraft, ...]


@dataclass(frozen=True)
class ElectionDraft:
    title: str
    positions: tuple[PositionDraft, ...]


@dataclass(frozen=True)
class VoterRegistration:
    full_name: str
    date_of_birth: date
    username: str


@dataclass(frozen=True)
class ElectionSummary:
    id: ElectionId
    title: str
    state: ElectionState


@dataclass(frozen=True)
class Candidate:
    id: CandidateId
    name: str
    party: str


@dataclass(frozen=True)
class Position:
    id: PositionId
    title: str
    candidates: tuple[Candidate, ...]


@dataclass(frozen=True)
class BallotChoice:
    election_id: ElectionId
    position_id: PositionId
    candidate_id: CandidateId


@dataclass(frozen=True)
class CandidateCount:
    candidate: Candidate
    votes: int


@dataclass(frozen=True)
class PositionResult:
    position: Position
    counts: tuple[CandidateCount, ...]
    leaders: tuple[CandidateId, ...]  # Empty for no votes, multiple for a tie.
