"""Canonical Pydantic schemas matching frontend models.ts and API_CONTRACT.md."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Category = Literal[
    "Accessories",
    "Bags",
    "Clothing",
    "Documents",
    "Electronics",
    "Keys",
    "Other",
]

VALID_CATEGORIES: tuple[str, ...] = (
    "Accessories",
    "Bags",
    "Clothing",
    "Documents",
    "Electronics",
    "Keys",
    "Other",
)

ReportKind = Literal["lost", "found"]
ClaimStatus = Literal["pending", "needs_more_info", "submitted", "under_review", "approved", "rejected"]
AnalysisStatus = Literal["queued", "processing", "completed", "failed"]
MatchStrength = Literal["strong", "potential", "weak"]
NotificationKind = Literal["match", "verification", "recovery"]
ExecutionStatus = Literal["queued", "running", "succeeded", "failed"]

RECOVERY_STEPS: tuple[str, ...] = (
    "Report submitted",
    "Match identified",
    "Verification submitted",
    "Claim approved",
    "Handover ready",
    "Item returned",
)

AGENT_NAMES: tuple[str, ...] = (
    "Intake Agent",
    "Vision Intelligence Agent",
    "Matching Detective Agent",
    "Ownership Verification Agent",
    "Fraud Detection Agent",
    "Notification Agent",
    "Recovery Coordination Agent",
)


class ApiErrorDetail(BaseModel):
    code: str
    message: str


class ApiErrorEnvelope(BaseModel):
    error: ApiErrorDetail


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    role: Literal["user", "admin"]
    orgId: str = "org-default"
    orgName: str = "ReclaimAI Campus"
    privacyConsentVersion: Optional[str] = None
    privacyConsentAt: Optional[str] = None


class OrganizationOut(BaseModel):
    id: str
    slug: str
    name: str
    retentionDays: int
    privacyPolicyVersion: str


class VenueLocationOut(BaseModel):
    id: str
    orgId: str
    campus: str
    building: str
    deskInstructions: str
    active: bool
    createdAt: str


class CreateLocationRequest(BaseModel):
    campus: str = Field(min_length=2, max_length=140)
    building: str = Field(default="", max_length=140)
    deskInstructions: str = Field(default="", max_length=300)


class UpdateLocationRequest(BaseModel):
    campus: Optional[str] = Field(default=None, min_length=2, max_length=140)
    building: Optional[str] = Field(default=None, max_length=140)
    deskInstructions: Optional[str] = Field(default=None, max_length=300)
    active: Optional[bool] = None


class UpdateOrganizationRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=140)
    retentionDays: Optional[int] = Field(default=None, ge=7, le=3650)


class PrivacyStatusOut(BaseModel):
    policyVersion: str
    consentedVersion: Optional[str] = None
    consentedAt: Optional[str] = None
    retentionDays: int
    orgId: str
    orgName: str


class ConsentRequest(BaseModel):
    accepted: bool
    version: str = Field(min_length=1, max_length=32)


class DeleteAccountRequest(BaseModel):
    confirmation: str = Field(min_length=1, max_length=32)
    password: Optional[str] = Field(default=None, max_length=200)


class RetentionSweepOut(BaseModel):
    orgId: str
    purgedSessions: int
    archivedReports: int
    scrubbedMedia: int
    purgedNotifications: int
    purgedAiCache: int
    ranAt: str


class MetricsOut(BaseModel):
    requestsTotal: int
    errors4xx: int
    errors5xx: int
    avgLatencyMs: float
    aiCallsToday: int
    aiCacheHits: int
    aiFailures: int
    fraudFlaggedTotal: int
    retentionSweepsTotal: int
    dbOk: bool
    mediaOk: bool


class EventEntry(BaseModel):
    label: str
    at: str


class PublicReportOut(BaseModel):
    id: str
    kind: ReportKind
    name: str
    category: Category
    brand: str
    colour: str
    description: str
    campus: str
    building: str
    location: str
    date: str
    time: str
    imageUrl: Optional[str] = None
    status: str
    createdAt: str
    timeline: list[EventEntry] = Field(default_factory=list)


class ImageSuggestions(BaseModel):
    name: Optional[str] = None
    category: Optional[Category] = None
    colour: Optional[str] = None
    brand: Optional[str] = None
    description: Optional[str] = None


class ImageAnalysisOut(BaseModel):
    id: str
    status: AnalysisStatus
    suggestions: Optional[ImageSuggestions] = None
    message: Optional[str] = None


class MatchMetrics(BaseModel):
    image: float = Field(ge=0, le=100)
    description: float = Field(ge=0, le=100)
    location: float = Field(ge=0, le=100)
    timestamp: float = Field(ge=0, le=100)


class MatchExplanation(BaseModel):
    reasons: list[str]
    missingEvidence: list[str]


class MatchOut(BaseModel):
    id: str
    lost: PublicReportOut
    found: PublicReportOut
    score: float = Field(ge=0, le=100)
    strength: MatchStrength
    status: str
    createdAt: str
    metrics: MatchMetrics
    explanation: MatchExplanation


class VerificationQuestionOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    prompt: str


class OwnershipClaimOut(BaseModel):
    id: str
    matchId: str
    itemName: str
    status: ClaimStatus
    questions: list[VerificationQuestionOut] = Field(default_factory=list)
    attemptCount: int = 0
    maxAttempts: int = 3
    adaptiveNotice: Optional[str] = None
    updatedAt: str


class NotificationOut(BaseModel):
    id: str
    kind: NotificationKind
    title: str
    body: str
    reportId: str
    at: str
    read: bool


class HandoverOut(BaseModel):
    instructions: str
    code: str
    qrPayload: Optional[str] = None
    expiresAt: str


class RecoveryOut(BaseModel):
    id: str
    itemName: str
    collectionStatus: str
    events: list[EventEntry] = Field(default_factory=list)
    handover: Optional[HandoverOut] = None


class AgentExecutionOut(BaseModel):
    id: str
    agent: str
    workflowId: str
    status: ExecutionStatus
    task: str
    startedAt: str
    durationMs: Optional[int] = None
    retryStatus: str
    progress: int = Field(ge=0, le=100)


class AgentSummaryItem(BaseModel):
    name: str
    status: str
    task: str
    successful: int
    failed: int


class AgentSummaryOut(BaseModel):
    workflowIds: list[str]
    agents: list[AgentSummaryItem]
    progress: Optional[int] = None


class DashboardStatistics(BaseModel):
    activeReports: int
    potentialMatches: int
    pendingVerification: int
    recoveredItems: int


class DashboardOut(BaseModel):
    statistics: DashboardStatistics
    activity: list[EventEntry]
    notifications: list[NotificationOut]
    reports: list[PublicReportOut]


class SettingsModel(BaseModel):
    matchAlerts: bool
    recoveryAlerts: bool


class PageOut(BaseModel):
    items: list
    total: int
    page: int
    pageSize: int


class AdminActionItem(BaseModel):
    id: str
    label: str


class AdminRecordOut(BaseModel):
    id: str
    title: str
    category: str
    status: str
    updatedAt: str
    actions: list[AdminActionItem] = Field(default_factory=list)


class AdminDetailField(BaseModel):
    label: str
    value: str


class AdminDetailOut(AdminRecordOut):
    summary: str
    details: list[AdminDetailField]
    history: list[EventEntry]


class CategoryCount(BaseModel):
    label: str
    count: int


class LocationHeatmapCell(BaseModel):
    campus: str
    building: str
    totalReports: int
    lostCount: int
    foundCount: int
    returnedCount: int


class AdminStatisticsOut(BaseModel):
    reports: int
    openClaims: int
    awaitingRecovery: int
    disputes: int
    byCategory: list[CategoryCount]
    recoveryRatePercent: float = 0.0
    avgRecoveryHours: Optional[float] = None
    matchAcceptanceRatePercent: float = 0.0
    avgAgentProcessingMs: Optional[int] = None
    locationHeatmap: list[LocationHeatmapCell] = Field(default_factory=list)


class DetectiveAssistRequest(BaseModel):
    kind: ReportKind = "lost"
    message: str = Field(min_length=2, max_length=2000)
    language: Literal["en", "te", "hi", "auto"] = "auto"
    timezone: str = Field(default="UTC", max_length=64)
    timezoneConfirmed: bool = True
    currentDraft: dict[str, str] = Field(default_factory=dict)


class MatchFeedbackRequest(BaseModel):
    outcome: Literal["confirmed", "rejected"]
    note: Optional[str] = Field(default=None, max_length=300)


# --- Request payloads ---

class CreateClaimRequest(BaseModel):
    matchId: str = Field(min_length=1, max_length=128)


class MarkReadRequest(BaseModel):
    read: bool


class AdminActionRequest(BaseModel):
    action: str = Field(min_length=1, max_length=64)
    expectedUpdatedAt: str = Field(min_length=1, max_length=64)
    code: Optional[str] = Field(default=None, max_length=64)
    note: Optional[str] = Field(default=None, max_length=500)


class RedeemHandoverRequest(BaseModel):
    code: str = Field(min_length=4, max_length=64)
    expectedUpdatedAt: Optional[str] = Field(default=None, max_length=64)


class LocalLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=140)
    password: str = Field(min_length=1, max_length=200)
    returnTo: str = "/app"


class FirebaseSessionRequest(BaseModel):
    idToken: str = Field(min_length=10, max_length=8192)
    returnTo: str = "/app"


# --- Strict Gemini structured output schemas ---

class GeminiVisionSchema(BaseModel):
    """Strict schema validated on Gemini Vision responses."""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=120)
    category: Category
    colour: str = Field(min_length=1, max_length=80)
    brand: str = Field(default="Unspecified", max_length=80)
    description: str = Field(min_length=5, max_length=500)
    visual_tags: list[str] = Field(default_factory=list, max_length=12)
    confidence_notes: str = Field(default="", max_length=300)


class GeminiQuestionItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1, max_length=32)
    prompt: str = Field(min_length=8, max_length=280)


class GeminiVerificationQuestionsSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    questions: list[GeminiQuestionItem] = Field(
        min_length=2, max_length=4
    )


class GeminiClaimEvaluationSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")
    recommendation: Literal["likely_owner", "needs_review", "suspicious"]
    confidence: int = Field(ge=0, le=100)
    summary: str = Field(min_length=5, max_length=500)
    flags: list[str] = Field(default_factory=list, max_length=8)
