"use client";

import React, { useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  ChevronRight,
  CheckCircle2,
  ExternalLink,
  Info,
  Loader2,
  LockKeyhole,
  LogIn,
  Monitor,
  Moon,
  Palette,
  Save,
  Server,
  Shield,
  Sun,
  User,
  Users,
} from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuthContext } from "@/context/AuthContext";
import { useTheme } from "next-themes";
import { useAuth } from "@/api/hooks";
import { api } from "@/api/client";
import { toast } from "sonner";
import { useTranslation } from "@/context/LanguageContext";
import { Language, translations } from "@/lib/translations";
import { OperationalStatus } from "@/components/ui/OperationalStatus";
import { PageHeader } from "@/components/platform/primitives";

const languageOptions = (Object.keys(translations) as Language[]).map((value) => ({
  value,
  label: translations[value].languageName,
}));


const SettingsSection = ({
  icon: Icon,
  title,
  description,
  children,
  id,
}: {
  icon: React.ElementType;
  title: string;
  description?: string;
  children: React.ReactNode;
  id?: string;
}) => (
  <Card id={id} className="spoor-surface stitch-settings-section scroll-mt-24 overflow-hidden">
    <CardHeader className="space-y-1 border-b border-slate-100 px-5 py-4 dark:border-slate-800/80">
      <CardTitle className="flex items-center gap-2 text-base font-black text-slate-900 dark:text-white">
        <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-blue-50 text-blue-600 dark:bg-blue-500/10 dark:text-blue-300">
          <Icon size={17} />
        </span>
        <span>{title}</span>
      </CardTitle>
      {description && <p className="pl-10 text-sm text-slate-500 dark:text-slate-400">{description}</p>}
    </CardHeader>
    <CardContent className="space-y-2 p-5">{children}</CardContent>
  </Card>
);

const SettingsRow = ({
  label,
  description,
  action,
  badge,
}: {
  label: string;
  description?: string;
  action: React.ReactNode;
  badge?: React.ReactNode;
}) => (
  <div className="flex flex-col gap-3 rounded-xl border border-slate-100 bg-slate-50/60 p-3 dark:border-slate-800 dark:bg-slate-900/40 sm:flex-row sm:items-center sm:justify-between">
    <div className="min-w-0 space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <Label className="text-sm font-bold text-slate-900 dark:text-white">{label}</Label>
        {badge}
      </div>
      {description && <p className="text-xs leading-relaxed text-slate-500 dark:text-slate-400">{description}</p>}
    </div>
    <div className="shrink-0">{action}</div>
  </div>
);

const LoginForm = () => {
  const { t } = useTranslation();
  const { login } = useAuthContext();
  const [username, setUsername] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState("");

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username || !password) return;
    setLoading(true);
    setError("");
    try {
      await login(username.trim(), password);
      toast.success(t.settings.signedIn);
    } catch {
      setError(t.settings.invalidLogin);
    } finally {
      setLoading(false);
    }
  };

  return (
    <form onSubmit={handleLogin} className="space-y-3">
      <div>
        <Label htmlFor="settings-login-name" className="text-xs font-black uppercase tracking-widest text-slate-500 dark:text-slate-400">{t.settings.username}</Label>
        <Input
          id="settings-login-name"
          className="mt-1 h-10 rounded-xl"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="username"
          required
        />
      </div>
      <div>
        <Label htmlFor="settings-login-password" className="text-xs font-black uppercase tracking-widest text-slate-500 dark:text-slate-400">{t.settings.password}</Label>
        <Input
          id="settings-login-password"
          type="password"
          className="mt-1 h-10 rounded-xl"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="current-password"
          required
        />
      </div>
      {error && <p className="text-sm font-semibold text-rose-600">{error}</p>}
      <Button type="submit" disabled={loading} className="h-10 w-full gap-2 rounded-xl bg-blue-600 font-bold text-white hover:bg-blue-700">
        {loading ? <Loader2 size={16} className="animate-spin" /> : <LogIn size={16} />}
        {t.settings.signIn}
      </Button>
    </form>
  );
};

const Settings = () => {
  const { t, language, setLanguage } = useTranslation();
  const navigate = useNavigate();
  const location = useLocation();
  const { data: authData } = useAuth();
  const { theme, setTheme } = useTheme();
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [oldPassword, setOldPassword] = useState("");
  const [saving, setSaving] = useState(false);
  const user = authData?.authenticated ? authData : null;
  const userRecord = (user ?? {}) as UnsafeBackendPayload;
  const isAdmin = userRecord.role === "admin";
  const sections = [
    { id: "appearance", label: t.settings.appPreferences },
    { id: "profile", label: t.settings.accountAccess },
    ...(user ? [{ id: "security", label: t.settings.accountSecurity }] : []),
    ...(isAdmin ? [{ id: "system", label: t.nav.admin }] : []),
  ];
  const requestedSection = location.hash.slice(1);
  const activeSection = sections.some(section => `settings-${section.id}` === requestedSection)
    ? requestedSection
    : ["settings-security", "settings-system"].includes(requestedSection) ? "settings-profile" : "settings-appearance";

  const openSettingsSection = (id: string) => {
    navigate({ pathname: "/settings", hash: `#settings-${id}` }, { replace: true });
  };

  const handleChangePassword = async () => {
    if (!oldPassword || !password || !confirmPassword) {
      toast.error(t.settings.fillPasswordFields);
      return;
    }
    if (password !== confirmPassword) {
      toast.error(t.settings.passwordMismatch);
      return;
    }
    setSaving(true);
    try {
      await api.auth.changePassword({ current_password: oldPassword, new_password: password });
      toast.success(t.settings.passwordUpdated);
      setOldPassword("");
      setPassword("");
      setConfirmPassword("");
    } catch {
      toast.error(t.settings.passwordUpdateFailed);
    } finally {
      setSaving(false);
    }
  };

  const accessState = (location.state as {
    reason?: "auth-required" | "admin-required";
    from?: { pathname?: string; search?: string; hash?: string };
  }) || {};
  const accessReason = accessState.reason;
  const accessFromPath = `${accessState.from?.pathname || "/ (dashboard)"}${accessState.from?.search || ""}${accessState.from?.hash || ""}`;
  const accessPrompt = accessReason === "admin-required"
    ? {
        tone: "critical" as const,
      title: t.settings.accountAccessAdminRequiredTitle,
      description: t.settings.accountAccessAdminRequiredDescription,
      details: [t.settings.accountAccessAdminRequiredBenefit, `${t.settings.accountAccessAdminRequiredFromLabel}: ${accessFromPath}`],
    }
    : accessReason === "auth-required"
      ? {
        tone: "info" as const,
        title: t.settings.accountAccessAuthRequiredTitle,
        description: t.settings.accountAccessAuthRequiredDescription,
        details: [t.settings.accountAccessAuthRequiredBenefit, `${t.settings.accountAccessAuthRequiredFromLabel}: ${accessFromPath}`],
      }
      : null;

  return (
    <div className="spoor-page">
      <div className="spoor-page-inner spoor-page-stack stitch-settings-page">
        <PageHeader
          eyebrow={t.settings.settingsCenter}
          eyebrowIcon={Shield}
          title={t.settings.title}
          description={t.settings.subtitle}
        />

        <nav className="stitch-settings-tabs" aria-label="Instellingensecties" role="tablist">
          {sections.map((section, index) => {
            const selected = activeSection === `settings-${section.id}`;
            return (
              <a key={section.id} id={`settings-tab-${section.id}`} role="tab" aria-selected={selected}
                aria-controls={`settings-panel-${section.id}`} tabIndex={selected ? 0 : -1}
                className={selected ? "is-active" : ""} href={`#settings-${section.id}`}
                onClick={event => { event.preventDefault(); openSettingsSection(section.id); }}
                onKeyDown={event => {
                  const targets: Record<string, number> = { Home: 0, End: sections.length - 1,
                    ArrowRight: (index + 1) % sections.length, ArrowLeft: (index + sections.length - 1) % sections.length };
                  if (!(event.key in targets)) return;
                  event.preventDefault();
                  const next = sections[targets[event.key]].id;
                  document.getElementById(`settings-tab-${next}`)?.focus();
                  openSettingsSection(next);
                }}
              >{section.label}</a>
            );
          })}
        </nav>

        <div className="grid grid-cols-1 gap-4">
          <div className="min-w-0 space-y-4">
            {activeSection === "settings-appearance" && <div id="settings-panel-appearance" role="tabpanel" aria-labelledby="settings-tab-appearance">
            <SettingsSection id="settings-appearance" icon={Palette} title={t.settings.appPreferences} description={t.settings.appPreferencesDescription}>
              <div className="stitch-settings-theme-choices" aria-label={t.settings.darkTheme}>
                <button type="button" className={theme === "light" ? "is-active" : ""} onClick={() => setTheme("light")}>
                  <Sun aria-hidden="true" />
                  <span>{t.settings.lightMode}</span>
                  {theme === "light" && <CheckCircle2 aria-hidden="true" />}
                </button>
                <button type="button" className={theme === "dark" ? "is-active" : ""} onClick={() => setTheme("dark")}>
                  <Moon aria-hidden="true" />
                  <span>{t.settings.darkMode}</span>
                  {theme === "dark" && <CheckCircle2 aria-hidden="true" />}
                </button>
                <button type="button" className={theme === "system" ? "is-active" : ""} onClick={() => setTheme("system")}>
                  <Monitor aria-hidden="true" />
                  <span>{t.settings.systemPreference}</span>
                  {theme === "system" && <CheckCircle2 aria-hidden="true" />}
                </button>
              </div>
              <SettingsRow
                label={t.settings.language}
                description={t.settings.languageDescription}
                action={(
                  <select
                    id="language"
                    value={language}
                    onChange={(e) => setLanguage(e.target.value as Language)}
                    className="h-10 min-w-44 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 shadow-sm dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                  >
                    {languageOptions.map((option) => (
                      <option key={option.value} value={option.value}>{option.label}</option>
                    ))}
                  </select>
                )}
              />
            </SettingsSection>
            </div>}

            {user && activeSection === "settings-security" && (
              <div id="settings-panel-security" role="tabpanel" aria-labelledby="settings-tab-security">
              <SettingsSection id="settings-security" icon={LockKeyhole} title={t.settings.accountSecurity} description={t.settings.accountSecurityDescription}>
                <div className="grid gap-3 md:grid-cols-2">
                  <div className="md:col-span-2">
                    <Label htmlFor="oldPassword" className="text-xs font-black uppercase tracking-widest text-slate-500">{t.settings.currentPassword}</Label>
                    <Input id="oldPassword" type="password" value={oldPassword} onChange={(e) => setOldPassword(e.target.value)} placeholder={t.settings.currentPassword} className="mt-1 rounded-xl" />
                  </div>
                  <div>
                    <Label htmlFor="password" className="text-xs font-black uppercase tracking-widest text-slate-500">{t.settings.newPassword}</Label>
                    <Input id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder={t.settings.newPassword} className="mt-1 rounded-xl" />
                  </div>
                  <div>
                    <Label htmlFor="confirmPassword" className="text-xs font-black uppercase tracking-widest text-slate-500">{t.settings.confirmPassword}</Label>
                    <Input id="confirmPassword" type="password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} placeholder={t.settings.confirmPassword} className="mt-1 rounded-xl" />
                  </div>
                  <Button onClick={handleChangePassword} disabled={saving} className="gap-2 rounded-xl md:col-span-2 md:justify-self-end">
                    {saving ? <Loader2 size={16} className="animate-spin" /> : <Save size={16} />}
                    {t.settings.updatePassword}
                  </Button>
                </div>
              </SettingsSection>
              </div>
            )}

          </div>

          <aside className="min-w-0 space-y-4">
            {activeSection === "settings-profile" && accessPrompt && (
              <OperationalStatus
                tone={accessPrompt.tone}
                title={accessPrompt.title}
                description={accessPrompt.description}
                details={accessPrompt.details}
                className="mb-1"
              />
            )}

            {activeSection === "settings-profile" && <div id="settings-panel-profile" role="tabpanel" aria-labelledby="settings-tab-profile">
            <Card id="settings-profile" className="spoor-surface stitch-settings-section scroll-mt-24 overflow-hidden">
              <CardHeader className="border-b border-slate-100 px-5 py-4 dark:border-slate-800/80">
                <CardTitle className="flex items-center gap-2 text-base font-black text-slate-900 dark:text-white">
                  <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-blue-50 text-blue-600 dark:bg-blue-500/10 dark:text-blue-300">
                    <User size={17} />
                  </span>
                  <span>{t.settings.accountAccess}</span>
                </CardTitle>
                <p className="pl-10 text-sm text-slate-500 dark:text-slate-400">
                  {user ? t.settings.accountAccessUserDescription : t.settings.accountAccessGuestDescription}
                </p>
              </CardHeader>
              <CardContent className="space-y-4 p-5">
                {!user ? (
                  <>
                    <div className="rounded-xl border border-blue-100 bg-blue-50 p-3 text-sm text-blue-800 dark:border-blue-400/20 dark:bg-blue-500/10 dark:text-blue-100">
                      <div className="flex gap-2">
                        <Info size={16} className="mt-0.5 shrink-0" />
                        <p>{t.settings.guestSettingsNote}</p>
                      </div>
                    </div>
                    <details className="group rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
                      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 text-sm font-black text-slate-800 marker:content-none dark:text-slate-100">
                        <span>{t.header.signIn}</span>
                        <ChevronRight size={16} className="text-slate-400 transition-transform group-open:rotate-90" />
                      </summary>
                      <div className="border-t border-slate-100 p-4 dark:border-slate-800">
                        <LoginForm />
                      </div>
                    </details>
                  </>
                ) : (
                  <div className="space-y-3">
                    <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-900/50">
                      <p className="text-xs font-black uppercase tracking-widest text-slate-400">{String(user.username).includes('@') ? t.settings.email : t.settings.username}</p>
                      <p className="mt-1 truncate text-base font-black text-slate-900 dark:text-white">{user.username}</p>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-sm">
                      <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-900/50">
                        <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{t.settings.role}</p>
                        <p className="mt-1 truncate font-bold capitalize text-slate-800 dark:text-slate-100">{user.role}</p>
                      </div>
                      <div className="rounded-xl bg-slate-50 p-3 dark:bg-slate-900/50">
                        <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{t.settings.status}</p>
                        <p className="mt-1 font-bold text-emerald-600">{t.settings.loggedIn}</p>
                      </div>
                    </div>
                    {userRecord.email && userRecord.email !== user.username && <p className="truncate text-sm text-slate-500">{userRecord.email}</p>}
                  </div>
                )}
              </CardContent>
            </Card>
            </div>}

            {isAdmin && activeSection === "settings-system" && (
              <div id="settings-panel-system" role="tabpanel" aria-labelledby="settings-tab-system">
              <SettingsSection
                id="settings-system"
                icon={Server}
                title={t.nav.admin}
                description={t.settings.settingsAdminSectionDescription}
              >
                <div className="space-y-2">
                  <SettingsRow
                    label={t.settings.settingsAdminSystemsManagementTitle}
                    description={t.settings.settingsAdminSystemsManagementDescription}
                    action={(
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => navigate("/admin")}
                        className="gap-2 rounded-xl"
                      >
                        <ExternalLink size={14} />
                        {t.common.open}
                      </Button>
                    )}
                  />
                  <SettingsRow
                    label={t.settings.settingsAdminUsersManagementTitle}
                    description={t.settings.settingsAdminUsersManagementDescription}
                    action={(
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => navigate("/admin#admin-users")}
                        className="gap-2 rounded-xl"
                      >
                        <Users size={14} />
                        {t.admin.users}
                      </Button>
                    )}
                  />
                </div>
              </SettingsSection>
              </div>
            )}

          </aside>
        </div>
      </div>
    </div>
  );
};

export default Settings;
