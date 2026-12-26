import { FormEvent, useEffect, useMemo, useState } from 'react';

type BaseCurrency = 'exalted' | 'chaos' | 'vaal';
type ActiveTab = 'currency' | 'white';

interface BuySell {
  buy: number;
  sell: number;
}

interface CrossRates {
  chaosInExalted: BuySell;
  vaalInExalted: BuySell;
  chaosInVaal: BuySell;
}

interface TargetCurrency {
  id: string;
  name: string;
  defaultGoldPerStep: number;
  prices: Record<BaseCurrency, BuySell>;
}

interface RouteResult {
  id: string;
  label: string;
  type: 'Direct' | 'Sell Bridge' | 'Buy Bridge';
  startCurrency: BaseCurrency;
  stepsCount: number;
  cost: number;
  revenue: number;
  netProfit: number;
  profitInExalted: number;
  roiPercent: number;
  totalGold: number;
  profitPer1kGoldEx: number;
  breakEvenSellPrice: number;
  targetSellPrice: number;
  sellPriceUnit: BaseCurrency;
  stepsDetail: string[];
}

interface WhiteBaseItem {
  name: string;
  exaltedValue: number | null;
  divineValue: number | null;
  ilvl: number | null;
  listings: number | null;
  priceSource: string;
  chanceTarget: string | null;
  chanceTargetDiv: number | null;
  tradeUrl: string;
}

interface WhiteBaseCategory {
  id: string;
  name: string;
  mode: 'direct_base_prices' | 'chance_target_hints';
  items: WhiteBaseItem[];
}

const API_URL = import.meta.env.VITE_API_URL || 'https://poe2tracker.onrender.com';
const TOKEN_KEY = 'poe2tracker_token';
const BASE_CURRENCIES: BaseCurrency[] = ['exalted', 'chaos', 'vaal'];
const LABELS: Record<BaseCurrency, string> = {
  exalted: 'Exalted',
  chaos: 'Chaos',
  vaal: 'Vaal',
};

function getConversionRate(from: BaseCurrency, to: BaseCurrency, cross: CrossRates): number {
  if (from === to) return 1;
  if (from === 'chaos' && to === 'exalted') return cross.chaosInExalted.sell;
  if (from === 'exalted' && to === 'chaos') return 1 / Math.max(cross.chaosInExalted.buy, 0.0001);
  if (from === 'vaal' && to === 'exalted') return cross.vaalInExalted.sell;
  if (from === 'exalted' && to === 'vaal') return 1 / Math.max(cross.vaalInExalted.buy, 0.0001);
  if (from === 'chaos' && to === 'vaal') return cross.chaosInVaal.sell;
  if (from === 'vaal' && to === 'chaos') return 1 / Math.max(cross.chaosInVaal.buy, 0.0001);
  return 1;
}

function getCostRate(from: BaseCurrency, to: BaseCurrency, cross: CrossRates): number {
  return 1 / Math.max(getConversionRate(from, to, cross), 0.000001);
}

function toExalted(amount: number, currency: BaseCurrency, cross: CrossRates): number {
  if (currency === 'exalted') return amount;
  if (currency === 'chaos') return amount * cross.chaosInExalted.sell;
  return amount * cross.vaalInExalted.sell;
}

export default function App() {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_KEY));
  const [pinInput, setPinInput] = useState<string>('');
  const [authLoading, setAuthLoading] = useState<boolean>(false);
  const [authError, setAuthError] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<ActiveTab>('currency');

  // Currency Flips state
  const [meta, setMeta] = useState<{ league?: string; source?: string; updatedAt?: string }>({});
  const [targets, setTargets] = useState<TargetCurrency[]>([]);
  const [crossRates, setCrossRates] = useState<CrossRates | null>(null);
  const [selectedId, setSelectedId] = useState<string>('annulment');
  const [quantity, setQuantity] = useState<number>(3);
  const [targetRoi, setTargetRoi] = useState<number>(5);
  const [goldPerOrbStep, setGoldPerOrbStep] = useState<number>(150);
  const [startFilter, setStartFilter] = useState<BaseCurrency | 'all'>('all');
  const [showEditor, setShowEditor] = useState<boolean>(false);
  const [expandedRouteId, setExpandedRouteId] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // White Bases module state
  const [whiteCategories, setWhiteCategories] = useState<WhiteBaseCategory[]>([]);
  const [whiteMeta, setWhiteMeta] = useState<{ league?: string; updatedAt?: string }>({});
  const [minExalted, setMinExalted] = useState<number>(3);
  const [whiteLoading, setWhiteLoading] = useState<boolean>(false);
  const [whiteError, setWhiteError] = useState<string | null>(null);

  const handleLogout = (reason?: string) => {
    localStorage.removeItem(TOKEN_KEY);
    setToken(null);
    setTargets([]);
    setCrossRates(null);
    setWhiteCategories([]);
    if (reason) setAuthError(reason);
  };

  const handleLogin = async (e: FormEvent) => {
    e.preventDefault();
    if (!pinInput.trim()) return;
    setAuthLoading(true);
    setAuthError(null);
    try {
      const res = await fetch(`${API_URL}/api/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pin: pinInput.trim() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `Login failed (HTTP ${res.status})`);
      }
      localStorage.setItem(TOKEN_KEY, data.token);
      setToken(data.token);
      setPinInput('');
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : 'Unable to unlock');
    } finally {
      setAuthLoading(false);
    }
  };

  const fetchRates = async (force = false, activeToken = token) => {
    if (!activeToken) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_URL}/api/rates${force ? '?force=true' : ''}`, {
        headers: { Authorization: `Bearer ${activeToken}` },
      });
      if (res.status === 401) {
        handleLogout('Session expired. Please enter your PIN.');
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setMeta({ league: data.league, source: data.source, updatedAt: data.updatedAt });
      setCrossRates(data.crossRates);
      setTargets(data.targets || []);
      if (data.targets?.length && !data.targets.some((t: TargetCurrency) => t.id === selectedId)) {
        setSelectedId(data.targets[0].id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch rates');
    } finally {
      setLoading(false);
    }
  };

  const fetchWhiteItems = async (force = false, minEx = minExalted, activeToken = token) => {
    if (!activeToken) return;
    setWhiteLoading(true);
    setWhiteError(null);
    try {
      const params = new URLSearchParams({
        min_exalted: String(minEx),
        limit_per_category: '2',
      });
      if (force) params.set('force', 'true');
      const res = await fetch(`${API_URL}/api/white-items?${params.toString()}`, {
        headers: { Authorization: `Bearer ${activeToken}` },
      });
      if (res.status === 401) {
        handleLogout('Session expired. Please enter your PIN.');
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setWhiteMeta({ league: data.league, updatedAt: data.updatedAt });
      setWhiteCategories(data.categories || []);
    } catch (err) {
      setWhiteError(err instanceof Error ? err.message : 'Failed to fetch white items');
    } finally {
      setWhiteLoading(false);
    }
  };

  useEffect(() => {
    if (token) {
      fetchRates(false, token);
    }
  }, [token]);

  useEffect(() => {
    if (token && activeTab === 'white' && whiteCategories.length === 0 && !whiteLoading) {
      fetchWhiteItems(false, minExalted, token);
    }
  }, [activeTab, token]);

  const activeTarget = targets.find((t) => t.id === selectedId) || targets[0];

  useEffect(() => {
    if (activeTarget) {
      setGoldPerOrbStep(activeTarget.defaultGoldPerStep);
    }
  }, [activeTarget?.id]);

  const updateTargetPrice = (base: BaseCurrency, side: 'buy' | 'sell', value: string) => {
    const num = parseFloat(value);
    if (Number.isNaN(num)) return;
    setTargets((prev) =>
      prev.map((t) =>
        t.id === activeTarget?.id
          ? { ...t, prices: { ...t.prices, [base]: { ...t.prices[base], [side]: num } } }
          : t
      )
    );
  };

  const updateCrossRate = (pair: keyof CrossRates, side: 'buy' | 'sell', value: string) => {
    const num = parseFloat(value);
    if (Number.isNaN(num) || !crossRates) return;
    setCrossRates({ ...crossRates, [pair]: { ...crossRates[pair], [side]: num } });
  };

  const routes = useMemo<RouteResult[]>(() => {
    if (!activeTarget || !crossRates) return [];
    const results: RouteResult[] = [];
    const qty = Math.max(1, quantity);

    for (const start of BASE_CURRENCIES) {
      {
        const cost = qty * activeTarget.prices[start].buy;
        const revenue = qty * activeTarget.prices[start].sell;
        const netProfit = revenue - cost;
        const roiPercent = cost > 0 ? (netProfit / cost) * 100 : 0;
        const profitInExalted = toExalted(netProfit, start, crossRates);
        const totalGold = goldPerOrbStep * qty * 2;
        const breakEven = cost / qty;

        results.push({
          id: `${start}-direct`,
          label: `${LABELS[start]} → ${activeTarget.name} → ${LABELS[start]}`,
          type: 'Direct',
          startCurrency: start,
          stepsCount: 2,
          cost,
          revenue,
          netProfit,
          profitInExalted,
          roiPercent,
          totalGold,
          profitPer1kGoldEx: totalGold > 0 ? (profitInExalted / totalGold) * 1000 : 0,
          breakEvenSellPrice: breakEven,
          targetSellPrice: breakEven * (1 + targetRoi / 100),
          sellPriceUnit: start,
          stepsDetail: [
            `1. Buy ${qty}× ${activeTarget.name} for ${cost.toFixed(2)} ${LABELS[start]} (${activeTarget.prices[start].buy}/ea)`,
            `2. Sell ${qty}× ${activeTarget.name} for ${revenue.toFixed(2)} ${LABELS[start]} (${activeTarget.prices[start].sell}/ea)`,
          ],
        });
      }

      for (const mid of BASE_CURRENCIES) {
        if (mid === start) continue;

        {
          const cost = qty * activeTarget.prices[start].buy;
          const midReceived = qty * activeTarget.prices[mid].sell;
          const midToStartRate = getConversionRate(mid, start, crossRates);
          const revenue = midReceived * midToStartRate;
          const netProfit = revenue - cost;
          const roiPercent = cost > 0 ? (netProfit / cost) * 100 : 0;
          const profitInExalted = toExalted(netProfit, start, crossRates);
          const totalGold = goldPerOrbStep * qty * 3;
          const breakEven = cost / Math.max(qty * midToStartRate, 0.000001);

          results.push({
            id: `${start}-sell-${mid}`,
            label: `${LABELS[start]} → ${activeTarget.name} → ${LABELS[mid]} → ${LABELS[start]}`,
            type: 'Sell Bridge',
            startCurrency: start,
            stepsCount: 3,
            cost,
            revenue,
            netProfit,
            profitInExalted,
            roiPercent,
            totalGold,
            profitPer1kGoldEx: totalGold > 0 ? (profitInExalted / totalGold) * 1000 : 0,
            breakEvenSellPrice: breakEven,
            targetSellPrice: breakEven * (1 + targetRoi / 100),
            sellPriceUnit: mid,
            stepsDetail: [
              `1. Buy ${qty}× ${activeTarget.name} for ${cost.toFixed(2)} ${LABELS[start]} (${activeTarget.prices[start].buy}/ea)`,
              `2. Sell ${qty}× ${activeTarget.name} for ${midReceived.toFixed(2)} ${LABELS[mid]} (${activeTarget.prices[mid].sell}/ea)`,
              `3. Convert ${midReceived.toFixed(2)} ${LABELS[mid]} → ${revenue.toFixed(2)} ${LABELS[start]}`,
            ],
          });
        }

        {
          const midNeeded = qty * activeTarget.prices[mid].buy;
          const startToMidCost = getCostRate(start, mid, crossRates);
          const cost = midNeeded * startToMidCost;
          const revenue = qty * activeTarget.prices[start].sell;
          const netProfit = revenue - cost;
          const roiPercent = cost > 0 ? (netProfit / cost) * 100 : 0;
          const profitInExalted = toExalted(netProfit, start, crossRates);
          const totalGold = goldPerOrbStep * qty * 3;
          const breakEven = cost / qty;

          results.push({
            id: `${start}-buy-${mid}`,
            label: `${LABELS[start]} → ${LABELS[mid]} → ${activeTarget.name} → ${LABELS[start]}`,
            type: 'Buy Bridge',
            startCurrency: start,
            stepsCount: 3,
            cost,
            revenue,
            netProfit,
            profitInExalted,
            roiPercent,
            totalGold,
            profitPer1kGoldEx: totalGold > 0 ? (profitInExalted / totalGold) * 1000 : 0,
            breakEvenSellPrice: breakEven,
            targetSellPrice: breakEven * (1 + targetRoi / 100),
            sellPriceUnit: start,
            stepsDetail: [
              `1. Convert ${cost.toFixed(2)} ${LABELS[start]} → ${midNeeded.toFixed(2)} ${LABELS[mid]}`,
              `2. Buy ${qty}× ${activeTarget.name} for ${midNeeded.toFixed(2)} ${LABELS[mid]} (${activeTarget.prices[mid].buy}/ea)`,
              `3. Sell ${qty}× ${activeTarget.name} for ${revenue.toFixed(2)} ${LABELS[start]} (${activeTarget.prices[start].sell}/ea)`,
            ],
          });
        }
      }
    }

    return results.sort((a, b) => b.profitInExalted - a.profitInExalted);
  }, [activeTarget, crossRates, quantity, targetRoi, goldPerOrbStep]);

  if (!token) {
    return (
      <div className="min-h-screen max-w-md mx-auto p-6 flex flex-col justify-center">
        <form
          onSubmit={handleLogin}
          className="p-6 rounded-2xl bg-slate-900 border border-slate-800 space-y-4 shadow-xl"
        >
          <div className="text-center space-y-1">
            <h1 className="text-xl font-bold text-amber-400">PoE 2 Flip Finder</h1>
            <p className="text-xs text-slate-400">Enter your PIN to unlock</p>
          </div>

          <input
            type="password"
            autoComplete="current-password"
            placeholder="Enter PIN / Passcode"
            value={pinInput}
            onChange={(e) => setPinInput(e.target.value)}
            className="w-full rounded-xl bg-slate-950 border border-slate-700 px-4 py-3 text-center text-base tracking-widest focus:outline-none focus:border-amber-500"
          />

          {authError && (
            <div className="p-3 rounded-xl bg-red-950/60 border border-red-800 text-xs text-red-200 text-center">
              {authError}
            </div>
          )}

          <button
            type="submit"
            disabled={authLoading}
            className="w-full py-3 rounded-xl bg-amber-500 hover:bg-amber-400 disabled:opacity-50 text-slate-950 font-bold text-sm active:scale-95 transition"
          >
            {authLoading ? 'Waking server & verifying...' : 'Unlock'}
          </button>
        </form>
      </div>
    );
  }

  const filteredRoutes =
    startFilter === 'all' ? routes : routes.filter((r) => r.startCurrency === startFilter);
  const bestRoute = filteredRoutes[0];

  return (
    <div className="min-h-screen max-w-md mx-auto p-4 pb-12 space-y-4">
      <header className="flex items-center justify-between pt-1 gap-2">
        <div>
          <h1 className="text-xl font-bold text-amber-400">PoE 2 Tracker</h1>
          <p className="text-xs text-slate-400">
            {(activeTab === 'currency' ? meta.league : whiteMeta.league) || 'Loading...'}
            {activeTab === 'currency' && meta.source ? ` • ${meta.source}` : ''}
            {activeTab === 'currency' && meta.updatedAt ? ` • ${meta.updatedAt}` : ''}
            {activeTab === 'white' && whiteMeta.updatedAt ? ` • ${whiteMeta.updatedAt}` : ''}
          </p>
        </div>
        <div className="flex items-center gap-1.5">
          <button
            onClick={() =>
              activeTab === 'currency' ? fetchRates(true) : fetchWhiteItems(true, minExalted)
            }
            className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium active:scale-95 transition"
          >
            Refresh
          </button>
          <button
            onClick={() => handleLogout()}
            className="px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-slate-300 hover:text-white text-xs font-medium active:scale-95 transition"
            title="Lock app"
          >
            Lock
          </button>
        </div>
      </header>

      {/* Main Module Tabs */}
      <div className="grid grid-cols-2 gap-1.5 bg-slate-900 p-1 rounded-xl border border-slate-800">
        <button
          onClick={() => setActiveTab('currency')}
          className={`py-2 rounded-lg text-xs font-bold transition ${
            activeTab === 'currency'
              ? 'bg-amber-500 text-slate-950'
              : 'text-slate-400 hover:text-slate-200'
          }`}
        >
          Currency Flips
        </button>
        <button
          onClick={() => setActiveTab('white')}
          className={`py-2 rounded-lg text-xs font-bold transition ${
            activeTab === 'white'
              ? 'bg-amber-500 text-slate-950'
              : 'text-slate-400 hover:text-slate-200'
          }`}
        >
          White Bases (&gt;{minExalted} Ex)
        </button>
      </div>

      {/* ================= MODULE 1: CURRENCY FLIPS ================= */}
      {activeTab === 'currency' && (
        <>
          {loading && (
            <div className="p-6 text-center rounded-xl bg-slate-900 text-sm text-slate-300">
              Waking up server & fetching live rates...
            </div>
          )}

          {error && (
            <div className="p-4 rounded-xl bg-red-950/60 border border-red-800 text-sm text-red-200">
              Error loading rates: {error}
            </div>
          )}

          {!loading && !error && activeTarget && crossRates && (
            <>
              <div className="flex gap-2 overflow-x-auto pb-1">
                {targets.map((t) => (
                  <button
                    key={t.id}
                    onClick={() => setSelectedId(t.id)}
                    className={`px-3.5 py-2 rounded-xl text-xs font-semibold whitespace-nowrap border transition ${
                      activeTarget.id === t.id
                        ? 'bg-amber-500 text-slate-950 border-amber-400'
                        : 'bg-slate-900 text-slate-300 border-slate-800'
                    }`}
                  >
                    {t.name}
                  </button>
                ))}
              </div>

              <div className="grid grid-cols-3 gap-2 bg-slate-900 p-3 rounded-2xl border border-slate-800">
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Qty Orbs</label>
                  <input
                    type="number"
                    min={1}
                    value={quantity}
                    onChange={(e) => setQuantity(Math.max(1, Number(e.target.value)))}
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Target ROI %</label>
                  <input
                    type="number"
                    step="any"
                    value={targetRoi}
                    onChange={(e) => setTargetRoi(Number(e.target.value))}
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Gold / Orb / Step</label>
                  <input
                    type="number"
                    min={0}
                    value={goldPerOrbStep}
                    onChange={(e) => setGoldPerOrbStep(Math.max(0, Number(e.target.value)))}
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-sm"
                  />
                </div>
              </div>

              <button
                onClick={() => setShowEditor(!showEditor)}
                className="w-full py-2 px-3 rounded-xl bg-slate-900 border border-slate-800 text-xs font-medium text-amber-300 flex justify-between items-center"
              >
                <span>Override Live Prices (Optional)</span>
                <span>{showEditor ? '▲ Hide' : '▼ Edit'}</span>
              </button>

              {showEditor && (
                <div className="p-3.5 rounded-2xl bg-slate-900 border border-slate-700 space-y-4 text-xs">
                  <div className="space-y-2">
                    <p className="font-semibold text-amber-400">
                      {activeTarget.name} Prices (per 1 orb)
                    </p>
                    {BASE_CURRENCIES.map((base) => (
                      <div key={base} className="grid grid-cols-3 gap-2 items-center">
                        <span className="text-slate-300 font-medium">In {LABELS[base]}</span>
                        <input
                          type="number"
                          step="any"
                          value={activeTarget.prices[base].buy}
                          onChange={(e) => updateTargetPrice(base, 'buy', e.target.value)}
                          placeholder="Buy"
                          className="rounded-lg bg-slate-950 border border-slate-700 px-2 py-1.5"
                        />
                        <input
                          type="number"
                          step="any"
                          value={activeTarget.prices[base].sell}
                          onChange={(e) => updateTargetPrice(base, 'sell', e.target.value)}
                          placeholder="Sell"
                          className="rounded-lg bg-slate-950 border border-slate-700 px-2 py-1.5"
                        />
                      </div>
                    ))}
                    <div className="grid grid-cols-3 gap-2 text-[10px] text-slate-500">
                      <span />
                      <span>Buy Cost</span>
                      <span>Sell Return</span>
                    </div>
                  </div>

                  <div className="pt-3 border-t border-slate-800 space-y-2">
                    <p className="font-semibold text-slate-300">Base Cross-Rates (Buy / Sell)</p>
                    {(
                      [
                        ['chaosInExalted', '1 Chaos → Ex'],
                        ['vaalInExalted', '1 Vaal → Ex'],
                        ['chaosInVaal', '1 Chaos → Vaal'],
                      ] as const
                    ).map(([key, label]) => (
                      <div key={key} className="grid grid-cols-3 gap-2 items-center">
                        <span className="text-slate-400">{label}</span>
                        <input
                          type="number"
                          step="any"
                          value={crossRates[key].buy}
                          onChange={(e) => updateCrossRate(key, 'buy', e.target.value)}
                          className="rounded-lg bg-slate-950 border border-slate-700 px-2 py-1.5"
                        />
                        <input
                          type="number"
                          step="any"
                          value={crossRates[key].sell}
                          onChange={(e) => updateCrossRate(key, 'sell', e.target.value)}
                          className="rounded-lg bg-slate-950 border border-slate-700 px-2 py-1.5"
                        />
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="grid grid-cols-4 gap-1.5 bg-slate-900 p-1 rounded-xl">
                {(['all', 'exalted', 'chaos', 'vaal'] as const).map((f) => (
                  <button
                    key={f}
                    onClick={() => setStartFilter(f)}
                    className={`py-1.5 rounded-lg text-xs font-semibold transition ${
                      startFilter === f ? 'bg-amber-500 text-slate-950' : 'text-slate-400'
                    }`}
                  >
                    {f === 'all' ? 'All' : LABELS[f]}
                  </button>
                ))}
              </div>

              {bestRoute && (
                <div className="p-4 rounded-2xl bg-emerald-950/40 border border-emerald-500/60 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-bold uppercase tracking-wider text-emerald-400">
                      ★ Best Profit Route
                    </span>
                    <span className="text-xs px-2 py-0.5 rounded-full bg-emerald-900/80 text-emerald-200">
                      {bestRoute.stepsCount} steps • {bestRoute.totalGold.toLocaleString()} Gold
                    </span>
                  </div>

                  <div className="text-sm font-bold text-white">{bestRoute.label}</div>

                  <div className="flex items-baseline justify-between">
                    <span
                      className={`text-lg font-extrabold ${
                        bestRoute.netProfit >= 0 ? 'text-emerald-400' : 'text-red-400'
                      }`}
                    >
                      {bestRoute.netProfit >= 0 ? '+' : ''}
                      {bestRoute.netProfit.toFixed(2)} {LABELS[bestRoute.startCurrency]}
                    </span>
                    <span className="text-xs font-semibold text-emerald-300">
                      ROI {bestRoute.roiPercent.toFixed(1)}% ({bestRoute.profitPer1kGoldEx.toFixed(1)} Ex / 1k Gold)
                    </span>
                  </div>

                  <div className="text-xs text-slate-300 space-y-1 pt-2 border-t border-emerald-900/60">
                    {bestRoute.stepsDetail.map((s, idx) => (
                      <div key={idx}>{s}</div>
                    ))}
                  </div>

                  <div className="grid grid-cols-2 gap-2 pt-2 border-t border-emerald-900/60 text-[11px]">
                    <div className="bg-slate-950/60 p-2 rounded-lg">
                      <span className="text-slate-400 block">Break-Even Sell</span>
                      <span className="font-semibold text-slate-100">
                        {bestRoute.breakEvenSellPrice.toFixed(2)} {LABELS[bestRoute.sellPriceUnit]}/orb
                      </span>
                    </div>
                    <div className="bg-slate-950/60 p-2 rounded-lg">
                      <span className="text-slate-400 block">Target (+{targetRoi}%) Sell</span>
                      <span className="font-semibold text-amber-300">
                        {bestRoute.targetSellPrice.toFixed(2)} {LABELS[bestRoute.sellPriceUnit]}/orb
                      </span>
                    </div>
                  </div>
                </div>
              )}

              <div className="space-y-2">
                <h2 className="text-xs font-semibold text-slate-400 uppercase tracking-wider">
                  All Combinations ({filteredRoutes.length})
                </h2>
                {filteredRoutes.map((route, idx) => {
                  const isOpen = expandedRouteId === route.id;
                  return (
                    <div
                      key={route.id}
                      onClick={() => setExpandedRouteId(isOpen ? null : route.id)}
                      className={`p-3 rounded-xl border cursor-pointer transition ${
                        idx === 0
                          ? 'bg-slate-900 border-emerald-600/60'
                          : 'bg-slate-900/70 border-slate-800'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="text-xs font-semibold text-slate-200">{route.label}</div>
                        <div
                          className={`text-xs font-bold whitespace-nowrap ${
                            route.netProfit >= 0 ? 'text-emerald-400' : 'text-red-400'
                          }`}
                        >
                          {route.netProfit >= 0 ? '+' : ''}
                          {route.netProfit.toFixed(2)} {LABELS[route.startCurrency]}
                        </div>
                      </div>
                      <div className="flex justify-between text-[11px] text-slate-400 mt-1">
                        <span>
                          {route.type} • {route.totalGold.toLocaleString()}g
                        </span>
                        <span>
                          ROI {route.roiPercent.toFixed(1)}% • ≈{route.profitInExalted.toFixed(1)} Ex
                        </span>
                      </div>

                      {isOpen && (
                        <div className="mt-2.5 pt-2.5 border-t border-slate-800 text-[11px] text-slate-300 space-y-1">
                          {route.stepsDetail.map((s, i) => (
                            <div key={i}>{s}</div>
                          ))}
                          <div className="pt-1 text-amber-300">
                            Break-even: {route.breakEvenSellPrice.toFixed(2)}{' '}
                            {LABELS[route.sellPriceUnit]} | Target (+{targetRoi}%):{' '}
                            {route.targetSellPrice.toFixed(2)} {LABELS[route.sellPriceUnit]}
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </>
      )}

      {/* ================= MODULE 2: WHITE BASES ================= */}
      {activeTab === 'white' && (
        <div className="space-y-4">
          <div className="p-3.5 rounded-2xl bg-slate-900 border border-slate-800 flex items-center justify-between gap-3">
            <div>
              <p className="text-xs font-semibold text-slate-200">Min Value Filter</p>
              <p className="text-[11px] text-slate-400">
                Top 2 white bases per category worth picking up
              </p>
            </div>
            <div className="flex items-center gap-1.5">
              <input
                type="number"
                min={1}
                step={1}
                value={minExalted}
                onChange={(e) => setMinExalted(Math.max(1, Number(e.target.value)))}
                className="w-16 rounded-lg bg-slate-950 border border-slate-700 px-2 py-1.5 text-sm text-center"
              />
              <span className="text-xs text-slate-400">Ex</span>
              <button
                onClick={() => fetchWhiteItems(true, minExalted)}
                className="px-2.5 py-1.5 rounded-lg bg-amber-500 text-slate-950 text-xs font-bold active:scale-95 transition"
              >
                Go
              </button>
            </div>
          </div>

          {whiteLoading && (
            <div className="p-6 text-center rounded-xl bg-slate-900 text-sm text-slate-300">
              Scanning poe.ninja for top white bases...
            </div>
          )}

          {whiteError && (
            <div className="p-4 rounded-xl bg-red-950/60 border border-red-800 text-sm text-red-200">
              Error loading white bases: {whiteError}
            </div>
          )}

          {!whiteLoading && !whiteError && (
            <div className="space-y-4">
              {whiteCategories.map((cat) => (
                <div key={cat.id} className="space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h2 className="text-xs font-bold uppercase tracking-wider text-amber-400">
                      {cat.name} (Top 2)
                    </h2>
                    <span className="text-[10px] px-2 py-0.5 rounded-full bg-slate-800 text-slate-300">
                      {cat.mode === 'direct_base_prices'
                        ? 'Live Base Prices'
                        : 'Chance Target Hints'}
                    </span>
                  </div>

                  {cat.items.length === 0 ? (
                    <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 text-xs text-slate-400">
                      No white {cat.name.toLowerCase()} currently found above {minExalted} Exalted.
                    </div>
                  ) : (
                    cat.items.map((item, idx) => (
                      <div
                        key={item.name}
                        className="p-4 rounded-2xl bg-slate-900 border border-slate-800 space-y-2"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <div className="flex items-center gap-2">
                              <span className="text-[11px] font-bold px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300">
                                #{idx + 1}
                              </span>
                              <span className="text-sm font-bold text-white">{item.name}</span>
                            </div>
                            {item.ilvl && (
                              <p className="text-[11px] text-slate-400 mt-0.5">
                                Recommended iLvl {item.ilvl}+
                                {item.listings ? ` • ${item.listings} listed` : ''}
                              </p>
                            )}
                          </div>

                          <div className="text-right">
                            {item.exaltedValue !== null ? (
                              <>
                                <div className="text-sm font-extrabold text-emerald-400">
                                  ~{item.exaltedValue} Ex
                                </div>
                                {item.divineValue !== null && item.divineValue >= 0.5 && (
                                  <div className="text-[11px] text-slate-400">
                                    ({item.divineValue} Div)
                                  </div>
                                )}
                              </>
                            ) : (
                              <span className="text-xs font-semibold text-amber-300">
                                Keep &amp; Check
                              </span>
                            )}
                          </div>
                        </div>

                        {item.chanceTarget && (
                          <div className="text-xs bg-slate-950/70 border border-slate-800 rounded-xl px-3 py-2 flex items-center justify-between">
                            <span className="text-slate-400">Chance Target:</span>
                            <span className="font-semibold text-amber-300">
                              {item.chanceTarget}
                              {item.chanceTargetDiv ? ` (~${item.chanceTargetDiv} Div)` : ''}
                            </span>
                          </div>
                        )}

                        <div className="flex items-center justify-between pt-1">
                          <span className="text-[10px] text-slate-500">{item.priceSource}</span>
                          <a
                            href={item.tradeUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="text-xs font-semibold text-indigo-400 hover:text-indigo-300"
                          >
                            Check on Trade2 ↗
                          </a>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
