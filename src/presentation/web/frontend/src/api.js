async function call(method, path, body) {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: 'same-origin',
  });
  const data = response.status === 204 ? null : await response.json();
  if (!response.ok) {
    const error = new Error((data && data.error) || `HTTP ${response.status}`);
    error.fieldErrors = data?.field_errors || {};
    error.status = response.status;
    throw error;
  }
  return data;
}
export const api = {
  get: (path) => call('GET', path),
  post: (path, body = {}) => call('POST', path, body),
  put: (path, body) => call('PUT', path, body),
  delete: (path) => call('DELETE', path),
};
export function streamRun(runId, onEvent, onConnectionChange = () => {}) {
  const source = new EventSource(`/api/apply/${encodeURIComponent(runId)}/events`);
  source.onopen = () => onConnectionChange('connected');
  source.onerror = () => onConnectionChange('reconnecting');
  source.onmessage = (message) => {
    const payload = JSON.parse(message.data);
    onEvent(payload);
    if (payload.type === 'done') source.close();
  };
  return () => source.close();
}
