// Same-origin API client. Mutating calls carry the per-install local token
// (spec section 11); the token is fetched once from the same origin.

export interface ApiErrorBody {
  code: string;
  message: string;
  retryable: boolean;
  request_id: string | null;
  details?: unknown;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public body: ApiErrorBody,
  ) {
    super(body.message);
  }
}

let tokenPromise: Promise<string> | null = null;

async function localToken(): Promise<string> {
  tokenPromise ??= fetch("/api/v1/local-token")
    .then((r) => r.json() as Promise<{ token: string }>)
    .then((b) => b.token);
  return tokenPromise;
}

async function handle<T>(r: Response): Promise<T> {
  if (!r.ok) {
    const body = (await r.json().catch(() => null)) as ApiErrorBody | null;
    throw new ApiError(
      r.status,
      body ?? { code: "http_error", message: `HTTP ${r.status}`, retryable: r.status >= 500, request_id: null },
    );
  }
  return (await r.json()) as T;
}

export async function apiGet<T>(path: string): Promise<T> {
  return handle<T>(await fetch(`/api/v1${path}`));
}

export async function apiPost<T>(path: string, body: unknown = {}): Promise<T> {
  const token = await localToken();
  return handle<T>(
    await fetch(`/api/v1${path}`, {
      method: "POST",
      headers: { "content-type": "application/json", "x-articulaite-token": token },
      body: JSON.stringify(body),
    }),
  );
}

export async function apiPut<T>(path: string, body: unknown): Promise<T> {
  const token = await localToken();
  return handle<T>(
    await fetch(`/api/v1${path}`, {
      method: "PUT",
      headers: { "content-type": "application/json", "x-articulaite-token": token },
      body: JSON.stringify(body),
    }),
  );
}

export async function apiPatch<T>(path: string, body: unknown): Promise<T> {
  const token = await localToken();
  return handle<T>(
    await fetch(`/api/v1${path}`, {
      method: "PATCH",
      headers: { "content-type": "application/json", "x-articulaite-token": token },
      body: JSON.stringify(body),
    }),
  );
}

export async function apiDelete<T>(path: string): Promise<T> {
  const token = await localToken();
  return handle<T>(await fetch(`/api/v1${path}`, { method: "DELETE", headers: { "x-articulaite-token": token } }));
}

/** Upload a file as the raw request body (no multipart). Recordings pass an idempotency key. */
export async function apiUpload<T>(path: string, blob: Blob, idempotencyKey?: string): Promise<T> {
  const token = await localToken();
  const headers: Record<string, string> = {
    "content-type": blob.type || "application/octet-stream",
    "x-articulaite-token": token,
  };
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  return handle<T>(await fetch(`/api/v1${path}`, { method: "POST", headers, body: blob }));
}
