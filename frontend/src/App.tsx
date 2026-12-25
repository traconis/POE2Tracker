import { useEffect, useState } from 'react';

interface CurrencyRate {
  id: string;
  name: string;
  baseCurrency: 'chaos' | 'exalted';
  buyPrice: number;
  sellPrice: number;
}

const API_URL = import.meta.env.VITE_API_URL || 'https://poe2tracker.onrender.com';

export default function App() {
  const [rates, setRates] = useState<CurrencyRate[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [baseFilter, setBaseFilter] = useState<'chaos' | 'exalted'>('chaos');
  const [selectedId, setSelectedId] = useState<string>('');
  const [quantity, setQuantity] = useState<number>(10);
  const [customBuy, setCustomBuy] = useState<string>('');
  const [customSell, setCustomSell] = useState<string>('');

  const fetchRates = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_URL}/api/rates`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setRates(data.rates || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch rates');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchRates();
  }, []);

  const filteredRates = rates.filter((r) => r.baseCurrency === baseFilter);
  const activeRate = filteredRates.find((r) => r.id === selectedId) || filteredRates[0];

  useEffect(() => {
    if (activeRate) {
      setSelectedId(activeRate.id);
      setCustomBuy(String(activeRate.buyPrice));
      setCustomSell(String(activeRate.sellPrice));
    }
  }, [activeRate?.id, baseFilter]);

  const buyUnit = parseFloat(customBuy) || 0;
  const sellUnit = parseFloat(customSell) || 0;
  const totalCost = buyUnit * quantity;
  const totalRevenue = sellUnit * quantity;
  const netProfit = totalRevenue - totalCost;
  const roi = totalCost > 0 ? (netProfit / totalCost) * 100 : 0;
  const unitLabel = baseFilter === 'chaos' ? 'Chaos' : 'Exalted';

  return (
    <div className="min-h-screen max-w-md mx-auto p-4 pb-10 space-y-5">
      <header className="flex items-center justify-between pt-2">
        <div>
          <h1 className="text-xl font-bold text-amber-400">PoE 2 Flip Simulator</h1>
          <p className="text-xs text-slate-400">Conquerors of Wraeclast</p>
        </div>
        <button
          onClick={fetchRates}
          className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium active:scale-95 transition"
        >
          Refresh
        </button>
      </header>

      {/* Base Currency Toggle */}
      <div className="grid grid-cols-2 gap-2 bg-slate-900 p-1 rounded-xl">
        <button
          onClick={() => setBaseFilter('chaos')}
          className={`py-2 rounded-lg text-sm font-semibold transition ${
            baseFilter === 'chaos' ? 'bg-amber-500 text-slate-950' : 'text-slate-400'
          }`}
        >
          Buy w/ Chaos
        </button>
        <button
          onClick={() => setBaseFilter('exalted')}
          className={`py-2 rounded-lg text-sm font-semibold transition ${
            baseFilter === 'exalted' ? 'bg-amber-500 text-slate-950' : 'text-slate-400'
          }`}
        >
          Buy w/ Exalted
        </button>
      </div>

      {loading && (
        <div className="p-6 text-center rounded-xl bg-slate-900 text-sm text-slate-300">
          Waking up server & fetching latest rates...
        </div>
      )}

      {error && (
        <div className="p-4 rounded-xl bg-red-950/60 border border-red-800 text-sm text-red-200">
          Error loading rates: {error}
        </div>
      )}

      {!loading && !error && activeRate && (
        <>
          {/* Currency Picker */}
          <div className="space-y-2">
            <label className="text-xs font-medium text-slate-400 uppercase tracking-wider">
              Select Currency
            </label>
            <div className="grid grid-cols-1 gap-2">
              {filteredRates.map((rate) => (
                <button
                  key={rate.id}
                  onClick={() => setSelectedId(rate.id)}
                  className={`flex items-center justify-between p-3 rounded-xl border text-left transition ${
                    activeRate.id === rate.id
                      ? 'bg-slate-800 border-amber-500'
                      : 'bg-slate-900 border-slate-800'
                  }`}
                >
                  <span className="font-medium text-sm">{rate.name}</span>
                  <span className="text-xs text-slate-300">
                    {rate.buyPrice} / {rate.sellPrice} {unitLabel}
                  </span>
                </button>
              ))}
            </div>
          </div>

          {/* Simulator Inputs */}
          <div className="p-4 rounded-2xl bg-slate-900 border border-slate-800 space-y-4">
            <div className="grid grid-cols-3 gap-3">
              <div>
                <label className="block text-xs text-slate-400 mb-1">Qty</label>
                <input
                  type="number"
                  min={1}
                  value={quantity}
                  onChange={(e) => setQuantity(Math.max(1, Number(e.target.value)))}
                  className="w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Buy ({unitLabel})</label>
                <input
                  type="number"
                  step="any"
                  value={customBuy}
                  onChange={(e) => setCustomBuy(e.target.value)}
                  className="w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Sell ({unitLabel})</label>
                <input
                  type="number"
                  step="any"
                  value={customSell}
                  onChange={(e) => setCustomSell(e.target.value)}
                  className="w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-sm"
                />
              </div>
            </div>

            {/* Profit Summary */}
            <div className="pt-3 border-t border-slate-800 space-y-1.5 text-sm">
              <div className="flex justify-between text-slate-400">
                <span>Total Cost</span>
                <span>
                  {totalCost.toFixed(2)} {unitLabel}
                </span>
              </div>
              <div className="flex justify-between text-slate-400">
                <span>Total Revenue</span>
                <span>
                  {totalRevenue.toFixed(2)} {unitLabel}
                </span>
              </div>
              <div className="flex justify-between items-baseline pt-2 font-bold text-base">
                <span>Net Profit</span>
                <span className={netProfit >= 0 ? 'text-emerald-400' : 'text-red-400'}>
                  {netProfit >= 0 ? '+' : ''}
                  {netProfit.toFixed(2)} {unitLabel} ({roi.toFixed(1)}%)
                </span>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
