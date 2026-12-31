"""What the guard needs from a password manager. Bitwarden's CLI is the one there is
(bitwarden.py); another one is a class with these methods, and the guard's rules stay the same.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from puck_tresor.sites import SavedUri


class ProviderError(Exception):
    """The password manager did not do it. Carries no text of its own making: an error message
    of the program behind it may quote what it was given."""


@dataclass(frozen=True)
class Entry:
    id: str
    name: str
    username: str
    uris: tuple[SavedUri, ...]
    collections: frozenset[str]
    # the owner allows using it like this: not in the bin, no "ask for the master password
    # again", the password not hidden from this account
    usable: bool = True
    has_code: bool = False
    password: str = field(default="", repr=False)


@dataclass(frozen=True)
class Account:
    server: str
    email: str
    password: str = field(repr=False)
    # Bitwarden's personal API key signs in without the code Bitwarden mails to a new device
    client_id: str = ""
    client_secret: str = field(default="", repr=False)
    # a two-step login code from an authenticator app
    code: str = field(default="", repr=False)


@dataclass(frozen=True)
class Code:
    value: str = field(repr=False)
    seconds: int = 0


class Provider(ABC):
    @abstractmethod
    def sign_in(self, account: Account) -> None:
        """Sets the account up here, in place of an earlier one."""

    @abstractmethod
    def sign_out(self) -> None:
        """Forgets the account and what was fetched with it."""

    @abstractmethod
    def collections(self) -> list[tuple[str, str]]:
        """Ids and names; the vault has to be open."""

    @abstractmethod
    def unlock(self, password: str) -> None: ...

    @abstractmethod
    def lock(self) -> None:
        """At once and from any thread, also while another call is running, which then fails.
        Nothing readable stays in memory."""

    @abstractmethod
    def sync(self) -> None: ...

    @abstractmethod
    def collection(self, wanted: str) -> str:
        """The id of the collection with this id or name; an error when it is not exactly one."""

    @abstractmethod
    def entries(self) -> list[Entry]:
        """The logins, without their passwords."""

    @abstractmethod
    def entry(self, entry_id: str) -> Entry | None:
        """One login with its password."""

    @abstractmethod
    def code(self, entry_id: str) -> Code:
        """The one-time code as it stands now, never the secret it is made from."""
