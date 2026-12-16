import { vi } from "vitest";

export interface Call {
  method: string;
  path: string; // without the /api/v1 prefix, including the query string
  body: unknown;
  headers: Record<string, string>;
}

type Handler = (call: Call) => unknown;

/**
 * Replace `fetch` with a table of handlers keyed by "METHOD /path" (query string
 * ignored when matching). Unknown routes answer 404 in the API's error shape.
 */
export function mockApi(routes: Record<string, unknown>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const path = url.replace("/api/v1", "");
      const call: Call = {
        method,
        path,
        body: typeof init?.body === "string" ? JSON.parse(init.body) : init?.body,
        headers: (init?.headers ?? {}) as Record<string, string>,
      };
      calls.push(call);
      const key = `${method} ${path.split("?")[0]}`;
      if (key === "GET /local-token") return new Response(JSON.stringify({ token: "tok" }), { status: 200 });
      if (!(key in routes)) {
        return new Response(
          JSON.stringify({ code: "not_found", message: "Not found.", retryable: false, request_id: null }),
          { status: 404 },
        );
      }
      const route = routes[key];
      const body = typeof route === "function" ? (route as Handler)(call) : route;
      if (body instanceof Response) return body;
      return new Response(JSON.stringify(body), { status: 200 });
    }),
  );
  return calls;
}

export function apiError(status: number, code: string, message: string): Response {
  return new Response(JSON.stringify({ code, message, retryable: false, request_id: null }), { status });
}
