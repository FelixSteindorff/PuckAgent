import { api } from "../api";
import { getLocale, t as translate, useT } from "../i18n";
import { MODELS_LOOK } from "../models-look";
import { ChatModel, type Change } from "../models-page/page";
import { Sheet } from "./Sheet";

const ask = (change?: Change) => (change ? api.changeModelsPage(change) : api.modelsPage());
const why = (e: unknown) => translate(e instanceof Error ? e.message : String(e));

/** The chat menu's *Model for this chat* (`nanomuse/server/chat_models.py`). */
export function ChatModelSheet({ chat, open, onClose }: { chat: string; open: boolean; onClose: () => void }) {
  const t = useT();
  return (
    <Sheet open={open} onClose={onClose} title={t("Model for this chat")}>
      <ChatModel key={chat} lang={getLocale()} look={MODELS_LOOK} chat={chat} ask={ask} why={why} />
    </Sheet>
  );
}
