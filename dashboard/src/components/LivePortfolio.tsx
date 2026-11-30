import { useCallback, useEffect, useMemo, useState, memo } from "react";
import {
  fetchPortfolio,
  fetchPositions,
  fetchOrders,
  fetchCombinedPortfolio,
  fetchTailHedge,
} from "../api";
import type { PortfolioSummary, Position, Order, TailHedgeStatus } from "../types";
import EquityHistoryChart from "./EquityHistoryChart";
import CorrelationPanel from "./CorrelationPanel";
import RiskStatusPanel from "./RiskStatusPanel";
import RebalancePanel from "./RebalancePanel";
import FilterStatusBanner from "./FilterStatusBanner";
import DataFreshnessPill from "./DataFreshnessPill";
import TailHedgePanel, { TailHedgePill } from "./TailHedgePanel";
import Tooltip from "./Tooltip";
import { showToast } from "./Toast";

type AccountView = 0 | 1 | 2 | 3 | 4; // 0 = combined; 3+4 retired, kept in type for history endpoints

// Only active accounts are shown in the live switcher. A3 retired 2026-04-20
// (now hosts the tail-leg paper pilot, shown by TailHedgePanel + the pill in
// the filter row; tab returns if the pilot graduates). A4 retired 2026-07-13.
// Retired strategies' backtests live in Backtests → Building Blocks; the
// Retired accounts (A2 09-25, A3, A4) get no tab; shadow trackers run in scripts/live_scorecard.py.
const ACCOUNTS: { id: AccountView; name: string; label: string }[] = [
  { id: 0, name: "Combined", label: "All Accounts" },
  { id: 1, name: "Jim 0.1", label: "Momentum" },
];

interface CombinedData {
  equity: number;
  cash: number;
  daily_pnl: number;
  total_unrealized_pl: number;
  positions_count: number;
  positions: (Position & { account: number })[];
  market_open: boolean;
}

function formatUsd(n: number) {
  return n.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
  });
}

// Order size, or filled/size while partially filled. Alpaca sends quantities
// as strings, and "0" is truthy, so `filled_qty || qty` showed 0 for every
// order queued after hours (2026-11-30).
function formatOrderQty(o: Order): string {
  const filled = Number(o.filled_qty ?? 0);
  if (o.qty == null) {
    if (filled > 0) return o.filled_qty;
    return o.notional != null ? formatUsd(o.notional) : "—";
  }
  if (filled > 0 && filled < Number(o.qty)) return `${o.filled_qty}/${o.qty}`;
  return filled > 0 ? o.filled_qty : o.qty;
}

function plColor(n: number) {
  if (n > 0) return "text-[#00d4aa]";
  if (n < 0) return "text-[#ff4d6a]";
  return "text-[#8888a0]";
}

const ACCOUNT_LABELS: Record<number, string> = {
  1: "0.1",
  2: "0.2",
  3: "0.3",
  4: "0.4",
};

export default function LivePortfolio() {
  const [account, setAccount] = useState<AccountView>(0);
  const [summary, setSummary] = useState<PortfolioSummary | null>(null);
  const [combined, setCombined] = useState<CombinedData | null>(null);
  const [positions, setPositions] = useState<Position[]>([]);
  const [combinedPositions, setCombinedPositions] = useState<
    (Position & { account: number })[]
  >([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [tailHedge, setTailHedge] = useState<TailHedgeStatus | null>(null);
  const [error, setError] = useState(false);

  // The pilot doesn't depend on the account view; one slow poll serves both
  // the pill and the panel. A failed fetch keeps the last state.
  useEffect(() => {
    const load = () => fetchTailHedge().then(setTailHedge).catch(() => {});
    load();
    const interval = setInterval(load, 60_000);
    return () => clearInterval(interval);
  }, []);
  const [chartRefreshKey, setChartRefreshKey] = useState(0);

  const refreshSingle = (acct: number) => {
    Promise.all([
      fetchPortfolio(acct),
      fetchPositions(acct),
      fetchOrders(acct),
    ])
      .then(([s, p, o]) => {
        setSummary(s);
        setPositions(p);
        setOrders(o);
        setError(false);
      })
      .catch((e) => {
        setError(true);
        showToast(`Failed to load account ${acct}: ${e.message}`);
      });
  };

  const refreshCombined = () => {
    // Fetch combined summary + orders from all accounts
    Promise.all([
      fetchCombinedPortfolio(),
      fetchOrders(1).catch((e) => { console.warn("Orders acct 1:", e.message); return []; }),
      fetchOrders(2).catch((e) => { console.warn("Orders acct 2:", e.message); return []; }),
      fetchOrders(3).catch((e) => { console.warn("Orders acct 3:", e.message); return []; }),
      fetchOrders(4).catch((e) => { console.warn("Orders acct 4:", e.message); return []; }),
    ])
      .then(([c, o1, o2, o3, o4]) => {
        setCombined(c);
        setCombinedPositions(c.positions || []);
        // Merge and sort orders by time
        const allOrders = [...o1, ...o2, ...o3, ...o4].sort(
          (a: Order, b: Order) =>
            new Date(b.submitted_at).getTime() -
            new Date(a.submitted_at).getTime()
        );
        setOrders(allOrders);
        setError(false);
      })
      .catch((e) => {
        setError(true);
        showToast(`Failed to load combined view: ${e.message}`);
      });
  };

  useEffect(() => {
    if (account === 0) {
      refreshCombined();
      const interval = setInterval(refreshCombined, 30000);
      return () => clearInterval(interval);
    } else {
      refreshSingle(account);
      const interval = setInterval(() => refreshSingle(account), 30000);
      return () => clearInterval(interval);
    }
  }, [account]);

  const switchAccount = useCallback((acct: AccountView) => {
    setAccount(acct);
  }, []);

  // Determine current view data
  const isCombined = account === 0;
  const viewData = useMemo(() => {
    if (isCombined) {
      if (!combined) return null;
      return {
        equity: combined.equity,
        cash: combined.cash,
        daily_pnl: combined.daily_pnl,
        total_unrealized_pl: combined.total_unrealized_pl,
        market_open: combined.market_open,
      };
    }
    if (!summary) return null;
    return {
      equity: summary.equity,
      cash: summary.cash,
      daily_pnl: summary.daily_pnl,
      total_unrealized_pl: summary.total_unrealized_pl,
      market_open: summary.market_open,
    };
  }, [isCombined, combined, summary]);

  const viewPositions = useMemo(
    () => (isCombined ? combinedPositions : positions),
    [isCombined, combinedPositions, positions]
  );

  const sortedPositions = useMemo(
    () => [...viewPositions].sort((a, b) => b.market_value - a.market_value),
    [viewPositions]
  );

  const recentOrders = useMemo(() => orders.slice(0, 20), [orders]);

  if (error) {
    return (
      <div className="space-y-4">
        <AccountTabs account={account} onSwitch={switchAccount} />
        <div className="rounded-xl border border-[#ff4d6a40] bg-[#ff4d6a10] p-6 text-sm text-[#ff4d6a]">
          Could not connect to Alpaca. Make sure the backend is running and
          credentials are configured.
        </div>
      </div>
    );
  }

  if (!viewData) {
    return (
      <div className="space-y-4">
        <AccountTabs account={account} onSwitch={switchAccount} />
        <div className="flex h-[200px] items-center justify-center rounded-xl border border-[#2a2a3e] bg-[#1a1a2e]">
          <p className="animate-pulse text-[#8888a0]">Loading portfolio...</p>
        </div>
      </div>
    );
  }

  const invested = viewData.equity - viewData.cash;

  return (
    <div className="space-y-6">
      {/* Account switcher */}
      <AccountTabs account={account} onSwitch={switchAccount} />

      {/* Risk status */}
      <RiskStatusPanel account={account} />

      {/* Regime filter status + data freshness */}
      <div className="flex flex-wrap gap-3">
        <FilterStatusBanner account={account} />
        <TailHedgePill data={tailHedge} />
        <DataFreshnessPill />
      </div>

      {/* Account summary cards */}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        <div className="rounded-xl border border-[#2a2a3e] bg-[#1a1a2e] p-4">
          <p className="text-xs font-medium tracking-wide text-[#8888a0] uppercase">
            Equity
          </p>
          <p className="mt-1 text-2xl font-semibold tabular-nums text-[#e8e8f0]">
            {formatUsd(viewData.equity)}
          </p>
        </div>
        <div className="rounded-xl border border-[#2a2a3e] bg-[#1a1a2e] p-4">
          <p className="text-xs font-medium tracking-wide text-[#8888a0] uppercase">
            Cash
          </p>
          <p className="mt-1 text-2xl font-semibold tabular-nums text-[#e8e8f0]">
            {formatUsd(viewData.cash)}
          </p>
        </div>
        <div className="rounded-xl border border-[#2a2a3e] bg-[#1a1a2e] p-4">
          <p className="text-xs font-medium tracking-wide text-[#8888a0] uppercase">
            Invested
          </p>
          <p className="mt-1 text-2xl font-semibold tabular-nums text-[#e8e8f0]">
            {formatUsd(invested)}
          </p>
        </div>
        <div className="rounded-xl border border-[#2a2a3e] bg-[#1a1a2e] p-4">
          <p className="text-xs font-medium tracking-wide text-[#8888a0] uppercase">
            Day P&L
          </p>
          <p
            className={`mt-1 text-2xl font-semibold tabular-nums ${plColor(viewData.daily_pnl)}`}
          >
            {formatUsd(viewData.daily_pnl)}
          </p>
        </div>
        <div className="rounded-xl border border-[#2a2a3e] bg-[#1a1a2e] p-4">
          <p className="text-xs font-medium tracking-wide text-[#8888a0] uppercase">
            Unrealized P&L
          </p>
          <p
            className={`mt-1 text-2xl font-semibold tabular-nums ${plColor(viewData.total_unrealized_pl)}`}
          >
            {formatUsd(viewData.total_unrealized_pl)}
          </p>
        </div>
      </div>

      {/* Rebalance — individual accounts only */}
      {!isCombined && summary && (
        <RebalancePanel
          account={account as 1 | 2 | 3 | 4}
          strategyId={summary.default_strategy}
          onExecuted={() => {
            setChartRefreshKey((k) => k + 1);
            // Refetch summary/positions/orders immediately so the panels
            // reflect the post-execute state instead of waiting for the
            // next 30s poll cycle.
            if (account === 0) refreshCombined();
            else refreshSingle(account);
          }}
        />
      )}

      {/* Live equity chart */}
      <EquityHistoryChart account={account} refreshKey={chartRefreshKey} />

      {/* Correlation monitor (combined view only) */}
      {/* Correlation needs two live accounts; the book is A1 only since 2026-09-25. */}
      {isCombined && ACCOUNTS.length > 2 && <CorrelationPanel />}

      {/* Positions table */}
      <PositionsTable
        positions={sortedPositions}
        isCombined={isCombined}
        totalUnrealizedPl={viewData.total_unrealized_pl}
        marketOpen={viewData.market_open}
      />

      {/* Tail hedge: VIXY paper pilot in A3, beside the book, not in its totals */}
      <TailHedgePanel data={tailHedge} />

      {/* Recent orders */}
      <OrdersTable orders={recentOrders} />
    </div>
  );
}

const PositionsTable = memo(function PositionsTable({
  positions,
  isCombined,
  totalUnrealizedPl,
  marketOpen,
}: {
  positions: (Position & { account?: number })[];
  isCombined: boolean;
  totalUnrealizedPl: number;
  marketOpen: boolean;
}) {
  return (
    <div className="rounded-xl border border-[#2a2a3e] bg-[#1a1a2e] p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-medium tracking-wide text-[#8888a0] uppercase">
          Positions ({positions.length})
        </h2>
        <div className="flex items-center gap-2">
          <span
            className={`h-2 w-2 rounded-full ${marketOpen ? "bg-[#00d4aa]" : "bg-[#8888a0]"}`}
          />
          <span className="text-xs text-[#8888a0]">
            {marketOpen ? "Market Open" : "Market Closed"}
          </span>
        </div>
      </div>
      {positions.length === 0 ? (
        <p className="py-8 text-center text-sm text-[#8888a0]">
          No open positions
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-[#2a2a3e] text-left text-xs font-medium tracking-wide text-[#8888a0] uppercase">
                <th className="pb-2 pr-4">Symbol</th>
                {isCombined && <th className="pb-2 pr-4">Acct</th>}
                <th className="pb-2 pr-4 text-right">Qty</th>
                <th className="pb-2 pr-4 text-right">Entry</th>
                <th className="pb-2 pr-4 text-right">Current</th>
                <th className="pb-2 pr-4 text-right">Mkt Value</th>
                <th className="pb-2 pr-4 text-right">P&L</th>
                <th className="pb-2 text-right">P&L %</th>
              </tr>
            </thead>
            <tbody>
              {positions.map((p) => {
                const nt = p.non_tradeable === true;
                const dim = "text-[#5a5a70]";
                return (
                <tr
                  key={
                    isCombined
                      ? `${(p as Position & { account: number }).account}-${p.symbol}`
                      : p.symbol
                  }
                  className="border-b border-[#2a2a3e]/50"
                >
                  <td className="py-2.5 pr-4 font-medium text-[#e8e8f0]">
                    <div className="flex items-center gap-2">
                      <span>{p.symbol}</span>
                      {nt && (
                        <Tooltip text="Contingent Value Right — a non-tradeable stub deposited from a merger/acquisition. Pays out cash if a future milestone is hit, otherwise expires worthless. Excluded from rebalancing.">
                          <span className="cursor-help rounded bg-[#8888a020] px-1.5 py-0.5 text-[10px] font-medium tracking-wide text-[#8888a0] uppercase">
                            CVR
                          </span>
                        </Tooltip>
                      )}
                    </div>
                  </td>
                  {isCombined && (
                    <td className="py-2.5 pr-4">
                      <span className="rounded bg-[#4d8eff20] px-1.5 py-0.5 text-xs font-medium text-[#4d8eff]">
                        {ACCOUNT_LABELS[
                          (p as Position & { account: number }).account
                        ] || "?"}
                      </span>
                    </td>
                  )}
                  <td className="py-2.5 pr-4 text-right tabular-nums text-[#e8e8f0]">
                    {p.qty}
                  </td>
                  <td className={`py-2.5 pr-4 text-right tabular-nums ${nt ? dim : "text-[#8888a0]"}`}>
                    {nt ? "—" : formatUsd(p.avg_entry_price)}
                  </td>
                  <td className={`py-2.5 pr-4 text-right tabular-nums ${nt ? dim : "text-[#e8e8f0]"}`}>
                    {nt ? "—" : formatUsd(p.current_price)}
                  </td>
                  <td className={`py-2.5 pr-4 text-right tabular-nums ${nt ? dim : "text-[#e8e8f0]"}`}>
                    {nt ? "—" : formatUsd(p.market_value)}
                  </td>
                  <td
                    className={`py-2.5 pr-4 text-right tabular-nums ${nt ? dim : plColor(p.unrealized_pl)}`}
                  >
                    {nt ? "—" : formatUsd(p.unrealized_pl)}
                  </td>
                  <td
                    className={`py-2.5 text-right tabular-nums ${nt ? dim : plColor(p.unrealized_plpc)}`}
                  >
                    {nt ? "—" : `${(p.unrealized_plpc * 100).toFixed(2)}%`}
                  </td>
                </tr>
                );
              })}
            </tbody>
            <tfoot>
              <tr className="border-t border-[#2a2a3e]">
                <td className="pt-2.5 pr-4 font-medium text-[#e8e8f0]">
                  Total
                </td>
                {isCombined && <td className="pt-2.5 pr-4" />}
                <td className="pt-2.5 pr-4" />
                <td className="pt-2.5 pr-4" />
                <td className="pt-2.5 pr-4" />
                <td className="pt-2.5 pr-4 text-right tabular-nums font-medium text-[#e8e8f0]">
                  {formatUsd(
                    positions.reduce((s, p) => s + p.market_value, 0)
                  )}
                </td>
                <td
                  className={`pt-2.5 pr-4 text-right tabular-nums font-medium ${plColor(totalUnrealizedPl)}`}
                >
                  {formatUsd(totalUnrealizedPl)}
                </td>
                <td />
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </div>
  );
});

const OrdersTable = memo(function OrdersTable({
  orders,
}: {
  orders: Order[];
}) {
  return (
    <div className="rounded-xl border border-[#2a2a3e] bg-[#1a1a2e] p-4">
      <h2 className="mb-3 text-sm font-medium tracking-wide text-[#8888a0] uppercase">
        Recent Orders
      </h2>
      {orders.length === 0 ? (
        <p className="py-8 text-center text-sm text-[#8888a0]">
          No orders yet
        </p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-[#2a2a3e] text-left text-xs font-medium tracking-wide text-[#8888a0] uppercase">
                <th className="pb-2 pr-4">Time</th>
                <th className="pb-2 pr-4">Symbol</th>
                <th className="pb-2 pr-4">Side</th>
                <th className="pb-2 pr-4 text-right">Qty</th>
                <th className="pb-2 pr-4 text-right">Fill Price</th>
                <th className="pb-2">Status</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((o) => (
                <tr
                  key={o.order_id}
                  className="border-b border-[#2a2a3e]/50"
                >
                  <td className="py-2.5 pr-4 tabular-nums text-[#8888a0]">
                    {o.filled_at
                      ? new Date(o.filled_at).toLocaleString("en-US", {
                          month: "short",
                          day: "numeric",
                          hour: "2-digit",
                          minute: "2-digit",
                        })
                      : new Date(o.submitted_at).toLocaleString("en-US", {
                          month: "short",
                          day: "numeric",
                          hour: "2-digit",
                          minute: "2-digit",
                        })}
                  </td>
                  <td className="py-2.5 pr-4 font-medium text-[#e8e8f0]">
                    {o.symbol}
                  </td>
                  <td className="py-2.5 pr-4">
                    <span
                      className={`rounded px-1.5 py-0.5 text-xs font-medium ${
                        o.side === "buy"
                          ? "bg-[#00d4aa20] text-[#00d4aa]"
                          : "bg-[#ff4d6a20] text-[#ff4d6a]"
                      }`}
                    >
                      {o.side.toUpperCase()}
                    </span>
                  </td>
                  <td className="py-2.5 pr-4 text-right tabular-nums text-[#e8e8f0]">
                    {formatOrderQty(o)}
                  </td>
                  <td className="py-2.5 pr-4 text-right tabular-nums text-[#8888a0]">
                    {o.filled_avg_price
                      ? formatUsd(o.filled_avg_price)
                      : "\u2014"}
                  </td>
                  <td className="py-2.5">
                    <span
                      className={`rounded px-1.5 py-0.5 text-xs font-medium ${
                        o.status === "filled"
                          ? "bg-[#00d4aa20] text-[#00d4aa]"
                          : o.status === "canceled" || o.status === "expired"
                            ? "bg-[#8888a020] text-[#8888a0]"
                            : "bg-[#ffc04d20] text-[#ffc04d]"
                      }`}
                    >
                      {o.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
});

const AccountTabs = memo(function AccountTabs({
  account,
  onSwitch,
}: {
  account: AccountView;
  onSwitch: (acct: AccountView) => void;
}) {
  return (
    <div className="flex rounded-lg border border-[#2a2a3e] bg-[#12121a] p-1 w-fit">
      {ACCOUNTS.map((acct) => (
        <button
          key={acct.id}
          onClick={() => onSwitch(acct.id)}
          className={`rounded-md px-4 py-2 text-xs font-medium transition-all ${
            account === acct.id
              ? acct.id === 0
                ? "bg-[#7c4dff] text-white"
                : "bg-[#4d8eff] text-white"
              : "text-[#8888a0] hover:text-[#e8e8f0]"
          }`}
        >
          <span className="font-semibold">{acct.name}</span>
          <span className="ml-1.5 opacity-70">{acct.label}</span>
        </button>
      ))}
    </div>
  );
});
