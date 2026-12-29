import { useEffect, useState } from 'react';

export interface MarketFlip {
  id: string;
  name: string;
  icon?: string;
  buyCurrency: 'divine' | 'chaos' | 'exalted';
  buyCurrencyIcon?: string;
  buyPrice: number;
  sellCurrency: 'divine' | 'chaos' | 'exalted';
  sellCurrencyIcon?: string;
  sellPrice: number;
  roiPercent: number;
  minRoiPercent: number;
  maxSize: number;
  profitEx: number;
  liquidity: 'Deep' | 'Medium' | 'Thin';
}

const CURRENCY_SHORT: Record<string, string> = {
  divine: 'div',
  chaos: 'c',
  exalted: 'ex',
};

const LIQUIDITY_STYLES: Record<MarketFlip['liquidity'], string> = {
  Deep: 'bg-emerald-950/70 border-emerald-500/50 text-emerald-400',
  Medium: 'bg-amber-950/70 border-amber-500/50 text-amber-400',
  Thin: 'bg-zinc-900 border-zinc-700 text-zinc-400',
};

const DOT_STYLES: Record<MarketFlip['liquidity'], string> = {
  Deep: 'bg-emerald-400',
  Medium: 'bg-amber-400',
  Thin: 'bg-zinc-400',
};

export function MarketFlips({
  apiUrl,
  token,
  onUnauthorized,
}: {
  apiUrl: string;
  token: string;
  onUnauthorized: () => void;
}) {
  const [flips, setFlips] = useState<MarketFlip[]>([]);
  const [divineInEx, setDivineInEx] = useState<number>(387.65);
  const [chaosInEx, setChaosInEx] = useState<number>(23.88);
  const [goldPerOrbStep, setGoldPerOrbStep] = useState<number>(150);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [liquidityFilter, setLiquidityFilter] = useState<'All' | 'Deep' | 'Medium'>('All');
  const [updatedAt, setUpdatedAt] = useState<string>('');

  const fetchFlips = async (force = false) => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${apiUrl}/api/flips${force ? '?force=true' : ''}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.status === 401) {
        onUnauthorized();
        return;
      }
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}));
        throw new Error(errBody.detail || `HTTP ${res.status}`);
      }
      const data = await res.json();
      setFlips(data.flips || []);
      setUpdatedAt(data.updatedAt || '');
      if (data.divineInExalted > 0) setDivineInEx(data.divineInExalted);
      if (data.chaosInExalted > 0) setChaosInEx(data.chaosInExalted);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load market flips');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchFlips(false);
  }, []);

  const toExalted = (amount: number, currency: MarketFlip['buyCurrency']) => {
    if (currency === 'exalted') return amount;
    if (currency === 'divine') return amount * divineInEx;
    return amount * chaosInEx;
  };

  const visibleFlips =
    liquidityFilter === 'All'
      ? flips
      : flips.filter((f) => f.liquidity === liquidityFilter);

  return (
    <div className="max-w-xl mx-auto space-y-4">
      {/* Header Controls */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 bg-zinc-900 p-1 rounded-xl border border-zinc-800">
          {(['All', 'Deep', 'Medium'] as const).map((lvl) => (
            <button
              key={lvl}
              onClick={() => setLiquidityFilter(lvl)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition ${
                liquidityFilter === lvl
                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                  : 'text-zinc-400 hover:text-zinc-200'
              }`}
            >
              {lvl}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1.5 bg-zinc-900 border border-zinc-800 rounded-xl px-2.5 py-1">
            <span className="text-[10px] uppercase tracking-wider text-zinc-400 whitespace-nowrap">
              Gold/orb/step
            </span>
            <input
              type="number"
              inputMode="numeric"
              min={0}
              value={goldPerOrbStep}
              onChange={(e) => setGoldPerOrbStep(Math.max(0, Number(e.target.value) || 0))}
              className="w-14 bg-zinc-950 border border-zinc-700 rounded-md px-1.5 py-0.5 text-right text-xs font-mono text-amber-300 tabular-nums focus:outline-none focus:border-amber-500"
            />
          </div>

          <button
            onClick={() => fetchFlips(true)}
            disabled={loading}
            className="px-3 py-1.5 rounded-xl bg-zinc-900 border border-zinc-800 hover:border-zinc-600 text-xs font-semibold text-zinc-200 active:scale-95 transition disabled:opacity-50"
          >
            {loading ? 'Scanning...' : updatedAt ? `Refresh • ${updatedAt}` : 'Refresh'}
          </button>
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-2xl bg-red-950/50 border border-red-800 text-xs text-red-200">
          {error}
        </div>
      )}

      {loading && flips.length === 0 && (
        <div className="p-8 text-center rounded-2xl bg-zinc-900/80 border border-zinc-800 text-sm text-zinc-400">
          Scanning Currency Exchange pairs...
        </div>
      )}

      {!loading && !error && visibleFlips.length === 0 && (
        <div className="p-8 text-center rounded-2xl bg-zinc-900/80 border border-zinc-800 text-sm text-zinc-400">
          No profitable flips found matching this filter.
        </div>
      )}

      {/* Flip Cards */}
      <div className="space-y-3.5">
        {visibleFlips.map((flip) => {
          const perUnitProfit = flip.maxSize > 0 ? flip.profitEx / flip.maxSize : 0;
          const unitCostEx = toExalted(flip.buyPrice, flip.buyCurrency);
          const unitsPer100Ex = unitCostEx > 0 ? 100 / unitCostEx : 0;
          // 3 steps: Buy -> Sell -> Convert back to starting currency
          const goldPer100Ex = Math.round(unitsPer100Ex * goldPerOrbStep * 3);

          return (
            <div
              key={flip.id}
              className="rounded-2xl bg-[#121518] border border-zinc-800/90 p-4 space-y-3.5 shadow-lg"
            >
              {/* Top Row: Icon + Name + Green ROI Badge */}
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0">
                  {flip.icon ? (
                    <img
                      src={flip.icon}
                      alt={flip.name}
                      className="w-9 h-9 object-contain shrink-0"
                    />
                  ) : (
                    <div className="w-9 h-9 rounded-lg bg-zinc-800 shrink-0" />
                  )}
                  <h3 className="text-base font-bold text-white truncate">{flip.name}</h3>
                </div>

                <div className="shrink-0 px-3 py-1.5 rounded-xl bg-emerald-950/60 border border-emerald-700/50 text-right">
                  <div className="text-sm font-extrabold text-emerald-400 tabular-nums leading-tight">
                    +{flip.roiPercent.toFixed(1)}%
                  </div>
                  <div className="text-[11px] font-medium text-emerald-400/75 tabular-nums">
                    ≥ +{flip.minRoiPercent.toFixed(1)}%
                  </div>
                </div>
              </div>

              {/* Middle Inset Box: BUY -> SELL -> Convert Back */}
              <div className="rounded-xl bg-[#090b0d] border border-zinc-800/70 px-4 py-3 grid grid-cols-[1fr_auto_1fr] items-center gap-2">
                <div className="flex flex-col items-center">
                  <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500 mb-1">
                    BUY
                  </span>
                  <div className="flex items-center gap-1.5">
                    {flip.buyCurrencyIcon ? (
                      <img
                        src={flip.buyCurrencyIcon}
                        alt={flip.buyCurrency}
                        className="w-5 h-5 object-contain"
                      />
                    ) : (
                      <span className="text-xs text-zinc-400">{CURRENCY_SHORT[flip.buyCurrency]}</span>
                    )}
                    <span className="text-base font-bold text-white tabular-nums">
                      {flip.buyPrice}
                    </span>
                  </div>
                </div>

                <span className="text-sky-400 text-lg font-bold">→</span>

                <div className="flex flex-col items-center">
                  <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500 mb-1">
                    SELL (→ {CURRENCY_SHORT[flip.buyCurrency]})
                  </span>
                  <div className="flex items-center gap-1.5">
                    {flip.sellCurrencyIcon ? (
                      <img
                        src={flip.sellCurrencyIcon}
                        alt={flip.sellCurrency}
                        className="w-5 h-5 object-contain"
                      />
                    ) : (
                      <span className="text-xs text-zinc-400">{CURRENCY_SHORT[flip.sellCurrency]}</span>
                    )}
                    <span className="text-base font-bold text-white tabular-nums">
                      {flip.sellPrice}
                    </span>
                  </div>
                </div>
              </div>

              {/* Footer Row: MAX SIZE + PROFIT + 1 UNIT + GOLD/100EX + Liquidity Pill */}
              <div className="flex items-end justify-between gap-2 pt-0.5">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                  <div>
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                      MAX SIZE
                    </div>
                    <div className="text-sm font-bold text-zinc-100 tabular-nums">
                      {flip.maxSize.toLocaleString()}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                      PROFIT
                    </div>
                    <div className="text-sm font-bold text-zinc-100 tabular-nums">
                      {flip.profitEx.toLocaleString()} ex
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                      1 UNIT
                    </div>
                    <div className="text-sm font-bold text-emerald-400 tabular-nums">
                      {perUnitProfit.toFixed(1)} ex
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                      GOLD / 100EX
                    </div>
                    <div className="text-sm font-bold text-amber-300 tabular-nums">
                      {goldPer100Ex.toLocaleString()}g
                    </div>
                  </div>
                </div>

                <span
                  className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full border text-xs font-semibold shrink-0 ${LIQUIDITY_STYLES[flip.liquidity]}`}
                >
                  <span className={`w-2 h-2 rounded-full ${DOT_STYLES[flip.liquidity]}`} />
                  {flip.liquidity}
                </span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
