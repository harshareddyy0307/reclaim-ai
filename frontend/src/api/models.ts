export interface User {
  id: string;
  name: string;
  email: string;
  role: "user" | "admin";
  orgId?: string;
  orgName?: string;
  privacyConsentVersion?: string | null;
  privacyConsentAt?: string | null;
}
export interface Organization {
  id: string;
  slug: string;
  name: string;
  retentionDays: number;
  privacyPolicyVersion: string;
}
export interface VenueLocation {
  id: string;
  orgId: string;
  campus: string;
  building: string;
  deskInstructions: string;
  active: boolean;
  createdAt: string;
}
export interface PrivacyStatus {
  policyVersion: string;
  consentedVersion: string | null;
  consentedAt: string | null;
  retentionDays: number;
  orgId: string;
  orgName: string;
}
export const categories = [
  "Accessories",
  "Bags",
  "Clothing",
  "Documents",
  "Electronics",
  "Keys",
  "Other",
] as const;
export type Category = (typeof categories)[number];
export type ReportKind = "lost" | "found";
export interface EventEntry {
  label: string;
  at: string;
}
export interface PublicReport {
  id: string;
  kind: ReportKind;
  name: string;
  category: Category;
  brand: string;
  colour: string;
  description: string;
  campus: string;
  building: string;
  location: string;
  date: string;
  time: string;
  imageUrl: string | null;
  status: string;
  createdAt: string;
  timeline: EventEntry[];
}
export interface LostReport extends PublicReport {
  kind: "lost";
}
export interface FoundReport extends PublicReport {
  kind: "found";
}
export interface ImageAnalysis {
  status: "queued" | "processing" | "completed" | "failed";
  id: string;
  suggestions?: Partial<
    Pick<PublicReport, "name" | "category" | "colour" | "brand" | "description">
  >;
  message?: string;
}
export interface MatchExplanation {
  reasons: string[];
  missingEvidence: string[];
}
export interface Match {
  id: string;
  lost: LostReport;
  found: FoundReport;
  score: number;
  strength: "strong" | "potential" | "weak";
  status: string;
  createdAt: string;
  metrics: {
    image: number;
    description: number;
    location: number;
    timestamp: number;
  };
  explanation: MatchExplanation;
}
export interface VerificationQuestion {
  id: string;
  prompt: string;
}
export type ClaimStatus =
  | "pending"
  | "needs_more_info"
  | "submitted"
  | "under_review"
  | "approved"
  | "rejected";
export interface OwnershipClaim {
  id: string;
  matchId: string;
  itemName: string;
  status: ClaimStatus;
  questions: VerificationQuestion[];
  attemptCount?: number;
  maxAttempts?: number;
  adaptiveNotice?: string | null;
  updatedAt: string;
}
export interface Notification {
  id: string;
  kind: "match" | "verification" | "recovery";
  title: string;
  body: string;
  reportId: string;
  at: string;
  read: boolean;
}
export const recoverySteps = [
  "Report submitted",
  "Match identified",
  "Verification submitted",
  "Claim approved",
  "Handover ready",
  "Item returned",
] as const;
export interface Recovery {
  id: string;
  itemName: string;
  collectionStatus: string;
  events: EventEntry[];
  handover?: {
    instructions: string;
    code: string;
    qrPayload?: string | null;
    expiresAt: string;
  };
}
export const agentNames = [
  "Intake Agent",
  "Vision Intelligence Agent",
  "Matching Detective Agent",
  "Ownership Verification Agent",
  "Fraud Detection Agent",
  "Notification Agent",
  "Recovery Coordination Agent",
] as const;
export interface AgentExecution {
  id: string;
  agent: (typeof agentNames)[number];
  workflowId: string;
  status: "queued" | "running" | "succeeded" | "failed";
  task: string;
  startedAt: string;
  durationMs: number | null;
  retryStatus: string;
  progress: number;
}
export interface DashboardStatistics {
  activeReports: number;
  potentialMatches: number;
  pendingVerification: number;
  recoveredItems: number;
}
export interface Dashboard {
  statistics: DashboardStatistics;
  activity: EventEntry[];
  notifications: Notification[];
  reports: PublicReport[];
}
export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
}
export interface AdminRecord {
  id: string;
  title: string;
  category: string;
  status: string;
  updatedAt: string;
  actions: { id: string; label: string }[];
}
export interface AdminDetail extends AdminRecord {
  summary: string;
  details: { label: string; value: string }[];
  history: EventEntry[];
}
export interface LocationHeatmapCell {
  campus: string;
  building: string;
  totalReports: number;
  lostCount: number;
  foundCount: number;
  returnedCount: number;
}
export interface AdminStatistics {
  reports: number;
  openClaims: number;
  awaitingRecovery: number;
  disputes: number;
  byCategory: { label: string; count: number }[];
  recoveryRatePercent?: number;
  avgRecoveryHours?: number | null;
  matchAcceptanceRatePercent?: number;
  avgAgentProcessingMs?: number | null;
  locationHeatmap?: LocationHeatmapCell[];
}
export interface DetectiveResponse {
  draft: Record<string, string>;
  missingFields: string[];
  followUpQuestions: string[];
  resolvedDateNote: string;
  aiStatus: string;
  degraded: boolean;
  degradedReason: string;
  requiresConfirmation: boolean;
}
export interface FeedbackIntelligenceReport {
  orgId: string;
  liveOutcomes: {
    totalMatches: number;
    confirmedMatches: number;
    rejectedMatches: number;
    approvedClaims: number;
    rejectedClaims: number;
    measuredPrecision: number | null;
    sufficientGroundTruth: boolean;
  };
  syntheticDatasetLimitations: string;
  presetComparisons: {
    preset: string;
    weights: Record<string, number>;
    precision: number;
    recall: number;
    f1: number;
    confusionMatrix: { tp: number; fp: number; fn: number; tn: number };
  }[];
  recommendations: string[];
  autoModifyBlocked: boolean;
}
export interface QualityCentreReport {
  generatedAt: string;
  snapshotCapturedAt: string | null;
  snapshotAvailable: boolean;
  environment: string;
  configuration: {
    storageBackend: string;
    mediaBackend: string;
    authMode: string;
    geminiConfigured: boolean;
    geminiModel: string;
    multiOrgEnabled: boolean;
    languagesSupported: string[];
    dbHealthy: boolean;
  };
  pillars: {
    id: string;
    title: string;
    status: string;
    metrics: Record<string, unknown>;
  }[];
  unverifiedPaths: string[];
}
export interface Settings {
  matchAlerts: boolean;
  recoveryAlerts: boolean;
}
