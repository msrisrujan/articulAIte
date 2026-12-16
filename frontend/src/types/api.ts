// Health and the smoke test return free-form JSON, so their shapes are described by hand.
// Everything else comes from the generated OpenAPI types (see types/practice.ts).

export type CheckStatus = "ok" | "warn" | "fail" | "not_configured";

export interface HealthCheck {
  name: string;
  status: CheckStatus;
  detail: string;
  data: Record<string, unknown>;
}

export interface Health {
  status: "ok" | "warn" | "fail";
  gateway_mode: "mock" | "sdk" | "api";
  versions: { sdk: string | null; cli: string | null };
  checks: HealthCheck[];
}

export interface SmokeResult {
  outcome: string;
  is_fixture: boolean;
  answer: { answer: string; status: string } | null;
  tool_attempts: string[];
  usage_warning: boolean;
}
