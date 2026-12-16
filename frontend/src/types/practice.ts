// API shapes come from the generated OpenAPI types (`make api-types`). The report body
// is stored JSON, so its shape is described here by hand (backend/app/services/report.py).
import type { components } from "./generated";

type S = components["schemas"];
export type SessionView = S["SessionView"];
export type TurnView = S["TurnView"];
export type AttemptView = S["AttemptView"];
export type QuickFeedback = S["QuickFeedbackView"];
export type QuestionView = S["QuestionView"];
export type MetricsView = S["MetricsView"];
export type ModeView = S["ModeView"];
export type HistoryPage = S["HistoryPage"];
export type HistoryItem = S["HistoryItem"];
export type SessionReport = S["SessionReport"];
export type ReportTurn = S["ReportTurn"];
export type CriteriaGroup = S["CriteriaGroup"];
export type TurnComparison = S["TurnComparison"];
export type ComparisonAttempt = S["ComparisonAttempt"];
export type SettingsView = S["SettingsView"];
export type SettingsUpdate = S["SettingsUpdate"];
export type Deleted = S["Deleted"];
export type Purged = S["Purged"];
export type PresentationSetup = S["PresentationSetup"];
export type DomainView = S["DomainView"];
export type UserTopicView = S["UserTopicView"];
export type UserQuestionView = S["UserQuestionView"];
export type TopicCreate = S["TopicCreate"];
export type QuestionCreate = S["QuestionCreate"];
export type ProfileView = S["ProfileView"];
export type FactView = S["FactView"];
export type StoryView = S["StoryView"];
export type StoryWrite = S["StoryWrite"];
export type PlanSummary = S["PlanSummary"];
export type PlanView = S["PlanView"];
export type CompetencyView = S["CompetencyView"];
export type SourceView = S["SourceView"];
export type SourceDetail = S["SourceDetail"];
export type ChunkView = S["ChunkView"];
export type SearchResults = S["SearchResults"];
export type SearchHit = S["SearchHit"];
export type SourceDeleted = S["SourceDeleted"];
export type ProgressView = S["ProgressView"];
export type ProgressSeries = S["ProgressSeries"];
export type SeriesPoint = S["SeriesPoint"];
export type CriterionGroup = S["CriterionGroup"];
export type RecurringGap = S["RecurringGap"];
export type DomainProgress = S["DomainProgress"];
export type BaselineView = S["BaselineView"];
export type GoalView = S["GoalView"];
export type GoalWrite = S["GoalWrite"];
export type DailyPlanView = S["DailyPlanView"];
export type PlanItemView = S["PlanItemView"];

export interface Segment {
  id: string;
  start_ms: number | null;
  end_ms: number | null;
  text: string;
  edited: boolean;
}

export interface Metric {
  id: string;
  label: string;
  value: number | null;
  unit: string;
  formula: string;
  reason: string | null;
}

export interface EvidenceItem {
  id: string | null;
  kind: "transcript" | "metric";
  segment_id: string | null;
  quote: string | null;
  start_ms: number | null;
  end_ms: number | null;
  edited: boolean;
  metric_id: string | null;
  metric_value: number | null;
}

export interface ReportCriterion {
  id: string;
  name: string;
  weight: number;
  judge: string;
  required: boolean;
  applicable: boolean;
  status: string;
  score: number | null;
  note: string | null;
  rationale: string;
  missing: string[];
  action: string;
  evidence: EvidenceItem[];
  rejected_evidence: number;
  score_rejected: boolean;
}

/** What a verdict rests on: an excerpt of one of your sources, or an entry of the answer key. */
export interface Basis {
  kind: "source" | "answer_key";
  ref: string;
  quote: string | null;
  source_id: string | null;
  chunk_id: string | null;
  title: string | null;
  category: string | null;
  where: string;
  ordinal: number | null;
}

export interface ClaimCheck {
  claim: string;
  verdict: "supported" | "contradicted" | "unverified";
  judge_verdict: string;
  explanation: string;
  downgraded_reason: string | null;
  evidence: EvidenceItem;
  basis: Basis | null;
}

export interface ReportSource {
  ref: string;
  source_id: string;
  chunk_id: string;
  title: string;
  category: string;
  locator: { page?: number | null; heading?: string | null; ordinal?: number | null };
}

export interface Report {
  is_fixture: boolean;
  input_mode: "voice" | "text";
  rubric: { id: string; version: string; status: string };
  question: { text: string; objectives: string[]; answer_key_status: string | null };
  score: {
    published: boolean;
    final: number | null;
    raw: number | null;
    coverage: number | null;
    cap_applied: boolean;
    cap_reason: string | null;
    band: string | null;
    readiness: string | null;
    withheld_reasons: string[];
    assessed_count: number;
    applicable_count: number;
  };
  criteria: ReportCriterion[];
  critical_errors: {
    criterion_id: string;
    claim: string;
    explanation: string;
    confirmed: boolean;
    provisional_reason: string | null;
    evidence: EvidenceItem;
    source?: Basis | null;
  }[];
  // Reports written before milestone 2b have neither of these.
  claim_checks?: ClaimCheck[];
  sources?: ReportSource[];
  coach: {
    headline: string;
    strengths: { criterion_id: string; text: string }[];
    priorities: { criterion_id: string; issue: string; why_it_matters: string; next_step: string }[];
    drill: { title: string; instructions: string; minutes: number };
    stronger_answer_outline: string[];
  } | null;
  notes: string[];
}

export const BUSY = new Set(["UPLOADED", "PROCESSING", "EVALUATING"]);

// Milestone 3: rubric studio, scoring history, calibration and maintenance.
export type RubricSummary = S["RubricSummary"];
export type RubricVersionSummary = S["VersionSummary"];
export type RubricVersionView = S["RubricVersionView"];
export type RubricDefinition = S["RubricDefinition"];
export type RubricCriterion = S["Criterion"];
export type ScoringHistory = S["ScoringHistory"];
export type RunSummary = S["RunSummary"];
export type DisputeView = S["DisputeView"];
export type CalibrationOverview = S["CalibrationOverview"];
export type CalibrationRun = S["RunView"];
export type CalibrationPlan = S["RunPlan"];
export type BackupList = S["BackupList"];
export type CleanupResult = S["CleanupResult"];
export type UsageSummary = S["UsageSummary"];
export type AuditPage = S["AuditPage"];
export type RoleLevelView = S["RoleLevelView"];
export type DrillOptions = S["DrillOptions"];
export type DrillView = S["DrillView"];
export type DrillRound = S["RoundView"];
export type DrillSummary = S["DrillSummary"];
export type PromptView = S["PromptView"];
