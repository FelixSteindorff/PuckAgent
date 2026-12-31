"""A real server with an invented till, for confirm.mjs. ``/test/buy`` makes the agent want to buy
something, ``/test/bought`` says what it bought. Beside it runs the guard of a password vault with
a pretended password manager behind it; ``/test/code`` gives a code to connect to it."""

import json
import sys
import threading
import time
from pathlib import Path

import uvicorn
from starlette.responses import JSONResponse

root = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(root), str(root / "tresor"), str(root / "tresor" / "tests")]

from fakes import FakeProvider  # noqa: E402
from person import Person  # noqa: E402
from puck_proof.box import Store  # noqa: E402
from puck_tresor.desk import Desk  # noqa: E402
from puck_tresor.guard import Guard  # noqa: E402
from puck_tresor.pair import new_code  # noqa: E402
from puck_tresor.server import make_server  # noqa: E402

from nanomuse.config import Settings  # noqa: E402
from nanomuse.llm import MockLLM  # noqa: E402
from nanomuse.schema import Function, LLMResponse, ToolCall  # noqa: E402
from nanomuse.server import create_app  # noqa: E402
from nanomuse.server.service import MuseService  # noqa: E402
from nanomuse.tresor import TresorKey  # noqa: E402
from tests.test_confirm import Shop  # noqa: E402

folder, port = Path(sys.argv[1]), int(sys.argv[2])
settings = Settings()
settings.data_dir, settings.agent.workspace = folder / "data", folder / "workspace"
settings.llm.api_key, settings.llm.stream = "test", False
settings.server.token = "throwaway-token"
settings.ensure_dirs()
llm = MockLLM([])
service = MuseService(settings, llm=llm)
shop = Shop(bought=[])
service.app.tools.add(shop)
(folder / "vault").mkdir()
store, token = Store(folder / "vault", b"k" * 40), "t" * 40
desk = Desk(store, FakeProvider(), Guard)
person = Person(desk.public()["key"], desk.person)
person.pair(new_code(store, time.time()))
person.change("pin", pin="olive-52")
guard = make_server(desk, token, ("127.0.0.1", 0))
threading.Thread(target=guard.serve_forever, daemon=True).start()
service.use_tresor(TresorKey(f"http://127.0.0.1:{guard.server_address[1]}", token))

app = create_app(settings, service)
count = 0


@app.middleware("http")
async def test_lines(request, go_on):
    global count
    if request.url.path == "/test/buy":
        count += 1
        call = ToolCall(function=Function(name="shop", arguments=json.dumps({"n": count})))
        llm.script += [LLMResponse(tool_calls=[call]), LLMResponse(content="All right.")]
        return JSONResponse(count)
    if request.url.path == "/test/bought":
        return JSONResponse(shop.bought)
    if request.url.path == "/test/code":
        return JSONResponse(new_code(store, time.time()))
    if request.url.path == "/test/opened":
        return JSONResponse([line["what"] for line in desk.state["history"]])
    return await go_on(request)


uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
