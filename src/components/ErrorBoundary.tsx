import React, { Component, ErrorInfo, ReactNode } from 'react';
import { Button } from '@/components/ui/button';
import { AlertTriangle, ClipboardCopy, Home, RotateCw } from 'lucide-react';
import { toast } from 'sonner';
import { isDynamicImportError, recoverFromDynamicImportError } from '@/lib/lazy-route';
import { tr } from "@/lib/phrases";
import { StatusBadge, Surface } from '@/components/platform/primitives';

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
  resetKey?: string;
}

interface State {
  hasError: boolean;
  error?: Error;
  errorInfo?: ErrorInfo;
}

class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    if (import.meta.env.DEV) console.error('[ErrorBoundary]', error, errorInfo);
    this.setState({ errorInfo });
    if (isDynamicImportError(error)) {
      void recoverFromDynamicImportError(error).catch(() => undefined);
    }
    if (import.meta.env.PROD) {
      // Example: Sentry.captureException(error, { extra: errorInfo });
    }
  }

  componentDidUpdate(previousProps: Props, previousState: State) {
    if (previousState.hasError && previousProps.resetKey !== this.props.resetKey) {
      this.handleRetry();
    }
  }

  handleRetry = () => {
    this.setState({ hasError: false, error: undefined, errorInfo: undefined });
  };

  handleHome = () => {
    window.history.pushState({}, '', '/');
    window.dispatchEvent(new PopStateEvent('popstate'));
    this.handleRetry();
  };

  handleCopy = async () => {
    const details = [
      this.state.error?.name,
      this.state.error?.message,
      this.state.error?.stack,
      this.state.errorInfo?.componentStack,
    ].filter(Boolean).join('\n\n');

    try {
      await navigator.clipboard.writeText(details || tr('Geen foutdetails beschikbaar.'));
      toast.success(tr('Foutdetails gekopieerd'));
    } catch {
      toast.error('Kopiëren niet gelukt');
    }
  };

  render() {
    if (this.state.hasError) {
      if (this.props.fallback) return this.props.fallback;
      const isStaleChunk = isDynamicImportError(this.state.error);
      return (
        <div className="spoor-page" role="alert" aria-live="assertive">
          <div className="spoor-page-inner flex min-h-[min(34rem,calc(100dvh-8rem))] items-center justify-center">
            <Surface className="w-full max-w-xl border-danger/25 p-5 text-center sm:p-7">
              <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-rose-50 text-rose-500 ring-1 ring-rose-100 dark:bg-rose-950/40 dark:ring-rose-900/60">
                <AlertTriangle size={30} aria-hidden="true" />
              </div>
              <StatusBadge tone="danger">{isStaleChunk ? 'Update nodig' : tr('Runtime fout')}</StatusBadge>
              <h2 className="mt-3 text-2xl font-black text-foreground">{isStaleChunk ? tr('SpoorTracker is bijgewerkt') : tr('Deze pagina liep vast')}</h2>
              <p className="mx-auto mt-2 max-w-md text-sm font-semibold leading-6 text-muted-foreground">
                {isStaleChunk
                  ? tr('Je browser had nog een oude pagina open. We laden automatisch de nieuwste versie; lukt dat niet meteen, herlaad dan handmatig.')
                  : tr('Probeer de pagina opnieuw te renderen. Als het blijft gebeuren, kopieer de foutdetails zodat de oorzaak sneller gevonden kan worden.')}
              </p>
              {this.state.error?.message && (
                <pre className="mt-4 max-h-28 overflow-auto rounded-lg bg-surface-inverse p-3 text-left text-xs text-surface-inverse-foreground">
                  {this.state.error.message}
                </pre>
              )}
              <div className="mt-5 grid gap-2 sm:grid-cols-3">
                <Button variant="outline" onClick={this.handleHome} className="gap-2">
                  <Home size={16} /> Home
                </Button>
                <Button variant="outline" onClick={this.handleCopy} className="gap-2">
                  <ClipboardCopy size={16} /> Kopieer fout
                </Button>
                <Button onClick={this.handleRetry} className="gap-2">
                  <RotateCw size={16} />{tr("Opnieuw proberen")}</Button>
              </div>
            </Surface>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export { ErrorBoundary };
