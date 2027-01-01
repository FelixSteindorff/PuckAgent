import { useT, type t as T } from "../i18n";
import type { HubDevice } from "../types";
import { REPO_URL } from "./CommunityNotice";
import { newerBuild, platformOf, running, type Builds, type Running } from "../versions";

/** "Puck 1.1.0, build 18"; before 1.1.0 there was no build number. */
export function puckLabel(r: Running, t: typeof T): string {
  return r.build === undefined ? t("Puck {version}", { version: r.version }) : t("Puck {version}, build {build}", { version: r.version, build: r.build });
}

/** What a device runs, in words; what it sent when there is no number in it. */
export function deviceVersion(d: Pick<HubDevice, "version">, t: typeof T): string {
  const now = running(d.version);
  return now ? puckLabel(now, t) : (d.version ?? "");
}

/** The sentence for a device whose Puck is older than the newest build for it; "" otherwise. */
export function outdatedText(d: HubDevice, builds: Builds | undefined, t: typeof T): string {
  const build = newerBuild(d, builds);
  const now = running(d.version);
  if (!build || !now) return "";
  const vars = { name: d.name, now: puckLabel(now, t), build };
  const says = d.online ? t("{name} is still running {now}. The newest is build {build}.", vars) : t("{name} last ran {now}. The newest is build {build}.", vars);
  const platform = platformOf(d);
  const todo =
    platform === "linux"
      ? t("Quit Puck there and start it again. If that changes nothing, install the new build there.")
      : platform === "ios"
        ? t("Update Puck there, for example in TestFlight.")
        : t("Update the server.");
  return `${says} ${todo}`;
}

/**
 * How to update the server. It knows whether it runs in a container, and not whether
 * server/install.sh or a Compose file of one's own started that, so the words cover both.
 * No `pip install -U`: Puck is installed from its repository, not from a package index.
 */
export function HowToUpdate({ container }: { container?: boolean }) {
  const t = useT();
  return (
    <div className="mt-1 text-[12px] text-muted">
      {container === false
        ? t("To update the server: make a backup, then run git pull in the folder Puck was installed from and install it again. It runs without a container here, so server/install.sh does not fit.")
        : t("To update the server: make a backup, then run git pull and sudo bash server/install.sh in the folder Puck was installed from. With a Compose file of your own, update it the way you set it up.")}{" "}
      <a
        href={`${REPO_URL}/blob/main/${container === false ? "docs/deployment.md#updating" : "server/README.md#install-and-update"}`}
        target="_blank"
        rel="noreferrer"
        className="text-accent underline-offset-2 hover:underline"
      >
        {t("Update and backup, step by step")}
      </a>
    </div>
  );
}

/** The versions of the account's other devices, for Settings, About. */
export function DeviceVersions({ devices, builds }: { devices: HubDevice[]; builds: Builds | undefined }) {
  const t = useT();
  const others = devices.filter((d) => !d.this && d.kind !== "web" && running(d.version));
  if (others.length === 0) return null;
  return (
    <section className="rounded-2xl bg-surface-2/60 px-3.5 py-2.5 text-[13px]" aria-label={t("Your other devices")}>
      <h3 className="font-medium">{t("Your other devices")}</h3>
      <ul className="mt-1 space-y-1.5">
        {others.map((d) => {
          const old = outdatedText(d, builds, t);
          return (
            <li key={d.id}>
              {old || `${d.name}: ${deviceVersion(d, t)}`}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
