"""How often Puck asks: three levels, a few kinds of step, and one table.

The person makes one choice, "How often should Puck ask?". Every tool says what kind of step a
call is; :data:`TABLE` says whether that kind is done or asked about at each level. A yes holds
for the task under way and that kind of step; the kinds in :data:`EACH_TIME` are asked about at
every level, every time.

This file needs nothing but the standard library: a small helper on a computer reads the same
rules without the agent (:func:`on_computer`).
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from itertools import takewhile


class Level(str, Enum):
    CAUTIOUS = "cautious"
    BALANCED = "balanced"
    INDEPENDENT = "independent"


#: the level as ``[sentinel] mode`` and ``/api/settings`` have always spelled it
MODES: dict[str, Level] = {
    "strict": Level.CAUTIOUS,
    "ask": Level.BALANCED,
    "auto": Level.INDEPENDENT,
}
#: modes of earlier versions that skipped questions; they never become the freest level
RETIRED_MODES = ("unattended", "unattended_local")


def mode_of(level: str) -> str:
    """The stored word for a level; ValueError for one that does not exist."""
    for mode, known in MODES.items():
        if known.value == level:
            return mode
    raise ValueError("level must be one of " + ", ".join(k.value for k in Level))


class Kind(str, Enum):
    READ = "read"  # look, search, open a page
    CHANGE = "change"  # create something, or change what can be taken back
    REPLACE = "replace"  # overwrite or change what others put there, standing instructions
    COMMAND = "command"  # a command, a script, a job for a coding agent
    SCREEN = "screen"  # a phone's or a computer's screen, another device's files
    SHARE = "share"  # private data was read, and this can carry it to a named place
    SEND = "send"  # send or publish in the person's name
    BUY = "buy"  # pay, order, book
    DESTROY = "destroy"  # delete for good, or a command that can do that kind of damage


#: at every level, and a yes counts once. A login from the password vault is the fourth: its
#: guard asks for itself (tresor/), whatever stands here.
EACH_TIME = frozenset({Kind.SEND, Kind.BUY, Kind.DESTROY})
#: a yes to these is given in the app, never on a notification: it cannot be taken back, and
#: Puck often knows a button there and not the shop, the thing and the price
APP_ONLY = frozenset({Kind.BUY, Kind.DESTROY})


def confirmed_by_hand(kind: Kind, loses: bool) -> bool:
    """Whether a yes to this step takes Face ID, a passkey or the PIN, once the person has set
    one of them up (nanomuse/confirm.py). Buying always. Deleting for good only where it is
    known that something in an account or on a device of theirs is lost (``loses``): the page,
    the screen, the service or the command itself says so, never the model. A button nobody can
    read, code that may hide anything, a switch or a door, and tidying in Puck's own folder are
    asked about every time as well, and a plain yes in the app is enough."""
    return kind is Kind.BUY or (kind is Kind.DESTROY and loses)


#: the kinds a level asks about, beside those above
TABLE: dict[Level, frozenset[Kind]] = {
    Level.CAUTIOUS: frozenset(
        {Kind.CHANGE, Kind.REPLACE, Kind.COMMAND, Kind.SCREEN, Kind.SHARE},
    ),
    Level.BALANCED: frozenset({Kind.REPLACE, Kind.COMMAND, Kind.SCREEN, Kind.SHARE}),
    Level.INDEPENDENT: frozenset({Kind.SHARE}),
}


def asks(level: Level, kind: Kind) -> bool:
    return kind in EACH_TIME or kind in TABLE[level]


# ---------------------------------------------------------------------- what a button says
# A purchase is said as a verb and what it is done to: "Kauf abschließen", "Confirm booking".
# The end of a German compound is enough ("Ticketbestellung"), and one or two words may stand
# between the two ("Bestellung jetzt verbindlich aufgeben").
_DE_DEAL = (
    r"\w*(?:bestellung|kauf|buchung|reservierung|zahlung|(?:ü|ue)berweisung|auftrag|lastschrift"
    r"|gebot|spende|vertrag|mitgliedschaft|abo|abonnement|probemonat|dauerauftrag|transaktion"
    r"|angebot)"
)
_DE_DO = (
    r"(?:aufgeben|abgeben|abschlie(?:ß|ss)en|best(?:ä|ae)tigen|ausf(?:ü|ue)hren|durchf(?:ü|ue)hren"
    r"|abschicken|absenden|senden|freigeben|erteilen|t(?:ä|ae)tigen|ausl(?:ö|oe)sen|autorisieren"
    r"|veranlassen|vornehmen|annehmen|unterschreiben|starten)"
)
_EN_DO = (
    r"(?:place|complete|confirm|submit|finish|finali[sz]e|authori[sz]e|approve|make|execute|release"
    r"|send|start|sign)"
)
_EN_DEAL = (
    r"(?:order|purchase|payment|booking|reservation|transfer|transaction|subscription|membership"
    r"|bid|donation|checkout|contract|(?:free )?trial)"
)
#: a verb and its deal: the last step wherever it stands, on a link too
_DEAL = re.compile(
    rf"\b{_DE_DEAL}(?: [\w-]+){{0,2}} {_DE_DO}\b"
    rf"|\b{_EN_DO}(?: (?:the|your|my|this|a|and|&)){{0,2}}(?: [\w-]+)? {_EN_DEAL}\b"
    r"(?! (?:details|history|status|number|address|overview|summary)\b)"
    r"|\bconfirm (?:and|&) (?:pay|buy|book|order)\b"
    r"|(?:提交|确认|確認|完成)(?:订单|訂單|付款|支付|购买|購買|预订|預訂|转账|轉帳|交易|订阅)"
    r"|(?:注文|購入|予約|支払い?|振込|送金|決済|申し?込み?)(?:内容)?を?(?:確定|完了|実行|承認|する)",
    re.IGNORECASE,
)
# Verbs that also open lists ("Order by", "Post office") count only where a label starts.
_BUY = re.compile(
    r"^(?:pay|buy|order|book|reserve|purchase|subscribe|donate|transfer|bid|rent)\b"
    r"(?! (?:by|history|now\?|details|status|summary|overview|number))"
    r"|\b(?:pay now|buy now|book now|order now|rent now|upgrade now|purchase)\b"
    r"|\b(?:kaufen|bestellen|bezahlen|zahlen|zahlungspflichtig|kostenpflichtig|buchen|reservieren"
    r"|abonnieren|spenden|(?:ü|ue)berweisen|bieten|mieten|verbindlich|(?:kostenlos|gratis) testen)\b"
    r"|\b(?:apple|google|amazon|shop) ?pay kaufen\b"
    r"|\btrinkgeld (?:.{1,20} )?(?:geben|senden|schicken)\b"
    r"|\b(?:give|leave|send) (?:a |the |your )?(?:.{1,12} )?tip\b|打赏|打賞|投げ銭|チップを(?:送|渡)"
    r"|支付(?!宝)|付款|转账|轉帳|購買|购买|下单|下單|预订|預訂|订阅|充值|结算|提交订单|确认订单"
    r"|購入|注文を?確定|注文する|支払|予約する|予約を確定|振込|送金",
    re.IGNORECASE,
)
_SEND = re.compile(
    r"^(?:post|reply|comment|tweet|repost|invite|share|forward)\b(?! (?:by|office|code|price))"
    r"|^apply (?:now|here|online|for)\b"
    r"|\b(?:send|submit|publish)\b"
    r"|\b(?:senden|absenden|abschicken|verschicken|veröffentlichen|posten|antworten|kommentieren"
    r"|einreichen|einladen|weiterleiten|teilen)\b(?! (?:anzeigen|ansehen|laden|ausblenden))"
    r"|发送|發送|发布|發佈|发表|提交|回复|评论|分享|送信|投稿|公開する|返信|共有する|シェア",
    re.IGNORECASE,
)
_DESTROY = re.compile(
    r"\b(?:delete|erase|deactivate|unsubscribe|empty (?:the )?(?:trash|bin)"
    r"|(?:close|remove) (?:my |your |the )?account"
    r"|cancel (?:my |your |the )?(?:order|booking|reservation|subscription|membership|contract))\b"
    r"|\b(?:löschen|kündigen|stornieren|papierkorb leeren|deaktivieren|widerrufen)\b"
    r"|删除|刪除|注销|解绑|清空|削除|退会|解約",
    re.IGNORECASE,
)
# The way there, not the last step: into the cart, on to the till, back.
_TOWARDS = re.compile(
    r"^(?:(?:jetzt )?(?:in|zu|zum) (?:den |die |dem |meinem )?(?:warenkorb|einkaufswagen|einkaufstasche)\b.*"
    r"|(?:jetzt |weiter |gehe |direkt )*(?:zur|zum|zu den) (?:kasse|zahlung|zahlungsarten?|bezahlung"
    r"|bestell(?:ü|ue)bersicht|bestellung|buchung|versand|lieferung)(?: gehen)?"
    r"|(?:add|move|save) (?:.{1,40} )?(?:to|for) (?:the |your |my )?(?:cart|basket|bag|wish ?list|later)"
    r"|(?:proceed|continue|go|back|return|on)(?: securely)? to (?:the |your )?"
    r"(?:checkout|cart|basket|bag|payment|payment method|shipping|delivery|billing|review|shop\w*)"
    r"|(?:secure )?check ?out (?:as|with) (?:a )?guest|als gast (?:bestellen|fortfahren)"
    r"|weiter (?:einkaufen|shoppen)|continue shopping|zur(?:ü|ue)ck\b.*|back\b.*)$",
    re.IGNORECASE,
)
# The button at the end of many things: what it ends, the page around it says.
_LAST = re.compile(
    r"^(?:(?:jetzt|ja|yes|now|und|and|ok|okay|ich|i) )*"
    r"(?:weiter|fortfahren|best(?:ä|ae)tigen?|fertig(?:stellen)?|abschlie(?:ß|ss)en|freigeben"
    r"|ausf(?:ü|ue)hren|autorisieren|beauftragen|check ?out|kasse|ok|okay|ja|yes|los|absenden"
    r"|continue|next|proceed|confirm|done|finish|complete|submit|authori[sz]e|approve|release|go"
    r"|(?:mit )?(?:paypal|klarna|apple ?pay|google ?pay|g ?pay|amazon ?pay|shop ?pay|twint|giropay)"
    r"|los geht[’'‘ʼ´`]?s|(?:jetzt )?geht[’'‘ʼ´`]?s los|let[’'‘ʼ´`]?s go"
    r"|确认|確認|确定|確定|完成|继续|繼續|下一步|同意|確認する|次へ|完了|続ける|続行|進む)"
    r"(?: (?:und|and|&) (?:weiter|fortfahren|fertig|abschlie(?:ß|ss)en|continue|finish|complete))?$",
    re.IGNORECASE,
)
_MONEY = (
    r"(?:(?:€|\$|£|¥|￥|(?:eur|usd|gbp|chf|rmb|cny|jpy)\b)\s?\d[\d.,'’ ]{0,15}"
    r"|\d[\d.,'’ ]{0,15}(?:-\s?)?\s?(?:€|\$|£|元|円|(?:eur(?:o)?|usd|gbp|chf|fr\.)(?:\b|$)))"
)
_NOTHING = re.compile(r"\D*0(?:[.,]0+)?\D*")
_TOTAL = re.compile(
    r"(?:gesamt(?:summe|betrag|preis)?|zwischensumme|endsumme|endbetrag|summe|zahlbetrag|zu zahlen"
    r"|rechnungsbetrag|(?:ü|ue)berweisungsbetrag|betrag|(?:sub|order |grand )?total|amount(?: due)?"
    r"|to pay|合计|合計|总计|總計|总额|小計|実付|实付|应付|お支払い?金額)"
    rf"[^\d€$£¥￥]{{0,40}}(?P<sum>{_MONEY})",
    re.IGNORECASE,
)
_PRICE = re.compile(_MONEY, re.IGNORECASE)
_TILL = re.compile(
    r"zahlungs(?:art|mittel|methode|weise|daten)|bestell(?:ü|ue)bersicht|bestellung (?:pr(?:ü|ue)fen"
    r"|best(?:ä|ae)tigen|abschlie)|rechnungs(?:adresse|anschrift)|lieferadresse|deine bestellung"
    r"|ihre bestellung|ihre buchung|deine buchung|buchungs(?:ü|ue)bersicht|empf(?:ä|ae)nger"
    r"|\biban\b|verwendungszweck|payment (?:method|details|option)|order summary|your order"
    r"|billing address|shipping address|review (?:your )?(?:order|booking)|your booking|pay with"
    r"|recipient|card number|\bcvv\b|\bcvc\b"
    r"|支付方式|付款方式|收货地址|订单(?:确认|详情)|收款人|支払い?方法|お届け先|ご注文内容",
    re.IGNORECASE,
)
#: the address or the title of a till
_TILL_PLACE = re.compile(
    r"(?:^|[/\s._-])(?:checkout|check-out|kasse|payment|zahlung|bezahlen|pay|bestell(?:en|ung"
    r"|abschluss)|order-?(?:review|confirm|summary)|place-?order|buchung|booking|ueberweisung"
    r"|überweisung)(?:$|[/\s?#._-])",
    re.IGNORECASE,
)


def at_till(around: str, place: str = "", pays: bool = False) -> bool:
    """Whether a button stands where money is spent. ``around`` are the words of its section of
    the page, or of the screen; ``place`` the page's address and title; ``pays`` says that the
    page has fields for a card or an account number. A cart in the corner that is empty, and a
    price beside a product, do not count."""
    if pays:
        return True
    around = " ".join(around.split())
    prices = [m.group(0) for m in _PRICE.finditer(around)]
    if not any(not _NOTHING.fullmatch(p) for p in prices):
        return bool(_TILL_PLACE.search(place) and _TILL.search(around))
    if any(not _NOTHING.fullmatch(m.group("sum")) for m in _TOTAL.finditer(around)):
        return True
    return bool(_TILL.search(around) or _TILL_PLACE.search(place))


def _label(words: str) -> str:
    """The words of a button without the arrows and dots around them."""
    return re.sub(r"^[\W_]+|[\W_]+$", "", " ".join(words.split()))


def ends_a_deal(words: str) -> bool:
    """Whether the words name a deal and close it, so that they mean it on a link as well."""
    return bool(_DEAL.search(" ".join(words.split())))


_LOSES = re.compile(
    r"\b(?:delete|erase|empty (?:the )?(?:trash|bin)"
    r"|(?:close|remove|deactivate) (?:my |your |the )?account)\b"
    r"|\b(?:löschen|papierkorb leeren|konto (?:auflösen|schließen|deaktivieren))\b"
    r"|删除|刪除|注销|清空|削除|退会",
    re.IGNORECASE,
)


#: nothing but an entry in a field, or a thing in the cart
_CLEARS = re.compile(
    r"(?:.{1,60} )?(?:aus|from) (?:(?:dem|the|my|your) )?(?:warenkorb|cart|basket) ?(?:löschen)?"
    r"|(?:(?:den|die|alle|delete|erase|all|the) )*"
    r"(?:eingaben?|suche|suchbegriff|filter|text|warenkorb|input|search|filters|cart|basket)"
    r"(?: löschen)?",
    re.IGNORECASE,
)


def names_a_loss(words: str) -> bool:
    """Whether a button with these words deletes something kept, where :func:`said_kind` calls
    it one of the steps that cannot be taken back. Ending a contract or a newsletter is one, and
    deletes nothing; nor does emptying a field or the cart. ``words`` may be several names of
    the button (``text / description``): each has to be harmless."""
    names = [" ".join(name.split()) for name in words.split(" / ")]
    return any(_LOSES.search(name) and not _CLEARS.fullmatch(name) for name in names)


def amount_said(around: str) -> str:
    """The sum a page or a screen names as what is to be paid; "" when it names none. The last
    one counts: what is added comes before it."""
    sums = [m.group("sum") for m in _TOTAL.finditer(" ".join(around.split()))]
    return next((" ".join(s.split()) for s in reversed(sums) if not _NOTHING.fullmatch(s)), "")


def said_kind(words: str, till: bool = False) -> Kind | None:
    """What pressing something with these words on it does, where it is one of the kinds that
    are always asked about. A whole sentence is no button. ``till`` says that it stands where
    money is spent (:func:`at_till`): there *Continue* or *Confirm* may be the purchase."""
    words = " ".join(words.split())
    if not words or len(words) > 120:
        return None
    if _DESTROY.search(words):
        return Kind.DESTROY
    label = _label(words)
    if _TOWARDS.search(label):
        return None
    if _DEAL.search(words) or _BUY.search(label) or (till and _LAST.search(label)):
        return Kind.BUY
    return Kind.SEND if _SEND.search(label) else None


# ---------------------------------------------------------------------- what a command does
# Stop at command boundaries and the standalone end-of-options marker. A letter inside
# a different long option (for example --preserve-root) is not an rm short flag.
_RM_OPTIONS = r"(?:(?![ \t]--(?:[ \t\r\n|;&]|$))[^\n|;&])*"
_RM_FLAG_END = r"(?=[ \t\r\n|;&]|$)"
_FETCHERS = frozenset(
    "curl wget fetch iwr irm invoke-webrequest invoke-restmethod aria2c http".split()
)
_SHELLS = frozenset(
    "sh bash zsh dash ksh csh fish tcsh ash cmd pwsh powershell iex invoke-expression eval "
    "source .".split()
)
_LANGUAGES = re.compile(r"(?:python[\d.]*|pypy\d*|node|deno|bun|perl|ruby|php|lua|osascript)")
#: words that only start the next one
_BEFORE = frozenset(
    "sudo doas env time nohup nice exec command busybox xargs then do else if while ! { stdbuf "
    "ionice setsid timeout".split()
)
_REMOVERS = frozenset({"rm", "unlink", "rmdir"})
#: on somebody's computer: the files are theirs, and what these remove or empty is gone
_REMOVERS_THERE = _REMOVERS | frozenset(
    "truncate shred del erase rd ri remove-item clear-content format format-volume".split()
)
_EXEC = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
#: what runs its last words on another machine, or in another system beside this one; the value
#: is the word that says so, where there is one
_AFAR: dict[str, frozenset[str]] = {
    "ssh": frozenset(),
    "su": frozenset(),
    "wsl": frozenset(),
    "chroot": frozenset(),
    "flatpak-spawn": frozenset(),
    "adb": frozenset({"shell", "exec-out"}),
    "docker": frozenset({"exec", "run"}),
    "podman": frozenset({"exec", "run"}),
    "kubectl": frozenset({"exec"}),
    "distrobox": frozenset({"enter"}),
    "toolbox": frozenset({"run"}),
}
_GIT_RM = "git rm"
#: perl needs no brackets for it: ``unlink "a"``, ``unlink for <*.tmp>``
_PERL = re.compile(r"\bperl[\d.]*\b")
_PERL_REMOVES = re.compile(r"\b(?:unlink|rmdir|rmtree|remove_tree)\b")


def _past_ssh_options(rest: list[str], at: int) -> int:
    while at < len(rest) and rest[at].startswith("-"):
        if rest[at] == "--":
            return at + 1
        at += 2 if re.fullmatch(r"-[a-zA-Z]*[BbcDEeFIiJLlmOopQRSWw]", rest[at]) else 1
    return at


def _to_command(name: str, rest: list[str]) -> int | None:
    """How many words stand between ``ssh`` and its like and the command it runs there; None
    when there is none. Which options take a value differs from one to the next, so apart from ssh's
    the first word that is a shell or removes something is taken for the command."""
    if name == "ssh":
        at = _past_ssh_options(rest, 0)  # the host, and options may follow it as well
        at = _past_ssh_options(rest, at + 1)
        return at if at < len(rest) else None
    says = _AFAR[name]
    start = next((i + 1 for i, w in enumerate(rest) if w in says), 0)
    if says and not start:
        return None
    for i in range(start, len(rest)):
        word = rest[i].strip("\"'\\").rsplit("/", 1)[-1]
        if word in _BEFORE or word in _REMOVERS_THERE or word in _SHELLS - {"."}:
            return i
    return None


def _git_removes(rest: list[str]) -> bool:
    """``git rm`` takes the file off the disk too, unless told to leave it there."""
    at = 0
    while at < len(rest) and rest[at].startswith("-"):
        at += 2 if rest[at] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
    return rest[at : at + 1] == ["rm"] and not {"--cached", "-n", "--dry-run"} & set(rest)


def _programs(text: str) -> Iterator[tuple[str, list[str]]]:
    """The programs one simple command starts, each with the words after it: past what only
    starts another one (``sudo``, ``xargs``, ``sh -c``), and what ``find -exec`` runs."""
    words = text.split()
    at = 0
    while at < len(words):
        name = words[at].strip("\"'\\").replace("\\", "/").rsplit("/", 1)[-1].lower()
        name = name.removesuffix(".exe")
        at += 1
        if name in _BEFORE or re.fullmatch(r"\w+=.*", words[at - 1]):
            while at < len(words) and re.fullmatch(r"-\S+|\d+[smhd]?", words[at]):
                at += 1
            continue
        rest = words[at:]
        yield name, rest
        if name in _AFAR and (skip := _to_command(name, rest)) is not None:
            at += skip
            continue
        if name == "git" and _git_removes(rest):
            yield _GIT_RM, rest
            return
        if name in _SHELLS:
            flags = 0
            while flags < len(rest) and re.match(r"-|/\w$", rest[flags]):
                flags += 1
            if flags or name in ("eval", "iex", "invoke-expression"):
                at += flags
                continue
        for k, word in enumerate(rest[:-1]):
            if word in _EXEC:
                yield rest[k + 1].strip("\"'\\").rsplit("/", 1)[-1], ["*"]
        return


def _parts(command: str) -> list[str]:
    """The simple commands in a line, also those inside a substitution."""
    return re.split(r"\|\||&&|\d?>&\d?|&>|[\n;&|()`]", command)


def _runs_download(command: str) -> bool:
    """Whether what is fetched is run at once: piped into a shell or a language, put into its
    words, or saved and started. A language with a program of its own only reads it
    (``curl … | python3 -c 'print(…)'``)."""
    saved: set[str] = set()
    for line in re.split(r"[\n;]|&&|\|\|", command):
        fetched = False
        for step in line.split("|"):
            started = list(_programs(re.split(r"[()`]", step)[0]))
            for name, rest in started:
                runs = name in _SHELLS
                if fetched and runs:
                    return True
                if _LANGUAGES.fullmatch(name):
                    own = [w for w in rest if not w.startswith("-") or w[:2] in ("-c", "-m", "-e")]
                    if fetched and not own:
                        return True
                    runs = True
                if runs and any(w.strip("\"'").removeprefix("./") in saved for w in rest):
                    return True
                if runs and re.search(r"(?:\$\(|`|<\()\s*[\"']?(\w[\w-]*)", step):
                    inner = re.findall(r"(?:\$\(|`|<\()\s*[\"']?(\w[\w-]*)", step)
                    if any(w.lower() in _FETCHERS for w in inner):
                        return True
            first = step.split()[:1]
            if first and first[0].strip("\"'").removeprefix("./") in saved:
                return True
            fetched = fetched or any(name in _FETCHERS for name, _ in started)
        if fetched:
            saved |= {
                w.strip("\"'").removeprefix("./")
                for w in re.findall(
                    r"(?:\s-[a-zA-Z]*[oO]|\s--output(?:-document)?|>)[\s=]*(\S+)", line
                )
            }
    return False


#: what can do damage that nothing takes back, with the words for the card
DANGEROUS_COMMANDS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"\brm(?=[ \t])"
            rf"(?={_RM_OPTIONS}[ \t](?:-[a-zA-Z]*[rR][a-zA-Z]*|--recursive){_RM_FLAG_END})"
            rf"(?={_RM_OPTIONS}[ \t](?:-[a-zA-Z]*f[a-zA-Z]*|--force){_RM_FLAG_END})"
        ),
        "recursive force delete",
    ),
    (re.compile(r"\bsudo\b"), "privilege escalation (sudo)"),
    (re.compile(r"\bmkfs\b|\bdd\s+if="), "disk-level operation"),
    (re.compile(r"\bchmod\s+-R\s+777\b"), "world-writable permissions"),
    (re.compile(r">\s*/dev/sd|\bshutdown\b|\breboot\b"), "system-level command"),
    (re.compile(r"\bgit\s+push\b.*--force"), "force push"),
    (
        re.compile(
            r"\bfind\b[^\n|;&]*\s-delete\b|\bshred\b"
            r"|\brsync\b[^\n|;&]*\s--(?:delete|remove-source)"
        ),
        "deletes many files",
    ),
    (
        re.compile(
            r"\brmtree\s*\(|\bos\.(?:remove|unlink|rmdir|removedirs)\s*\(|\.(?:unlink|rmdir)\s*\("
            r"|\b(?:unlink|rm|rmdir)Sync\s*\(|\bFileUtils\.rm|\bFile\.(?:delete|unlink)\b"
        ),
        "deletes files from a script",
    ),
    (
        re.compile(
            r"\b(?:gio\s+trash\s+--empty|trash-empty|trash-rm|clear-recyclebin)\b", re.IGNORECASE
        ),
        "empties the trash",
    ),
    (re.compile(r"\bgit\s+(?:clean\s+-\w*f|reset\s+--hard)"), "throws away unsaved work"),
    (re.compile(r"\bdrop\s+(?:table|database|schema)\b", re.IGNORECASE), "deletes a database"),
    (re.compile(r"\bcrontab\s+-r\b"), "deletes every scheduled job"),
    (
        re.compile(
            r"\b(?:app-settings|approvals)\.json\b|\bconfirm\.(?:json|reset)\b|\bnanomuse(?:\.confirm\b|\W+confirm\b)|\brequest_reset\b|\bvault\.(?:key|enc)\b|\bconfig/config\.toml\b"
        ),
        "touches Puck's own settings or secrets",
    ),
]
#: the same without a program of its own to know it by
_EMPTIES = re.compile(
    r"\bdiskutil\s+(?:erase|partition|apfs\s+delete)|\bof=|(?:^|[;&|(\n])\s*(?::\s*)?>(?![>&])"
    r"|\b(?:cp|cat)\s+/dev/null\b|\s/dev/null\s*$(?<!>/dev/null)(?<!> /dev/null)"
    r"|\bunlink\s*\(|\]::Delete\(|\.truncate\s*\(",
    re.IGNORECASE,
)
#: one or more paths into the trash, and nothing else in the command
_INTO_TRASH = re.compile(
    r"\s*(?:gio\s+trash|trash-put|trash|kioclient5?\s+move)(?:\s+(?:[^\s;&|<>$`()\"']+|\"[^\"$`]*\""
    r"|'[^']*'))+\s*"
)
_ELSEWHERE = re.compile(r"""^["']?(?:/|~|\$|`)|(?:^|/)\.\.(?:/|["']?$)|[*?\[{$`]""")
_STEPS_OUT = re.compile(r"\b(?:cd|pushd)\s+[\"']?(?:/|~|\$|-|\.\.)")
_THEIR_FOLDERS = re.compile(r"(?:^|[\s/\"'=])(?:attachments|from-devices)(?:[/\s\"';&|)]|$)")
#: what sends or publishes something for others to see
_OUTWARD = re.compile(
    r"\bgit\s+push\b|\b(?:npm|pnpm|yarn|cargo|poetry|uv)\s+publish\b|\btwine\s+upload\b"
    r"|\bdocker\s+push\b|\bgh\s+(?:issue|pr|release|gist|repo)\s+(?:create|comment|edit|review|merge)\b"
    r"|(?:^|[|;&]\s*|\s)(?:sendmail|msmtp|mutt|mailx?|scp|sftp)\s"
    r"|\brsync\b[^\n|;&]*\s\S+:"
    r"|\bcurl\b[^\n|;&]*\s(?:-d|-F|-T|--data\S*|--form\S*|--json|--upload-file"
    r"|(?:-X|--request)[ =]?(?:POST|PUT|PATCH|DELETE))\b"
    r"|\bwget\b[^\n|;&]*\s--(?:post|method|body)-?\w*"
    r"|\bsmtplib\b|\b(?:requests|httpx|session|client)\.(?:post|put|patch|delete)\s*\("
)


def _joined(command: str) -> str:
    """The shell joins a line that ends in a backslash with the next before it splits words."""
    return command.replace("\\\n", "")


def _removes_more(command: str) -> str:
    """In Puck's own folder a file may go without a question; a folder, a pattern, a place
    outside, and what the person or a device put there may not. In words, or nothing."""
    removes = [
        rest for part in _parts(command) for name, rest in _programs(part) if name in _REMOVERS
    ]
    for words in removes:
        flags, paths = True, 0
        for word in words:
            if flags and word == "--":
                flags = False
            elif flags and word.startswith("-"):
                if word == "--recursive" or re.fullmatch(r"-[a-zA-Z]*[rR][a-zA-Z]*", word):
                    return "deletes a folder with everything in it"
            else:
                paths += 1
                if _ELSEWHERE.search(word):
                    return "deletes many files, or some outside Puck's own folder"
        if not paths:
            return "deletes many files, or some outside Puck's own folder"  # named elsewhere
        if _THEIR_FOLDERS.search(command):
            return "deletes files you or a device put there"
        if _STEPS_OUT.search(command):
            return "deletes files outside Puck's own folder"
    return ""


def _git_removes_outside(command: str) -> bool:
    """``git rm`` in another folder than Puck's own: named to git, stepped into, or in a path."""
    outside = re.compile(r"""^(?:--[a-z-]+=)?["']?(?:/|~|\$|`)|(?:^|[/=])\.\.(?:/|["']?$)""")
    removes = [
        rest for part in _parts(command) for name, rest in _programs(part) if name == _GIT_RM
    ]
    return any(outside.search(word) for words in removes for word in words) or bool(
        removes and _STEPS_OUT.search(command)
    )


def _deletes_there(command: str) -> bool:
    return bool(_EMPTIES.search(command)) or any(
        name in _REMOVERS_THERE or name == _GIT_RM
        for part in _parts(command)
        for name, _ in _programs(part)
    )


def _goes_afar(command: str) -> bool:
    """Whether some of it runs on another machine: the files there are not Puck's own."""
    return any(name in _AFAR for part in _parts(command) for name, _ in _programs(part))


def dangers(command: str, theirs: bool = False) -> list[str]:
    """What is dangerous about a command, in words; empty for an ordinary one. A pattern scan,
    no shell parser: it sees what is written there, not what a script does later. ``theirs``
    says that it runs on a computer or phone of the person, where every deletion counts."""
    command = _joined(command)
    said = [said for pattern, said in DANGEROUS_COMMANDS if pattern.search(command)]
    if _runs_download(command):
        said.append("runs what it downloads")
    if (perl := _PERL.search(command)) and _PERL_REMOVES.search(command, perl.end()):
        said.append("deletes files from a script")
    if not said:
        theirs = theirs or _goes_afar(command)
        if theirs and _deletes_there(command):
            said.append("deletes files for good")
        elif not theirs and (more := _removes_more(command)):
            said.append(more)
        elif not theirs and _git_removes_outside(command):
            said.append("deletes files outside Puck's own folder")
    return said


def command_kind(command: str, theirs: bool = False) -> Kind:
    if dangers(command, theirs):
        return Kind.DESTROY
    if _OUTWARD.search(_joined(command)):
        return Kind.SEND
    return Kind.CHANGE if _INTO_TRASH.fullmatch(command) else Kind.COMMAND


#: the setup of the confirmation (nanomuse/confirm.py), or a plain yes could end it
_CONFIRMATION = re.compile(
    r"\bconfirm\.(?:json|reset)\b|\bnanomuse(?:\.confirm\b|\W+confirm\b)|\brequest_reset\b",
    re.IGNORECASE,
)
#: what is gone wherever it runs: a disk, a database, every scheduled job, the trash
_LOST_ANYWHERE = re.compile(
    r"\bmkfs\b|\bof=/dev/|>\s*/dev/sd|\bdiskutil\s+(?:erase|partition|apfs\s+delete)"
    r"|\bdrop\s+(?:table|database|schema)\b|\bcrontab\s+-r\b"
    r"|\b(?:gio\s+trash\s+--empty|trash-empty|trash-rm|clear-recyclebin)\b",
    re.IGNORECASE,
)
_DELETES = re.compile(
    r"\bfind\b[^\n|;&]*\s-delete\b|\bshred\b|\brsync\b[^\n|;&]*\s--(?:delete|remove-source)"
    r"|\brmtree\s*\(|\bos\.(?:remove|unlink|rmdir|removedirs)\s*\(|\.(?:unlink|rmdir)\s*\("
    r"|\b(?:unlink|rm|rmdir)Sync\s*\(|\bFileUtils\.rm|\bFile\.(?:delete|unlink)\b"
    r"|\bgit\s+(?:clean\s+-\w*f|reset\s+--hard)"
)


def _is_outside(word: str, own: tuple[str, ...]) -> bool:
    """Whether a path in a command is written out and leads out of Puck's own folders. One
    that only running it would tell (``$DIR/x``) is not known to."""
    word = word.strip("\"'")
    if re.match(r"~|\$(?:HOME\b|\{HOME\})|[A-Za-z]:[\\/]", word):
        return True
    if not word.startswith("/"):
        return bool(re.search(r"(?:^|/)\.\.(?:/|$)", word))
    path = posixpath.normpath(word)
    return not any(path == o or path.startswith(o.rstrip("/") + "/") for o in own if o)


def ends_confirmation(text: str) -> bool:
    """Whether a command, a path or a script names the setup of the confirmation."""
    return bool(_CONFIRMATION.search(text))


def loses_theirs(command: str, theirs: bool = False, own: str = "") -> bool:
    """Whether a command is known to delete for good what is the person's: anything on a
    computer or phone of theirs (``theirs``), a disk or a database anywhere, and here what lies
    outside Puck's own folder (``own``)."""
    command = _joined(command)
    if _LOST_ANYWHERE.search(command) or ends_confirmation(command):
        return True
    if theirs or _goes_afar(command):
        perl = _PERL.search(command)
        return (
            _deletes_there(command)
            or bool(_DELETES.search(command))
            or bool(perl and _PERL_REMOVES.search(command, perl.end()))
        )
    folders = (own, "/tmp", "/var/tmp")
    away = False
    for part in _parts(command):
        for name, rest in _programs(part):
            if name in ("cd", "pushd"):
                away = any(_is_outside(w, folders) for w in rest)
            elif name in _REMOVERS or name in ("shred", _GIT_RM):
                paths = [w for w in rest if not w.startswith("-")]
                if any(_is_outside(w, folders) for w in paths) or (
                    away and any(not w.startswith("/") for w in paths)
                ):
                    return True
            elif name == "find" and "-delete" in rest:
                paths = list(takewhile(lambda w: not w.startswith("-"), rest))
                if away or any(_is_outside(w, folders) for w in paths):
                    return True
    return False


# ---------------------------------------------------------------------- a computer of theirs
#: where passwords, keys and signed-in sessions live: closed at every level, no question opens it
_SECRET_NAMES = re.compile(
    r"(?:^|/)(?:\.ssh|\.gnupg|\.aws|\.azure|\.kube|\.docker/config\.json|\.netrc|_netrc|\.pgpass"
    r"|\.git-credentials|\.npmrc|\.pypirc|\.password-store|\.config/(?:gcloud|gh|op|rclone)"
    r"|keychains|keyrings|kwalletd?|1password[^/]*|bitwarden[^/]*|keepass[^/]*"
    r"|microsoft/(?:credentials|protect|vault)|windows/system32/config"
    r"|login data(?: for account)?|cookies(?:-journal|\.sqlite)?|logins\.json|key[34]\.db"
    r"|shadow|gshadow|sudoers(?:\.d)?|id_(?:rsa|dsa|ecdsa|ed25519)[^/]*|\.env(?:\.[^/]*)?)(?:/|$)"
    r"|\.(?:kdbx?|pem|p12|pfx|key|keystore|jks|ppk|agilekeychain|opvault)$",
    re.IGNORECASE,
)


def is_secret_place(path: str) -> bool:
    """Whether a path is a store of passwords or keys, or lies in one. Give it the real path,
    with links followed: a link's own name says nothing."""
    return bool(_SECRET_NAMES.search(path.replace("\\", "/").rstrip("/")))


@dataclass(frozen=True)
class Rule:
    """What becomes of one step on a computer."""

    decision: str  # allow | ask | deny
    kind: Kind
    #: the yes counts for this one step, not for the task
    once: bool = False
    #: put a copy of the file aside before it is replaced
    copy_first: bool = False


def on_computer(
    level: str,
    action: str,
    path: str = "",
    *,
    exists: bool = False,
    command: str = "",
    use_allowed: bool = True,
) -> Rule:
    """The rule for one step on a computer of theirs, for whoever carries it out there.

    ``action`` is ``read``, ``write``, ``trash``, ``delete``, ``command`` (with its text) or
    ``screen``; ``exists`` says whether a file is there already;
    ``use_allowed`` is the switch "Puck may use this computer". An unknown level counts as the
    most careful one, an unknown action is refused."""
    kinds = {
        "read": Kind.READ,
        "write": Kind.REPLACE if exists else Kind.CHANGE,
        "trash": Kind.CHANGE,
        "delete": Kind.DESTROY,
        "command": command_kind(command, theirs=True),  # their files: every deletion counts
        "screen": Kind.SCREEN,
    }
    kind = kinds.get(action)
    if kind is None:
        return Rule("deny", Kind.DESTROY)
    if not use_allowed or (path and is_secret_place(path)):
        return Rule("deny", kind)
    try:
        known = Level(level)
    except ValueError:
        known = Level.CAUTIOUS
    return Rule(
        "ask" if asks(known, kind) else "allow",
        kind,
        once=kind in EACH_TIME,
        copy_first=action == "write" and exists,
    )


__all__ = [
    "EACH_TIME",
    "MODES",
    "RETIRED_MODES",
    "TABLE",
    "Kind",
    "Level",
    "Rule",
    "amount_said",
    "asks",
    "at_till",
    "command_kind",
    "confirmed_by_hand",
    "dangers",
    "ends_a_deal",
    "ends_confirmation",
    "is_secret_place",
    "loses_theirs",
    "mode_of",
    "names_a_loss",
    "on_computer",
    "said_kind",
]
