import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.tsx";
import "./globals.css";
import "./styles/stitch-transplant.css";
import { safeRemoveLocalStorage } from "./lib/storage";

safeRemoveLocalStorage('train-store');


const serviceWorkerUpdateKeys = new Set<string>();

function notifyServiceWorkerUpdate(cacheKey = 'unknown', previousCaches: string[] = []) {
  if (typeof window === 'undefined') return;
  const safeCacheKey = String(cacheKey || 'unknown');
  const safePreviousCaches = previousCaches.map((item) => String(item || '').trim()).filter(Boolean).slice(0, 10);
  const eventKey = `${safeCacheKey}:${safePreviousCaches.join('|')}`;
  if (serviceWorkerUpdateKeys.has(eventKey)) return;
  serviceWorkerUpdateKeys.add(eventKey);
  const event = new CustomEvent('spoortracker:service-worker-updated', { detail: { cache: safeCacheKey, previousCaches: safePreviousCaches } });
  window.dispatchEvent(event);
}

const rootElement = document.getElementById("root");

if (!rootElement) {
  throw new Error("SpoorTracker root element ontbreekt in index.html");
}

createRoot(rootElement).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);

if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  navigator.serviceWorker.addEventListener('message', (event) => {
    const message = event.data;
    if (message?.type === 'SW_UPDATED') notifyServiceWorkerUpdate(message.cache || 'message', Array.isArray(message.previousCaches) ? message.previousCaches : []);
  });

  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').then((registration) => {
      registration.addEventListener('updatefound', () => {
        const installing = registration.installing;
        installing?.addEventListener('statechange', () => {
          // De service worker zelf stuurt pas een update-event na activatie en
          // alleen wanneer er oudere SpoorTracker-caches bestonden. Daardoor
          // vermijden we dubbele of valse update-toasts bij eerste installatie.
        });
      });
      if (registration.waiting && navigator.serviceWorker.controller) registration.waiting.postMessage({ type: 'SKIP_WAITING' });
    }).catch(() => {
      // PWA caching is optional; the web app must remain usable without it.
    });
  });
}
