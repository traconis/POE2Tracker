import { FormEvent, useEffect, useMemo, useState } from 'react';
import { MarketFlips } from './MarketFlips';
import { QuickPrices } from './QuickPrices';

type BaseCurrency = 'exalted' | 'chaos' | 'vaal' | 'divine';
type TabMode = 'scanner' | 'flips' | 'prices' | 'whites';

interface BuySell {
  buy: number;
  sell: number;
}

interface CrossRates {
  divineInExalted: BuySell;
  divineInChaos: BuySell;
  divineInVaal: BuySell;
  chaosInExalted: BuySell;
  chaosInVaal: BuySell;
  vaalInExalted: BuySell;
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
  category?: string;
  exaltedValue?: number;
  itemLevel?: number | null;
  chanceTarget?: string | null;
  tradeUrl?: string | null;
}

interface WhiteBaseCategory {
  category: string;
  items: WhiteBaseItem[];
}

const API_URL = import.meta.env.VITE_API_URL || 'https://poe2tracker.onrender.com';
const TOKEN_KEY = 'poe2tracker_token';
const PRICES_STORAGE_KEY = 'poe2tracker_manual_prices_v2';

const BASE_CURRENCIES: BaseCurrency[] = ['exalted', 'chaos', 'vaal', 'divine'];
const LABELS: Record<BaseCurrency, string> = {
  exalted: 'Exalted',
  chaos: 'Chaos',
  vaal: 'Vaal',
  divine: 'Divine',
};

const EPS = 1e-9;

function payWholeOrbs(exact: number): number {
  if (!Number.isFinite(exact) || exact <= 0) return 0;
  return Math.ceil(exact - EPS);
}

function receiveWholeOrbs(exact: number): number {
  if (!Number.isFinite(exact) || exact <= 0) return 0;
  return Math.floor(exact + EPS);
}

function round2(n: number): number {
  return Math.round((Number.isFinite(n) ? n : 0) * 100) / 100;
}

function formatStepAmount(rounded: number, exact: number, dir: 'up' | 'down'): string {
  const diff = Math.abs(rounded - exact);
  if (diff > 0.005) {
    return `${rounded} (exact ${exact.toFixed(2)} ${dir === 'up' ? '↑' : '↓'})`;
  }
  return `${rounded}`;
}

const DEFAULT_CROSS_RATES: CrossRates = {
  divineInExalted: { buy: 312.8, sell: 322.0 },
  divineInChaos: { buy: 25.1, sell: 25.85 },
  divineInVaal: { buy: 66.0, sell: 69.0 },
  chaosInExalted: { buy: 13.8, sell: 14.2 },
  chaosInVaal: { buy: 2.7, sell: 2.78 },
  vaalInExalted: { buy: 5.0, sell: 5.25 },
};

const DEFAULT_TARGETS: TargetCurrency[] = [
  {
    id: 'annulment',
    name: 'Orb of Annulment',
    defaultGoldPerStep: 150,
    prices: {
      exalted: { buy: 112.0, sell: 122.0 },
      chaos: { buy: 9.5, sell: 9.85 },
      vaal: { buy: 24.0, sell: 25.0 },
      divine: { buy: 0.36, sell: 0.38 },
    },
  },
  {
    id: 'divine',
    name: 'Divine Orb',
    defaultGoldPerStep: 250,
    prices: {
      exalted: { buy: 312.8, sell: 322.0 },
      chaos: { buy: 25.1, sell: 25.85 },
      vaal: { buy: 66.0, sell: 69.0 },
      divine: { buy: 1.0, sell: 1.0 },
    },
  },
  {
    id: 'chance',
    name: 'Orb of Chance',
    defaultGoldPerStep: 100,
    prices: {
      exalted: { buy: 10.0, sell: 11.0 },
      chaos: { buy: 0.72, sell: 0.78 },
      vaal: { buy: 2.0, sell: 2.15 },
      divine: { buy: 0.03, sell: 0.04 },
    },
  },
  {
    id: 'alchemy',
    name: 'Orb of Alchemy',
    defaultGoldPerStep: 50,
    prices: {
      exalted: { buy: 1.0, sell: 1.1 },
      chaos: { buy: 0.07, sell: 0.08 },
      vaal: { buy: 0.2, sell: 0.22 },
      divine: { buy: 0.0, sell: 0.0 },
    },
  },
  {
    id: 'regal',
    name: 'Regal Orb',
    defaultGoldPerStep: 50,
    prices: {
      exalted: { buy: 1.0, sell: 1.1 },
      chaos: { buy: 0.07, sell: 0.08 },
      vaal: { buy: 0.2, sell: 0.22 },
      divine: { buy: 0.0, sell: 0.0 },
    },
  },
];

function getConversionRate(from: BaseCurrency, to: BaseCurrency, cross: CrossRates): number {
  if (from === to) return 1;
  if (from === 'divine' && to === 'exalted') return cross.divineInExalted.sell;
  if (from === 'exalted' && to === 'divine')
    return cross.divineInExalted.buy > 0 ? 1 / cross.divineInExalted.buy : 0;

  if (from === 'divine' && to === 'chaos') return cross.divineInChaos.sell;
  if (from === 'chaos' && to === 'divine')
    return cross.divineInChaos.buy > 0 ? 1 / cross.divineInChaos.buy : 0;

  if (from === 'divine' && to === 'vaal') return cross.divineInVaal.sell;
  if (from === 'vaal' && to === 'divine')
    return cross.divineInVaal.buy > 0 ? 1 / cross.divineInVaal.buy : 0;

  if (from === 'chaos' && to === 'exalted') return cross.chaosInExalted.sell;
  if (from === 'exalted' && to === 'chaos')
    return cross.chaosInExalted.buy > 0 ? 1 / cross.chaosInExalted.buy : 0;

  if (from === 'chaos' && to === 'vaal') return cross.chaosInVaal.sell;
  if (from === 'vaal' && to === 'chaos')
    return cross.chaosInVaal.buy > 0 ? 1 / cross.chaosInVaal.buy : 0;

  if (from === 'vaal' && to === 'exalted') return cross.vaalInExalted.sell;
  if (from === 'exalted' && to === 'vaal')
    return cross.vaalInExalted.buy > 0 ? 1 / cross.vaalInExalted.buy : 0;

  return 0;
}

function getCostRate(from: BaseCurrency, to: BaseCurrency, cross: CrossRates): number {
  const conv = getConversionRate(from, to, cross);
  return conv > 0 ? 1 / conv : 0;
}

function toExalted(amount: number, currency: BaseCurrency, cross: CrossRates): number {
  if (currency === 'exalted') return amount;
  if (currency === 'chaos') return amount * cross.chaosInExalted.sell;
  if (currency === 'vaal') return amount * cross.vaalInExalted.sell;
  return amount * cross.divineInExalted.sell;
}

function getEffectiveTargetPrice(
  target: TargetCurrency,
  base: BaseCurrency,
  cross: CrossRates
): BuySell {
  if (target.id === 'divine') {
    if (base === 'exalted') return cross.divineInExalted;
    if (base === 'chaos') return cross.divineInChaos;
    if (base === 'vaal') return cross.divineInVaal;
    return { buy: 1, sell: 1 };
  }
  return target.prices[base];
}

function PriceInput({
  value,
  onChange,
  placeholder,
}: {
  value: number;
  onChange: (num: number) => void;
  placeholder?: string;
}) {
  const [focused, setFocused] = useState(false);
  const [draft, setDraft] = useState(value.toFixed(2));

  useEffect(() => {
    if (!focused) {
      setDraft(value.toFixed(2));
    }
  }, [value, focused]);

  return (
    <input
      type="text"
      inputMode="decimal"
      value={draft}
      placeholder={placeholder || '0.00'}
      onFocus={(e) => {
        setFocused(true);
        e.currentTarget.select();
      }}
      onChange={(e) => {
        const cleaned = e.target.value.replace(',', '.');
        if (!/^\d*\.?\d{0,2}$/.test(cleaned)) return;
        setDraft(cleaned);
        if (cleaned === '' || cleaned === '.') {
          onChange(0);
          return;
        }
        const parsed = parseFloat(cleaned);
        if (!Number.isNaN(parsed)) {
          onChange(round2(parsed));
        }
      }}
      onBlur={() => {
        setFocused(false);
        const parsed = parseFloat(draft);
        const finalVal = Number.isNaN(parsed) ? 0 : round2(parsed);
        onChange(finalVal);
        setDraft(finalVal.toFixed(2));
      }}
      className="w-full rounded-lg bg-slate-950 border border-slate-700 hover:border-slate-500 focus:border-amber-500 focus:ring-1 focus:ring-amber-500/40 focus:outline-none px-2.5 py-1.5 text-right text-xs lg:text-sm font-mono tabular-nums text-slate-100 transition"
    />
  );
}

export default function App() {
  const [token, setToken] = useState<string | null>(() => localStorage.getItem(TOKEN_KEY));
  const [pinInput, setPinInput] = useState<string>('');
  const [authLoading, setAuthLoading] = useState<boolean>(false);
  const [authError, setAuthError] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<TabMode>('scanner');

  const savedInitial = useMemo(() => {
    try {
      const raw = localStorage.getItem(PRICES_STORAGE_KEY);
      if (!raw) return null;
      return JSON.parse(raw) as { crossRates?: CrossRates; targets?: TargetCurrency[] };
    } catch {
      return null;
    }
  }, []);

  const [meta, setMeta] = useState<{ league?: string; source?: string; updatedAt?: string }>({});
  const [crossRates, setCrossRates] = useState<CrossRates>(
    savedInitial?.crossRates || DEFAULT_CROSS_RATES
  );
  const [targets, setTargets] = useState<TargetCurrency[]>(
    savedInitial?.targets?.length ? savedInitial.targets : DEFAULT_TARGETS
  );
  const [selectedId, setSelectedId] = useState<string>('annulment');
  const [quantity, setQuantity] = useState<number>(3);
  const [targetRoi, setTargetRoi] = useState<number>(5);
  const [goldPerOrbStep, setGoldPerOrbStep] = useState<number>(150);
  const [startFilter, setStartFilter] = useState<BaseCurrency | 'all'>('all');
  const [expandedRouteId, setExpandedRouteId] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const [minWhiteEx, setMinWhiteEx] = useState<number>(3);
  const [whiteCategories, setWhiteCategories] = useState<WhiteBaseCategory[]>([]);
  const [whiteLoading, setWhiteLoading] = useState<boolean>(false);
  const [whiteError, setWhiteError] = useState<string | null>(null);

  useEffect(() => {
    try {
      localStorage.setItem(PRICES_STORAGE_KEY, JSON.stringify({ crossRates, targets }));
    } catch {
      // Ignore storage quota errors
    }
  }, [crossRates, targets]);

  const handleLogout = (reason?: string) => {
    localStorage.removeItem(TOKEN_KEY);
    setToken(null);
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

  const syncRatesFromApi = async (force = false, activeToken = token) => {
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

      const apiTargets = (data.targets || []).filter((t: any) => t.id !== 'mirror');
      const divFromApi = apiTargets.find((t: any) => t.id === 'divine');

      const nextCross: CrossRates = {
        divineInExalted: {
          buy: round2(
            data.crossRates?.divineInExalted?.buy ??
              divFromApi?.prices?.exalted?.buy ??
              DEFAULT_CROSS_RATES.divineInExalted.buy
          ),
          sell: round2(
            data.crossRates?.divineInExalted?.sell ??
              divFromApi?.prices?.exalted?.sell ??
              DEFAULT_CROSS_RATES.divineInExalted.sell
          ),
        },
        divineInChaos: {
          buy: round2(
            data.crossRates?.divineInChaos?.buy ??
              divFromApi?.prices?.chaos?.buy ??
              DEFAULT_CROSS_RATES.divineInChaos.buy
          ),
          sell: round2(
            data.crossRates?.divineInChaos?.sell ??
              divFromApi?.prices?.chaos?.sell ??
              DEFAULT_CROSS_RATES.divineInChaos.sell
          ),
        },
        divineInVaal: {
          buy: round2(
            data.crossRates?.divineInVaal?.buy ??
              divFromApi?.prices?.vaal?.buy ??
              DEFAULT_CROSS_RATES.divineInVaal.buy
          ),
          sell: round2(
            data.crossRates?.divineInVaal?.sell ??
              divFromApi?.prices?.vaal?.sell ??
              DEFAULT_CROSS_RATES.divineInVaal.sell
          ),
        },
        chaosInExalted: {
          buy: round2(data.crossRates?.chaosInExalted?.buy ?? DEFAULT_CROSS_RATES.chaosInExalted.buy),
          sell: round2(data.crossRates?.chaosInExalted?.sell ?? DEFAULT_CROSS_RATES.chaosInExalted.sell),
        },
        chaosInVaal: {
          buy: round2(data.crossRates?.chaosInVaal?.buy ?? DEFAULT_CROSS_RATES.chaosInVaal.buy),
          sell: round2(data.crossRates?.chaosInVaal?.sell ?? DEFAULT_CROSS_RATES.chaosInVaal.sell),
        },
        vaalInExalted: {
          buy: round2(data.crossRates?.vaalInExalted?.buy ?? DEFAULT_CROSS_RATES.vaalInExalted.buy),
          sell: round2(data.crossRates?.vaalInExalted?.sell ?? DEFAULT_CROSS_RATES.vaalInExalted.sell),
        },
      };

      const divExBuy = nextCross.divineInExalted.buy;
      const divExSell = nextCross.divineInExalted.sell;

      const normalizedTargets: TargetCurrency[] = apiTargets.map((t: any) => {
        const exBuy = round2(t.prices?.exalted?.buy ?? 0);
        const exSell = round2(t.prices?.exalted?.sell ?? 0);
        const derivedDivBuy =
          t.id === 'divine' ? 1 : divExBuy > 0 ? round2(exBuy / divExBuy) : 0;
        const derivedDivSell =
          t.id === 'divine' ? 1 : divExSell > 0 ? round2(exSell / divExSell) : 0;

        return {
          id: t.id,
          name: t.name,
          defaultGoldPerStep: t.defaultGoldPerStep ?? 100,
          prices: {
            exalted: { buy: exBuy, sell: exSell },
            chaos: {
              buy: round2(t.prices?.chaos?.buy ?? 0),
              sell: round2(t.prices?.chaos?.sell ?? 0),
            },
            vaal: {
              buy: round2(t.prices?.vaal?.buy ?? 0),
              sell: round2(t.prices?.vaal?.sell ?? 0),
            },
            divine: {
              buy: round2(t.prices?.divine?.buy ?? derivedDivBuy),
              sell: round2(t.prices?.divine?.sell ?? derivedDivSell),
            },
          },
        };
      });

      setCrossRates(nextCross);
      if (normalizedTargets.length) {
        setTargets(normalizedTargets);
        if (!normalizedTargets.some((t) => t.id === selectedId)) {
          setSelectedId(normalizedTargets[0].id);
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch baseline rates');
    } finally {
      setLoading(false);
    }
  };

  const fetchWhiteItems = async (minEx = minWhiteEx, activeToken = token) => {
    if (!activeToken) return;
    setWhiteLoading(true);
    setWhiteError(null);
    try {
      const res = await fetch(`${API_URL}/api/white-items?min_ex=${minEx}`, {
        headers: { Authorization: `Bearer ${activeToken}` },
      });
      if (res.status === 401) {
        handleLogout('Session expired. Please enter your PIN.');
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (Array.isArray(data.categories)) {
        setWhiteCategories(data.categories);
      } else if (Array.isArray(data.items)) {
        setWhiteCategories([{ category: 'Belts', items: data.items }]);
      } else {
        setWhiteCategories([]);
      }
    } catch (err) {
      setWhiteError(err instanceof Error ? err.message : 'Failed to load white bases');
    } finally {
      setWhiteLoading(false);
    }
  };

  useEffect(() => {
    if (token && !savedInitial) {
      syncRatesFromApi(false, token);
    }
  }, [token]);

  useEffect(() => {
    if (token && activeTab === 'whites' && whiteCategories.length === 0) {
      fetchWhiteItems(minWhiteEx, token);
    }
  }, [token, activeTab]);

  const activeTarget = targets.find((t) => t.id === selectedId) || targets[0];

  useEffect(() => {
    if (activeTarget) {
      setGoldPerOrbStep(activeTarget.defaultGoldPerStep);
    }
  }, [activeTarget?.id]);

  const updateTargetPrice = (base: BaseCurrency, side: 'buy' | 'sell', value: number) => {
    setTargets((prev) =>
      prev.map((t) =>
        t.id === activeTarget?.id
          ? { ...t, prices: { ...t.prices, [base]: { ...t.prices[base], [side]: value } } }
          : t
      )
    );
  };

  const updateCrossRate = (pair: keyof CrossRates, side: 'buy' | 'sell', value: number) => {
    setCrossRates((prev) => ({
      ...prev,
      [pair]: { ...prev[pair], [side]: value },
    }));
  };

  const routes = useMemo<RouteResult[]>(() => {
    if (!activeTarget) return [];
    const results: RouteResult[] = [];
    const qty = Math.max(1, Math.floor(quantity || 1));
    const validBases = BASE_CURRENCIES.filter((b) => b !== activeTarget.id);

    for (const start of validBases) {
      const startPrice = getEffectiveTargetPrice(activeTarget, start, crossRates);

      if (startPrice.buy > 0 && startPrice.sell > 0) {
        const exactCost = qty * startPrice.buy;
        const cost = payWholeOrbs(exactCost);
        const exactRevenue = qty * startPrice.sell;
        const revenue = receiveWholeOrbs(exactRevenue);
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
            `1. Buy ${qty}× ${activeTarget.name} → Pay ${formatStepAmount(cost, exactCost, 'up')} ${LABELS[start]} (${startPrice.buy.toFixed(2)}/ea)`,
            `2. Sell ${qty}× ${activeTarget.name} → Receive ${formatStepAmount(revenue, exactRevenue, 'down')} ${LABELS[start]} (${startPrice.sell.toFixed(2)}/ea)`,
          ],
        });
      }

      for (const mid of validBases) {
        if (mid === start) continue;
        const midPrice = getEffectiveTargetPrice(activeTarget, mid, crossRates);

        const midToStartRate = getConversionRate(mid, start, crossRates);
        if (startPrice.buy > 0 && midPrice.sell > 0 && midToStartRate > 0) {
          const exactCost = qty * startPrice.buy;
          const cost = payWholeOrbs(exactCost);
          const exactMidReceived = qty * midPrice.sell;
          const midReceived = receiveWholeOrbs(exactMidReceived);
          const exactRevenue = midReceived * midToStartRate;
          const revenue = receiveWholeOrbs(exactRevenue);
          const netProfit = revenue - cost;
          const roiPercent = cost > 0 ? (netProfit / cost) * 100 : 0;
          const profitInExalted = toExalted(netProfit, start, crossRates);
          const totalGold = goldPerOrbStep * qty * 3;
          const breakEven = cost / (qty * midToStartRate);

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
              `1. Buy ${qty}× ${activeTarget.name} → Pay ${formatStepAmount(cost, exactCost, 'up')} ${LABELS[start]} (${startPrice.buy.toFixed(2)}/ea)`,
              `2. Sell ${qty}× ${activeTarget.name} → Receive ${formatStepAmount(midReceived, exactMidReceived, 'down')} ${LABELS[mid]} (${midPrice.sell.toFixed(2)}/ea)`,
              `3. Convert ${midReceived} ${LABELS[mid]} → Receive ${formatStepAmount(revenue, exactRevenue, 'down')} ${LABELS[start]}`,
            ],
          });
        }

        const startToMidCost = getCostRate(start, mid, crossRates);
        if (midPrice.buy > 0 && startPrice.sell > 0 && startToMidCost > 0) {
          const exactMidNeeded = qty * midPrice.buy;
          const midNeeded = payWholeOrbs(exactMidNeeded);
          const exactCost = midNeeded * startToMidCost;
          const cost = payWholeOrbs(exactCost);
          const exactRevenue = qty * startPrice.sell;
          const revenue = receiveWholeOrbs(exactRevenue);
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
              `1. Buy ${midNeeded} ${LABELS[mid]} → Pay ${formatStepAmount(cost, exactCost, 'up')} ${LABELS[start]}`,
              `2. Buy ${qty}× ${activeTarget.name} → Pay ${formatStepAmount(midNeeded, exactMidNeeded, 'up')} ${LABELS[mid]} (${midPrice.buy.toFixed(2)}/ea)`,
              `3. Sell ${qty}× ${activeTarget.name} → Receive ${formatStepAmount(revenue, exactRevenue, 'down')} ${LABELS[start]} (${startPrice.sell.toFixed(2)}/ea)`,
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
          className="p-6 lg:p-8 rounded-2xl bg-slate-900 border border-slate-800 space-y-4 shadow-2xl"
        >
          <div className="text-center space-y-1">
            <h1 className="text-2xl font-bold text-amber-400">PoE 2 Flip Finder</h1>
            <p className="text-xs text-slate-400">Enter your PIN to unlock</p>
          </div>

          <input
            type="password"
            autoComplete="current-password"
            placeholder="Enter PIN / Passcode"
            value={pinInput}
            onChange={(e) => setPinInput(e.target.value)}
            className="w-full rounded-xl bg-slate-950 border border-slate-700 px-4 py-3 text-center text-base tracking-widest focus:outline-none focus:border-amber-500 focus:ring-1 focus:ring-amber-500/40"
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
    <div className="min-h-screen max-w-md lg:max-w-6xl mx-auto px-4 py-4 lg:px-8 lg:py-6 pb-12 space-y-4 lg:space-y-6">
      <header className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3 pb-2 lg:border-b lg:border-slate-800/80">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h1 className="text-xl lg:text-2xl font-bold text-amber-400 tracking-tight">
              PoE 2 Flip Finder
            </h1>
            <p className="text-[11px] lg:text-xs text-slate-400">
              {meta.league || 'Manual Prices'}{' '}
              {meta.updatedAt ? `• Synced ${meta.updatedAt}` : '• Whole-Orb Rounding'}
            </p>
          </div>

          <div className="flex lg:hidden items-center gap-1.5">
            {activeTab === 'flips' && (
              <button
                onClick={() => syncRatesFromApi(true)}
                disabled={loading}
                className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-xs font-medium active:scale-95 transition"
              >
                {loading ? 'Syncing...' : 'Sync API'}
              </button>
            )}
            {activeTab === 'whites' && (
              <button
                onClick={() => fetchWhiteItems(minWhiteEx)}
                disabled={whiteLoading}
                className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-xs font-medium active:scale-95 transition"
              >
                {whiteLoading ? 'Loading...' : 'Refresh'}
              </button>
            )}
            <button
              onClick={() => handleLogout()}
              className="px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-slate-300 hover:text-white text-xs font-medium active:scale-95 transition"
            >
              Lock
            </button>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="grid grid-cols-4 gap-1.5 bg-slate-900 p-1 rounded-xl border border-slate-800 w-full lg:w-[460px]">
            <button
              onClick={() => setActiveTab('scanner')}
              className={`py-2 lg:py-1.5 rounded-lg text-xs font-bold transition ${
                activeTab === 'scanner'
                  ? 'bg-amber-500 text-slate-950 shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Market Flips
            </button>
            <button
              onClick={() => setActiveTab('flips')}
              className={`py-2 lg:py-1.5 rounded-lg text-xs font-bold transition ${
                activeTab === 'flips'
                  ? 'bg-amber-500 text-slate-950 shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Calculator
            </button>
            <button
              onClick={() => setActiveTab('prices')}
              className={`py-2 lg:py-1.5 rounded-lg text-xs font-bold transition ${
                activeTab === 'prices'
                  ? 'bg-amber-500 text-slate-950 shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Prices
            </button>
            <button
              onClick={() => setActiveTab('whites')}
              className={`py-2 lg:py-1.5 rounded-lg text-xs font-bold transition ${
                activeTab === 'whites'
                  ? 'bg-amber-500 text-slate-950 shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              White Bases
            </button>
          </div>

          <div className="hidden lg:flex items-center gap-2">
            {activeTab === 'flips' && (
              <button
                onClick={() => syncRatesFromApi(true)}
                disabled={loading}
                className="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-xs font-semibold active:scale-95 transition whitespace-nowrap"
              >
                {loading ? 'Syncing...' : 'Sync API'}
              </button>
            )}
            {activeTab === 'whites' && (
              <button
                onClick={() => fetchWhiteItems(minWhiteEx)}
                disabled={whiteLoading}
                className="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-xs font-semibold active:scale-95 transition whitespace-nowrap"
              >
                {whiteLoading ? 'Loading...' : 'Refresh'}
              </button>
            )}
            <button
              onClick={() => handleLogout()}
              className="px-3.5 py-2 rounded-xl bg-slate-900 border border-slate-700 text-slate-300 hover:text-white hover:border-slate-500 text-xs font-semibold active:scale-95 transition"
            >
              Lock
            </button>
          </div>
        </div>
      </header>

      {/* ==================== TAB 0: MARKET FLIPS SCANNER ==================== */}
      {activeTab === 'scanner' && (
        <MarketFlips
          apiUrl={API_URL}
          token={token}
          onUnauthorized={() => handleLogout('Session expired. Please enter your PIN.')}
        />
      )}

      {/* ==================== TAB: QUICK PRICES ==================== */}
      {activeTab === 'prices' && (
        <QuickPrices
          apiUrl={API_URL}
          token={token}
          onUnauthorized={() => handleLogout('Session expired. Please enter your PIN.')}
        />
      )}

      {/* ==================== TAB 1: CURRENCY CALCULATOR ==================== */}
      {activeTab === 'flips' && activeTarget && (
        <>
          {error && (
            <div className="p-3 rounded-xl bg-red-950/60 border border-red-800 text-xs text-red-200">
              API sync note: {error} (You can still enter prices manually below.)
            </div>
          )}

          <div className="space-y-4 lg:space-y-0 lg:grid lg:grid-cols-12 lg:gap-6 lg:items-start">
            <div className="space-y-4 lg:col-span-5 lg:sticky lg:top-6">
              <div className="flex flex-nowrap lg:flex-wrap gap-2 overflow-x-auto lg:overflow-visible pb-1 lg:pb-0">
                {targets.map((t) => (
                  <button
                    key={t.id}
                    onClick={() => setSelectedId(t.id)}
                    className={`px-3.5 py-2 rounded-xl text-xs font-semibold whitespace-nowrap border transition cursor-pointer ${
                      activeTarget.id === t.id
                        ? 'bg-amber-500 text-slate-950 border-amber-400 shadow-sm'
                        : 'bg-slate-900 text-slate-300 border-slate-800 hover:border-slate-600 hover:text-white'
                    }`}
                  >
                    {t.name}
                  </button>
                ))}
              </div>

              <div className="grid grid-cols-3 gap-2.5 bg-slate-900 p-3.5 rounded-2xl border border-slate-800">
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Qty Orbs</label>
                  <input
                    type="number"
                    inputMode="numeric"
                    min={1}
                    value={quantity}
                    onChange={(e) => setQuantity(Math.max(1, Math.floor(Number(e.target.value) || 1)))}
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 hover:border-slate-500 focus:border-amber-500 focus:outline-none px-2.5 py-1.5 text-sm font-mono tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Target ROI %</label>
                  <input
                    type="number"
                    inputMode="decimal"
                    step="any"
                    value={targetRoi}
                    onChange={(e) => setTargetRoi(Number(e.target.value) || 0)}
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 hover:border-slate-500 focus:border-amber-500 focus:outline-none px-2.5 py-1.5 text-sm font-mono tabular-nums"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Gold / Orb / Step</label>
                  <input
                    type="number"
                    inputMode="numeric"
                    min={0}
                    value={goldPerOrbStep}
                    onChange={(e) => setGoldPerOrbStep(Math.max(0, Number(e.target.value) || 0))}
                    className="w-full rounded-lg bg-slate-950 border border-slate-700 hover:border-slate-500 focus:border-amber-500 focus:outline-none px-2.5 py-1.5 text-sm font-mono tabular-nums"
                  />
                </div>
              </div>

              <div className="p-4 rounded-2xl bg-slate-900 border border-slate-700/80 space-y-4 shadow-lg">
                {activeTarget.id !== 'divine' && (
                  <div className="space-y-2">
                    <div className="grid grid-cols-[1fr_92px_92px] lg:grid-cols-[1fr_104px_104px] gap-2 items-center">
                      <span className="text-xs lg:text-sm font-bold text-amber-400">
                        {activeTarget.name} (1 orb)
                      </span>
                      <span className="text-[10px] uppercase tracking-wider text-slate-400 text-right pr-1">
                        Buy (Pay)
                      </span>
                      <span className="text-[10px] uppercase tracking-wider text-slate-400 text-right pr-1">
                        Sell (Get)
                      </span>
                    </div>

                    {BASE_CURRENCIES.map((base) => (
                      <div
                        key={base}
                        className="grid grid-cols-[1fr_92px_92px] lg:grid-cols-[1fr_104px_104px] gap-2 items-center"
                      >
                        <span className="text-xs lg:text-sm font-medium text-slate-200">
                          In {LABELS[base]}
                        </span>
                        <PriceInput
                          value={activeTarget.prices[base].buy}
                          onChange={(val) => updateTargetPrice(base, 'buy', val)}
                        />
                        <PriceInput
                          value={activeTarget.prices[base].sell}
                          onChange={(val) => updateTargetPrice(base, 'sell', val)}
                        />
                      </div>
                    ))}
                  </div>
                )}

                <div
                  className={`space-y-2 ${
                    activeTarget.id !== 'divine' ? 'pt-3.5 border-t border-slate-800' : ''
                  }`}
                >
                  <div className="grid grid-cols-[1fr_92px_92px] lg:grid-cols-[1fr_104px_104px] gap-2 items-center">
                    <span className="text-xs lg:text-sm font-bold text-sky-300">
                      Divine / Chaos / Vaal / Exalted
                    </span>
                    <span className="text-[10px] uppercase tracking-wider text-slate-400 text-right pr-1">
                      Buy (Pay)
                    </span>
                    <span className="text-[10px] uppercase tracking-wider text-slate-400 text-right pr-1">
                      Sell (Get)
                    </span>
                  </div>

                  {(
                    [
                      ['divineInExalted', '1 Divine → Exalted'],
                      ['divineInChaos', '1 Divine → Chaos'],
                      ['divineInVaal', '1 Divine → Vaal'],
                      ['chaosInExalted', '1 Chaos → Exalted'],
                      ['chaosInVaal', '1 Chaos → Vaal'],
                      ['vaalInExalted', '1 Vaal → Exalted'],
                    ] as const
                  ).map(([key, label]) => (
                    <div
                      key={key}
                      className="grid grid-cols-[1fr_92px_92px] lg:grid-cols-[1fr_104px_104px] gap-2 items-center"
                    >
                      <span className="text-xs lg:text-sm text-slate-300">{label}</span>
                      <PriceInput
                        value={crossRates[key].buy}
                        onChange={(val) => updateCrossRate(key, 'buy', val)}
                      />
                      <PriceInput
                        value={crossRates[key].sell}
                        onChange={(val) => updateCrossRate(key, 'sell', val)}
                      />
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="space-y-4 lg:col-span-7">
              <div className="grid grid-cols-5 gap-1.5 bg-slate-900 p-1 rounded-xl border border-slate-800">
                {(['all', 'exalted', 'chaos', 'vaal', 'divine'] as const).map((f) => (
                  <button
                    key={f}
                    onClick={() => setStartFilter(f)}
                    className={`py-1.5 lg:py-2 rounded-lg text-[11px] lg:text-xs font-semibold transition cursor-pointer ${
                      startFilter === f
                        ? 'bg-amber-500 text-slate-950 shadow-sm'
                        : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {f === 'all' ? 'All' : LABELS[f]}
                  </button>
                ))}
              </div>

              {bestRoute ? (
                <div className="p-4 lg:p-5 rounded-2xl bg-emerald-950/40 border border-emerald-500/60 space-y-3 shadow-lg">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] lg:text-xs font-bold uppercase tracking-wider text-emerald-400">
                      ★ Best Profit Route (Whole Orbs)
                    </span>
                    <span className="text-xs px-2.5 py-0.5 rounded-full bg-emerald-900/80 text-emerald-200 tabular-nums">
                      {bestRoute.stepsCount} steps • {bestRoute.totalGold.toLocaleString()}g
                    </span>
                  </div>

                  <div className="text-sm lg:text-base font-bold text-white">{bestRoute.label}</div>

                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span
                      className={`text-xl lg:text-2xl font-extrabold tabular-nums ${
                        bestRoute.netProfit > 0
                          ? 'text-emerald-400'
                          : bestRoute.netProfit === 0
                          ? 'text-slate-300'
                          : 'text-red-400'
                      }`}
                    >
                      {bestRoute.netProfit > 0 ? '+' : ''}
                      {bestRoute.netProfit} {LABELS[bestRoute.startCurrency]}
                    </span>
                    <span className="text-xs lg:text-sm font-semibold text-emerald-300 tabular-nums">
                      ROI {bestRoute.roiPercent.toFixed(1)}% ({bestRoute.profitPer1kGoldEx.toFixed(1)} Ex / 1k g)
                    </span>
                  </div>

                  <div className="text-xs lg:text-sm text-slate-200 space-y-1.5 pt-2.5 border-t border-emerald-900/60 font-mono tabular-nums">
                    {bestRoute.stepsDetail.map((s, idx) => (
                      <div key={idx}>{s}</div>
                    ))}
                  </div>

                  <div className="grid grid-cols-2 gap-2.5 pt-2.5 border-t border-emerald-900/60 text-xs">
                    <div className="bg-slate-950/60 p-2.5 rounded-xl border border-slate-800/60">
                      <span className="text-slate-400 block text-[11px]">Break-Even Sell</span>
                      <span className="font-semibold text-slate-100 tabular-nums">
                        {bestRoute.breakEvenSellPrice.toFixed(2)} {LABELS[bestRoute.sellPriceUnit]}/orb
                      </span>
                    </div>
                    <div className="bg-slate-950/60 p-2.5 rounded-xl border border-slate-800/60">
                      <span className="text-slate-400 block text-[11px]">Target (+{targetRoi}%) Sell</span>
                      <span className="font-semibold text-amber-300 tabular-nums">
                        {bestRoute.targetSellPrice.toFixed(2)} {LABELS[bestRoute.sellPriceUnit]}/orb
                      </span>
                    </div>
                  </div>
                </div>
              ) : (
                <div className="p-6 rounded-2xl bg-slate-900 border border-slate-800 text-xs lg:text-sm text-slate-400 text-center">
                  Enter Buy and Sell prices (&gt; 0.00) to calculate routes.
                </div>
              )}

              {filteredRoutes.length > 0 && (
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h2 className="text-xs font-semibold text-slate-400 uppercase tracking-wider">
                      All Combinations ({filteredRoutes.length})
                    </h2>
                    <span className="text-[11px] text-slate-500">Click any route for step-by-step math</span>
                  </div>

                  <div className="space-y-2">
                    {filteredRoutes.map((route, idx) => {
                      const isOpen = expandedRouteId === route.id;
                      return (
                        <div
                          key={route.id}
                          onClick={() => setExpandedRouteId(isOpen ? null : route.id)}
                          className={`p-3.5 rounded-xl border cursor-pointer transition ${
                            idx === 0
                              ? 'bg-slate-900 border-emerald-600/60 hover:border-emerald-500'
                              : 'bg-slate-900/70 border-slate-800 hover:border-slate-600 hover:bg-slate-900'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-3">
                            <div className="text-xs lg:text-sm font-semibold text-slate-200">
                              {route.label}
                            </div>
                            <div
                              className={`text-xs lg:text-sm font-bold whitespace-nowrap tabular-nums ${
                                route.netProfit > 0
                                  ? 'text-emerald-400'
                                  : route.netProfit === 0
                                  ? 'text-slate-400'
                                  : 'text-red-400'
                              }`}
                            >
                              {route.netProfit > 0 ? '+' : ''}
                              {route.netProfit} {LABELS[route.startCurrency]}
                            </div>
                          </div>
                          <div className="flex justify-between text-[11px] lg:text-xs text-slate-400 mt-1 tabular-nums">
                            <span>
                              {route.type} • {route.totalGold.toLocaleString()}g
                            </span>
                            <span>
                              ROI {route.roiPercent.toFixed(1)}% • ≈{route.profitInExalted.toFixed(1)} Ex
                            </span>
                          </div>

                          {isOpen && (
                            <div className="mt-3 pt-3 border-t border-slate-800 text-[11px] lg:text-xs text-slate-300 space-y-1.5 font-mono tabular-nums">
                              {route.stepsDetail.map((s, i) => (
                                <div key={i}>{s}</div>
                              ))}
                              <div className="pt-1.5 text-amber-300 font-sans">
                                Break-even: {route.breakEvenSellPrice.toFixed(2)} {LABELS[route.sellPriceUnit]} | Target (+
                                {targetRoi}%): {route.targetSellPrice.toFixed(2)} {LABELS[route.sellPriceUnit]}
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          </div>
        </>
      )}

      {/* ==================== TAB 2: WHITE BASES ==================== */}
      {activeTab === 'whites' && (
        <div className="space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-slate-900 p-4 rounded-2xl border border-slate-800">
            <div>
              <div className="text-sm font-semibold text-slate-200">Minimum Value Filter</div>
              <div className="text-xs text-slate-400">Show top 2 white bases per category</div>
            </div>
            <div className="flex items-center gap-2">
              <input
                type="number"
                inputMode="numeric"
                min={1}
                value={minWhiteEx}
                onChange={(e) => setMinWhiteEx(Math.max(1, Number(e.target.value) || 1))}
                className="w-20 rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-sm text-right font-mono tabular-nums"
              />
              <button
                onClick={() => fetchWhiteItems(minWhiteEx)}
                className="px-4 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold text-xs active:scale-95 transition"
              >
                Apply
              </button>
            </div>
          </div>

          {whiteLoading && (
            <div className="p-8 text-center rounded-2xl bg-slate-900 text-sm text-slate-300">
              Loading white base values...
            </div>
          )}

          {whiteError && (
            <div className="p-4 rounded-2xl bg-red-950/60 border border-red-800 text-xs lg:text-sm text-red-200">
              Error loading white bases: {whiteError}
            </div>
          )}

          {!whiteLoading && !whiteError && whiteCategories.length === 0 && (
            <div className="p-8 text-center rounded-2xl bg-slate-900 border border-slate-800 text-xs lg:text-sm text-slate-400">
              No white bases found above {minWhiteEx} Exalted.
            </div>
          )}

          {!whiteLoading &&
            !whiteError &&
            whiteCategories.map((cat) => (
              <div key={cat.category} className="space-y-3">
                <h2 className="text-xs lg:text-sm font-semibold text-amber-400 uppercase tracking-wider">
                  {cat.category} (Top {cat.items.length})
                </h2>
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
                  {cat.items.map((item, idx) => (
                    <div
                      key={`${item.name}-${idx}`}
                      className="p-4 rounded-2xl bg-slate-900 border border-slate-800 hover:border-slate-700 space-y-3 transition"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="text-sm lg:text-base font-bold text-white">{item.name}</div>
                          {item.chanceTarget && (
                            <div className="text-xs text-amber-300 mt-0.5">
                              Chance target: {item.chanceTarget}
                            </div>
                          )}
                        </div>
                        {typeof item.exaltedValue === 'number' && (
                          <span className="px-2.5 py-1 rounded-lg bg-emerald-950/80 border border-emerald-700/60 text-xs font-bold text-emerald-300 whitespace-nowrap tabular-nums">
                            ~{item.exaltedValue.toFixed(1)} Ex
                          </span>
                        )}
                      </div>
                      <div className="flex items-center justify-between text-xs text-slate-400 pt-2 border-t border-slate-800/80">
                        <span>{item.itemLevel ? `iLvl ${item.itemLevel}+` : 'Normal (White) Base'}</span>
                        {item.tradeUrl && (
                          <a
                            href={item.tradeUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="text-sky-400 hover:text-sky-300 font-semibold"
                          >
                            Check on Trade2 ↗
                          </a>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ))}
        </div>
      )}
    </div>
  );
}
