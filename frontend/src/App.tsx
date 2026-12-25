  const [meta, setMeta] = useState<{ league?: string; source?: string; updatedAt?: string }>({});

  const fetchRates = async (force = false) => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_URL}/api/rates${force ? '?force=true' : ''}`);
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
