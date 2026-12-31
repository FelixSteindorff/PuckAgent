import { useEffect, useRef, useState } from "react";
import { primaryBtn } from "../components/Form";
import { useT } from "../i18n";
import type { SignInBack } from "../sign-in-return";

/** What the browser shows at the end of a sign-in that began in the desktop app's window. */
export function SignInReturn({ back }: { back: SignInBack }) {
  const t = useT();
  const heading = useRef<HTMLHeadingElement>(null);
  const [copied, setCopied] = useState("");
  const title = "code" in back ? t("Almost done") : t("Not connected");
  useEffect(() => {
    document.title = `${title} · Puck`;
    heading.current?.focus();
  }, [title]);
  const copy = (code: string) => {
    setCopied("");
    // over plain http a browser has no clipboard to offer
    (navigator.clipboard?.writeText(code) ?? Promise.reject(new Error("none"))).then(
      () => setCopied(t("Code copied")),
      () => setCopied(t("Copying did not work. Type the code into Puck's window.")),
    );
  };
  return (
    <main className="mx-auto flex min-h-full max-w-md flex-col justify-center gap-4 px-6 py-10 text-[15px]">
      <h1 ref={heading} tabIndex={-1} className="text-[22px] font-semibold outline-none">
        {title}
      </h1>
      {"code" in back ? (
        <>
          <p>{t("Go back to Puck's window, where you began, and enter this code there:")}</p>
          <p className="select-all text-[34px] font-semibold tabular-nums tracking-wide">
            {/* two groups of four, each digit read on its own */}
            <span aria-hidden>{`${back.code.slice(0, 4)} ${back.code.slice(4)}`}</span>
            <span className="sr-only">{[...back.code].join(" ")}</span>
          </p>
          <div>
            <button type="button" onClick={() => copy(back.code)} className={primaryBtn}>
              {t("Copy the code")}
            </button>
          </div>
          <p role="status" className="min-h-5 text-[13px] text-muted">
            {copied}
          </p>
          <p className="text-[13.5px] text-muted">{t("The code is good for ten minutes. Give it to nobody: with it, somebody else could get at your account. If you did not begin this in your own Puck, close this page.")}</p>
        </>
      ) : (
        <p>
          {t(back.failed)} {t("You can close this page and go back to Puck's window.")}
        </p>
      )}
    </main>
  );
}
