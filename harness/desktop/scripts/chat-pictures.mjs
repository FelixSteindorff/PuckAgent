// A picture from another site is requested as soon as the chat draws it, and its address can
// carry what the model knows. Hand it to the bundle's component (src/client/Pictures.tsx),
// which decides whether it loads by itself. Without that component only the description shows.
// The client ships as one built file, so this edits the built text.
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const before = "l.jsx(Db,{src:h,alt:n,destination:e,preview:a?void 0:u},h)";
const drawn = `/^https?:/i.test(h)&&new URL(h).origin!==location.origin?globalThis.nanomuseChatPicture?l.jsx(globalThis.nanomuseChatPicture,{src:h,destination:e,alt:n,inLink:a,streaming:s,children:${before}},h):l.jsx("span",{className:dt.imageAlt,children:n},h):${before}`;
// `s` and `a` are the streaming and in-link flags only in this very function
const head = "function zb({destination:e,alt:n,pathImages:o,streaming:s,inLink:a}){const{fileImages:u}=Bc(),f=s?void 0:k8(e),h=(f===void 0?void 0:u?.resolve(f.path))??Lb(e,o);return h===void 0?l.jsx(\"span\",{className:dt.imageAlt,children:n}):";

export function chatPicturesSource(source) {
  const old = source.split(head + before).length - 1;
  const done = source.split(head + drawn).length - 1;
  // the component is drawn nowhere else
  if (old + done !== 1 || source.split("l.jsx(Db,").length - 1 !== (done ? 2 : 1)) {
    throw new Error("Harness chat pictures changed. Review MarkdownImage in the web frontend");
  }
  return done ? source : source.replace(head + before, () => head + drawn);
}

export function patchChatPictures(stage) {
  const root = join(stage, "node_modules", "@deepseek-ai", "dsh-web-frontend");
  const { version } = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
  if (version !== "0.2.0-rc.2") throw new Error(`Review chat pictures for dsh-web-frontend ${version}.`);
  const assets = join(root, "dist", "assets");
  const entries = readdirSync(assets).filter((name) => /^index-.*\.js$/.test(name));
  if (entries.length !== 1) throw new Error(`Review chat pictures: ${entries.length} entry files in dsh-web-frontend.`);
  const path = join(assets, entries[0]);
  const source = readFileSync(path, "utf8");
  const next = chatPicturesSource(source);
  if (next !== source) writeFileSync(path, next);
}
