import { useEffect, useState } from 'react';
import { apiRequest } from '@/shared/api/client';

interface ReliabilityBin {
  from: number;
  to: number;
  sampleSize: number;
  observed: number;
  lower95: number;
  upper95: number;
}

interface MethodMetrics {
  sampleSize: number;
  accuracy: number;
  brierScore: number;
  logLoss: number;
  reliability: ReliabilityBin[];
}

export type ModelBacktest = {
  status: 'available';
  generatedAt: string;
  methods: Record<'neural' | 'statistical', MethodMetrics>;
} | { status: 'unavailable' };

export function useModelBacktest() {
  const [report, setReport] = useState<ModelBacktest | null>(null);
  useEffect(() => {
    const request = new AbortController();
    apiRequest<ModelBacktest>('/model/backtest', { signal: request.signal })
      .then(setReport)
      .catch(() => {
        if (!request.signal.aborted) setReport({ status: 'unavailable' });
      });
    return () => request.abort();
  }, []);
  return report;
}
