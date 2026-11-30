import { useEffect, useState } from 'react';
import { apiRequest } from '@/shared/api/client';
import { useLanguage, useT } from '@/shared/i18n';

interface FormData {
  source: string;
  season: string | null;
  latestGameAt: string | null;
  periods: Array<{
    key: 'last5' | 'last10' | 'season' | 'home' | 'away';
    games: number;
    pts: number | null;
    reb: number | null;
    ast: number | null;
  }>;
}

export function FormComparison({ endpoint }: { endpoint: string }) {
  const t = useT();
  const { language } = useLanguage();
  const [result, setResult] = useState<{ data: FormData | null } | null>(null);

  useEffect(() => {
    const request = new AbortController();
    setResult(null);
    apiRequest<FormData>(endpoint, { signal: request.signal }, false)
      .then((data) => setResult({ data }))
      .catch(() => {
        if (!request.signal.aborted) setResult({ data: null });
      });
    return () => request.abort();
  }, [endpoint]);

  const data = result?.data;
  const locale = language === 'ru' ? 'ru-RU' : 'en-US';
  const numeric = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
  const date = data?.latestGameAt?.slice(0, 10);

  return (
    <section className="card p-5 sm:p-6" aria-label={t('form.title')}>
      <h3 className="text-xl font-semibold">{t('form.title')}</h3>
      {!data?.periods?.length ? (
        <p className="mt-3 text-sm text-[var(--text-2)]" role="status">
          {t(result === null ? 'form.loading' : data ? 'form.empty' : 'form.failed')}
        </p>
      ) : (
        <>
          <p className="mt-2 text-sm text-[var(--text-2)]">
            {data.source} · {t('live.season')} {data.season || '—'}
            {date && <> · {t('form.latestGame')} <time dateTime={date}>{date}</time></>}
          </p>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <caption className="sr-only">{t('form.title')}</caption>
              <thead>
                <tr className="border-b border-[var(--line)]">
                  {['period', 'games', 'points', 'rebounds', 'assists'].map((column) => (
                    <th key={column} scope="col" className="px-2 py-2 font-medium">{t(`form.${column}`)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.periods.map((period) => (
                  <tr key={period.key} className="border-b border-[var(--line)] last:border-0">
                    <th scope="row" className="whitespace-nowrap px-2 py-2 font-normal">{t(`form.${period.key}`)}</th>
                    {[period.games, period.pts, period.reb, period.ast].map((value, index) => (
                      <td key={index} className="px-2 py-2 tab-num">{value === null ? '—' : numeric.format(value)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
