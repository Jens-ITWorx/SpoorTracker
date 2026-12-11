import 'leaflet/dist/leaflet.css';
import Leaflet from 'leaflet';

/**
 * Leaflet is shipped with SpoorTracker instead of injected from a third-party
 * CDN. Vite still isolates it in the dedicated map-vendor chunk, while a
 * static import avoids the UMD interop mismatch seen in development mode.
 */
export async function loadLeaflet() {
  return Leaflet;
}
