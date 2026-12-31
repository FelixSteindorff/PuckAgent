import { useMemo, useState } from "react";
import { api } from "../api";
import { takePresetHint } from "../components/AllowanceWays";
import { PageBar } from "../components/BackBar";
import { getLocale, t as translate, useT } from "../i18n";
import { MODELS_LOOK } from "../models-look";
import { ModelsPage, type Change } from "../models-page/page";
import { invalidateProviders } from "../providers";
import { useStore } from "../store";
import { player } from "../voice/player";

/** *Models* (`../models-page`): every provider and every task, for the whole server. */
export function ModelsScreen() {
  const t = useT();
  const { setTab } = useStore();
  // "Use my own key" elsewhere leads here with a provider in mind
  const [start] = useState(() => {
    const hint = takePresetHint();
    return hint === "qwen" ? "bailian" : hint ?? undefined;
  });
  const ways = useMemo(
    () => ({
      ask: (change?: Change) => (change ? api.changeModelsPage(change) : api.modelsPage()),
      why: (e: unknown) => translate(e instanceof Error ? e.message : String(e)),
      changed: invalidateProviders,
      hear: (text: string, voice: string, speed?: number) => player.read(`try:${voice}:${speed ?? ""}`, text, getLocale(), { voice, speed }),
    }),
    [],
  );
  return (
    <div className="flex h-full flex-col">
      <PageBar title={t("Models")} onBack={() => setTab("you")} />
      <div className="flex-1 overflow-y-auto px-4 pb-8">
        <ModelsPage lang={getLocale()} look={MODELS_LOOK} level={2} start={start} {...ways} />
      </div>
    </div>
  );
}
