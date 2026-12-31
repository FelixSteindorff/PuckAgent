import { Bug, Github } from "lucide-react";
import { useT } from "../i18n";

export const REPO_URL = "https://github.com/FelixSteindorff/PuckAgent";
export const ISSUES_URL = "https://github.com/FelixSteindorff/PuckAgent/issues/new/choose";

/** Under *About*: what Puck is, in two sentences, and where its source and its issues are. */
export function CommunityNotice() {
  const t = useT();
  return (
    <section className="space-y-3">
      <p className="text-[13px] leading-relaxed text-fg/85">
        {t("Puck is free software under the GPL-3.0 and built on nanoMuse. It has no central service: the server is your own, or that of somebody you trust.")}
      </p>
      <div className="flex flex-wrap gap-2 text-[12.5px] font-medium">
        <a href={REPO_URL} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-3 py-1.5 text-fg hover:bg-surface-2">
          <Github size={13} /> {t("Open on GitHub")}
        </a>
        <a href={ISSUES_URL} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-3 py-1.5 text-fg hover:bg-surface-2">
          <Bug size={13} /> {t("Report a bug or ask for a feature")}
        </a>
      </div>
    </section>
  );
}
