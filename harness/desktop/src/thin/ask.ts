import { net } from "electron";
import type { Answer } from "./address";

const TIMEOUT_MS = 8_000;
const MAX_BODY = 64 * 1024;

/**
 * One GET through Chromium's own network, so that proxy and certificates count as they do for the
 * page. Sends no cookie and follows no forwarding: another address is the person's to choose.
 */
export function ask(url: string): Promise<Answer> {
  return new Promise((resolve) => {
    const request = net.request({ url, redirect: "manual", credentials: "omit", cache: "no-store" });
    let settled = false;
    const done = (answer: Answer) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(answer);
      request.abort();
    };
    const timer = setTimeout(() => done({ failed: "net::ERR_TIMED_OUT" }), TIMEOUT_MS);
    request.on("redirect", (_status, _method, to) => done({ redirect: to }));
    request.on("error", (error) => done({ failed: error.message }));
    request.on("response", (response) => {
      let body = "";
      response.on("data", (chunk) => {
        body += chunk.toString("utf8");
        if (body.length > MAX_BODY) done({ status: response.statusCode, body: "" });
      });
      response.on("end", () => done({ status: response.statusCode, body }));
      response.on("aborted", () => done({ failed: "net::ERR_ABORTED" }));
      response.on("error", () => done({ failed: "net::ERR_FAILED" }));
    });
    request.end();
  });
}
