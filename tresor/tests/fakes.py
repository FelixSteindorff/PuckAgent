"""A password manager and a clock for the tests."""

from __future__ import annotations

from puck_tresor.provider import Account, Code, Entry, Provider, ProviderError
from puck_tresor.sites import SavedUri

PASSWORD = "the master password"
SERVER = "https://vault.example.org"
SECRET = "s3cret-of-the-shop"


class FakeProvider(Provider):
    """A password manager in memory."""

    def __init__(self) -> None:
        self.is_open = False
        self.offline = False
        self.syncs = 0
        self.account: Account | None = None
        self.found = {
            "shop": Entry(
                "shop",
                "Shop",
                "me",
                (SavedUri("https://shop.com"),),
                frozenset({"puck"}),
                has_code=True,
                password=SECRET,
            ),
            "bank": Entry(
                "bank",
                "Bank",
                "me",
                (SavedUri("https://bank.com"),),
                frozenset({"private"}),
                password="bank-secret",
            ),
        }

    def _need(self) -> None:
        if not self.is_open or self.offline:
            raise ProviderError

    def sign_in(self, account: Account) -> None:
        if self.offline or account.server != SERVER:
            raise ProviderError
        self.account = account

    def sign_out(self) -> None:
        self.lock()
        self.account = None

    def collections(self) -> list[tuple[str, str]]:
        self._need()
        return [("puck", "Puck"), ("private", "Private")]

    def unlock(self, password: str) -> None:
        if password != PASSWORD:
            raise ProviderError
        self.is_open = True

    def lock(self) -> None:
        self.is_open = False

    def sync(self) -> None:
        self._need()
        self.syncs += 1

    def collection(self, wanted: str) -> str:
        self._need()
        if wanted not in ("Puck", "puck"):
            raise ProviderError
        return "puck"

    def entries(self) -> list[Entry]:
        self._need()
        return list(self.found.values())

    def entry(self, entry_id: str) -> Entry | None:
        self._need()
        return self.found.get(entry_id)

    def code(self, entry_id: str) -> Code:
        self._need()
        return Code("123456", 20)


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now

    def minutes(self, count: float) -> None:
        self.now += count * 60
