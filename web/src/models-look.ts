import { inputCls, primaryBtn, secondaryBtn } from "./components/Form";
import type { Look } from "./models-page/page";

/** The web app's look for `models-page/`: the page *Models* and the model of one chat. */
export const MODELS_LOOK: Look = {
  section: { className: "mb-4 rounded-3xl border border-border/70 bg-surface p-4 shadow-sm" },
  heading: { className: "text-[17px] font-semibold outline-none" },
  row: { className: "mt-4" },
  rowHeading: { className: "text-[15px] font-semibold" },
  text: { className: "mt-1 break-words text-[13.5px] leading-snug outline-none" },
  muted: { className: "mt-1 text-[13px] leading-snug text-muted" },
  label: { className: "mt-2 mb-1 block text-[13px]" },
  field: { className: inputCls },
  button: { className: secondaryBtn },
  primary: { className: primaryBtn },
  // the arrow is drawn, not written: a written one would be read out with the name
  fold: { className: "flex w-full items-center justify-between pr-1 text-left after:size-2 after:rotate-45 after:border-b-2 after:border-r-2 after:border-muted after:content-[''] aria-expanded:after:-rotate-[135deg]" },
  link: { className: "text-accent underline" },
  buttons: { className: "mt-2 flex flex-wrap gap-2" },
  list: { className: "divide-y divide-border/70 [&>li]:pb-4" },
  ask: { className: "mt-3 rounded-2xl border border-border p-3" },
  status: { className: "min-h-5 py-2 text-[13.5px] font-medium" },
};
