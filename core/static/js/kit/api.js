/** Shell API request helpers that throw Error(detail) on non-2xx responses. */

async function unwrap(res) {
  if (!res.ok) {
    const msg = res.data?.detail || `Request failed (${res.status})`;
    throw new Error(msg);
  }
  return res.data || {};
}

export async function apiGet(shell, url) {
  return unwrap(await shell.apiJson(url));
}

export async function apiPost(shell, url, body = {}) {
  return unwrap(await shell.postJson(url, body));
}

export async function apiMutate(shell, method, url, body = null) {
  const opts = { method };
  if (body !== null) {
    opts.headers = { "Content-Type": "application/json" };
    opts.body = JSON.stringify(body);
  }
  const res = await shell.apiFetch(url, opts);
  let data = {};
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) throw new Error(data?.detail || `Request failed (${res.status})`);
  return data;
}
