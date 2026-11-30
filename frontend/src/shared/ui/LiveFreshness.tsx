import type { LiveFreshnessInfo } from '@/shared/api/live';
import { useLanguage, useT } from '@/shared/i18n';

interface Props {
  data: LiveFreshnessInfo | null;
  status?: LiveFreshnessInfo['freshness'];
}

export function LiveFreshness({ data, status = data?.freshness }: Props) {
  const t = useT();
  const { language } = useLanguage();
  const timestamp = data?.fetchedAt ? new Date(data.fetchedAt * 1000) : null;
  return (
    <p className="flex flex-wrap gap-x-2 gap-y-1 text-xs text-[var(--text-2)]" role="status">
      <span>{data?.source ?? 'ESPN'}</span>
      {data?.season && <span>· {t('live.season')} {data.season}</span>}
      {timestamp && (
        <span>· {t('live.fetched')} <time dateTime={timestamp.toISOString()}>
          {timestamp.toLocaleString(language === 'ru' ? 'ru-RU' : 'en-US', {
            day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit',
          })}
        </time></span>
      )}
      {status === 'stale' && <span className="text-[var(--gold)]">· {t('live.stale')}</span>}
      {status === 'unavailable' && <span className="text-[var(--danger)]">· {t('live.unavailable')}</span>}
    </p>
  );
}
