import { memo } from "react";
import type { TailHedgeStatus } from "../types";
import Tooltip from "./Tooltip";

// VIXY tail-leg paper pilot (A3, execution/tail_leg.py). Sized off the book
// but kept out of its totals, so it sits beside the positions table rather
// than inside it. The pill goes in the filter row and says at a glance
// whether the hedge is on, flat, or has an order waiting for the open.

const RATIO_TIP = [
  "VIX9D / VIX3M: the S&P 500 volatility the options market expects",
  "over the next 9 days, divided by the next 3 months.",
  "Normally below 1.0. Above 1.0 near-term fear dominates (backwardation);",
  "at 1.10 or more it is deep backwardation, historically a crash regime.",
  "",
  "The pilot buys VIXY on a close at or above the threshold and sells on",
  "a close back below it. Signals come after the close, so orders fill",
  "at the next open.",
].join("\n");

function usd(n: number) {
  return n.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2 });
}

function signedPct(x: number) {
  return `${x >= 0 ? "+" : ""}${(x * 100).toFixed(1)}%`;
}

function shortDate(iso: string) {
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function shares(q: number) {
  return q.toLocaleString("en-US", { maximumFractionDigits: 2 });
}

function ratio(r: number | null) {
  return r == null ? "—" : r.toFixed(2);
}

function plColor(n: number) {
  if (n > 0) return "text-[#00d4aa]";
  if (n < 0) return "text-[#ff4d6a]";
  return "text-[#8888a0]";
}

interface Look {
  label: string;
  dot: string;
  text: string;
  chip: string;
  pill: string;
}

const BLUE = { dot: "bg-[#4d8eff]", text: "text-[#4d8eff]", chip: "bg-[#4d8eff20] text-[#4d8eff]", pill: "border-[#4d8eff40] bg-[#4d8eff08]" };
const AMBER = { dot: "bg-[#ffc04d]", text: "text-[#ffc04d]", chip: "bg-[#ffc04d20] text-[#ffc04d]", pill: "border-[#ffc04d40] bg-[#ffc04d08]" };
const GRAY = { dot: "bg-[#8888a0]", text: "text-[#8888a0]", chip: "bg-[#8888a020] text-[#8888a0]", pill: "border-[#2a2a3e] bg-[#1a1a2e]" };

function look(d: TailHedgeStatus): Look {
  if (d.pending.some((o) => o.side === "sell")) return { label: "exit queued for the open", ...BLUE };
  if (d.pending.some((o) => o.side === "buy")) return { label: "entry queued for the open", ...BLUE };
  if (d.position) return { label: "on", ...AMBER };
  return { label: "flat", ...GRAY };
}

export const TailHedgePill = memo(function TailHedgePill({ data }: { data: TailHedgeStatus | null }) {
  if (!data) return null;
  const s = look(data);
  const p = data.position;
  return (
    <div className={`flex items-center gap-2 rounded-xl border px-4 py-2.5 ${s.pill}`}>
      <span className={`h-2 w-2 rounded-full ${s.dot}`} />
      <span className="flex items-center gap-1 text-sm text-[#8888a0]">
        <span>
          Tail hedge <span className={s.text}>{s.label}</span>
          {p && (
            <>
              {" · "}
              <span className="tabular-nums text-[#e8e8f0]">
                {shares(p.qty)} {data.symbol}
              </span>{" "}
              <span className={`tabular-nums ${plColor(p.unrealized_pl)}`}>{signedPct(p.unrealized_pct)}</span>
            </>
          )}
          {" ·"}
        </span>
        <Tooltip text={RATIO_TIP}>
          <span className="cursor-help border-b border-dotted border-[#8888a0]">VIX9D/3M</span>
        </Tooltip>
        <span className="tabular-nums">
          <span className="text-[#e8e8f0]">{ratio(data.signal.ratio)}</span> / {data.threshold.toFixed(2)}
        </span>
      </span>
    </div>
  );
});

const TH = "pb-2 pr-4 text-right";
const TD = "py-2.5 pr-4 text-right tabular-nums";

export default memo(function TailHedgePanel({ data }: { data: TailHedgeStatus | null }) {
  if (!data) return null;
  const s = look(data);
  const p = data.position;
  return (
    <div className="rounded-xl border border-[#2a2a3e] bg-[#1a1a2e] p-4">
      <div className="mb-1 flex items-center justify-between">
        <h2 className="text-sm font-medium tracking-wide text-[#8888a0] uppercase">
          Tail hedge — {data.symbol}
        </h2>
        <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${s.chip}`}>{s.label}</span>
      </div>
      <p className="mb-3 text-xs text-[#8888a0]">
        Paper pilot in account {data.account}. Buys {Math.round(data.fraction * 100)}% of the book in{" "}
        {data.symbol} when VIX9D/3M closes at or above {data.threshold.toFixed(2)} (last close{" "}
        <span className="tabular-nums text-[#e8e8f0]">{ratio(data.signal.ratio)}</span>) and sells when it
        closes back below. Sized off the book, kept out of its totals.
      </p>

      {p && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-[#2a2a3e] text-left text-xs font-medium tracking-wide text-[#8888a0] uppercase">
                <th className="pb-2 pr-4">Opened</th>
                <th className={TH}>Qty</th>
                <th className={TH}>Entry</th>
                <th className={TH}>Current</th>
                <th className={TH}>Mkt Value</th>
                <th className={TH}>P&L</th>
                <th className="pb-2 text-right">P&L %</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td className="py-2.5 pr-4 text-[#e8e8f0]">
                  {p.opened_at ? shortDate(p.opened_at) : "—"}
                  {p.entry_ratio != null && (
                    <span className="ml-2 text-xs text-[#8888a0]">at {ratio(p.entry_ratio)}</span>
                  )}
                </td>
                <td className={`${TD} text-[#e8e8f0]`}>{shares(p.qty)}</td>
                <td className={`${TD} text-[#8888a0]`}>{usd(p.avg_entry)}</td>
                <td className={`${TD} text-[#e8e8f0]`}>{usd(p.price)}</td>
                <td className={`${TD} text-[#e8e8f0]`}>{usd(p.market_value)}</td>
                <td className={`${TD} ${plColor(p.unrealized_pl)}`}>{usd(p.unrealized_pl)}</td>
                <td className={`py-2.5 text-right tabular-nums ${plColor(p.unrealized_pl)}`}>
                  {signedPct(p.unrealized_pct)}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      )}

      {data.pending.map((o) => (
        <p key={o.submitted_at} className="mt-2 text-xs text-[#4d8eff]">
          {o.side === "buy" ? "Buy" : "Sell"}{" "}
          {o.qty != null
            ? `${shares(o.qty)} ${data.symbol}`
            : o.notional != null
              ? `${usd(o.notional)} of ${data.symbol}`
              : data.symbol}{" "}
          placed {shortDate(o.submitted_at)}, waiting for the open ({o.status.replace(/_/g, " ")})
        </p>
      ))}

      <div className="mt-4 mb-2 flex items-center justify-between">
        <h3 className="text-xs font-medium tracking-wide text-[#8888a0] uppercase">
          Round trips ({data.trades.length})
        </h3>
        {data.trades.length > 0 && (
          <span className={`text-xs tabular-nums ${plColor(data.realized_pl)}`}>
            realized {usd(data.realized_pl)}
          </span>
        )}
      </div>
      {data.trades.length === 0 ? (
        <p className="py-3 text-center text-sm text-[#8888a0]">No completed trades yet</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-[#2a2a3e] text-left text-xs font-medium tracking-wide text-[#8888a0] uppercase">
                <th className="pb-2 pr-4">Held</th>
                <th className={TH}>VIX9D/3M in → out</th>
                <th className={TH}>Qty</th>
                <th className={TH}>Entry</th>
                <th className={TH}>Exit</th>
                <th className={TH}>P&L</th>
                <th className="pb-2 text-right">P&L %</th>
              </tr>
            </thead>
            <tbody>
              {data.trades.map((t) => (
                <tr key={t.opened_at} className="border-b border-[#2a2a3e]/50 last:border-b-0">
                  <td className="py-2.5 pr-4 text-[#e8e8f0]">
                    {shortDate(t.opened_at)} → {shortDate(t.closed_at)}
                  </td>
                  <td className={`${TD} text-[#8888a0]`}>
                    {ratio(t.entry_ratio)} → {ratio(t.exit_ratio)}
                  </td>
                  <td className={`${TD} text-[#e8e8f0]`}>{shares(t.qty)}</td>
                  <td className={`${TD} text-[#8888a0]`}>{usd(t.entry_price)}</td>
                  <td className={`${TD} text-[#e8e8f0]`}>{usd(t.exit_price)}</td>
                  <td className={`${TD} ${plColor(t.pnl)}`}>{usd(t.pnl)}</td>
                  <td className={`py-2.5 text-right tabular-nums ${plColor(t.pnl)}`}>{signedPct(t.pnl_pct)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
});
