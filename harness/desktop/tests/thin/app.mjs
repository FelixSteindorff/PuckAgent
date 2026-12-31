// The thin app under test, for window.mjs and background.mjs: started with a folder of its own and
// driven through Chromium's debugging port. The app is not told that it is being tested.
import { spawn } from "node:child_process";
import { chmodSync, mkdirSync, readFileSync, readlinkSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

/** Its path; the package fetches the program the first time somebody asks. */
const electron = () => createRequire(import.meta.url)("electron");
export const root = fileURLToPath(new URL("../..", import.meta.url));
const flag = process.argv.indexOf("--app");
export const program = flag > 0 ? [process.argv[flag + 1]] : [electron(), join(root, "out/thin/main.js")];
export const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

/** `privateBus`: this test already runs on a D-Bus of its own, which the app may use. */
export function kit(work, program, privateBus = false) {
  const bin = join(work, "bin");
  mkdirSync(bin);
  const opened = join(work, "opened.txt");
  writeFileSync(opened, "");
  // stands in for the browser and the file manager: writes down what would have been opened
  writeFileSync(join(bin, "xdg-open"), `#!/bin/sh\nprintf '%s\\n' "$1" >> '${opened}'\n`);
  chmodSync(join(bin, "xdg-open"), 0o755);
  const browser = () => readFileSync(opened, "utf8").split("\n").filter(Boolean);

  class App {
    constructor(name, settings = {}) {
      this.home = join(work, name);
      mkdirSync(this.home, { recursive: true });
      writeFileSync(join(this.home, "settings.json"), JSON.stringify(settings));
    }

    env() {
      const env = { ...process.env, HOME: work, XDG_CONFIG_HOME: join(work, "config"), PUCK_PREVIEW_HOME: this.home, PUCK_APP_HOME: this.home, PATH: `${bin}:${process.env.PATH}`, LANGUAGE: "en", LC_ALL: "C.UTF-8" };
      // neither the person's desktop nor their session bus
      for (const name of ["WAYLAND_DISPLAY", ...(privateBus ? [] : ["DBUS_SESSION_BUS_ADDRESS"]), "AT_SPI_BUS_ADDRESS", "ELECTRON_RUN_AS_NODE"]) delete env[name];
      return env;
    }

    start(...more) {
      return spawn(program[0], [...program.slice(1), "--ozone-platform=x11", ...more], { env: this.env(), stdio: ["ignore", "ignore", "pipe"] });
    }

    async open(...more) {
      this.child = this.start("--remote-debugging-port=0", ...more);
      this.port = await new Promise((done, fail) => {
        let text = "";
        const timer = setTimeout(() => fail(new Error(`the app did not start: ${text}`)), 20_000);
        this.child.stderr.on("data", (d) => {
          text += d;
          const found = /DevTools listening on ws:\/\/[^:]+:(\d+)/.exec(text);
          if (found) (clearTimeout(timer), done(Number(found[1])));
        });
        this.child.on("exit", (code) => fail(new Error(`the app ended with ${code}: ${text}`)));
      });
      return this;
    }

    async targets() {
      return (await (await fetch(`http://127.0.0.1:${this.port}/json`)).json()).filter((t) => t.type === "page");
    }

    /** The main window alone, or one of the small ones by its page: `settings.html`. */
    async pages(name = "") {
      const small = /\/(settings|downloads|find|question|allow|confirm)\.html/;
      return (await this.targets()).filter((t) => (name ? t.url.includes(`/${name}`) : !small.test(t.url)));
    }

    /** One command to a page, as the developer tools send it. */
    async command(method, params, name) {
      const [page] = await this.pages(name);
      if (!page) throw new Error(`no window ${name ?? ""}`);
      const socket = new WebSocket(page.webSocketDebuggerUrl);
      try {
        await new Promise((done, fail) => ((socket.onopen = done), (socket.onerror = fail)));
        const answer = new Promise((done, fail) => {
          socket.onmessage = (m) => done(JSON.parse(m.data));
          socket.onclose = () => fail(new Error("the page went away"));
          setTimeout(() => fail(new Error("no answer from the page")), 5_000).unref();
        });
        socket.send(JSON.stringify({ id: 1, method, params }));
        const { result, error } = await answer;
        if (error) throw new Error(error.message);
        return result;
      } finally {
        socket.close();
      }
    }

    /** Runs `code` in a page and gives its value. */
    async run(code, name) {
      const result = await this.command("Runtime.evaluate", { expression: code, awaitPromise: true, returnByValue: true, userGesture: true }, name);
      if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description);
      return result.result.value;
    }

    /** A key that does nothing, pressed by a person as far as the page can tell. */
    async touch() {
      for (const type of ["keyDown", "keyUp"]) await this.command("Input.dispatchKeyEvent", { type, key: "Shift", code: "ShiftLeft", windowsVirtualKeyCode: 16 });
    }

    /** Waits until `code` is true in the page, whatever page is there by then. */
    async until(code, what, ms = 12_000, name) {
      const end = Date.now() + ms;
      let last;
      while (Date.now() < end) {
        try {
          last = await this.run(code, name);
          if (last) return last;
        } catch (exc) {
          last = exc;
        }
        await sleep(100);
      }
      const seen = await this.run("location.href + ' | ' + document.body.innerText", name).catch(String);
      throw new Error(`waited for: ${what}. Last: ${last}. Page: ${seen}`);
    }

    async connect(text, button = "connect") {
      await this.until("!!document.getElementById('address') && !!window.puckWindow", "the address page");
      await this.run(`(() => { const i = document.getElementById("address"); if (${JSON.stringify(text)} !== null) { i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event("input")); } document.getElementById(${JSON.stringify(button)}).click(); })()`);
    }

    log() {
      return readFileSync(join(this.home, "desktop.log"), "utf8");
    }

    /** After the app started itself again: its new port and process, which is no child of this one. */
    async again(before) {
      const end = Date.now() + 20_000;
      while (Date.now() < end) {
        try {
          const port = Number(readFileSync(join(this.home, "DevToolsActivePort"), "utf8").split("\n")[0]);
          if (port !== before && (await fetch(`http://127.0.0.1:${port}/json`)).ok) {
            this.pid = Number(readlinkSync(join(this.home, "SingletonLock")).split("-").pop());
            this.port = port;
            return;
          }
        } catch {
          /* not there yet */
        }
        await sleep(100);
      }
      throw new Error(`the app did not come back: ${this.log()}`);
    }

    async close() {
      if (this.pid) {
        process.kill(this.pid, "SIGTERM");
        this.pid = undefined;
        return void (await sleep(1_500));
      }
      if (this.child.exitCode !== null) return;
      this.child.removeAllListeners("exit");
      const gone = new Promise((done) => this.child.once("exit", done));
      this.child.kill("SIGTERM");
      await Promise.race([gone, sleep(4_000).then(() => this.child.kill("SIGKILL"))]);
    }
  }

  return { App, browser };
}
