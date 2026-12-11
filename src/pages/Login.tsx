import React, { FormEvent, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import {
  ArrowRight,
  Eye,
  EyeOff,
  Loader2,
  LockKeyhole,
  UserRound,
  TrainFront,
  UserRoundSearch,
} from "lucide-react";
import { useAuthContext } from "@/context/AuthContext";
import { RailNetworkIllustration } from "@/components/visuals/RailNetworkIllustration";
import { ITWorxSignature } from "@/components/branding/ITWorxSignature";
import { getRememberedLogin, REMEMBERED_LOGIN_KEY } from "@/lib/auth-storage";
import { safeSetLocalStorage, safeRemoveLocalStorage } from "@/lib/storage";
import { ApiRequestError } from "@/api/fetch";
import { tr } from "@/lib/phrases";

type LoginLocationState = {
  from?: { pathname?: string; search?: string; hash?: string };
  reason?: "auth-required" | "admin-required";
};

export function safeLoginRedirect(from?: LoginLocationState["from"]): string {
  const pathname = String(from?.pathname || "");
  if (!pathname.startsWith("/") || pathname.startsWith("//") || pathname === "/login") return "/";

  const search = from?.search && from.search.startsWith("?") ? from.search : "";
  const hash = from?.hash && from.hash.startsWith("#") ? from.hash : "";
  const candidate = `${pathname}${search}${hash}`;
  try {
    const decoded = decodeURIComponent(candidate);
    if (candidate.includes("\\") || decoded.includes("\\") || decoded.startsWith("//")) return "/";
  } catch {
    return "/";
  }
  return candidate;
}

interface LoginProps {
  onGuest: () => void;
}

export default function Login({ onGuest }: LoginProps) {
  const { login, loading } = useAuthContext();
  const location = useLocation();
  const navigate = useNavigate();
  const state = location.state as LoginLocationState | null;
  const [username, setUsername] = useState(getRememberedLogin);
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(Boolean(getRememberedLogin()));
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [showRecovery, setShowRecovery] = useState(false);

  const redirectPath = safeLoginRedirect(state?.from);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      await login(username.trim(), password);
      if (remember) {
        safeSetLocalStorage(REMEMBERED_LOGIN_KEY, username.trim());
      } else {
        safeRemoveLocalStorage(REMEMBERED_LOGIN_KEY);
      }
      navigate(redirectPath, { replace: true });
    } catch (failure) {
      if (failure instanceof ApiRequestError && failure.status === 401) {
        setError(tr("Controleer je gebruikersnaam en wachtwoord."));
      } else if (failure instanceof ApiRequestError && failure.status === 429) {
        setError(tr("Te veel aanmeldpogingen. Probeer het later opnieuw."));
      } else {
        setError(tr("Aanmelden is tijdelijk niet beschikbaar. Probeer het opnieuw."));
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleGuest = () => {
    setError("");
    onGuest();
    navigate("/", { replace: true });
  };

  return (
    <main className="stitch-login" aria-labelledby="login-title">
      <section className="stitch-login__story" aria-label="SpoorTracker introductie">
        <div className="stitch-login__story-image" aria-hidden="true" />
        <div className="stitch-login__story-shade" aria-hidden="true" />
        <div className="stitch-login__story-grid" aria-hidden="true" />
        <div className="stitch-login__story-content">
          <div className="stitch-login__brand stitch-login__brand--desktop">
            <span className="stitch-login__brand-mark"><TrainFront aria-hidden="true" /></span>
            <span className="stitch-login__brand-copy"><span>SpoorTracker</span><ITWorxSignature inverse /></span>
          </div>

          <div className="stitch-login__story-body">
            <div className="stitch-login__narrative">
              <h2>{tr("Live spoorinformatie, rapportage en persoonlijke ritanalyse.")}</h2>
            </div>
            <RailNetworkIllustration />
          </div>
        </div>
      </section>

      <section className="stitch-login__canvas">
        <div className="stitch-login__mobile-intro">
          <span className="stitch-login__brand-mark"><TrainFront aria-hidden="true" /></span>
          <strong>SpoorTracker</strong>
          <ITWorxSignature inverse />
          <h1>{tr("Welkom terug")}</h1>
        </div>

        <div className="stitch-login__form-wrap">
          <header className="stitch-login__heading">
            <h1 id="login-title">{tr("Welkom terug")}</h1>
            <p>{tr("Meld je aan voor je persoonlijke ritten en rapporten.")}</p>
          </header>

          <form className="stitch-login__form" onSubmit={handleSubmit}>
            {state?.reason === "auth-required" && (
              <div className="stitch-login__notice" role="status">
                {tr("Meld je aan om deze persoonlijke omgeving te openen.")}
              </div>
            )}
            {state?.reason === "admin-required" && (
              <div className="stitch-login__notice" role="status">
                {tr("Deze omgeving vereist een beheerdersaccount.")}
              </div>
            )}

            <div className="stitch-login__field">
              <label htmlFor="login-username">{tr("Gebruikersnaam")}</label>
              <span className="stitch-login__input-shell">
                <UserRound className="stitch-login__input-icon" aria-hidden="true" />
                <input
                  id="login-username"
                  name="username"
                  autoComplete="username"
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  autoCapitalize="none"
                  spellCheck={false}
                  required
                />
              </span>
            </div>

            <div className="stitch-login__field">
              <span className="stitch-login__label-row">
                <label htmlFor="login-password">{tr("Wachtwoord")}</label>
                <button type="button" aria-expanded={showRecovery} aria-controls="login-recovery" onClick={() => setShowRecovery(value => !value)}>{tr("Wachtwoord vergeten?")}</button>
              </span>
              <span className="stitch-login__input-shell">
                <LockKeyhole className="stitch-login__input-icon" aria-hidden="true" />
                <input
                  id="login-password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                />
                <button
                  className="stitch-login__password-toggle"
                  type="button"
                  onClick={() => setShowPassword((value) => !value)}
                  aria-label={showPassword ? tr("Wachtwoord verbergen") : tr("Wachtwoord tonen")}
                >
                  {showPassword ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
                </button>
              </span>
              <p id="login-recovery" className="stitch-login__notice" role="status" hidden={!showRecovery}>{tr("Vraag de beheerder van deze SpoorTracker-installatie om je wachtwoord opnieuw in te stellen.")}</p>
            </div>

            <label className="stitch-login__remember">
              <input type="checkbox" checked={remember} onChange={(event) => setRemember(event.target.checked)} />
              <span>{tr("Gebruikersnaam onthouden")}</span>
            </label>

            {error && <p className="stitch-login__error" role="alert">{error}</p>}

            <button className="stitch-login__submit" type="submit" disabled={submitting || loading} aria-label={tr("Aanmelden")} aria-busy={submitting || loading}>
              {submitting || loading ? <Loader2 className="animate-spin" aria-hidden="true" /> : <span>{tr("Aanmelden")}</span>}
              {!submitting && !loading && <ArrowRight aria-hidden="true" />}
            </button>

            <div className="stitch-login__divider"><span>{tr("of")}</span></div>

            <button className="stitch-login__guest" type="button" onClick={handleGuest}>
              <UserRoundSearch aria-hidden="true" />
              <span>{tr("Gastmodus")}</span>
            </button>
          </form>

          <p className="stitch-login__support">{tr("Als gast kun je de livekaart, het vertrekbord en de routeplanner gebruiken.")}</p>
        </div>
      </section>
    </main>
  );
}
