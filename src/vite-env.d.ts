/// <reference types="vite/client" />

// Legacy backend payloads are normalized at runtime throughout the app.
// Keep this alias explicit so future typing work has one searchable marker.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type UnsafeBackendPayload = any;
