import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
  Activity,
  Database,
  Download,
  HardDriveDownload,
  Shield,
  Users,
} from 'lucide-react';
import { useAuth } from '@/app/providers/AuthProvider';
import { apiRequest, downloadApiFile, type AdminUser, type AuditLog, type Backup } from '@/shared/api/client';
import { Glass } from '@/shared/ui/Glass';
import { Chip } from '@/shared/ui/Chip';
import { LoadingSpinner } from '@/shared/ui/LoadingSpinner';

interface AdminStats {
  totalUsers: number;
  totalTeams: number;
  totalPlayers: number;
  totalMatches: number;
  totalPredictions: number;
  totalBackups: number;
  accuracy: number | null;
  lastBackupAt: string | null;
}

interface ImportStatus {
  import_state: 'fresh' | 'stale' | 'failed' | 'unknown';
  last_data_update: { success: boolean; timestamp: string; failed?: number } | null;
  last_successful_import: string | null;
  latest_game_date: string | null;
  next_data_update: string | null;
}

const importStatusLabels: Record<ImportStatus['import_state'], string> = {
  fresh: 'Импорт актуален',
  stale: 'Обновление просрочено',
  failed: 'Ошибка импорта',
  unknown: 'Ожидаем первый импорт',
};

type AdminTab = 'overview' | 'users' | 'logs' | 'backups';

function formatDateTime(value: string | null | undefined) {
  return value ? new Date(value).toLocaleString('ru-RU') : '—';
}

function formatRole(role: string) {
  const roles: Record<string, string> = {
    admin: 'Администратор',
    operator: 'Оператор',
    user: 'Пользователь',
    client: 'Пользователь',
  };
  return roles[role] || role;
}

function formatBackupStatus(status: string) {
  const statuses: Record<string, string> = {
    created: 'Создан',
    completed: 'Готов',
    failed: 'Ошибка',
    restored: 'Восстановлен',
  };
  return statuses[status] || status;
}

export const AdminPage = () => {
  const { user, isAdmin, loading: authLoading } = useAuth();
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<AdminTab>('overview');
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [importStatus, setImportStatus] = useState<ImportStatus | null>(null);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [backups, setBackups] = useState<Backup[]>([]);
  const [loading, setLoading] = useState(false);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

  useEffect(() => {
    if (!authLoading && !isAdmin) {
      navigate('/', { replace: true });
    }
  }, [authLoading, isAdmin, navigate]);

  useEffect(() => {
    if (!isAdmin) return;

    const load = async () => {
      setLoading(true);
      setNotice(null);
      try {
        if (activeTab === 'overview') {
          const [overview, freshness] = await Promise.all([
            apiRequest<AdminStats>('/admin/stats', undefined, false),
            apiRequest<ImportStatus>('/admin/update-status', undefined, false).catch(() => null),
          ]);
          setStats(overview);
          setImportStatus(freshness);
          return;
        }
        if (activeTab === 'users') {
          setUsers(await apiRequest<AdminUser[]>('/admin/users', undefined, false));
          return;
        }
        if (activeTab === 'logs') {
          setLogs(await apiRequest<AuditLog[]>('/admin/logs', undefined, false));
          return;
        }
        setBackups(await apiRequest<Backup[]>('/admin/backups', undefined, false));
      } catch (error) {
        console.error('Не удалось загрузить данные администратора', error);
        setNotice({ type: 'error', message: 'Не удалось загрузить данные админ-панели с бэкенда.' });
      } finally {
        setLoading(false);
      }
    };
    load();
  }, [activeTab, isAdmin]);

  const loadOverview = async () => {
    setStats(await apiRequest<AdminStats>('/admin/stats', undefined, false));
  };
  const loadUsers = async () => {
    setUsers(await apiRequest<AdminUser[]>('/admin/users', undefined, false));
  };
  const loadBackups = async () => {
    setBackups(await apiRequest<Backup[]>('/admin/backups', undefined, false));
  };

  const handleExportReport = async () => {
    setBusyKey('export-report');
    setNotice(null);
    try {
      await downloadApiFile('/v1/operations/report.csv', 'score-operations.csv');
    } catch {
      setNotice({ type: 'error', message: 'Не удалось скачать отчёт импорта.' });
    } finally {
      setBusyKey(null);
    }
  };

  const handleCreateBackup = async () => {
    setBusyKey('create-backup');
    setNotice(null);
    try {
      const backup = await apiRequest<Backup>('/admin/backup', { method: 'POST' }, false);
      await Promise.all([loadBackups(), loadOverview()]);
      setActiveTab('backups');
      setNotice({ type: 'success', message: `Снимок создан: ${backup.filename}` });
    } catch (e) {
      console.error(e);
      setNotice({ type: 'error', message: 'Не удалось создать снимок.' });
    } finally {
      setBusyKey(null);
    }
  };

  const toggleUserBlock = async (target: AdminUser) => {
    setBusyKey(`user-${target.id}`);
    setNotice(null);
    try {
      const updated = await apiRequest<AdminUser>(
        `/admin/users/${target.id}/block`,
        { method: 'PUT', body: JSON.stringify({ isBlocked: !target.isBlocked }) },
        false,
      );
      await Promise.all([loadUsers(), loadOverview()]);
      setNotice({
        type: 'success',
        message: `${updated.username} теперь ${updated.isBlocked ? 'заблокирован' : 'активен'}.`,
      });
    } catch (e: any) {
      console.error(e);
      setNotice({ type: 'error', message: e?.message || 'Не удалось обновить статус пользователя.' });
    } finally {
      setBusyKey(null);
    }
  };

  if (authLoading || !user) {
    return (
      <div className="flex min-h-[60vh] items-center justify-center">
        <LoadingSpinner size="md" label="Проверяем доступ администратора" />
      </div>
    );
  }

  if (!isAdmin) return null;

  const activeUsers = users.filter((u) => !u.isBlocked).length;
  const blockedUsers = users.filter((u) => u.isBlocked).length;
  const headlineCards = [
    { label: 'Пользователи', value: stats?.totalUsers ?? 0, accent: 'court' },
    { label: 'Прогнозы', value: stats?.totalPredictions ?? 0, accent: 'gold' },
    { label: 'Игроки', value: stats?.totalPlayers ?? 0, accent: 'mint' },
    { label: 'Матчи', value: stats?.totalMatches ?? 0, accent: 'ice' },
  ] as const;

  return (
    <div className="admin-page relative">
      {/* HERO */}
      <section className="relative isolate overflow-hidden border-b border-cream-100/6">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_top,rgba(255,59,59,0.08),transparent_55%)]" />
        <div className="pointer-events-none absolute inset-0 court-grid opacity-25" />

        <div className="relative mx-auto w-full max-w-[1400px] px-4 pb-16 pt-32 sm:px-6 lg:px-10 lg:pt-40">
          <div className="flex flex-wrap items-center gap-2">
            <Chip variant="live" icon={<Shield className="h-3 w-3" />}>
              Закрытая зона
            </Chip>
            <Chip>{user.email}</Chip>
          </div>
          <h1 className="display mt-6 text-6xl text-balance text-cream-50 sm:text-7xl lg:text-8xl">
            Центр <span className="text-gradient-court">управления</span>.
          </h1>
          <p className="mt-6 max-w-2xl font-sans-display text-base leading-relaxed text-cream-300">
            Управление пользователями, журнал аудита, снимки данных и состояние импорта
            и обслуживания проекта.
          </p>

          <div className="mt-8 flex flex-wrap gap-3">
            <button
              onClick={handleCreateBackup}
              disabled={busyKey === 'create-backup'}
              className="btn btn-primary disabled:cursor-not-allowed disabled:opacity-60"
            >
              <HardDriveDownload className="h-4 w-4" />
              {busyKey === 'create-backup' ? 'Создаём...' : 'Новый снимок'}
            </button>
            <button onClick={() => setActiveTab('users')} className="btn btn-secondary">
              <Users className="h-4 w-4" />
              Пользователи
            </button>
          </div>
        </div>
      </section>

      {/* TABS */}
      <section className="sticky top-[68px] z-20 border-b border-cream-100/6 bg-ink-950/85 backdrop-blur-2xl">
        <div className="mx-auto flex w-full max-w-[1400px] items-center justify-between gap-3 px-4 py-4 sm:px-6 lg:px-10">
          <div className="seg">
            {(
              [
                ['overview', 'Обзор', Activity],
                ['users', 'Пользователи', Users],
                ['logs', 'Аудит', Database],
                ['backups', 'Снимки', Download],
              ] as const
            ).map(([tabId, label, Icon]) => (
              <button
                key={tabId}
                onClick={() => setActiveTab(tabId)}
                className={`seg-item inline-flex items-center gap-2 ${activeTab === tabId ? 'seg-item-active' : ''}`}
              >
                <Icon className="h-3.5 w-3.5" />
                {label}
              </button>
            ))}
          </div>
        </div>
      </section>

      {/* CONTENT */}
      <section className="relative mx-auto w-full max-w-[1400px] px-4 py-12 sm:px-6 lg:px-10">
        {notice && (
          <motion.div
            initial={{ opacity: 0, y: -10 }}
            animate={{ opacity: 1, y: 0 }}
            className="mb-8"
          >
            <Glass
              rounded="xl"
              className={`p-4 ${
                notice.type === 'success'
                  ? 'border-emerald-400/20 bg-emerald-500/[0.06] text-emerald-100'
                  : 'border-rose-400/20 bg-rose-500/[0.06] text-rose-100'
              }`}
            >
              {notice.message}
            </Glass>
          </motion.div>
        )}

        {loading ? (
          <div className="flex min-h-[40vh] items-center justify-center">
            <LoadingSpinner size="md" label="Загружаем данные" />
          </div>
        ) : (
          <>
            {activeTab === 'overview' && (
              <div className="space-y-8">
                <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  {headlineCards.map((card) => (
                    <Glass key={card.label} rounded="2xl" className="p-6">
                      <p className="stat-label">{card.label}</p>
                      <p
                        className={`stat-value mt-3 text-4xl ${
                          card.accent === 'gold' ? 'text-signal-gold' : 'text-cream-50'
                        }`}
                      >
                        {card.value.toLocaleString('ru-RU')}
                      </p>
                    </Glass>
                  ))}
                </div>

                <Glass rounded="2xl" className="p-6">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <h3 className="font-sans-display text-lg text-cream-50">Импорт матчей ESPN</h3>
                    <Chip variant={importStatus?.import_state === 'fresh' ? 'mint' :
                      importStatus?.import_state === 'failed' ? 'court' : 'gold'}>
                      {importStatus ? importStatusLabels[importStatus.import_state] : 'Статус недоступен'}
                    </Chip>
                  </div>
                  <dl className="mt-4 grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
                    {[
                      ['Последний успешный импорт', importStatus?.last_successful_import],
                      ['Последняя попытка', importStatus?.last_data_update?.timestamp],
                      ['Последний матч с результатом', importStatus?.latest_game_date],
                      ['Следующее обновление', importStatus?.next_data_update],
                    ].map(([label, time]) => (
                      <div key={label}>
                        <dt className="text-cream-300">{label}</dt>
                        <dd className="mt-1 font-mono text-cream-50">{formatDateTime(time)}</dd>
                      </div>
                    ))}
                  </dl>
                  {!!importStatus?.last_data_update?.failed && (
                    <p className="mt-4 text-sm text-signal-gold">
                      Записей вне импорта по результатам проверки: {importStatus.last_data_update.failed}
                    </p>
                  )}
                  <button type="button" className="btn btn-secondary mt-5" onClick={handleExportReport}
                    disabled={busyKey === 'export-report'}>
                    <Download className="h-4 w-4" /> Отчёт за 7 дней CSV
                  </button>
                </Glass>

                <div className="grid gap-6 lg:grid-cols-[1fr_400px]">
                  <Glass rounded="3xl" className="overflow-hidden">
                    <div className="border-b border-cream-100/6 p-6">
                      <p className="font-sans-display text-[10px] uppercase tracking-[0.32em] text-cream-400">
                        Срез системы
                      </p>
                    </div>
                    <div className="divide-y divide-cream-100/6">
                      {[
                        ['Команды в базе', stats?.totalTeams ?? 0],
                        ['Матчи в базе', stats?.totalMatches ?? 0],
                        ['Игроки в базе', stats?.totalPlayers ?? 0],
                        ['Прогнозы в базе', stats?.totalPredictions ?? 0],
                        ['Снимки данных', stats?.totalBackups ?? 0],
                        ['Последний снимок', formatDateTime(stats?.lastBackupAt)],
                        ['Точность модели', `${Math.round(stats?.accuracy ?? 0)}%`],
                      ].map(([label, value]) => (
                        <div key={label} className="flex items-center justify-between p-5">
                          <span className="font-sans-display text-sm text-cream-300">{label}</span>
                          <span className="stat-value text-lg text-cream-50">{value}</span>
                        </div>
                      ))}
                    </div>
                  </Glass>

                  <Glass rounded="3xl" className="p-6">
                    <p className="font-sans-display text-[10px] uppercase tracking-[0.32em] text-cream-400">
                      Быстрые действия
                    </p>
                    <div className="mt-6 grid gap-3">
                      <button
                        onClick={handleCreateBackup}
                        disabled={busyKey === 'create-backup'}
                        className="btn btn-primary justify-center disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        <Download className="h-4 w-4" />
                        {busyKey === 'create-backup' ? 'Создаём...' : 'Создать снимок'}
                      </button>
                      <button onClick={() => setActiveTab('logs')} className="btn btn-secondary justify-center">
                        <Database className="h-4 w-4" />
                        Журнал аудита
                      </button>
                      <button onClick={() => setActiveTab('users')} className="btn btn-secondary justify-center">
                        <Users className="h-4 w-4" />
                        Пользователи
                      </button>
                    </div>
                  </Glass>
                </div>
              </div>
            )}

            {activeTab === 'users' && (
              <div className="space-y-6">
                <div className="grid gap-3 sm:grid-cols-2">
                  <Glass rounded="xl" className="p-5">
                    <p className="stat-label">Активные</p>
                    <p className="stat-value mt-2 text-3xl text-emerald-300">{activeUsers}</p>
                  </Glass>
                  <Glass rounded="xl" className="p-5">
                    <p className="stat-label">Заблокированные</p>
                    <p className="stat-value mt-2 text-3xl text-rose-300">{blockedUsers}</p>
                  </Glass>
                </div>

                <Glass rounded="3xl" className="overflow-hidden">
                  {users.length === 0 ? (
                    <div className="p-8 text-center font-sans-display text-sm text-cream-400">
                      Бэкенд не вернул пользователей.
                    </div>
                  ) : (
                    <div className="divide-y divide-cream-100/6">
                      {users.map((u) => (
                        <div key={u.id} className="flex flex-wrap items-center justify-between gap-4 p-5">
                          <div className="flex items-center gap-4">
                            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-court-500 to-court-700 font-mono text-sm font-semibold text-cream-50">
                              {(u.name || u.username || u.email).charAt(0).toUpperCase()}
                            </div>
                            <div>
                              <p className="display text-xl text-cream-50">{u.name || u.username}</p>
                              <p className="font-sans-display text-xs text-cream-400">{u.email}</p>
                              <p className="mt-0.5 font-mono text-[10px] uppercase tracking-[0.22em] text-cream-400">
                                Регистрация {new Date(u.createdAt).toLocaleDateString('ru-RU')}
                              </p>
                            </div>
                          </div>
                          <div className="flex items-center gap-3">
                            <Chip variant={u.role === 'admin' ? 'gold' : u.role === 'operator' ? 'court' : 'default'}>
                              {formatRole(u.role)}
                            </Chip>
                            <Chip variant={u.isBlocked ? 'live' : 'mint'}>
                              {u.isBlocked ? 'Заблокирован' : 'Активен'}
                            </Chip>
                            <button
                              onClick={() => toggleUserBlock(u)}
                              disabled={busyKey === `user-${u.id}` || (u.role === 'admin' && !u.isBlocked)}
                              title={
                                u.role === 'admin' && !u.isBlocked
                                  ? 'Администратор не может заблокировать администратора'
                                  : undefined
                              }
                              className={`btn ${
                                u.isBlocked
                                  ? 'btn-secondary border-emerald-400/20 text-emerald-200 hover:border-emerald-400/40'
                                  : 'btn-secondary border-rose-400/20 text-rose-200 hover:border-rose-400/40'
                              } disabled:cursor-not-allowed disabled:opacity-50`}
                            >
                              {u.role === 'admin' && !u.isBlocked
                                ? 'Недоступно'
                                : busyKey === `user-${u.id}`
                                  ? '...'
                                  : u.isBlocked
                                    ? 'Разблокировать'
                                    : 'Заблокировать'}
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </Glass>
              </div>
            )}

            {activeTab === 'logs' && (
              <Glass rounded="3xl" className="overflow-hidden">
                <div className="border-b border-cream-100/6 p-6">
                  <p className="font-sans-display text-[10px] uppercase tracking-[0.32em] text-cream-400">
                    Журнал аудита
                  </p>
                </div>
                {logs.length === 0 ? (
                  <div className="p-8 text-center font-sans-display text-sm text-cream-400">
                    Событий аудита пока нет.
                  </div>
                ) : (
                  <div className="divide-y divide-cream-100/6">
                    {logs.map((log) => (
                      <div key={log.id} className="p-5">
                        <div className="flex flex-wrap items-center gap-2">
                          <Chip>
                            <span className="font-mono text-[10px]">{formatDateTime(log.createdAt)}</span>
                          </Chip>
                          <Chip variant="court">{log.action}</Chip>
                          <Chip variant="default">{log.entity}</Chip>
                        </div>
                        <p className="mt-3 font-mono text-xs text-cream-200 break-all">
                          {log.details ? JSON.stringify(log.details) : '—'}
                        </p>
                        {log.user && (
                          <p className="mt-2 font-sans-display text-xs text-cream-400">
                            Автор · {log.user.username || log.user.name || log.user.email}
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </Glass>
            )}

            {activeTab === 'backups' && (
              <div className="space-y-6">
                <Glass rounded="3xl" className="p-6">
                  <div className="flex flex-wrap items-center justify-between gap-4">
                    <div>
                      <p className="font-sans-display text-[10px] uppercase tracking-[0.32em] text-cream-400">
                        Снимки данных
                      </p>
                      <h3 className="display mt-2 text-3xl text-cream-50">Создать частичный снимок данных</h3>
                      <p className="mt-2 max-w-md font-sans-display text-sm text-cream-300">
                        JSON-снимок включает команды и до 1000 последних матчей. Для восстановления базы используйте полный бэкап PostgreSQL.
                      </p>
                    </div>
                    <button
                      onClick={handleCreateBackup}
                      disabled={busyKey === 'create-backup'}
                      className="btn btn-primary disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      <Download className="h-4 w-4" />
                      {busyKey === 'create-backup' ? 'Создаём...' : 'Новый снимок'}
                    </button>
                  </div>
                </Glass>

                <Glass rounded="3xl" className="overflow-hidden">
                  {backups.length === 0 ? (
                    <div className="p-8 text-center font-sans-display text-sm text-cream-400">
                      Снимков пока нет.
                    </div>
                  ) : (
                    <div className="divide-y divide-cream-100/6">
                      {backups.map((backup) => (
                        <div key={backup.id} className="flex flex-wrap items-center justify-between gap-4 p-5">
                          <div>
                            <p className="display text-xl text-cream-50">{backup.filename}</p>
                            <div className="mt-1 flex flex-wrap items-center gap-2 font-sans-display text-xs text-cream-400">
                              <span>{formatDateTime(backup.createdAt)}</span>
                              <span>·</span>
                              <span>{(backup.size / 1024).toFixed(2)} КБ</span>
                              <span>·</span>
                              <span>{backup.type}</span>
                            </div>
                          </div>
                          <Chip variant="mint">{formatBackupStatus(backup.status)}</Chip>
                        </div>
                      ))}
                    </div>
                  )}
                </Glass>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
};

export default AdminPage;
