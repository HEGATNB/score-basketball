import { useEffect, useState } from 'react';
import { liveApi, type LiveScoreboard } from '@/shared/api/live';

export function useLiveScoreboard(refreshMs = 30_000) {
  const [scoreboard, setScoreboard] = useState<LiveScoreboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const data = await liveApi.scoreboard();
        if (!cancelled) {
          setScoreboard(data);
          setFailed(false);
        }
      } catch {
        if (!cancelled) {
          setScoreboard(null);
          setFailed(true);
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
          timer = setTimeout(load, refreshMs);
        }
      }
    };

    void load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [refreshMs]);

  const freshness = failed ? 'unavailable' : scoreboard?.freshness;
  return { scoreboard, loading, freshness };
}
