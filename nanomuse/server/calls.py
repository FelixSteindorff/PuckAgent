"""A call with Puck, as far as the server is concerned: words in, sentences out, and no sound.

Whoever does the speaking (the voice service, or a test) reads :attr:`Call.out` and says what
happens: the person's words (:meth:`Call.heard`), that they began to speak over the voice
(:meth:`Call.interrupt`), and how far each sentence was played (:meth:`Call.said`). The work is
done by the chat's own agent, under the same rules as ever.

- What Puck said is what was heard. A reply the person interrupted is cut to that, in the history
  the model has and in the chat; until it is spoken, no other device gets it. What the turn did
  stays as it is. Hanging up cuts nothing: the whole reply is in the chat then.
- A question waits beside the run and is asked when it is quiet. On the level *independent* a clear
  yes right after it counts, for that one step; on the others only the button, once all of a mail
  was heard. What only the app may allow stays there.
- Everything goes on meanwhile. Longer work, routines, goals and reminders run in chats of their
  own beside the call; what they have to say is told in the next pause, or by a notification.

Nobody waits for ever: the voice says that it is there (:meth:`Call.alive`), in silence too, and
without a sign of it for :data:`SILENT_S` the call is over. The same when it is there and plays
nothing of what it should.
"""

from __future__ import annotations

import asyncio
import contextvars
import re
from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from nanomuse import prompts
from nanomuse.agent.calling import Calling
from nanomuse.agent.core import Incoming
from nanomuse.logger import logger
from nanomuse.permissions import MODES, Level
from nanomuse.schema import Message
from nanomuse.sentinel.gate import Late, current_task
from nanomuse.sentinel.handover import bring_back, hand_over
from nanomuse.server import ask_note
from nanomuse.server.events import new_id
from nanomuse.server.failures import HOME_ONLY
from nanomuse.speech.text import Cutter, Piece, sentences

if TYPE_CHECKING:
    from nanomuse.server.service import MuseService, Thread

#: without a sign of the voice for so long the connection is lost; it reports every few seconds
SILENT_S = 30.0
#: a sentence takes half a minute at most; one that is not played for so long never will be
STUCK_S = 60.0
#: works Puck hands over at a time: a model that goes round in circles must not begin a hundred
MOST_BESIDE = 8
#: sentences of such a result that are told; the rest is in its chat
MOST_TOLD = 8

#: before the title of a piece of work Puck was asked for: what is told of it begins with "Done"
_DONE = "\0"

#: what became of reading a question
_READ, _IN_APP = "read", "read, to be answered in the app"

#: words that answer what was just asked, and stop
_NO = re.compile(
    r"^(?:nein|nee|ne|no|nope|nicht|bitte nicht|lieber nicht|auf keinen fall|don'?t|do not|cancel"
    r"|abbrechen|lass(?: es)?|vergiss es|不|不要|不用|别|取消|いいえ|いや|やめて)\b",
    re.IGNORECASE,
)
_STOP = re.compile(
    r"^(?:stop+|stopp|halt|warte|hör auf|aufhören|wait|停|停下|等等|止めて|ストップ|待って)\b",
    re.IGNORECASE,
)
#: a yes and nothing besides: "yes, but on Saturday" is a new wish, and the model hears it
_YES = re.compile(
    r"(?:ja+|jo|jep|jawohl|klar|gerne?|okay|ok|yes|yeah|yep|sure|go ahead|do it|send it|mach (?:das|es|mal)"
    r"|tu (?:das|es)|(?:schick|send)e? (?:sie|es|ihn|das)(?: ab| los)?|(?:schick|send)e? ab|einverstanden"
    r"|passt|genau|好的?|可以|行|是的?|发吧|はい|うん|ええ|お願いします?|送って)"
    r"(?:[\s,.!、，。]+(?:ja+|bitte|gerne?|klar|okay|ok|please|puck|danke|thanks?|mach (?:das|es|mal)"
    r"|tu (?:das|es)|(?:schick|send)e? (?:sie|es|ihn|das)(?: ab| los)?|(?:schick|send)e? ab|do it|send it"
    r"|yes|sure|go ahead|吧|请|お願いします?))*[\s.!。！]*",
    re.IGNORECASE,
)
_LINES: dict[str, dict[str, str]] = {
    "moment": {
        "en": "One moment.",
        "de": "Einen Moment.",
        "zh": "稍等。",
        "ja": "少しお待ちください。",
    },
    "again": {
        "en": "I could not hear that. Please say it again.",
        "de": "Das habe ich nicht verstanden. Sag es bitte noch einmal.",
        "zh": "我没听清，请再说一遍。",
        "ja": "聞き取れませんでした。もう一度お願いします。",
    },
    "there": {
        "en": "Are you still there?",
        "de": "Bist du noch da?",
        "zh": "你还在吗？",
        "ja": "まだいらっしゃいますか？",
    },
    "aloud": {
        "en": "The answer is very personal. Shall I say it aloud?",
        "de": "Die Antwort ist sehr persönlich. Soll ich sie laut sagen?",
        "zh": "这个回答很私密，要我念出来吗？",
        "ja": "とても個人的な内容です。声に出して読みますか？",
    },
    "in_chat": {
        "en": "The answer is in the chat.",
        "de": "Die Antwort steht im Chat.",
        "zh": "回答在聊天里。",
        "ja": "回答はチャットにあります。",
    },
    "in_app": {
        "en": "The question is waiting in the app. You can answer it there.",
        "de": "Die Frage wartet in der App. Dort kannst du sie beantworten.",
        "zh": "这个问题在应用里等着，请在那里回答。",
        "ja": "この確認はアプリで待っています。そちらで答えてください。",
    },
    "by_hand": {
        "en": "Please confirm that in the app with Face ID, a passkey or your PIN. I am still here.",
        "de": "Bestätige das bitte in der App, mit Face ID, Passkey oder PIN. Ich bleibe dran.",
        "zh": "请在应用里用面容 ID、通行密钥或 PIN 确认。我不会挂断。",
        "ja": "アプリで、Face ID、パスキー、または PIN で確認してください。通話はこのまま続きます。",
    },
    "unlock": {
        "en": "To confirm that, unlock your device and open Puck. The question is waiting.",
        "de": "Zum Bestätigen musst du dein Gerät entsperren und Puck öffnen. Die Frage wartet.",
        "zh": "要确认，请解锁设备并打开 Puck。这个问题会等着。",
        "ja": "確認するには、端末のロックを解除して Puck を開いてください。質問はそのまま待っています。",
    },
    "confirmed": {
        "en": "It is confirmed.",
        "de": "Es ist bestätigt.",
        "zh": "已经确认。",
        "ja": "確認されました。",
    },
    "closed": {
        "en": "It was not confirmed, and the question is no longer open. Nothing was done.",
        "de": "Es wurde nicht bestätigt, und die Frage ist nicht mehr offen. Es ist nichts passiert.",
        "zh": "没有得到确认，这个问题已经关闭。什么都没有执行。",
        "ja": "確認されないまま、質問は終わりました。何も実行していません。",
    },
    "allowed": {
        "en": "The yes has come.",
        "de": "Das Ja ist angekommen.",
        "zh": "已经收到同意。",
        "ja": "許可を受け取りました。",
    },
    "refused": {
        "en": "It was answered with no.",
        "de": "Es wurde mit Nein beantwortet.",
        "zh": "已经被拒绝了。",
        "ja": "いいえと答えられました。",
    },
    "failed": {
        "en": "That did not work. The chat says why.",
        "de": "Das hat nicht geklappt. Warum, steht im Chat.",
        "zh": "没有成功，原因写在聊天里。",
        "ja": "うまくいきませんでした。理由はチャットにあります。",
    },
    HOME_ONLY: {
        "en": "The model at home did not answer, and I may not ask one on the internet. You can allow that in the chat.",
        "de": "Das Modell zu Hause hat nicht geantwortet, und eines im Internet darf ich nicht fragen. Erlauben kannst du das im Chat.",
        "zh": "家里的模型没有回答，我也不能去问互联网上的模型。你可以在聊天里允许。",
        "ja": "自宅のモデルが答えず、インターネット上のモデルには聞けません。チャットで許可できます。",
    },
    "done": {
        "en": "Done: {title}.",
        "de": "Fertig: {title}.",
        "zh": "已完成：{title}。",
        "ja": "終わりました：{title}。",
    },
    "not_done": {
        "en": "Not finished: {title}. The chat says why.",
        "de": "Nicht fertig geworden: {title}. Warum, steht im Chat.",
        "zh": "没有完成：{title}，原因写在聊天里。",
        "ja": "終わりませんでした：{title}。理由はチャットにあります。",
    },
    "rest": {
        "en": "The rest is in its own chat.",
        "de": "Der Rest steht in einem eigenen Chat.",
        "zh": "其余内容在单独的聊天里。",
        "ja": "続きは別のチャットにあります。",
    },
}


def fixed_lines(language: str) -> set[str]:
    short = language.split("-")[0].lower()
    return {lines.get(short, lines["en"]) for lines in _LINES.values()}


def _yes(text: str) -> bool:
    return bool(_YES.fullmatch(text.strip()))


def _short(pattern: re.Pattern[str], text: str) -> bool:
    """Whether ``text`` is little more than that one word."""
    said = text.strip(" .,!?。，！？")
    # Chinese and Japanese have no spaces, so no end of a word to look for
    asian = bool(re.search(r"[぀-ヿ一-鿿]", said))
    if len(said) > (8 if asian else 30) or (not asian and len(said.split()) > 4):
        return False
    return bool(pattern.search(said) or (asian and re.match(pattern.pattern[:-2], said)))


@dataclass
class Part:
    n: int
    said: str
    words: str
    #: how much of it was played, 0 to 1
    heard: float = 0.0


@dataclass(eq=False)
class Talk:
    """One thing Puck says: a reply, a question, or a line of its own."""

    parts: list[Part] = field(default_factory=list)
    #: nothing comes after these parts
    whole: bool = False
    #: the bubble of a reply, and the message in the model's history
    event: str = ""
    message: Message | None = None
    card: str = ""
    #: for a question: what the button on the call has to bring back; "" when it gets none
    seen: str = ""
    #: a question whose yes takes a proof in the app
    by_hand: bool = False
    #: very personal, and nobody has said yet that it may be heard
    withheld: bool = False
    #: the chat of the work whose result this is: it is no reply, so it stays whole in the chat, and
    #: when nothing of it is heard it is a notification
    result_of: str = ""
    #: and it was said that the chat has it
    in_chat: bool = False

    @property
    def over(self) -> bool:
        return self.whole and all(p.heard >= 1 for p in self.parts)

    def heard(self) -> str:
        """The words that were played."""
        out = []
        for part in self.parts:
            if part.heard >= 1:
                out.append(part.words)
                continue
            # of a sentence that stands for a password, nothing of the real one was said
            if part.heard > 0 and part.said == part.words:
                at = int(len(part.said) * part.heard)
                start = part.said[:at]
                if " " in part.said and part.said[at : at + 1].strip():
                    start = start.rpartition(" ")[0]
                out.append(start.strip())
            break
        return " ".join(p for p in out if p)


class Call:
    def __init__(self, calls: Calls, thread: Thread, language: str, private: bool):
        self.calls, self.svc, self.thread = calls, calls.svc, thread
        self.language = language
        #: only the person hears it (headphones); the device knows that
        self.private = private
        #: the app is not in front or the device is locked: nothing can be shown there now
        self.away = False
        self._confirming = False
        self.mode = Calling(prompts.CALL, news=self._news)
        #: what is to be said and done, for whoever has the voice
        self.out: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.ended = ""
        self.talks: list[Talk] = []
        self._growing: tuple[Talk, Cutter] | None = None
        self._withheld: list[Talk] = []
        self._numbers = 0
        self._speaking = False
        self._busy = thread.busy
        self._tools: set[str] = set()
        # "Aloud?" was asked, and what the person said to it
        self._asking = False
        self._aloud: bool | None = None
        #: what a yes to a question has to bring back; without it there is none on the call
        self._seen: dict[str, str] = {}
        #: the first line of a question, as it is read out: what a yes or a no is about
        self._about: dict[str, str] = {}
        #: questions raised in this call that are open, and what became of reading them
        self.cards: dict[str, str] = {}
        #: those of them that take a proof, and whether it was said that the device is locked
        self._by_hand: dict[str, bool] = {}
        self._later: deque[tuple[str, str, bool]] = deque()
        self._own_answer = ""
        #: the question that was the last thing said, so that a short no is meant for it
        self._just_read = ""
        self._result_of = ""
        self._told_model: list[str] = []
        #: the chats of the work that goes on beside, and what it is called
        self.beside: dict[str, str] = {}
        self._watch: asyncio.TimerHandle | None = None
        self._owed: asyncio.TimerHandle | None = None
        self.alive()

    # ------------------------------------------------------------------ what the voice does
    @property
    def _free(self) -> bool:
        """Whether Puck may act by itself, and so takes a spoken yes and says what it has."""
        return MODES.get(self.svc.settings.sentinel.mode) == Level.INDEPENDENT

    def alive(self) -> None:
        """The voice is there. To be said every few seconds, whatever else happens."""
        if self._watch is not None:
            self._watch.cancel()
        if not self.ended:
            loop = asyncio.get_running_loop()
            self._watch = loop.call_later(SILENT_S, self._lost, "no sign of the voice")

    def heard(self, text: str) -> None:
        """The person said something, whole."""
        text = text.strip()
        if not text or not self._there():
            return
        self.alive()
        if self._asking and self._answer_aloud(text):
            return
        self.interrupt()
        stop = _short(_STOP, text)
        card, self._just_read = self._just_read, ""
        if card and _short(_NO, text):
            self._decline(card)
        elif card in self._by_hand and _yes(text):
            # their yes brings up what confirms it, on every level, and is none by itself
            self.svc.show_on_call(self.thread, text)
            self._prove(card, yes=True)
            self._remind(card)
            return
        elif card and _yes(text) and self._free:
            try:
                taken = self.yes(card, self._seen.get(card, ""))
            except ValueError:
                # this step wants more than a word: it goes on waiting in the app
                self._line("in_app")
                taken = True
            if taken:
                self.svc.show_on_call(self.thread, text)
                return
        if not self.svc.say_on_call(self.thread, text, self.language, self.mode):
            return
        run = self.thread.running
        if run is not None and run.run == "person" and (stop or not self._tools or self._stuck()):
            # it has not begun to act on anything: better one answer to all that was said
            self.svc.pause_thread(self.thread)

    def speaking(self, on: bool) -> None:
        """The person is speaking, or has stopped. While they are, Puck begins nothing new."""
        self.alive()
        self._speaking = on
        self._stir()
        if not on:
            self._next()

    def said(self, n: int, share: float = 1.0) -> None:
        """Sentence ``n`` was played, up to ``share`` of it. To be told of every one."""
        self.alive()
        for talk in self.talks:
            for part in talk.parts:
                if part.n == n:
                    part.heard = max(part.heard, min(1.0, share))
                    self._stir()
                    if talk.over:
                        self._finish(talk)
                    return

    def interrupt(self) -> None:
        """The person speaks over the voice: it is silent now, and what was not heard was not
        said."""
        if self.ended:
            return
        talks, self.talks = self.talks, []
        growing, self._growing = self._growing, None
        if growing is not None and growing[0] not in talks:
            talks.append(growing[0])
        if growing is not None and growing[0].withheld:
            self._growing = growing  # nothing of it sounds yet; "Aloud?" is still open
            talks.remove(growing[0])
        if not talks:
            return
        self._hush()
        agent = self.thread.agent
        for talk in talks:
            if talk.result_of:
                self._unheard(talk)
            elif talk.card:
                *before, last = talk.parts
                if last.heard > 0 and all(p.heard >= 1 for p in before):
                    self._was_read(talk)  # they answered while its last words were spoken
                else:
                    self.cards[talk.card] = "not read to the end"
            elif talk.message is not None:
                if talk.over:
                    continue
                heard = talk.heard()
                agent.cut_reply(talk.message, heard)
                if heard:
                    self.svc.ui.patch(self.thread.id, talk.event, text=heard, interrupted=True)
                else:
                    self.thread.timeline.remove(talk.event)
                    self.svc.bus.publish(
                        {"kind": "event_removed", "thread": self.thread.id, "id": talk.event}
                    )
                self._note_cut(heard)
            elif growing is not None and talk is growing[0]:
                self._cut_growing(talk)
        self._release()

    def yes(self, card: str, seen: str, on: str = "") -> bool:
        """The button on the call, or a clear word: only once the question was heard. What the
        server raises for a step that needs a proof is the caller's; the call goes on."""
        if card in self.cards and self.svc.ui.wants_hand(card):
            return self.svc.decide(card, True, on=on)  # which raises it
        if self.cards.get(card) != _READ or not seen or seen != self._seen.get(card):
            return False
        self._own_answer = card
        try:
            return self.svc.decide(card, True, on=on)
        finally:
            self._own_answer = ""

    def no(self, card: str) -> bool:
        """The button beside it. A no needs no reading to the end, and is said, as one from
        another device is."""
        return card in self.cards and self.svc.decide(card, False)

    @property
    def confirming(self) -> bool:
        """The app shows what confirms a question. With no such question open there is nothing to
        show, whatever the app said last: a call does not stay on for ever by it."""
        return self._confirming and bool(self._by_hand)

    @property
    def quiet(self) -> bool:
        """Nobody says anything, and nothing is on its way."""
        return not (self.talks or self._growing or self._speaking or self.svc.has_run(self.thread))

    @property
    def waits_for_words(self) -> bool:
        busy = self.talks or self._speaking or self.confirming
        return self.svc.has_run(self.thread) and not busy

    def say(self, which: str) -> None:
        """One of the lines that need no model."""
        if not self.ended:
            self._line(which)

    def output(self, private: bool, away: bool = False, confirming: bool = False) -> None:
        """How it is on the device: headphones or not, whether the app can show something, and
        whether it shows what confirms a question. Until that is closed Puck begins nothing new,
        since a screen reader is reading there."""
        self.private, self.away, self._confirming = private, away, confirming
        if away:
            for card, told in self._by_hand.items():
                if not told and self.cards.get(card) == _READ:
                    self._remind(card)
                    break
        self._next()

    def hang_up(self) -> None:
        self.calls.end("hung_up", self)

    # ------------------------------------------------------------------ what happens in the chat
    def on_message(self, msg: dict[str, Any]) -> None:
        kind = msg.get("kind")
        mine = msg.get("thread") == self.thread.id
        if kind == "delta" and mine:
            self._written(str(msg["id"]), str(msg["text"]))
        elif kind == "stream_end" and mine and msg.get("discard"):
            self._growing = None
        elif kind == "event":
            self._happened(msg["event"])
        elif kind == "update":
            self._changed(msg["event"])
        elif kind == "thread" and msg["thread"].get("id") == self.thread.id:
            busy = bool(msg["thread"].get("busy"))
            if busy != self._busy:
                self._busy = busy
                self._tools.clear()
                self._tell("working", on=busy)
            if not busy:
                self._growing = None  # broken off: it became no reply
                self._next()

    def _written(self, sid: str, text: str) -> None:
        run = self.thread.running
        if run is None or run.run != "person" or self.thread.stopping:
            return
        if self._growing is None:
            self._growing = (self._reply(sid), Cutter(self.language))
        talk, cutter = self._growing
        self._add(talk, cutter.feed(text))

    def _happened(self, event: dict[str, Any]) -> None:
        kind, thread = event.get("type"), event.get("thread")
        waits = event.get("status") == "pending"
        if kind == "approval" and waits and thread in (self.thread.id, *self.beside):
            self.cards[event["id"]] = "not read yet"
            self._later.append(("card", event["id"], False))
            self._next()
        elif thread != self.thread.id or event.get("source"):
            return
        elif kind == "assistant" and not event.get("interrupted"):
            self._replied(event)
        elif kind == "tool" and event.get("status") == "running":
            self._tools.add(event["id"])
        elif kind == "question" and waits:
            self._line_of(str(event.get("text") or ""))
        elif kind == "notice" and event.get("level") == "error":
            self._line(HOME_ONLY if event.get("code") == HOME_ONLY else "failed")

    def _replied(self, event: dict[str, Any]) -> None:
        """A reply is complete: the one that was streaming, or one that comes in one piece."""
        growing, self._growing = self._growing, None
        if growing is not None and growing[0].event == event["id"]:
            talk, rest = growing[0], growing[1].end()
        else:
            talk, cutter = self._reply(event["id"]), Cutter(self.language)
            text = str(event.get("text") or "")
            rest = [*cutter.feed(text), *cutter.end()]
        history = self.thread.agent.messages
        talk.message = history[-1] if history else None
        self._add(talk, rest)
        talk.whole = True
        if not talk.parts:
            if str(event.get("text") or "").strip():  # and not only what it thought
                self._line("in_chat")  # a table or code and nothing else
        elif talk.over:
            self._finish(talk)

    def _changed(self, event: dict[str, Any]) -> None:
        if event.get("type") == "tool" and event.get("status") != "running":
            self._tools.discard(event["id"])
        elif event.get("type") == "approval" and event.get("status") != "pending":
            self._answered(event)

    # ------------------------------------------------------------------ speaking
    def _tell(self, kind: str, **body: Any) -> None:
        self.out.put_nowait({"kind": kind, **body})

    def _hush(self) -> None:
        self._tell("hush", n=self._numbers)
        self._stir()

    def _reply(self, sid: str) -> Talk:
        talk = Talk(event=sid, result_of=self._result_of)
        personal = self.thread.id in self.svc.ui.kept
        if personal and not (self._free or self.private or self._aloud):
            talk.withheld = True
            self._withheld.append(talk)
        return talk

    def _add(self, talk: Talk, pieces: list[Piece]) -> None:
        for piece in pieces:
            self._numbers += 1
            talk.parts.append(Part(self._numbers, piece.said, piece.words))
            if not talk.withheld:
                self._sound(talk, talk.parts[-1])
        if talk.withheld and talk.parts and not self._asking:
            if self._aloud is None:
                self._asking = True
                self._line("aloud")
            elif not talk.in_chat:
                talk.in_chat = True
                self._keep_silent()

    def _sound(self, talk: Talk, part: Part) -> None:
        if talk not in self.talks:
            self.talks.append(talk)
        self._just_read = talk.card
        self._tell("say", n=part.n, text=part.said, **({"card": talk.card} if talk.card else {}))
        self._stir()

    def _line(self, which: str, **words: str) -> None:
        lines = _LINES[which]
        said = lines.get(self.language.split("-")[0].lower(), lines["en"])
        self._line_of(said.format(**words))

    def _line_of(self, text: str) -> None:
        """Something that is said and is no reply: it is in no history."""
        self._speak(Talk(), text)

    def _speak(self, talk: Talk, text: str) -> None:
        self._add(talk, [Piece(s, s) for s in sentences(text, self.language)])
        talk.whole = True

    def _finish(self, talk: Talk) -> None:
        if talk in self.talks:
            self.talks.remove(talk)
        if talk.card and talk.card in self.cards:
            self._was_read(talk)
        self._stir()
        self._release()
        self._next()

    def _was_read(self, talk: Talk) -> None:
        self.cards[talk.card] = _READ if talk.seen or talk.by_hand else _IN_APP
        if talk.by_hand:
            self._prove(talk.card)
            return
        self._seen[talk.card] = talk.seen
        if talk.seen:
            self._tell("ready", card=talk.card, seen=talk.seen, about=self._about[talk.card])

    def _unheard(self, talk: Talk) -> None:
        if not talk.heard() and (event := self.thread.timeline.get(talk.event)):
            self.svc.answer_ready(talk.result_of, str(event.get("text") or ""))

    def _cut_growing(self, talk: Talk) -> None:
        """The reply is still being written: the run ends, and what was heard is its reply."""
        heard = talk.heard()
        sid = self.svc.ui.cut_stream(self.thread.id)
        if heard:
            self.thread.agent.said(heard, interrupted=True)
            self.svc.ui.emit(
                {
                    "id": sid,
                    "type": "assistant",
                    "thread": self.thread.id,
                    "text": heard,
                    "final": True,
                    "interrupted": True,
                }
            )
        self._note_cut(heard)
        self.svc.pause_thread(self.thread)

    def _note_cut(self, heard: str) -> None:
        self._told_model.append(
            "They interrupted you: of your last reply they heard only what stands above."
            if heard
            else "They interrupted you before they heard anything of your last reply."
        )

    def _next(self) -> None:
        """When it is quiet: the next question, or the news of work that went on beside."""
        while (
            self._later
            and not (self.ended or self._speaking or self.talks or self._growing or self._asking)
            and not self.confirming
            and not (self.thread.busy or self.thread.behind or not self.thread.inbox.empty())
        ):
            what, name, failed = self._later.popleft()
            if what == "card":
                self._ask(name)
            elif what == "read":
                self._ask(name, whole=True)
            else:
                self._bring(name, failed)

    # ------------------------------------------------------------------ very personal
    def _answer_aloud(self, text: str) -> bool:
        """What was said to "Aloud?". Whether that is all it was."""
        self._asking = False
        no = _short(_NO, text) or _short(_STOP, text)
        # anything else is no answer: the next time it is asked again
        self._aloud = True if _yes(text) else False if no else None
        question = [t for t in self.talks if not t.message]
        if question:
            self.talks = [t for t in self.talks if t not in question]
            self._hush()
        if not self._aloud:
            for talk in self._withheld:
                talk.in_chat = True
            self._keep_silent(say=no)
            return no
        withheld, self._withheld = self._withheld, []
        for talk in withheld:
            talk.withheld = False
            for part in talk.parts:
                self._sound(talk, part)
        return True

    def _keep_silent(self, say: bool = True) -> None:
        """It is not said, and the chat has it."""
        self._withheld.clear()
        if say and not self.talks:
            self._line("in_chat")
        self._next()

    # ------------------------------------------------------------------ questions
    def _request(self, card: str) -> tuple[dict[str, Any] | None, Any]:
        return self.svc.ui.card(card), self.svc.ui.asked.get(card)

    def _ask(self, card: str, whole: bool = False) -> None:
        event, request = self._request(card)
        if card not in self.cards or event is None or request is None:
            return
        german = self.svc._german()
        if self._free:
            words, may = ask_note.asked_aloud(event, request, german, whole)
        else:
            words, may = ask_note.aloud(event, request, german)
        self._about[card] = words.split("\n")[0][:200]
        self.cards[card] = "being read"
        confirm = self.svc.ui.confirm
        if self.svc.ui.wants_hand(card) and confirm is not None:
            if confirm.damaged:
                self._speak(Talk(card=card), f"{words}\n{confirm.damaged_words(german)}")
                return
            self._by_hand.setdefault(card, False)
            self._speak(Talk(card=card, by_hand=True), f"{words}\n{self._how(card)}")
            return
        talk = Talk(card=card, seen=ask_note.seen(card, words, "") if may else "")
        self._speak(talk, words if may else f"{words}\n{self._noted('in_app')}")

    def _noted(self, which: str) -> str:
        # in the language of the question, which the note is written in
        return _LINES[which]["de" if self.svc._german() else "en"]

    def _how(self, card: str) -> str:
        """What to do to confirm it, for where the device is now."""
        if self.away:
            self._by_hand[card] = True
        return self._noted("unlock" if self.away else "by_hand")

    def _remind(self, card: str) -> None:
        self._line_of(self._how(card))
        self._just_read = card  # a no after it is still meant for the question

    def _prove(self, card: str, yes: bool = False) -> None:
        """The app may show what confirms it. ``yes``: they said yes, so it is to come up now."""
        self._tell("proof", card=card, about=self._about[card], yes=yes)

    def _stuck(self) -> bool:
        """Whether the run itself waits for an answer: a question no other way was found for."""
        asked = self.svc.ui.asked
        return any(
            (request := asked.get(card)) is not None
            and request.wait_s is None
            and self.thread.timeline.get(card) is not None
            for card in self.cards
        )

    def _current(self) -> str:
        """The question the person last heard of."""
        known = [c for c, state in self.cards.items() if state != "not read yet"]
        return known[-1] if known else ""

    def _decline(self, card: str) -> None:
        event = self.svc.ui.card(card)
        if event is not None:
            self._told_model.append(f"They said no, and it was not done: {event.get('summary')}.")
            self._own_answer = card
            self.svc.decide(card, False)
            self._own_answer = ""

    def waiting_step(self, action: str) -> bool:
        card = self._current() or next(iter(self.cards), "")
        if not card:
            return False
        if action == "withdraw":
            self._own_answer = card
            done = self.svc.decide(card, False)
            self._own_answer = ""
            return done
        self._later = deque(one for one in self._later if one[1] != card)
        self._later.appendleft(("read", card, False))
        return True

    def _answered(self, event: dict[str, Any]) -> None:
        """A question is settled, here or on another device, or nobody waits for it any more."""
        card, status = event["id"], event.get("status")
        by_hand = self._by_hand.pop(card, None) is not None
        if self.cards.pop(card, None) is None:
            return
        self._later = deque(one for one in self._later if one[1] != card)
        self._tell("card_over", card=card, status=status)
        reading = next((t for t in self.talks if t.card == card), None)
        if reading is not None:
            self.talks.remove(reading)
            self._hush()
            for talk in self.talks:
                for part in talk.parts:
                    if part.heard < 1:
                        self._tell("say", n=part.n, text=part.said)
        if card == self._own_answer:
            return
        if status == "approved":
            self._line("confirmed" if event.get("confirmed") else "allowed")
        elif status == "denied":
            self._told_model.append(f"They said no, and it was not done: {event.get('summary')}.")
            self._line("refused")
        elif by_hand:
            self._told_model.append(
                f"It was not confirmed in time, and it was not done: {event.get('summary')}."
            )
            self._line("closed")

    # ------------------------------------------------------------------ work beside
    def done(self, thread: str, text: str, failed: bool) -> None:
        self._results[thread] = text
        self._later.append(("done", thread, failed))
        self._next()

    @property
    def _results(self) -> dict[str, str]:
        return self.calls.results

    def _bring(self, thread: str, failed: bool) -> None:
        lead, result = self.beside.get(thread, ""), self._results.pop(thread, "")
        if lead.startswith(_DONE):
            lead = self._words("not_done" if failed else "done").format(title=lead[len(_DONE) :])
        personal = thread in self.svc.ui.kept
        told = [] if failed else sentences(result, self.language)
        if personal and not (self._free or self.private or self._aloud):
            told, more = [], True
        else:
            more = len(told) > MOST_TOLD
            bring_back(self.svc.app.sentinel, thread, self.thread.id)
        rest = [self._words("rest")] if more else []
        text = " ".join(part for part in (lead, *told[:MOST_TOLD], *rest) if part)
        message = self.thread.agent.said(text)
        if personal and told:
            message.meta["stays_here"] = True
            self.svc.ui.stays_here(self.thread.id)
        self._result_of = thread
        self.svc.ui.emit(
            {"type": "assistant", "thread": self.thread.id, "text": text, "final": True}
        )
        self._result_of = ""
        self.svc.bus.publish({"kind": "thread", "thread": self.thread.meta()})

    def _words(self, which: str) -> str:
        return _LINES[which].get(self.language.split("-")[0].lower(), _LINES[which]["en"])

    # ------------------------------------------------------------------ for the model
    def _news(self) -> list[str]:
        told, self._told_model = self._told_model, []
        for card, state in self.cards.items():
            event = self.svc.ui.card(card)
            if event is not None:
                told.append(f"Waits for their yes: {event.get('summary')} ({state}).")
        return told

    # ------------------------------------------------------------------ an end in any case
    def _there(self) -> bool:
        if not self.ended and self.svc.threads.get(self.thread.id) is not self.thread:
            self.calls.end("gone", self)
        return not self.ended

    def _stir(self) -> None:
        """What is to be played has changed, or was played. For as long as there is something, the
        next of it has to follow."""
        if self._owed is not None:
            self._owed.cancel()
            self._owed = None
        if any(p.heard < 1 for t in self.talks for p in t.parts) and not self.ended:
            loop = asyncio.get_running_loop()
            self._owed = loop.call_later(STUCK_S, self._stuck_sound)

    def _stuck_sound(self) -> None:
        if self._speaking:
            self._stir()  # it is silent because they speak, for as long as they do
        else:
            self._lost("it plays nothing")

    def _lost(self, why: str) -> None:
        logger.info("call: lost, {}", why)
        self.calls.end("lost", self)

    def _release(self) -> None:
        """Replies that were spoken or cut may go to the other devices now."""
        self.svc.sync.turn_finished(self.thread)

    def close(self, reason: str) -> list[Talk]:
        """Over. The replies of which nothing was heard yet."""
        self.ended = reason
        for timer in (self._watch, self._owed):
            if timer is not None:
                timer.cancel()
        for talk in self.talks:
            if talk.result_of:
                self._unheard(talk)
        unheard = [
            t
            for t in self.talks
            if t.event
            and not t.result_of
            and t.whole
            and t.parts
            and not any(p.heard for p in t.parts)
        ]
        self.talks.clear()
        self._withheld.clear()
        self._growing = None
        self._tell("end", reason=reason)
        return unheard


class Calls:
    """The call that is on. A person is in one at a time."""

    def __init__(self, svc: MuseService):
        self.svc = svc
        self.call: Call | None = None
        #: results of work beside that nobody has heard yet, by its chat
        self.results: dict[str, str] = {}

    def check(self, thread_id: str) -> Thread:
        """The chat, when a call can be made in it."""
        thread = self.svc.threads.get(thread_id)
        if thread is None or not self.svc.sync.visible(thread):
            raise KeyError(thread_id)
        if thread.device or self.svc.hub.turns.owns_input(thread_id):
            raise ValueError("this chat belongs to another device")
        return thread

    def start(self, thread_id: str, language: str = "", private: bool = False) -> Call:
        """``private``: only the person hears it, for instance over headphones."""
        svc, thread = self.svc, self.check(thread_id)
        self.end("replaced")
        if language:
            thread.agent.ui_language = language
        call = self.call = Call(
            self, thread, language or svc._reply_language() or thread.agent.ui_language, private
        )
        waiting = [thread.inbox.get_nowait() for _ in range(thread.inbox.qsize())]
        for item in waiting:
            if isinstance(item, Incoming) and self.goes_beside(item):
                self.beside(thread, item)
            else:
                thread.inbox.put_nowait(item)
        svc.ui.on_call.add(thread.id)
        svc.bus.listeners.append(call.on_message)
        logger.info("call: begun")
        return call

    def end(self, reason: str, call: Call | None = None) -> None:
        """Over: the voice stops, the work does not. ``call``: only when it is this one."""
        svc, ending = self.svc, self.call
        if ending is None or (call is not None and call is not ending):
            return
        self.call = None
        svc.bus.listeners.remove(ending.on_message)
        thread = ending.thread
        svc.ui.on_call.discard(thread.id)
        unheard = ending.close(reason)
        logger.info("call: over ({})", reason)
        if reason == "server":
            return
        gone = reason == "gone" or svc.threads.get(thread.id) is not thread
        for what, name, failed in ending._later:
            if what == "done":
                svc.answer_ready(name, self.results.pop(name, ""), failed)
        if gone:
            return
        svc._ensure_worker(thread)
        svc.sync.turn_finished(thread)
        if unheard and (event := thread.timeline.get(unheard[-1].event)):
            svc.answer_ready(thread.id, str(event.get("text") or ""))

    def gone(self, thread_id: str) -> None:
        """The chat is deleted, emptied or moved."""
        if self.call is not None and self.call.thread.id == thread_id:
            self.end("gone")

    def stopped(self, thread_id: str) -> bool:
        """The stop button, pressed while something is said."""
        if self.call is None or self.call.thread.id != thread_id or not self.call.talks:
            return False
        self.call.interrupt()
        return True

    def mode(self, thread_id: str) -> Calling | None:
        """How to speak to the model in this chat while the person is on the phone in it."""
        on = self.call is not None and self.call.thread.id == thread_id
        return self.call.mode if on and self.call is not None else None

    def holds(self, event_id: str) -> bool:
        """Whether this reply is being spoken, so that how much of it was said is still open."""
        return self.call is not None and any(t.event == event_id for t in self.call.talks)

    # ------------------------------------------------------------------ work beside
    def goes_beside(self, incoming: Incoming) -> bool:
        """Whether nobody waits for this at the other end: a routine, a goal, a reminder."""
        return self.call is not None and incoming.run in ("schedule", "feed", "goal")

    def beside(self, thread: Thread, incoming: Incoming) -> None:
        """What would begin in the chat of the call goes on in one of its own."""
        label = thread.purposes.pop(incoming.text, "")
        kind, _, name = label.rpartition(": ")
        # a reminder speaks for itself; of the others one hears first what it is
        child = self._begin(name or label, "" if kind == "Reminder" else f"{name}:", incoming)
        if label:
            child.purposes[incoming.text] = label
        bring_back(self.svc.app.sentinel, thread.id, child.id)

    def in_background(self, title: str, text: str) -> str:
        """Begin a piece of work in a chat of its own, with the rights of the run that asks."""
        svc, call, task = self.svc, self.call, current_task()
        if call is None or task is None or task.conversation_id != call.thread.id:
            raise ValueError("there is no call; do it here")
        under_way = [t for i in call.beside if (t := svc.threads.get(i)) and svc.has_run(t)]
        if len(under_way) >= MOST_BESIDE:
            raise ValueError("enough is under way already; wait until one of them is done")
        title, again = title or text[:60], new_id("task")
        thread = self._begin(
            title,
            _DONE + title,
            Incoming(f"{text}\n\n{prompts.BESIDE_CALL}", task=again, relayed=True),
        )
        hand_over(svc.app.sentinel, task, thread.id, again)
        svc.ui.emit({"type": "notice", "level": "info", "text": text, "thread": thread.id})
        return thread.id

    def _begin(self, title: str, lead: str, incoming: Incoming) -> Thread:
        assert self.call is not None
        chat = self.call.thread
        thread = self.svc.create_thread(title)
        thread.agent.ui_language = incoming.language = chat.agent.ui_language
        incoming.beside = chat.id
        self.call.beside[thread.id] = lead
        thread.inbox.put_nowait(incoming)
        # a run of its own: nothing of the one that asked for it goes along unseen. It begins
        # when the caller is through
        contextvars.Context().run(self.svc._ensure_worker, thread)
        return thread

    def is_beside(self, thread: Thread) -> bool:
        """Whether this chat works beside the call that is on, which tells what comes of it."""
        return self.call is not None and thread.id in self.call.beside

    def brings(self, thread: Thread, text: str, failed: bool = False) -> bool:
        if self.call is None or not self.is_beside(thread):
            return False
        self.call.done(thread.id, text, failed)
        return True

    def finished(self, thread: Thread, text: str, failed: bool) -> bool:
        """A run has ended. Whether the person hears of it from here."""
        run, call = thread.running, self.call
        if self.brings(thread, text, failed):
            return True
        if run is None or run.run != "person":
            return False
        if run.beside or (run.call and (call is None or call.mode is not run.call)):
            self.svc.answer_ready(thread.id, text, failed)
            return True
        return run.call is not None

    def waiting_step(self, action: str) -> bool:
        return self.call is not None and self.call.waiting_step(action)

    def late(self, thread: Thread, late: Late) -> None:
        """A step that waited beside a call was agreed to and done: its task goes on."""
        self.svc.ui.emit(
            {"type": "notice", "level": "info", "text": late.summary, "thread": thread.id}
        )
        thread.inbox.put_nowait(
            Incoming(
                prompts.LATE_STEP.format(
                    step=late.summary, result=late.result.for_model(20_000), work=late.task.purpose
                ),
                language=thread.agent.ui_language,
                task=late.task.id,
                relayed=True,
                call=self.mode(thread.id),
            )
        )
        contextvars.Context().run(self.svc._ensure_worker, thread)


__all__ = ["Call", "Calls", "fixed_lines"]
