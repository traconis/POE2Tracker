import { useEffect, useMemo, useState } from 'react';

interface QuickPriceItem {
  id: string;
  name: string;
  category: string;
  priceEx: number;
  priceDiv: number;
  volume: number;
  icon: string;
}

interface QuickPricesProps {
  apiUrl: string;
  token: string;
  onUnauthorized: () => void;
}

function formatDiv(val: number): string {
  if (!Number.isFinite(val) || val <= 0) return '0';
  if (val < 1) return val.toFixed(3);
  return val.toFixed(2);
}

function formatEx(val: number): string {
  if (!Number.isFinite(val) || val <= 0) return '0';
  if (val >= 10) return Math.round(val).toLocaleString();
  if (val >= 1) return val.toFixed(1);
  return val.toFixed(2);
}

export function QuickPrices({ apiUrl, token, onUnauthorized }: QuickPricesProps) {
  const [items, setItems] = useState<QuickPriceItem[]>([]);
  const [updatedAt, setUpdatedAt] = useState<string>('');
  const [search, setSearch] = useState<string>('');
  const [category, setCategory] = useState<string>('All');
  const [qty, setQty] = useState<number>(1);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const fetchPrices = async (force = false) => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${apiUrl}/api/quick-prices${force ? '?force=true' : ''}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.status === 401) {
        onUnauthorized();
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setItems(Array.isArray(data.items) ? data.items : []);
      setUpdatedAt(data.updatedAt || '');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load prices');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchPrices(false);
  }, []);

  const categories = useMemo(
    () => ['All', ...Array.from(new Set(items.map((i) => i.category)))],
    [items]
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter((item) => {
      const matchesCat = category === 'All' || item.category === category;
      const matchesSearch = !q || item.name.toLowerCase().includes(q);
      return matchesCat && matchesSearch;
    });
  }, [items, category, search]);

  return (
    <div className="space-y-4">
      {/* Controls */}
      <div className="flex flex-col sm:flex-row gap-2.5 bg-slate-900 p-3.5 rounded-2xl border border-slate-800">
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search (e.g. Chaos, Perfect, Uncut, Omen)..."
          className="flex-1 rounded-xl bg-slate-950 border border-slate-700 hover:border-slate-500 focus:border-amber-500 focus:outline-none px-3 py-2 text-xs lg:text-sm text-slate-100"
        />

        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1.5 bg-slate-950 border border-slate-700 rounded-xl px-3 py-1.5">
            <span className="text-xs text-slate-400">Qty ×</span>
            <input
              type="number"
              inputMode="numeric"
              min={1}
              value={qty}
              onChange={(e) => setQty(Math.max(1, Math.floor(Number(e.target.value) || 1)))}
              className="w-12 bg-transparent text-xs lg:text-sm font-mono font-bold text-amber-400 text-right focus:outline-none tabular-nums"
            />
          </div>

          <button
            onClick={() => fetchPrices(true)}
            disabled={loading}
            className="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-xs font-semibold active:scale-95 transition whitespace-nowrap"
          >
            {loading ? 'Loading...' : 'Refresh'}
          </button>
        </div>
      </div>

      {/* Category Pills */}
      <div className="flex flex-wrap gap-1.5">
        {categories.map((cat) => (
          <button
            key={cat}
            onClick={() => setCategory(cat)}
            className={`px-3 py-1.5 rounded-xl text-xs font-semibold border transition cursor-pointer ${
              category === cat
                ? 'bg-amber-500 text-slate-950 border-amber-400'
                : 'bg-slate-900 text-slate-300 border-slate-800 hover:border-slate-600'
            }`}
          >
            {cat}
          </button>
        ))}
      </div>

      {error && (
        <div className="p-4 rounded-2xl bg-red-950/60 border border-red-800 text-xs text-red-200">
          Error loading prices: {error}
        </div>
      )}

      {loading && items.length === 0 ? (
        <div className="p-8 text-center rounded-2xl bg-slate-900 text-sm text-slate-300">
          Loading poe.ninja prices...
        </div>
      ) : (
        <div className="rounded-2xl bg-slate-900 border border-slate-800 overflow-hidden">
          <div className="flex items-center justify-between px-4 py-2.5 border-b border-slate-800 text-[11px] text-slate-400">
            <span>Showing {filtered.length} items (most expensive first)</span>
            {updatedAt && <span>Updated {updatedAt}</span>}
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs lg:text-sm">
              <thead className="bg-slate-950/70 text-[10px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-4 py-2.5">Item</th>
                  <th className="px-3 py-2.5 hidden sm:table-cell">Category</th>
                  <th className="px-4 py-2.5 text-right whitespace-nowrap">1× (Div / Ex)</th>
                  {qty > 1 && (
                    <th className="px-4 py-2.5 text-right text-amber-400 whitespace-nowrap">
                      {qty}× (Div / Ex)
                    </th>
                  )}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {filtered.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-800/40 transition">
                    <td className="px-4 py-2 flex items-center gap-2.5 text-slate-100 font-medium">
                      {item.icon && (
                        <img
                          src={item.icon}
                          alt=""
                          className="w-5 h-5 object-contain shrink-0"
                          loading="lazy"
                        />
                      )}
                      <span>{item.name}</span>
                    </td>
                    <td className="px-3 py-2 text-xs text-slate-400 hidden sm:table-cell">
                      {item.category}
                    </td>
                    <td className="px-4 py-2 text-right font-mono tabular-nums whitespace-nowrap">
                      <span className="text-sky-300">{formatDiv(item.priceDiv)}</span>
                      <span className="text-slate-500"> / </span>
                      <span className="text-slate-100">{formatEx(item.priceEx)}</span>
                    </td>
                    {qty > 1 && (
                      <td className="px-4 py-2 text-right font-mono font-bold tabular-nums whitespace-nowrap">
                        <span className="text-amber-300">{formatDiv(item.priceDiv * qty)}</span>
                        <span className="text-slate-500"> / </span>
                        <span className="text-amber-400">{formatEx(item.priceEx * qty)}</span>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
