/** What the relay keeps, in figures only: the record, the apps' reports, the deletions and
 *  conversation sync. */

import type { PageProps } from "../App";
import { download } from "../lib/api";
import { bytes, dateOf, fmt, nowS } from "../lib/format";
import { useData } from "../lib/hooks";
import { nameOf, useT } from "../lib/i18n";
import type { ClientEventsSummary, Deletions, Overview, RecordView, Sync } from "../lib/types";
import { Bars, Legend, Ranks } from "../ui/charts";
import { Btn, Grid, Kpi, Kpis, Panel, useToast } from "../ui/primitives";
import { Loaded, dayLabels, dayTitles } from "./common";

export function Data({ days }: PageProps) {
  const T = useT();
  const toast = useToast();
  const sy = useData<Sync>("/v1/admin/sync", { poll: 300_000 });
  const re = useData<RecordView>(`/v1/admin/record?days=${days}`, { poll: 300_000 });
  const ev = useData<ClientEventsSummary>(`/v1/admin/client-events/summary?days=${days}`, { poll: 300_000 });
  const de = useData<Deletions>("/v1/admin/deletions", { poll: 600_000 });
  const ov = useData<Overview>("/v1/admin/overview?days=7", { maxAge: 300_000 });
  const offsetH = Number(ov.data?.settings.day_offset_h || 0);
  return (
    <>
      <Loaded q={re} title={T.da.reTitle}>
        {(r) => (
          <Panel
            title={T.da.reTitle}
            sub={r.on ? T.da.reNote : r.totals.n > 0 ? T.da.reOffKept : T.da.reOff}
          >
            {(r.on || r.totals.n > 0) && (
              <>
                <Kpis>
                  <Kpi flat label={T.da.reQuestions} value={fmt(r.period.questions)} sub={T.da.reQuestionsSub(r.questions.calls_mean ? r.questions.calls_mean.toFixed(1) : "–")} tone="accent" />
                  <Kpi flat label={T.da.reTurns} value={fmt(r.period.n)} sub={T.da.reTurnsSub(r.totals.n, r.totals.accounts)} />
                  <Kpi flat label={T.da.reWithMedia} value={fmt(r.questions.with_media)} sub={T.da.reWithHands + " " + fmt(r.questions.with_hands)} />
                  {r.questions.pending > 0 && <Kpi flat label={T.da.rePending} value={fmt(r.questions.pending)} sub={T.da.rePendingSub} tone="warn" />}
                  <Kpi flat label={T.g.accounts} value={fmt(r.period.accounts)} sub={T.g.period(days)} />
                  <Kpi flat label={T.da.reOwn} value={fmt(r.totals.own)} sub={T.da.reOwnSub} />
                  <Kpi flat label={T.da.rePartial} value={fmt(r.totals.partial)} />
                  <Kpi flat label={T.da.reFiles} value={fmt(r.totals.files)} sub={T.da.reFilesSub(r.totals.media)} />
                  <Kpi flat label={T.da.reStore} value={bytes(r.totals.store_bytes)} sub={T.da.reStoreSub(bytes(r.media_cap_bytes))} tone={r.totals.store_bytes > 0.9 * r.media_cap_bytes ? "warn" : undefined} />
                  <Kpi flat label={T.g.day} value={T.da.reKeep(r.keep_days)} small />
                </Kpis>
                <Bars
                  series={[
                    { name: T.da.reLegend.turns, values: r.days.map((x) => x.turns), color: "var(--c2)" },
                    { name: T.da.reLegend.questions, values: r.days.map((x) => x.questions), color: "var(--c1)" },
                  ]}
                  lines={[{ name: T.da.reLegend.media, values: r.days.map((x) => x.media), color: "var(--c4)" }]}
                  labels={dayLabels(r.days.map((x) => x.day), offsetH)}
                  titles={dayTitles(r.days.map((x) => x.day), offsetH)}
                  height={120}
                />
                <Legend className="mt-2" items={[{ name: T.da.reLegend.turns, color: "var(--c2)" }, { name: T.da.reLegend.questions, color: "var(--c1)" }, { name: T.da.reLegend.media, color: "var(--c4)" }]} />
                {Object.keys(r.questions.calls_per_question || {}).length > 0 && (
                  <div className="mt-3">
                    <div className="hint mb-1">{T.da.rePerQuestion}</div>
                    <Ranks rows={Object.entries(r.questions.calls_per_question).map(([b, n]) => ({ name: T.da.reBucket(b), value: n, color: b === "1" ? "var(--c1)" : "var(--c3)" }))} showShare />
                  </div>
                )}
              </>
            )}
          </Panel>
        )}
      </Loaded>
      <Loaded q={ev} title={T.da.evTitle}>
        {(e) => {
          const kinds = Object.entries(e.kinds).sort((a, b) => b[1] - a[1]);
          const facets = Object.entries(e.facets).flatMap(([kind, keys]) => Object.entries(keys).map(([key, split]) => ({ kind, key, split })));
          return (
            <Panel
              title={T.da.evTitle}
              sub={T.da.evNote}
            >
              <Kpis>
                <Kpi flat label={T.da.evTotal} value={fmt(e.total)} sub={T.da.evTotalSub(e.accounts)} />
                {kinds.slice(0, 5).map(([k, n]) => (
                  <Kpi key={k} flat label={nameOf(T.da.evKinds, k)} value={fmt(n)} small />
                ))}
              </Kpis>
              <Grid cols={3}>
                <Panel title={T.da.evByKind}>
                  <Ranks rows={kinds.map(([k, n]) => ({ name: nameOf(T.da.evKinds, k), value: n, color: "var(--c3)" }))} showShare />
                </Panel>
                {facets.map((f) => (
                  <Panel key={`${f.kind}.${f.key}`} title={`${nameOf(T.da.evKinds, f.kind)} · ${nameOf(T.da.evFacet, f.key)}`}>
                    <Ranks
                      rows={Object.entries(f.split)
                        .sort((a, b) => b[1] - a[1])
                        .map(([code, n]) => ({ name: nameOf(T.da.evCodes, code), value: n, color: code === "deny" || code === "down" || code === "false" || code === "failed" ? "var(--bad)" : code === "ask" ? "var(--warn)" : "var(--ok)" }))}
                      showShare
                    />
                  </Panel>
                ))}
              </Grid>
              {!e.total && <div className="hint py-6 text-center">{T.g.none}</div>}
            </Panel>
          );
        }}
      </Loaded>
      <Loaded q={de} title={T.da.deTitle}>
        {(l) => (
          <Panel
            title={T.da.deTitle}
            sub={T.da.deNote}
            right={
              <Btn size="sm" onClick={() => download("/v1/admin/deletions", "nanomuse-deletions.json").catch((e) => toast(String(e.message || e), "bad"))}>
                {T.da.deExport}
              </Btn>
            }
          >
            <Kpis>
              <Kpi flat label={T.da.deTitle} value={fmt(l.deletions.length)} sub={T.da.deCount(l.deletions.length)} />
              <Kpi flat label={nameOf(T.da.deScope, "samples")} value={fmt(l.deletions.filter((x) => x.scope === "samples").length)} small />
              <Kpi flat label={nameOf(T.da.deScope, "account")} value={fmt(l.deletions.filter((x) => x.scope === "account").length)} small />
              <Kpi flat label={T.g.day} value={l.deletions.length ? dateOf(l.deletions[l.deletions.length - 1].ts) : "–"} small />
            </Kpis>
          </Panel>
        )}
      </Loaded>
      <Loaded q={sy} title={T.da.syTitle}>
        {(s) => (
          <Panel title={T.da.syTitle} sub={T.da.syNote}>
            <Kpis>
              <Kpi flat label={T.da.syOn} value={fmt(s.accounts_enabled)} sub={T.da.syOnSub(s.accounts_disabled)} />
              <Kpi flat label={T.da.syWith} value={fmt(s.accounts_with_data)} />
              <Kpi
                flat
                label={T.da.syConvs}
                value={fmt(s.conversations)}
                sub={s.limits.conversations != null && s.limits.conversations > 0 ? `${T.g.limit} ${fmt(s.limits.conversations)}` : T.g.unlimited}
              />
              <Kpi
                flat
                label={T.da.syMsgs}
                value={fmt(s.messages)}
                sub={s.limits.messages != null && s.limits.messages > 0 ? T.da.syMsgsSub(s.limits.messages) : T.g.unlimited}
              />
              <Kpi flat label={T.da.syBytes} value={bytes(s.bytes)} />
              <Kpi flat label={T.g.day} value={dateOf(nowS())} small />
            </Kpis>
          </Panel>
        )}
      </Loaded>
    </>
  );
}
