import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Flame, Home, Plane } from 'lucide-react';
import type { Match, PredictionPreview } from '@/shared/api/client';
import { useT } from '@/shared/i18n';
import { predictionMethod } from '@/shared/lib/predictionMethod';
import { TeamMark } from './TeamMark';

interface MatchCardProps {
  match: Match;
  delay?: number;
  variant?: 'default' | 'compact' | 'featured';
  prediction?: PredictionPreview;
}

/* ============================== Date / pretty ============================== */

function formatRu(date: string) {
  try {
    const d = new Date(date);
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const target = new Date(d);
    target.setHours(0, 0, 0, 0);
    const diff = Math.round((target.getTime() - today.getTime()) / 86_400_000);
    const time = d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
    if (diff === 0) return `Сегодня · ${time}`;
    if (diff === 1) return `Завтра · ${time}`;
    if (diff > 1 && diff < 7) {
      const wd = d.toLocaleDateString('ru-RU', { weekday: 'short' });
      return `${wd[0].toUpperCase()}${wd.slice(1)} · ${time}`;
    }
    return `${d.toLocaleDateString('ru-RU', { day: '2-digit', month: 'short' })} · ${time}`;
  } catch {
    return '—';
  }
}

export const MatchCard = ({
  match,
  variant = 'default',
  prediction,
}: MatchCardProps) => {
  const navigate = useNavigate();
  const t = useT();
  const storageKey = match?.id ? `score:home-prediction:${match.id}` : '';
  const [picked, setPicked] = useState<'a' | 'b' | null>(() => {
    if (!storageKey || typeof window === 'undefined') return null;
    try {
      const saved = window.localStorage.getItem(storageKey);
      return saved === 'a' || saved === 'b' ? saved : null;
    } catch {
      return null;
    }
  });
  if (!match || !match.homeTeam || !match.awayTeam) return null;

  const isFinished = match.status === 'finished';
  const homeProbability = prediction?.probabilityTeam1;
  const awayProbability = prediction?.probabilityTeam2;
  const homeValue = isFinished ? match.homeScore : homeProbability;
  const awayValue = isFinished ? match.awayScore : awayProbability;
  const homeLeads = homeValue != null && awayValue != null && homeValue > awayValue;
  const awayLeads = homeValue != null && awayValue != null && awayValue > homeValue;
  const homeDisplay = homeValue == null ? '—' : isFinished ? homeValue : `${homeValue}%`;
  const awayDisplay = awayValue == null ? '—' : isFinished ? awayValue : `${awayValue}%`;
  const method = prediction ? t(predictionMethod(prediction.modelVersion)) : t('prediction.unavailable');
  const savePick = (value: 'a' | 'b') => {
    setPicked(value);
    if (!storageKey || typeof window === 'undefined') return;
    try {
      window.localStorage.setItem(storageKey, value);
    } catch {
      // localStorage can be unavailable in private/browser-restricted contexts.
    }
  };

  /* ---------- COMPACT ---------- */
  if (variant === 'compact') {
    return (
      <button
        onClick={() => navigate(`/matches/${match.id}`)}
        className="match-card w-full text-left"
      >
        <div className="meta flex items-center justify-between font-mono text-[10px] uppercase tracking-[0.16em] text-[var(--text-3)]">
          <span>{formatRu(match.date)}</span>
          {isFinished ? (
            <span className="tag tag-gold">ОКОНЧЕН</span>
          ) : (
            <span className="tag">СКОРО</span>
          )}
        </div>
        <div className="mt-4 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <TeamMark team={match.homeTeam} size="sm" />
            <span className="font-mono text-xs text-[var(--text-2)]">{match.homeTeam.abbrev}</span>
          </div>
          <span className="font-display text-lg tab-num">
            {homeDisplay} · {awayDisplay}
          </span>
          <div className="flex items-center gap-2">
            <span className="font-mono text-xs text-[var(--text-2)]">{match.awayTeam.abbrev}</span>
            <TeamMark team={match.awayTeam} size="sm" />
          </div>
        </div>
        {!isFinished && <p className="mt-2 text-xs text-[var(--text-2)]">{method}</p>}
      </button>
    );
  }

  /* ---------- FEATURED ---------- */
  if (variant === 'featured') {
    return (
      <div className="match-card">
        <div className="meta flex items-center justify-between">
          <span className="font-mono text-[11px] uppercase tracking-[0.16em] text-[var(--text-3)]">
            {formatRu(match.date)}
          </span>
          <span className="tag tag-hot">
            <Flame className="h-3 w-3" /> ИГРА ВЕЧЕРА
          </span>
        </div>

        <div className="mt-7 grid grid-cols-[1fr_auto_1fr] items-center gap-6">
          <div className="text-center">
            <TeamMark team={match.homeTeam} size="lg" className="mx-auto mb-3" showGlow />
            <div className="font-display text-2xl uppercase">{match.homeTeam.abbrev}</div>
            <div className="mt-1 inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-[0.14em] text-[var(--text-3)]">
              <Home className="h-3 w-3" />
              {match.homeTeam.wins}-{match.homeTeam.losses}
            </div>
          </div>
          <div className="flex flex-col items-center gap-1 text-center">
            <span className="font-mono text-[10px] uppercase tracking-[0.18em] text-[var(--text-mute)]">
              ПРОТИВ
            </span>
            {isFinished && <span className="font-display text-2xl">{homeDisplay} · {awayDisplay}</span>}
          </div>
          <div className="text-center">
            <TeamMark team={match.awayTeam} size="lg" className="mx-auto mb-3" showGlow />
            <div className="font-display text-2xl uppercase">{match.awayTeam.abbrev}</div>
            <div className="mt-1 inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-[0.14em] text-[var(--text-3)]">
              <Plane className="h-3 w-3" />
              {match.awayTeam.wins}-{match.awayTeam.losses}
            </div>
          </div>
        </div>

        {!isFinished && homeProbability != null && awayProbability != null && (
          <div className="mt-7 grid h-14 grid-cols-2 overflow-hidden rounded-[14px] border border-[var(--line-strong)]">
            <div className="flex items-center justify-center font-display text-2xl" style={{ background: 'var(--accent-deep)', color: '#fff5f5' }}>
              {homeDisplay}
            </div>
            <div className="flex items-center justify-center font-display text-2xl" style={{ background: 'var(--surface-3)', color: 'var(--text)' }}>
              {awayDisplay}
            </div>
          </div>
        )}
        {!isFinished && <p className="mt-4 text-xs text-[var(--text-2)]">{method}</p>}

        <div className="mt-5 flex items-center gap-2">
          <button
            className={`btn flex-1 justify-center ${picked === 'a' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => savePick('a')}
          >
            На {match.homeTeam.abbrev}
          </button>
          <button
            className={`btn flex-1 justify-center ${picked === 'b' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => savePick('b')}
          >
            На {match.awayTeam.abbrev}
          </button>
          <button
            className="btn btn-ghost"
            onClick={() => navigate(`/matches/${match.id}`)}
          >
            Подробнее <span className="arrow">→</span>
          </button>
        </div>
      </div>
    );
  }

  /* ---------- DEFAULT ---------- */
  return (
    <article
      className="match-card"
      onClick={() => navigate(`/matches/${match.id}`)}
      style={
        {
          '--mc-home': match.homeTeam.brandColor || 'var(--accent)',
          '--mc-away': match.awayTeam.brandColor || 'var(--ai)',
        } as React.CSSProperties
      }
    >
      <div className="meta flex items-center justify-between font-mono text-[10px] uppercase tracking-[0.16em] text-[var(--text-3)]">
        <span>{formatRu(match.date)}</span>
        {isFinished ? (
          <span className="tag tag-gold">ОКОНЧЕН</span>
        ) : (
          <span className="tag">СКОРО</span>
        )}
      </div>

      <div className="mt-5 flex flex-col gap-3.5">
        <div className={`flex items-center justify-between ${awayLeads ? 'opacity-55' : ''}`}>
          <div className="flex items-center gap-3">
            <TeamMark team={match.homeTeam} size="md" />
            <div>
              <div className="flex items-center gap-1.5 text-sm font-semibold">
                {match.homeTeam.abbrev}
                <Home className="h-3 w-3 text-[var(--text-mute)]" aria-label="Дома" />
              </div>
              <div className="font-mono text-[10px] text-[var(--text-3)]">
                {match.homeTeam.wins}-{match.homeTeam.losses}
              </div>
            </div>
          </div>
          <div
            className="font-display text-2xl"
            style={{ color: homeLeads ? 'var(--accent)' : 'var(--text-mute)' }}
          >
            {homeDisplay}
          </div>
        </div>

        <div className={`flex items-center justify-between ${homeLeads ? 'opacity-55' : ''}`}>
          <div className="flex items-center gap-3">
            <TeamMark team={match.awayTeam} size="md" />
            <div>
              <div className="flex items-center gap-1.5 text-sm font-semibold">
                {match.awayTeam.abbrev}
                <Plane className="h-3 w-3 text-[var(--text-mute)]" aria-label="Выезд" />
              </div>
              <div className="font-mono text-[10px] text-[var(--text-3)]">
                {match.awayTeam.wins}-{match.awayTeam.losses}
              </div>
            </div>
          </div>
          <div
            className="font-display text-2xl"
            style={{ color: awayLeads ? 'var(--accent)' : 'var(--text-mute)' }}
          >
            {awayDisplay}
          </div>
        </div>
      </div>
      {!isFinished && <p className="mt-3 text-xs text-[var(--text-2)]">{method}</p>}

      {/* Pick footer — always present on default cards (intelligence or not) */}
      {!isFinished && (
        <div
          className="mt-4 flex gap-2 border-t border-dashed border-[var(--line)] pt-4"
          onClick={(e) => e.stopPropagation()}
        >
          <button
            className={`flex flex-1 flex-col items-center gap-1 rounded-[10px] border px-2.5 py-2.5 font-semibold transition ${
              picked === 'a'
                ? 'border-[var(--accent)] bg-[var(--accent)] text-white'
                : 'border-[var(--line)] bg-[var(--surface-2)] text-[var(--text-2)] hover:bg-[var(--surface-3)]'
            }`}
            onClick={() => savePick('a')}
          >
            <span className="font-mono text-[10px] tracking-[0.1em]">{match.homeTeam.abbrev}</span>
            {homeProbability != null && <span className="font-display text-base">{homeDisplay}</span>}
          </button>
          <button
            className={`flex flex-1 flex-col items-center gap-1 rounded-[10px] border px-2.5 py-2.5 font-semibold transition ${
              picked === 'b'
                ? 'border-[var(--accent)] bg-[var(--accent)] text-white'
                : 'border-[var(--line)] bg-[var(--surface-2)] text-[var(--text-2)] hover:bg-[var(--surface-3)]'
            }`}
            onClick={() => savePick('b')}
          >
            <span className="font-mono text-[10px] tracking-[0.1em]">{match.awayTeam.abbrev}</span>
            {awayProbability != null && <span className="font-display text-base">{awayDisplay}</span>}
          </button>
        </div>
      )}
    </article>
  );
};

export default MatchCard;
