import type { Match } from '@/shared/api/client';

function calendarText(value: string) {
  return value.replace(/[\\;,\r\n]/g, (char) => char === '\r' || char === '\n' ? '\\n' : '\\' + char);
}

function timeStamp(date: Date) {
  return date.toISOString().replace(/[-:]|\.\d{3}/g, '');
}

export function downloadMatchReminder(match: Match) {
  const start = new Date(match.date);
  if (!Number.isFinite(start.getTime())) return;
  const file = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//SCORE//NBA Calendar//EN',
    'BEGIN:VEVENT',
    `UID:${calendarText(match.gameId || String(match.id))}@score-nba`,
    `DTSTAMP:${timeStamp(new Date())}`,
    `DTSTART:${timeStamp(start)}`,
    `SUMMARY:${calendarText(`${match.homeTeam.name} vs ${match.awayTeam.name}`)}`,
    'BEGIN:VALARM',
    'ACTION:DISPLAY',
    'TRIGGER:-PT15M',
    'DESCRIPTION:NBA match in 15 minutes',
    'END:VALARM',
    'END:VEVENT',
    'END:VCALENDAR',
    '',
  ].join('\r\n');
  const url = URL.createObjectURL(new Blob([file], { type: 'text/calendar;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'score-match.ics';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
