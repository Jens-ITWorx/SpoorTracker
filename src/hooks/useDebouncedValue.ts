import { useEffect, useState } from 'react';

export function useDebouncedValue<T>(value: T, delayMs = 250): T {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const numericDelay = Number(delayMs);
    const safeDelay = Number.isFinite(numericDelay) ? Math.min(3000, Math.max(0, numericDelay)) : 250;
    const timer = window.setTimeout(() => setDebounced(value), safeDelay);
    return () => window.clearTimeout(timer);
  }, [value, delayMs]);

  return debounced;
}
