"use client";

import React, { useEffect, useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Server, Database, Activity, Download, Loader2, RefreshCw, Trash2, BarChart3, AlertTriangle, UserPlus, Users, ShieldCheck, KeyRound } from 'lucide-react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';
import { useAuth, useRealtimeAlerts, useRealtimeDiagnostics, useRealtimeHealth, useRealtimeObservability, useRunRealtimeCleanupStale, useRunRealtimeSnapshotMaintenance } from '@/api/hooks';
import SnapshotReplayPanel from '@/components/admin/SnapshotReplayPanel';
import { useTranslation } from '@/context/LanguageContext';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { formatBelgianTimeFromEpoch } from '@/lib/time';
import { tr } from "@/lib/phrases";
import { useLocation, useNavigate } from 'react-router-dom';

type AdminTab = 'overview' | 'users' | 'realtime' | 'data' | 'logs';

const adminTabFromHash = (value = ''): AdminTab => {
  const hash = value.toLowerCase();
  if (hash.includes('user')) return 'users';
  if (hash.includes('realtime')) return 'realtime';
  if (hash.includes('data') || hash.includes('cache') || hash.includes('snapshot')) return 'data';
  if (hash.includes('log')) return 'logs';
  return 'overview';
};

const Admin = () => {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const location = useLocation();
  const navigate = useNavigate();
  const [showLogs, setShowLogs] = useState(false);
  const [activeTab, setActiveTab] = useState<AdminTab>(() => adminTabFromHash(window.location.hash));
  const [newUsername, setNewUsername] = useState('');
  const [newDisplayName, setNewDisplayName] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newRole, setNewRole] = useState<'user' | 'admin'>('user');
  const [resetPasswordByUser, setResetPasswordByUser] = useState<Record<string, string>>({});
  const authQuery = useAuth();
  const authData = (authQuery.data as UnsafeBackendPayload) ?? {};
  const isAdmin = Boolean(authData.authenticated && authData.role === 'admin');
  const adminQueriesEnabled = isAdmin;

  const systemQuery  = useQuery({ queryKey: ['admin', 'system'],  queryFn: ({ signal }) => api.admin.systemStatus({ signal }),  staleTime: 30_000, retry: false, enabled: adminQueriesEnabled });
  const metricsQuery = useQuery({ queryKey: ['admin', 'metrics'], queryFn: ({ signal }) => api.admin.healthMetrics({ signal }), staleTime: 30_000, retry: false, enabled: adminQueriesEnabled });
  const logsQuery    = useQuery({ queryKey: ['admin', 'logs'],    queryFn: ({ signal }) => api.admin.logsStats({ signal }),     staleTime: 30_000, retry: false, enabled: adminQueriesEnabled });
  const logLinesQ    = useQuery({ queryKey: ['admin', 'loglines'], queryFn: ({ signal }) => api.admin.logs('INFO', 100, { signal }), enabled: showLogs && adminQueriesEnabled, staleTime: 10_000 });
  const usersQuery   = useQuery({ queryKey: ['admin', 'users'],   queryFn: ({ signal }) => api.admin.users({ signal }), staleTime: 15_000, retry: false, enabled: adminQueriesEnabled });
  const sessionsQuery = useQuery({ queryKey: ['admin', 'sessions'], queryFn: ({ signal }) => api.admin.sessions({ signal }), staleTime: 30_000, retry: false, enabled: adminQueriesEnabled });
  const realtimeHealthQuery = useRealtimeHealth({ enabled: adminQueriesEnabled });
  const realtimeAlertsQuery = useRealtimeAlerts({ enabled: adminQueriesEnabled });
  const realtimeDiagnosticsQuery = useRealtimeDiagnostics({ enabled: adminQueriesEnabled });
  const realtimeObservabilityQuery = useRealtimeObservability({ enabled: adminQueriesEnabled });
  const cleanupStale = useRunRealtimeCleanupStale();
  const snapshotMaintenance = useRunRealtimeSnapshotMaintenance();

  const cacheInvalidate = useMutation({
    mutationFn: () => api.admin.cacheInvalidate(''),
    onSuccess: () => { toast.success(tr('Cache geleegd.')); qc.invalidateQueries({ queryKey: ['admin'] }); },
    onError:   () => toast.error(tr('Cache leegmaken mislukt.')),
  });

  const createUser = useMutation({
    mutationFn: () => api.admin.createUser({
      username: newUsername.trim(),
      password: newPassword,
      role: newRole,
      display_name: newDisplayName.trim() || undefined,
    }),
    onSuccess: () => {
      toast.success(tr('Account aangemaakt.'));
      setNewUsername('');
      setNewDisplayName('');
      setNewPassword('');
      setNewRole('user');
      qc.invalidateQueries({ queryKey: ['admin', 'users'] });
    },
    onError: (error: Error) => toast.error(error.message || tr('Account aanmaken mislukt.')),
  });

  const updateUser = useMutation({
    mutationFn: ({ userId, body }: { userId: number; body: { role?: 'user' | 'admin'; is_active?: boolean; display_name?: string } }) => api.admin.updateUser(userId, body),
    onSuccess: () => { toast.success(tr('Gebruiker bijgewerkt.')); qc.invalidateQueries({ queryKey: ['admin', 'users'] }); },
    onError: (error: Error) => toast.error(error.message || tr('Gebruiker bijwerken mislukt.')),
  });

  const resetPassword = useMutation({
    mutationFn: ({ userId, password }: { userId: number; password: string }) => api.admin.resetUserPassword(userId, password),
    onSuccess: (_data, variables) => {
      toast.success(tr('Wachtwoord opnieuw ingesteld.'));
      setResetPasswordByUser(prev => ({ ...prev, [String(variables.userId)]: '' }));
    },
    onError: (error: Error) => toast.error(error.message || tr('Wachtwoord resetten mislukt.')),
  });

  const deleteUser = useMutation({
    mutationFn: (userId: number) => api.admin.deleteUser(userId),
    onSuccess: () => { toast.success(tr('Gebruiker verwijderd.')); qc.invalidateQueries({ queryKey: ['admin', 'users'] }); },
    onError: (error: Error) => toast.error(error.message || tr('Gebruiker verwijderen mislukt.')),
  });

  const cleanupSessions = useMutation({
    mutationFn: () => api.admin.cleanupSessions(),
    onSuccess: () => { toast.success(tr('Verlopen sessies opgeruimd.')); qc.invalidateQueries({ queryKey: ['admin', 'sessions'] }); },
    onError: (error: Error) => toast.error(error.message || tr('Sessies opruimen mislukt.')),
  });

  const online  = !systemQuery.isError;
  const loading = systemQuery.isLoading && metricsQuery.isLoading;

  const sys  = (systemQuery.data  as UnsafeBackendPayload) ?? {};
  const met  = (metricsQuery.data as UnsafeBackendPayload) ?? {};
  const logs = (logsQuery.data    as UnsafeBackendPayload) ?? {};
  const usersPayload = (usersQuery.data as UnsafeBackendPayload) ?? {};
  const users = Array.isArray(usersPayload.users) ? usersPayload.users as UnsafeBackendPayload[] : [];
  const activeAdmins = users.filter(user => user.role === 'admin' && user.is_active).length;
  const sessionsPayload = (sessionsQuery.data as UnsafeBackendPayload) ?? {};
  const activeSessions = Number(sessionsPayload.active_sessions ?? 0);
  const currentUserId = Number(authData.user_id ?? authData.id ?? 0);
  const runtimeHealth = (realtimeHealthQuery.data as UnsafeBackendPayload) ?? {};
  const runtimeDiagnostics = (realtimeDiagnosticsQuery.data as UnsafeBackendPayload) ?? {};
  const realtimeObservabilityPayload = (realtimeObservabilityQuery.data as UnsafeBackendPayload) ?? {};
  const runtimeObservability = (realtimeObservabilityPayload.data || realtimeObservabilityPayload || runtimeHealth.observability || runtimeDiagnostics.observability || {}) as UnsafeBackendPayload;
  const runtimeObservabilitySummary = (runtimeObservability.summary || {}) as UnsafeBackendPayload;
  const runtimeObservabilityCoverage = (runtimeObservability.coverage || {}) as UnsafeBackendPayload;
  const runtimeObservabilityFreshness = (runtimeObservability.freshness || {}) as UnsafeBackendPayload;
  const positionCoverage = (runtimeObservabilityCoverage.position || {}) as UnsafeBackendPayload;
  const routeCoverage = (runtimeObservabilityCoverage.route_context || {}) as UnsafeBackendPayload;
  const destinationCoverage = (runtimeObservabilityCoverage.destination || {}) as UnsafeBackendPayload;
  const sourceFreshness = (runtimeObservability.source_freshness || {}) as UnsafeBackendPayload;
  const runtimeAlerts = Array.isArray(realtimeAlertsQuery.data) ? realtimeAlertsQuery.data as UnsafeBackendPayload[] : [];
  const runtimeRegistry = runtimeDiagnostics.status?.registry ?? runtimeHealth.registry ?? {};
  const snapshotSummary = runtimeDiagnostics.snapshot_summary ?? runtimeHealth.snapshots ?? {};
  const eventSummary = runtimeDiagnostics.event_summary ?? {};
  const lifecycleEvents = Array.isArray(runtimeDiagnostics.lifecycle_events) ? runtimeDiagnostics.lifecycle_events.slice(0, 5) : [];
  const alertCounts = runtimeAlerts.reduce((acc, alert) => {
    const key = String(alert?.severity || 'info');
    acc[key] = (acc[key] || 0) + 1;
    return acc;
  }, {} as Record<string, number>);
  const runtimeTone = runtimeHealth.severity === 'critical'
    ? 'bg-rose-500'
    : runtimeHealth.severity === 'warning'
      ? 'bg-amber-500'
      : runtimeHealth.severity === 'info'
        ? 'bg-sky-500'
        : 'bg-emerald-500';

  const formatBytes = (mb?: number) => mb != null ? `${mb.toFixed(1)} MB` : '—';
  const formatAge   = (s?: number)  => s  != null ? `${Math.round(s)}s geleden` : '—';
  const formatRuntimeSeconds = (s?: number) => s != null ? `${Math.round(s)}s` : 'n/a';
  const formatPercent = (value?: number) => value != null ? `${Math.round(Number(value) * 100)}%` : 'n/a';
  const formatScore = (value?: number) => value != null ? `${Math.round(Number(value))}/100` : 'n/a';
  const formatCoverage = (payload?: UnsafeBackendPayload) => payload?.ratio != null ? `${Math.round(Number(payload.ratio) * 100)}%` : 'n/a';
  const qualityTone = String(runtimeObservabilitySummary.quality_label || '').toLowerCase();
  const qualityBadgeClass = qualityTone.includes('sterk') ? 'bg-emerald-500' : qualityTone.includes('bruikbaar') ? 'bg-blue-500' : qualityTone.includes('beperkt') ? 'bg-amber-500' : qualityTone.includes('zwak') || qualityTone.includes('bron') ? 'bg-rose-500' : 'bg-slate-500';
  const canCreateUser = newUsername.trim().length >= 2 && newPassword.length >= 8 && !createUser.isPending;
  const tabs: Array<{ id: AdminTab; label: string; description: string; icon: React.ElementType; badge?: string | number }> = [
    { id: 'overview', label: tr('Overzicht'), description: tr('Status en kerngezondheid'), icon: Server },
    { id: 'users', label: tr('Gebruikers'), description: tr('Accounts, rollen en sessies'), icon: Users, badge: users.length },
    { id: 'realtime', label: 'Realtime', description: 'Live registry en datakwaliteit', icon: Activity, badge: runtimeAlerts.length },
    { id: 'data', label: 'Data & cache', description: 'Databases, snapshots en onderhoud', icon: Database },
    { id: 'logs', label: 'Logs', description: tr('Poller, fouten en logviewer'), icon: BarChart3, badge: Number(met.last_poll_errors ?? 0) || undefined },
  ];

  useEffect(() => {
    setActiveTab(adminTabFromHash(location.hash));
  }, [location.hash]);

  const switchTab = (tab: AdminTab) => {
    setActiveTab(tab);
    const hashByTab: Record<AdminTab, string> = {
      overview: 'admin-overview',
      users: 'admin-users',
      realtime: 'admin-realtime',
      data: 'admin-data',
      logs: 'admin-logs',
    };
    navigate({ pathname: '/admin', hash: `#${hashByTab[tab]}` }, { replace: true });
  };

  if (authQuery.isLoading) {
    return (
      <div className="spoor-page">
        <div className="spoor-page-inner">
          <div className="spoor-surface flex min-h-36 items-center justify-center gap-2 p-4 text-sm font-bold text-slate-500">
            <Loader2 size={18} className="animate-spin text-blue-500" />{tr("Beheersessie controleren...")}</div>
        </div>
      </div>
    );
  }

  if (!isAdmin) {
    return (
      <div className="spoor-page">
        <div className="spoor-page-inner">
          <div className="spoor-surface max-w-2xl p-5">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-50 text-amber-600 dark:bg-amber-900/20 dark:text-amber-300">
                <AlertTriangle size={20} />
              </div>
              <div>
                <h1 className="text-xl font-black text-slate-900 dark:text-white">{tr("Adminrechten vereist")}</h1>
                <p className="mt-1 text-sm text-slate-500">{tr("Deze pagina toont systeemstatus, cache, logs en realtime-diagnostiek. Meld je aan met een adminaccount via Instellingen om deze beheerfuncties te gebruiken.")}</p>
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="spoor-page">
      <div className="spoor-page-inner spoor-page-stack">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="spoor-page-title">{t.nav.admin}</h1>
            <p className="spoor-page-copy">{tr("Systeemstatus, poller, cache en logs.")}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge className={cn('font-bold', online ? 'bg-emerald-500' : 'bg-rose-500')}>
              {online ? 'Online' : 'Offline'}
            </Badge>
            <Button variant="outline" size="sm" onClick={() => qc.invalidateQueries({ queryKey: ['admin'] })} className="rounded-xl gap-2">
              <RefreshCw size={14} />{tr("Verversen")}</Button>
          </div>
        </div>

        {loading ? (
          <div className="spoor-surface flex min-h-36 items-center justify-center gap-2 p-4 text-sm font-bold text-slate-500">
            <Loader2 size={18} className="animate-spin" />{tr("Laden...")}</div>
        ) : (
          <div className="space-y-3">
            {/* KPI Strip */}
            <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
              {[
                { label: tr('Ritten in DB'),    val: met.traindb_trips?.toLocaleString() ?? '—',        color: 'text-blue-600',    bg: 'bg-blue-50 dark:bg-blue-900/20' },
                { label: 'Stops in DB',     val: met.traindb_stops?.toLocaleString() ?? '—',        color: 'text-emerald-600', bg: 'bg-emerald-50 dark:bg-emerald-900/20' },
                { label: 'DB grootte',      val: formatBytes(met.db_size_mb),                       color: 'text-amber-600',   bg: 'bg-amber-50 dark:bg-amber-900/20' },
                { label: 'Poller lag',      val: formatAge(met.poll_lag_s),                         color: met.poll_lag_s > 120 ? 'text-rose-600' : 'text-slate-600', bg: 'bg-slate-50 dark:bg-slate-800' },
              ].map(k => (
                <div key={k.label} className={cn('rounded-xl border border-slate-100/70 p-3 dark:border-slate-800/70', k.bg)}>
                  <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400 mb-1">{k.label}</p>
                  <p className={cn('truncate text-lg font-black', k.color)}>{k.val}</p>
                </div>
              ))}
            </div>

            <Card className="spoor-surface overflow-hidden">
              <CardContent className="p-2">
                <div className="grid grid-cols-2 gap-2 lg:grid-cols-5">
                  {tabs.map((tab) => {
                    const Icon = tab.icon;
                    const selected = activeTab === tab.id;
                    return (
                      <button
                        key={tab.id}
                        type="button"
                        onClick={() => switchTab(tab.id)}
                        className={cn(
                          'flex min-h-16 items-center gap-3 rounded-xl px-3 py-2 text-left transition-colors',
                          selected
                            ? 'bg-blue-600 text-white shadow-sm'
                            : 'bg-slate-50 text-slate-600 hover:bg-white hover:text-slate-950 dark:bg-slate-900/70 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white',
                        )}
                        aria-pressed={selected}
                        aria-label={tab.label}
                      >
                        <span className={cn(
                          'flex h-9 w-9 shrink-0 items-center justify-center rounded-xl',
                          selected ? 'bg-white/15 text-white' : 'bg-white text-blue-600 shadow-sm dark:bg-slate-950 dark:text-blue-300',
                        )}>
                          <Icon size={17} />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="flex items-center gap-2 text-sm font-black">
                            {tab.label}
                            {tab.badge !== undefined && (
                              <span className={cn(
                                'rounded-full px-1.5 py-0.5 text-[10px] font-black',
                                selected ? 'bg-white/15 text-white' : 'bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
                              )}>
                                {tab.badge}
                              </span>
                            )}
                          </span>
                          <span className={cn('mt-0.5 block truncate text-[11px] font-semibold', selected ? 'text-blue-100' : 'text-slate-400')}>
                            {tab.description}
                          </span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </CardContent>
            </Card>

            {/* Gebruikersbeheer */}
            {activeTab === 'users' && (
            <Card id="admin-users" className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900">
              <CardHeader className="flex flex-col gap-3 pb-3 md:flex-row md:items-center md:justify-between">
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-600 dark:bg-blue-900/20 dark:text-blue-300">
                    <Users size={20} />
                  </div>
                  <div>
                    <CardTitle className="text-base font-black">{tr("Gebruikersbeheer")}</CardTitle>
                    <p className="mt-1 text-sm text-slate-500">{tr("Maak accounts aan, kies de rol en beheer toegang zonder buiten de adminpagina te gaan.")}</p>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="outline" className="text-[10px] font-black">{users.length} accounts</Badge>
                  <Badge className="bg-emerald-500 text-[10px] font-black">{activeAdmins} actieve admins</Badge>
                  <Badge variant="outline" className="text-[10px] font-black">{activeSessions} sessies</Badge>
                  <Button variant="outline" size="sm" onClick={() => cleanupSessions.mutate()} disabled={cleanupSessions.isPending} className="rounded-xl gap-2">
                    {cleanupSessions.isPending ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />} Sessies opschonen
                  </Button>
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="grid grid-cols-1 gap-2 rounded-xl border border-slate-100 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-800/50 lg:grid-cols-[1.1fr_1.1fr_1fr_0.8fr_auto]">
                  <div>
                    <label htmlFor="admin-create-username" className="mb-1 block text-[10px] font-black uppercase tracking-widest text-muted-foreground">{tr("Gebruikersnaam")}</label>
                    <Input id="admin-create-username" value={newUsername} onChange={(event) => setNewUsername(event.target.value)} placeholder="bv. beheerder" className="h-9 rounded-xl" />
                  </div>
                  <div>
                    <label htmlFor="admin-create-display" className="mb-1 block text-[10px] font-black uppercase tracking-widest text-muted-foreground">{tr("Naam / e-mail optioneel")}</label>
                    <Input id="admin-create-display" value={newDisplayName} onChange={(event) => setNewDisplayName(event.target.value)} placeholder="optioneel" className="h-9 rounded-xl" />
                  </div>
                  <div>
                    <label htmlFor="admin-create-password" className="mb-1 block text-[10px] font-black uppercase tracking-widest text-muted-foreground">{tr("Tijdelijk wachtwoord")}</label>
                    <Input id="admin-create-password" type="password" autoComplete="new-password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} placeholder="min. 8 tekens" className="h-9 rounded-xl" />
                  </div>
                  <div>
                    <label htmlFor="admin-create-role" className="mb-1 block text-[10px] font-black uppercase tracking-widest text-muted-foreground">{tr("Rol")}</label>
                    <Select value={newRole} onValueChange={(value) => setNewRole(value as 'user' | 'admin')}>
                      <SelectTrigger id="admin-create-role" className="h-9 rounded-xl"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="user">{tr("Gewone gebruiker")}</SelectItem>
                        <SelectItem value="admin">{tr("Admin gebruiker")}</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div className="flex items-end">
                    <Button onClick={() => createUser.mutate()} disabled={!canCreateUser} className="h-9 w-full rounded-xl gap-2">
                      {createUser.isPending ? <Loader2 size={14} className="animate-spin" /> : <UserPlus size={14} />} Aanmaken
                    </Button>
                  </div>
                </div>

                {usersQuery.isError && (
                  <div className="rounded-xl bg-rose-50 p-3 text-sm font-semibold text-rose-700 dark:bg-rose-900/20 dark:text-rose-300">{tr("Gebruikerslijst kon niet geladen worden. Controleer je adminsessie en backendstatus.")}</div>
                )}

                <div className="space-y-2">
                  {usersQuery.isLoading ? (
                    <div className="flex items-center gap-2 rounded-xl bg-slate-50 p-3 text-sm font-bold text-slate-500 dark:bg-slate-800">
                      <Loader2 size={16} className="animate-spin" />{tr("Gebruikers laden...")}</div>
                  ) : users.length ? users.map((user) => {
                    const userId = Number(user.user_id ?? user.id);
                    const isSelf = userId === currentUserId;
                    const role = String(user.role || 'user') as 'user' | 'admin';
                    const active = Boolean(user.is_active);
                    const resetValue = resetPasswordByUser[String(userId)] || '';
                    const lastAdminRisk = role === 'admin' && activeAdmins <= 1;
                    return (
                      <div key={userId || user.username} className="rounded-xl border border-slate-100 bg-white p-3 shadow-sm dark:border-slate-800 dark:bg-slate-950/40">
                        <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <p className="truncate text-sm font-black text-slate-900 dark:text-white">{user.username || tr('Onbekende gebruiker')}</p>
                              {isSelf && <Badge variant="outline" className="text-[9px] font-black">jij</Badge>}
                              <Badge className={cn('text-[9px] font-black uppercase', role === 'admin' ? 'bg-blue-600' : 'bg-slate-500')}>
                                {role === 'admin' ? 'admin' : 'user'}
                              </Badge>
                              <Badge className={cn('text-[9px] font-black uppercase', active ? 'bg-emerald-500' : 'bg-rose-500')}>
                                {active ? 'actief' : 'uitgeschakeld'}
                              </Badge>
                            </div>
                            <p className="mt-1 text-xs text-slate-500">
                              {user.display_name || tr('Geen naam/e-mail ingesteld')} · aangemaakt {user.created_at ? String(user.created_at).slice(0, 10) : 'onbekend'} · laatste login {user.last_login ? String(user.last_login).slice(0, 16).replace('T', ' ') : 'nog nooit'}
                            </p>
                          </div>

                          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:flex xl:items-center">
                            <Select value={role} onValueChange={(value) => updateUser.mutate({ userId, body: { role: value as 'user' | 'admin' } })} disabled={updateUser.isPending || (lastAdminRisk && role === 'admin')}>
                              <SelectTrigger aria-label={`${tr("Rol")} · ${user.username}`} className="h-9 rounded-xl xl:w-44"><SelectValue /></SelectTrigger>
                              <SelectContent>
                                <SelectItem value="user">{tr("Gewone gebruiker")}</SelectItem>
                                <SelectItem value="admin">{tr("Admin gebruiker")}</SelectItem>
                              </SelectContent>
                            </Select>
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => updateUser.mutate({ userId, body: { is_active: !active } })}
                              disabled={updateUser.isPending || isSelf || (active && lastAdminRisk)}
                              className="h-9 rounded-xl gap-2"
                            >
                              <ShieldCheck size={14} /> {active ? tr('Uitschakelen') : 'Activeren'}
                            </Button>
                            <div className="flex gap-2 sm:col-span-2 xl:w-72">
                              <Input type="password" autoComplete="new-password" aria-label={`${tr("Nieuw wachtwoord")} · ${user.username}`} value={resetValue} onChange={(event) => setResetPasswordByUser(prev => ({ ...prev, [String(userId)]: event.target.value }))} placeholder={tr("nieuw wachtwoord")} className="h-9 rounded-xl" />
                              <Button variant="outline" size="sm" onClick={() => resetPassword.mutate({ userId, password: resetValue })} disabled={resetPassword.isPending || resetValue.length < 8} className="h-9 rounded-xl gap-2">
                                <KeyRound size={14} /> Reset
                              </Button>
                            </div>
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => deleteUser.mutate(userId)}
                              disabled={deleteUser.isPending || isSelf || lastAdminRisk}
                              className="h-9 rounded-xl gap-2 text-rose-600 hover:text-rose-700"
                            >
                              <Trash2 size={14} />{tr("Verwijderen")}</Button>
                          </div>
                        </div>
                        {lastAdminRisk && (
                          <p className="mt-2 rounded-lg bg-amber-50 px-2.5 py-1.5 text-xs font-semibold text-amber-700 dark:bg-amber-900/20 dark:text-amber-300">{tr("Dit is het laatste actieve adminaccount. Demoten, uitschakelen of verwijderen is beveiligd geblokkeerd.")}</p>
                        )}
                      </div>
                    );
                  }) : (
                    <div className="rounded-xl bg-slate-50 p-3 text-sm font-semibold text-slate-500 dark:bg-slate-800">{tr("Nog geen gebruikers gevonden. Maak hierboven het eerste account aan.")}</div>
                  )}
                </div>
              </CardContent>
            </Card>
            )}

            {/* Realtime runtime */}
            {activeTab === 'realtime' && (
            <div id="admin-realtime" className="space-y-3">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <h2 className="text-lg font-black tracking-tight text-slate-900 dark:text-white">{tr("Realtime systeem")}</h2>
                  <p className="text-sm text-slate-500">{tr("Live registry, snapshots en operationele waarschuwingen.")}</p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge className={cn('font-bold uppercase', runtimeTone)}>
                    {runtimeHealth.status ?? 'unknown'}
                  </Badge>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => qc.invalidateQueries({ queryKey: ['realtime'] })}
                    className="rounded-xl gap-2"
                  >
                    <RefreshCw size={14} />{tr("Realtime verversen")}</Button>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 xl:grid-cols-3">
                <Card className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900 xl:col-span-2">
                  <CardHeader className="flex flex-row items-center justify-between gap-3 pb-3">
                    <div className="flex items-center gap-2">
                      <Activity size={20} className="text-emerald-500" />
                      <CardTitle className="text-base font-bold">{tr("Systeemgezondheid")}</CardTitle>
                    </div>
                    {realtimeHealthQuery.isFetching && <Loader2 size={14} className="animate-spin text-slate-400" />}
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                      {[
                        { label: 'Diagnostische registry entries', val: runtimeRegistry.total_count ?? 0 },
                        { label: tr('Actieve live records'), val: runtimeRegistry.active_count ?? 0 },
                        { label: 'Snapshot-leeftijd', val: formatRuntimeSeconds(runtimeHealth.snapshot_age_s) },
                        { label: tr('Laatste registry-update'), val: formatRuntimeSeconds(runtimeHealth.registry_freshness_s) },
                      ].map(item => (
                        <div key={item.label} className="rounded-lg bg-slate-50 p-2.5 dark:bg-slate-800">
                          <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">{item.label}</p>
                          <p className="mt-1 truncate text-base font-black text-slate-800 dark:text-slate-100">{item.val}</p>
                        </div>
                      ))}
                    </div>

                    <div className="rounded-xl border border-slate-100 bg-slate-50/80 p-3 dark:border-slate-800 dark:bg-slate-800/60">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <p className="text-xs font-black uppercase tracking-widest text-slate-400">Realtime datakwaliteit</p>
                          <p className="mt-1 text-sm font-bold text-slate-700 dark:text-slate-200">
                            {runtimeObservabilitySummary.message || tr('Nog geen observability-meting beschikbaar.')}
                          </p>
                        </div>
                        <Badge className={cn('font-bold uppercase', qualityBadgeClass)}>
                          {runtimeObservabilitySummary.quality_label || 'onbekend'} · {formatScore(runtimeObservabilitySummary.quality_score)}
                        </Badge>
                      </div>
                      <div className="mt-3 grid grid-cols-2 gap-2 md:grid-cols-4">
                        {[
                          { label: 'Posities', val: formatCoverage(positionCoverage), hint: positionCoverage.label },
                          { label: 'Routecontext', val: formatCoverage(routeCoverage), hint: routeCoverage.label },
                          { label: 'Bestemming', val: formatCoverage(destinationCoverage), hint: destinationCoverage.label },
                          { label: 'Verouderd', val: formatPercent(runtimeObservabilityFreshness.stale_ratio), hint: sourceFreshness.status },
                        ].map(item => (
                          <div key={item.label} className="rounded-lg bg-white p-2 dark:bg-slate-900/70">
                            <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{item.label}</p>
                            <p className="mt-1 text-base font-black text-slate-800 dark:text-slate-100">{item.val}</p>
                            {item.hint && <p className="truncate text-[10px] font-semibold text-slate-400">{String(item.hint)}</p>}
                          </div>
                        ))}
                      </div>
                      {Array.isArray(runtimeObservability.warnings) && runtimeObservability.warnings.length > 0 && (
                        <div className="mt-3 space-y-1">
                          {runtimeObservability.warnings.slice(0, 3).map((warning: UnsafeBackendPayload, index: number) => (
                            <p key={warning.code ?? index} className="rounded-lg bg-amber-50 px-2.5 py-1.5 text-xs font-semibold text-amber-700 dark:bg-amber-900/20 dark:text-amber-300">
                              {warning.message || warning.code || 'Datakwaliteit vraagt aandacht.'}
                            </p>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                      {Object.entries(runtimeHealth.checks ?? {}).map(([key, ok]) => (
                        <div key={key} className="flex items-center justify-between rounded-lg bg-slate-50 dark:bg-slate-800 px-3 py-2 text-xs">
                          <span className="font-medium text-slate-600 dark:text-slate-300">{key.replace(/_/g, ' ')}</span>
                          <Badge className={cn('text-[10px] font-bold', ok ? 'bg-emerald-500' : 'bg-amber-500')}>
                            {ok ? 'OK' : 'Check'}
                          </Badge>
                        </div>
                      ))}
                      {Object.keys(runtimeHealth.checks ?? {}).length === 0 && (
                        <p className="text-sm text-slate-500">{tr("Nog geen runtime health checks beschikbaar.")}</p>
                      )}
                    </div>

                    {runtimeHealth.last_error && (
                      <div className="rounded-xl bg-rose-50 dark:bg-rose-900/20 p-3 text-xs text-rose-700 dark:text-rose-300">
                        {runtimeHealth.last_error}
                      </div>
                    )}
                  </CardContent>
                </Card>

                <Card className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900">
                  <CardHeader className="flex flex-row items-center justify-between gap-3 pb-3">
                    <div className="flex items-center gap-2">
                      <AlertTriangle size={20} className="text-amber-500" />
                      <CardTitle className="text-base font-bold">{tr("Live waarschuwingen")}</CardTitle>
                    </div>
                    <Badge variant="outline" className="text-[10px]">{runtimeAlerts.length}</Badge>
                  </CardHeader>
                  <CardContent className="space-y-2.5">
                    <div className="grid grid-cols-3 gap-2">
                      {[
                        { label: tr('Kritiek'), value: alertCounts.critical || 0, cls: 'text-rose-600 bg-rose-50 dark:bg-rose-900/20' },
                        { label: tr('Waarschuwing'), value: alertCounts.warning || 0, cls: 'text-amber-600 bg-amber-50 dark:bg-amber-900/20' },
                        { label: 'Info', value: alertCounts.info || 0, cls: 'text-sky-600 bg-sky-50 dark:bg-sky-900/20' },
                      ].map(item => (
                        <div key={item.label} className={cn('rounded-lg p-2.5 text-center', item.cls)}>
                          <p className="text-lg font-black">{item.value}</p>
                          <p className="text-[10px] font-bold uppercase">{item.label}</p>
                        </div>
                      ))}
                    </div>

                    <div className="space-y-2">
                      {runtimeAlerts.slice(0, 3).map((alert: UnsafeBackendPayload) => (
                        <div key={alert.id ?? alert.title} className="rounded-xl border border-slate-100 dark:border-slate-800 p-3">
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-sm font-bold text-slate-800 dark:text-slate-100 truncate">{alert.title}</p>
                            <Badge className={cn('text-[9px]', alert.severity === 'critical' ? 'bg-rose-500' : alert.severity === 'warning' ? 'bg-amber-500' : 'bg-sky-500')}>
                              {alert.severity ?? 'info'}
                            </Badge>
                          </div>
                          <p className="mt-1 text-xs text-slate-500 line-clamp-2">{alert.description}</p>
                          {alert.context?.delay_minutes != null && (
                            <p className="mt-2 text-[11px] font-mono text-rose-500">+{alert.context.delay_minutes} min</p>
                          )}
                        </div>
                      ))}
                      {!runtimeAlerts.length && (
                        <p className="rounded-xl bg-emerald-50 dark:bg-emerald-900/20 px-3 py-2 text-xs text-emerald-700 dark:text-emerald-300">{tr("Geen live waarschuwingen actief.")}</p>
                      )}
                    </div>
                  </CardContent>
                </Card>
              </div>

              <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
                <Card className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900 xl:col-span-2">
                  <CardHeader className="flex flex-row items-center gap-2 pb-3">
                    <Database size={20} className="text-blue-500" />
                    <CardTitle className="text-base font-bold">Snapshots & events</CardTitle>
                  </CardHeader>
                  <CardContent className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <div className="space-y-2">
                      {[
                        { label: 'Geheugen-snapshots', val: snapshotSummary.count ?? 0 },
                        { label: 'Bewaarde snapshots', val: snapshotSummary.persisted?.count ?? snapshotSummary.count ?? 0 },
                        { label: tr('Laatste count'), val: snapshotSummary.latest_count ?? 0 },
                        { label: 'Aandeel vertraagd', val: formatPercent(runtimeDiagnostics.intelligence?.delay_density) },
                      ].map(item => (
                        <div key={item.label} className="flex justify-between text-sm">
                          <span className="text-slate-500">{item.label}</span>
                          <span className="font-mono text-slate-700 dark:text-slate-300">{item.val}</span>
                        </div>
                      ))}
                    </div>
                    <div className="space-y-2">
                      <div className="flex justify-between text-sm">
                        <span className="text-slate-500">Levenscyclus-events</span>
                        <span className="font-mono text-slate-700 dark:text-slate-300">{eventSummary.count ?? 0}</span>
                      </div>
                      <div className="max-h-32 space-y-1 overflow-y-auto rounded-lg bg-slate-950 p-3">
                        {lifecycleEvents.map((event: UnsafeBackendPayload, index: number) => (
                          <div key={`${event.train_id ?? 'event'}-${index}`} className="text-[11px] font-mono text-slate-400">
                            <span className="text-blue-400">{event.event_type ?? 'event'}</span>
                            <span className="mx-2 text-slate-600">{event.train_id ?? event.id ?? ''}</span>
                            <span>{String(event.timestamp ?? '').slice(11, 19)}</span>
                          </div>
                        ))}
                        {!lifecycleEvents.length && <p className="text-xs text-slate-500">{tr("Geen events beschikbaar.")}</p>}
                      </div>
                    </div>
                  </CardContent>
                </Card>

                <Card className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900">
                  <CardHeader className="flex flex-row items-center gap-2 pb-3">
                    <Trash2 size={20} className="text-slate-500" />
                    <CardTitle className="text-base font-bold">{tr("Realtime-acties")}</CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={cleanupStale.isPending}
                      onClick={() => cleanupStale.mutate(undefined, {
                        onSuccess: (data: UnsafeBackendPayload) => toast.success(`Stale cleanup klaar: ${data?.metrics?.stale_count ?? 0} stale treinen.`),
                        onError: () => toast.error(tr('Stale cleanup mislukt.')),
                      })}
                      className="w-full rounded-xl gap-2 text-xs"
                    >
                      {cleanupStale.isPending ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />}
                      Stale treinen opruimen
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={snapshotMaintenance.isPending}
                      onClick={() => snapshotMaintenance.mutate({ max_age_days: 7, max_records: 5000 }, {
                        onSuccess: (data: UnsafeBackendPayload) => toast.success(`Snapshot maintenance klaar: ${data?.deleted_old ?? 0} oud, ${data?.deleted_over_limit ?? 0} over limiet.`),
                        onError: () => toast.error(tr('Snapshot maintenance mislukt.')),
                      })}
                      className="w-full rounded-xl gap-2 text-xs"
                    >
                      {snapshotMaintenance.isPending ? <Loader2 size={12} className="animate-spin" /> : <Trash2 size={12} />}
                      Snapshot maintenance
                    </Button>
                    <p className="text-[11px] leading-relaxed text-slate-500">
                      Deze acties gebruiken de centrale live-registry en snapshotopslag; kaart en borden blijven op dezelfde bron afgestemd.
                    </p>
                  </CardContent>
                </Card>
              </div>

            </div>
            )}

            {activeTab === 'data' && (
              <div id="admin-data" className="space-y-3">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <div>
                    <h2 className="text-lg font-black tracking-tight text-slate-900 dark:text-white">Data & cache</h2>
                    <p className="text-sm text-slate-500">Databasegrootte, snapshotonderhoud, cache en replaycontrole.</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button variant="outline" size="sm" onClick={() => navigate('/gtfs')} className="rounded-xl gap-2">
                      <Database size={14} /> Datahub openen
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => qc.invalidateQueries({ queryKey: ['admin'] })}
                      className="rounded-xl gap-2"
                    >
                      <RefreshCw size={14} />{tr("Data verversen")}</Button>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
                  <Card className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900">
                    <CardHeader className="flex flex-row items-center gap-2 pb-3">
                      <Database size={20} className="text-amber-500" />
                      <CardTitle className="text-base font-bold">Databases</CardTitle>
                    </CardHeader>
                    <CardContent className="space-y-3">
                      {[
                        { label: 'Trains.db', val: formatBytes(met.db_size_mb) },
                        { label: 'TripStore.db', val: formatBytes(met.tripstore_size_mb) },
                        { label: tr('Stations'), val: met.traindb_stations ?? 'n/a' },
                        { label: 'Daily aggregates', val: met.daily_aggregates ?? 'n/a' },
                      ].map(r => (
                        <div key={r.label} className="flex justify-between text-sm">
                          <span className="text-slate-500">{r.label}</span>
                          <span className="font-mono text-slate-700 dark:text-slate-300">{r.val}</span>
                        </div>
                      ))}
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => cacheInvalidate.mutate()}
                        disabled={cacheInvalidate.isPending}
                        className="mt-2 w-full rounded-xl gap-2 text-xs"
                      >
                        {cacheInvalidate.isPending ? <Loader2 size={12} className="animate-spin" /> : <Trash2 size={12} />}
                        Cache leegmaken
                      </Button>
                    </CardContent>
                  </Card>

                  <Card className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900 lg:col-span-2">
                    <CardHeader className="flex flex-row items-center gap-2 pb-3">
                      <Database size={20} className="text-blue-500" />
                      <CardTitle className="text-base font-bold">Snapshots & onderhoud</CardTitle>
                    </CardHeader>
                    <CardContent className="grid grid-cols-1 gap-3 md:grid-cols-2">
                      <div className="space-y-2">
                        {[
                          { label: 'Geheugen-snapshots', val: snapshotSummary.count ?? 0 },
                          { label: 'Bewaarde snapshots', val: snapshotSummary.persisted?.count ?? snapshotSummary.count ?? 0 },
                          { label: tr('Laatste count'), val: snapshotSummary.latest_count ?? 0 },
                          { label: 'Aandeel vertraagd', val: formatPercent(runtimeDiagnostics.intelligence?.delay_density) },
                        ].map(item => (
                          <div key={item.label} className="flex justify-between text-sm">
                            <span className="text-slate-500">{item.label}</span>
                            <span className="font-mono text-slate-700 dark:text-slate-300">{item.val}</span>
                          </div>
                        ))}
                      </div>
                      <div className="space-y-2">
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={cleanupStale.isPending}
                          onClick={() => cleanupStale.mutate(undefined, {
                            onSuccess: (data: UnsafeBackendPayload) => toast.success(`Stale cleanup klaar: ${data?.metrics?.stale_count ?? 0} stale treinen.`),
                            onError: () => toast.error(tr('Stale cleanup mislukt.')),
                          })}
                          className="w-full rounded-xl gap-2 text-xs"
                        >
                          {cleanupStale.isPending ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />}
                          Stale treinen opruimen
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={snapshotMaintenance.isPending}
                          onClick={() => snapshotMaintenance.mutate({ max_age_days: 7, max_records: 5000 }, {
                            onSuccess: (data: UnsafeBackendPayload) => toast.success(`Snapshot maintenance klaar: ${data?.deleted_old ?? 0} oud, ${data?.deleted_over_limit ?? 0} over limiet.`),
                            onError: () => toast.error(tr('Snapshot maintenance mislukt.')),
                          })}
                          className="w-full rounded-xl gap-2 text-xs"
                        >
                          {snapshotMaintenance.isPending ? <Loader2 size={12} className="animate-spin" /> : <Trash2 size={12} />}
                          Snapshot maintenance
                        </Button>
                        <p className="text-[11px] leading-relaxed text-slate-500">{tr("Onderhoudsacties raken stale records, caches en snapshotopslag. De live-count semantiek blijft brongetrouw.")}</p>
                      </div>
                    </CardContent>
                  </Card>
                </div>

                <SnapshotReplayPanel />
              </div>
            )}

            {/* Cards grid */}
            {activeTab === 'overview' && (
            <div id="admin-overview" className="grid grid-cols-1 gap-3 md:grid-cols-3">
              {/* Backend */}
              <Card className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900">
                <CardHeader className="flex flex-row items-center gap-2 pb-3">
                  <Server size={20} className="text-blue-500" />
                  <CardTitle className="text-base font-bold">Backend</CardTitle>
                </CardHeader>
                <CardContent className="space-y-3">
                  {[
                    { label: tr('Status'),        val: sys.status ?? '—' },
                    { label: 'Versie',         val: sys.version ?? '—' },
                    { label: tr('Webhook secret'), val: sys.security?.webhook_secret_configured ? '✓ geconfigureerd' : '⚠ niet ingesteld' },
                    { label: 'Last poll',       val: (sys.last_poll ?? sys.db?.last_poll) ? String(sys.last_poll ?? sys.db?.last_poll).slice(0, 19).replace('T',' ') : '—' },
                  ].map(r => (
                    <div key={r.label} className="flex justify-between text-sm">
                      <span className="text-slate-500">{r.label}</span>
                      <span className="font-mono text-slate-700 dark:text-slate-300 truncate max-w-[160px] text-right">{r.val}</span>
                    </div>
                  ))}
                </CardContent>
              </Card>

              {/* Database */}
              <Card className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900">
                <CardHeader className="flex flex-row items-center gap-2 pb-3">
                  <Database size={20} className="text-amber-500" />
                  <CardTitle className="text-base font-bold">Database</CardTitle>
                </CardHeader>
                <CardContent className="space-y-3">
                  {[
                    { label: 'Trains.db',        val: formatBytes(met.db_size_mb) },
                    { label: 'TripStore.db',      val: formatBytes(met.tripstore_size_mb) },
                    { label: tr('Stations'),          val: met.traindb_stations ?? '—' },
                    { label: 'Daily aggregates',  val: met.daily_aggregates ?? '—' },
                  ].map(r => (
                    <div key={r.label} className="flex justify-between text-sm">
                      <span className="text-slate-500">{r.label}</span>
                      <span className="font-mono text-slate-700 dark:text-slate-300">{r.val}</span>
                    </div>
                  ))}
                  <Button
                    variant="outline" size="sm"
                    onClick={() => cacheInvalidate.mutate()}
                    disabled={cacheInvalidate.isPending}
                    className="w-full rounded-xl mt-2 gap-2 text-xs"
                  >
                    {cacheInvalidate.isPending ? <Loader2 size={12} className="animate-spin" /> : <Trash2 size={12} />}
                    Cache leegmaken
                  </Button>
                </CardContent>
              </Card>

              {/* Poller & Logs */}
              <Card className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900">
                <CardHeader className="flex flex-row items-center gap-2 pb-3">
                  <Activity size={20} className="text-emerald-500" />
                  <CardTitle className="text-base font-bold">Poller & Logs</CardTitle>
                </CardHeader>
                <CardContent className="space-y-3">
                  {[
                    { label: tr('Poll fouten'),     val: met.last_poll_errors ?? '0' },
                    { label: 'Poll lag',         val: formatAge(met.poll_lag_s) },
                    { label: tr('Storingen cached'), val: met.disturbances_cached ?? '—' },
                    { label: 'Persoonl. trips',  val: met.personal_trips ?? '—' },
                  ].map(r => (
                    <div key={r.label} className="flex justify-between text-sm">
                      <span className="text-slate-500">{r.label}</span>
                      <span className="font-mono text-slate-700 dark:text-slate-300">{r.val}</span>
                    </div>
                  ))}
                  <a
                    href={api.admin.logsDownloadUrl()}
                    className="w-full mt-2 inline-flex items-center justify-center gap-2 rounded-xl border border-slate-200 dark:border-slate-700 px-4 py-2 text-xs font-medium hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors"
                  >
                    <Download size={12} /> Download logs
                  </a>
                </CardContent>
              </Card>
            </div>
            )}

            {/* Recent poll errors */}
            {activeTab === 'logs' && (sys.recent_poll_errors?.length ?? 0) > 0 && (
              <Card className="rounded-xl border border-rose-100 bg-rose-50 shadow-sm dark:border-rose-900/30 dark:bg-rose-900/10">
                <CardHeader className="flex flex-row items-center gap-2 pb-3">
                  <AlertTriangle size={18} className="text-rose-500" />
                  <CardTitle className="text-base font-bold text-rose-700 dark:text-rose-300">{tr("Recente Poller Fouten")}</CardTitle>
                </CardHeader>
                <CardContent className="space-y-2">
                  {(sys.recent_poll_errors ?? []).map((e: UnsafeBackendPayload, i: number) => (
                    <div key={`${String(e.polled_at || e.ts || i)}-${String(e.error || e.message || '').slice(0, 40)}`} className="text-xs font-mono text-rose-600 dark:text-rose-300 bg-rose-100/50 dark:bg-rose-900/20 rounded-lg px-3 py-2">
                      <span className="opacity-60">{String(e.polled_at || '').slice(0,19)} </span>
                      {e.error}
                    </div>
                  ))}
                </CardContent>
              </Card>
            )}

            {/* Log viewer toggle */}
            {activeTab === 'logs' && (
              <Card className="rounded-xl border-none bg-white shadow-sm dark:bg-slate-900">
              <CardHeader className="flex flex-row items-center justify-between pb-3">
                <div className="flex items-center gap-2">
                  <BarChart3 size={18} className="text-slate-500" />
                  <CardTitle className="text-base font-bold">Live Logs</CardTitle>
                </div>
                <Button variant="outline" size="sm" onClick={() => setShowLogs(v => !v)} className="rounded-xl text-xs">
                  {showLogs ? 'Verbergen' : 'Tonen'}
                </Button>
              </CardHeader>
              {showLogs && (
                <CardContent>
                  {logLinesQ.isLoading ? (
                    <div className="py-4 flex justify-center"><Loader2 size={16} className="animate-spin text-slate-400" /></div>
                  ) : (
                    <div className="max-h-64 space-y-1 overflow-y-auto rounded-xl bg-slate-950 p-3">
                      {((logLinesQ.data as UnsafeBackendPayload)?.entries ?? (logLinesQ.data as UnsafeBackendPayload)?.logs ?? []).slice(-50).reverse().map((line: UnsafeBackendPayload, i: number) => (
                        <div key={`${String(line.ts || line.time || i)}-${String(line.level || 'INFO')}-${String(line.msg || line.message || '').slice(0, 40)}`} className={cn('text-[11px] font-mono',
                          (line.level || '').includes('ERROR') ? 'text-rose-400' :
                          (line.level || '').includes('WARN')  ? 'text-amber-400' :
                          'text-slate-400'
                        )}>
                          <span className="opacity-50">{line.ts ? formatBelgianTimeFromEpoch(Number(line.ts), '') : ''} </span>
                          <span className={cn('font-bold mr-2',
                            (line.level || '').includes('ERROR') ? 'text-rose-300' :
                            (line.level || '').includes('WARN')  ? 'text-amber-300' :
                            'text-blue-400'
                          )}>[{line.level || 'INFO'}]</span>
                          {line.msg || line.message || JSON.stringify(line)}
                        </div>
                      ))}
                      {!(logLinesQ.data as UnsafeBackendPayload)?.logs?.length && (
                        <p className="text-slate-500 text-xs">{tr("Geen log-regels beschikbaar.")}</p>
                      )}
                    </div>
                  )}
                </CardContent>
              )}
            </Card>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export default Admin;
