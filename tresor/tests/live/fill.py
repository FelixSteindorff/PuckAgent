"""Puck in its real image, signing in at the shop of shop.py with the real tools. Started as
root in place of ``nanomuse.launch``; the test answers the question on the person's side."""

import asyncio
import json

SHOP = "https://www.shop.com/login"


async def main() -> None:
    from nanomuse import tresor
    from nanomuse.app import NanoMuseApp
    from nanomuse.config import load_settings
    from nanomuse.schema import Function, ToolCall
    from nanomuse.tools.tresor_tool import SavedLogin
    from nanomuse.ui import HeadlessUI
    from playwright.async_api import BrowserType

    # the browser does not know the authority of this test; nothing else is changed
    launch = BrowserType.launch_persistent_context

    async def trusting(self, *args, **options):  # noqa: ANN001, ANN002, ANN003, ANN202
        return await launch(self, *args, ignore_https_errors=True, **options)

    BrowserType.launch_persistent_context = trusting

    app = NanoMuseApp(load_settings(), HeadlessUI(approve=True))
    browser = next(t for t in app.tools if t.name == "browser")
    pictures: list[str] = []
    browser.on_frame = lambda f: pictures.append(f"{f.url} {f.title} {f.action}")
    login = SavedLogin(
        tresor=tresor.Tresor(tresor.take_key()), sentinel=app.sentinel, browser=browser
    )
    tools = {"browser": browser, "saved_login": login}
    out: list[list[object]] = []

    async def call(tool: str, action: str, **args: str) -> None:
        arguments = json.dumps({"action": action, **args})
        made = ToolCall(function=Function(name=tool, arguments=arguments))
        result = await app.sentinel.guard(made, tools[tool])
        out.append([f"{tool} {action}", result.ok, result.output or result.error])

    said = "Sign in to www.shop.com for me"
    token = app.sentinel.begin_task(said, conversation="c", request=said)
    await call("saved_login", "request", url=SHOP, reason="to look at the orders")
    await call("browser", "navigate", url="https://www.sh0p.com/login")
    await call("saved_login", "fill")
    await call("browser", "navigate", url=SHOP + "?onward")
    await call("saved_login", "fill")
    await call("browser", "navigate", url=SHOP)
    await call("saved_login", "fill")
    await call("saved_login", "code")
    await call("browser", "extract")
    await call("browser", "screenshot")
    await call("saved_login", "lock")
    await call("saved_login", "fill")
    app.sentinel.end_task(token)
    await browser.cleanup()
    print("RESULT " + json.dumps({"calls": out, "pictures": pictures}))


if __name__ == "__main__":
    from nanomuse import cli
    from nanomuse import launch as start

    cli.app = lambda: asyncio.run(main())
    start.main()
