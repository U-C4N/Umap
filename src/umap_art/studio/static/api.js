let token = sessionStorage.getItem('umap-studio-token') || '';

export class ApiError extends Error {
  constructor(error, status) {
    super(error.message || error.code || 'Request failed');
    this.name = 'ApiError'; this.code = error.code; this.details = error.details; this.status = status;
  }
}

export async function request(path, options = {}) {
  const method = options.method || 'GET';
  const headers = new Headers(options.headers || {});
  if (method !== 'GET' && token) headers.set('X-Studio-Token', token);
  let body = options.body;
  if (body !== undefined && !(body instanceof Blob) && !(body instanceof ArrayBuffer)) {
    headers.set('Content-Type', 'application/json'); body = JSON.stringify(body);
  }
  const response = await fetch(path, { ...options, method, headers, body, credentials: 'same-origin' });
  const data = response.status === 204 ? {} : await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(data.error || { message: `HTTP ${response.status}` }, response.status);
  return data;
}

export async function bootstrap() {
  const fragment = location.hash.slice(1);
  if (fragment) {
    token = fragment.startsWith('token=') ? new URLSearchParams(fragment).get('token') : decodeURIComponent(fragment);
    // Remove the one-time secret before any navigation or resource links are made.
    history.replaceState(null, '', location.pathname + location.search);
    const session = await request('/api/session', { method: 'POST', headers: { 'X-Studio-Token': token } });
    token = session.token || token;
  } else {
    const session = await request('/api/session'); token = session.token || token;
  }
  sessionStorage.setItem('umap-studio-token', token);
}

export function mutate(path, body, method = 'POST') { return request(path, { method, body }); }
export function requestId() { return crypto.randomUUID(); }
export function artifactUrl(id, download = false) { return `/api/artifacts/${encodeURIComponent(id)}/content${download ? '?download=1' : ''}`; }
export async function upload(file, kind, name = file.name) {
  return request(`/api/uploads?kind=${encodeURIComponent(kind)}&name=${encodeURIComponent(name)}`, { method: 'POST', body: file });
}
