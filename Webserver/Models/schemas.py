"""Pydantic schemas and event dataclasses for HarnessAgents Webserver."""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: Optional[str] = None
    prompt: Optional[str] = None
    query: Optional[str] = None
    sessionId: Optional[str] = None
    model: Optional[str] = None
    activeWorkspace: Optional[str] = None
    activeCodeFile: Optional[str] = None

    def get_text(self) -> str:
        return (self.message or self.prompt or self.query or "").strip()


class ApprovalRequest(BaseModel):
    actionId: str
    decision: bool
    alwaysAllow: Optional[bool] = False
    answer: Optional[str] = None


class SessionCreateRequest(BaseModel):
    sessionId: Optional[str] = None
    title: Optional[str] = "New Hyperflow Task"
    model: Optional[str] = None


class HistorySaveRequest(BaseModel):
    messages: List[Dict[str, Any]]
    title: Optional[str] = None


class BrowserSelectorResolveRequest(BaseModel):
    query: str
    snapshot: Dict[str, Any]
    model: Optional[str] = None


class BrowserHealRequest(BaseModel):
    failedStep: Dict[str, Any]
    error: str = ""
    fingerprint: Optional[Dict[str, Any]] = None
    snapshot: Dict[str, Any]
    model: Optional[str] = None


class BrowserExploreStepRequest(BaseModel):
    goal: str
    history: List[Dict[str, Any]] = []
    snapshot: Dict[str, Any]
    model: Optional[str] = None


class SkillFindRequest(BaseModel):
    query: str = ""
    includeRemote: bool = True
    owner: str = ""


class SkillInstallRequest(BaseModel):
    source: str
    skillName: str = ""


class AdaptRunRequest(BaseModel):
    mode: str = "parallel"
    k: int = 1
    maxTasks: int = 1
    autoPromote: bool = False
    task: str = ""


class AdaptPromoteRequest(BaseModel):
    candidateDir: str
    reason: str = ""
    notes: str = ""


class AdaptRollbackRequest(BaseModel):
    version: Optional[str] = None


class RuntimeConfigUpdateRequest(BaseModel):
    updates: Dict[str, Any] = {}
    scope: str = "global"


class RosterUpdateRequest(BaseModel):
    roster: Dict[str, Dict[str, Any]] = {}
    scope: str = "global"


@dataclass
class AgentEvent:
    type: str
    data: Dict[str, Any]
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class HitlAction:
    id: str
    type: str
    title: str
    file_path: str
    status: str = "pending"
    diff_preview: str = ""
    command: str = ""
    risk: str = "WORKSPACE_WRITE"
    arguments: Dict[str, Any] = field(default_factory=dict)
    description: str = ""
    mode: str = "permission"
    question: str = ""
    options: List[str] = field(default_factory=list)
    tool_name: str = ""
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class FinanceChatRequest(BaseModel):
    message: str
    conversationId: Optional[str] = None
    model: Optional[str] = None
    # "voice": the reply is spoken aloud, so the agent answers briefly and leaves details on screen.
    channel: Optional[str] = None
    language: Optional[str] = None
    # Run controls chosen in the chat (thinking, flow, internet, browser, accuracy, knowledge relevance); validated server-side.
    controls: Optional[Dict[str, Any]] = None


class FinanceHitlAnswerRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=4000)


class FinanceThreadCreateRequest(BaseModel):
    conversationId: Optional[str] = None
    title: Optional[str] = "New Consultation"
    model: Optional[str] = None


class KnowledgeIngestRequest(BaseModel):
    docKey: str
    title: str
    content: str
    docType: str = "operational"
    sourceAuthority: str = "ACMIIL_PRODUCT"
    approvalStatus: str = "approved"
    version: str = "1.0"
    productTags: List[str] = ["MF", "SIF", "BASKET", "PMS", "TRADING", "IPO"]
    validFrom: Optional[str] = None
    validTo: Optional[str] = None


class KnowledgeRetrieveRequest(BaseModel):
    query: str
    topK: int = 4
    conversationId: Optional[str] = None


class FinanceFeedbackRequest(BaseModel):
    conversationId: str
    messageId: str
    rating: int
    note: str = ""


class PortalLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)
    remember: bool = False


class PortalSignupRequest(BaseModel):
    firstName: str = Field(min_length=1, max_length=60)
    lastName: str = Field(default="", max_length=60)
    email: str = Field(min_length=5, max_length=200)
    password: str = Field(min_length=10, max_length=200)


class EvidenceSqlRequest(BaseModel):
    sql: str
    queryName: str = "custom_query"


class ThreadRenameRequest(BaseModel):
    title: str


class AdminPartnerCreateRequest(BaseModel):
    partnerCode: str
    name: str
    email: str
    password: str
    preferredLanguage: str = "en"
    status: str = "active"


class PromptSuggestionsRequest(BaseModel):
    prefix: str = ""


class PartnerSettingsUpdateRequest(BaseModel):
    custom_instructions: Optional[str] = None
    base_prompt_key: Optional[str] = None
    response_style: Optional[str] = None
    preferred_language: Optional[str] = None
    auto_dream: Optional[bool] = None
    rag_top_k: Optional[int] = None


class MemorySearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    tiers: Optional[List[str]] = None
    k: int = Field(default=10, ge=1, le=50)


class PreferenceUpsertRequest(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=300)
    source: str = Field(default="manual", max_length=40)


class StagingChunkIdsRequest(BaseModel):
    chunk_ids: List[str] = Field(min_length=1)
    included: bool = True


class StagingChunkEditRequest(BaseModel):
    content: str = Field(min_length=1)


class StagingExcludeRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=600)


class StagingCommitRequest(BaseModel):
    doc_type: str = "operational"
    title: Optional[str] = None
    doc_key: Optional[str] = None
    source_authority: Optional[str] = "ACMIIL_PRODUCT"
    version: str = "1.0"
    product_tags: List[str] = Field(default_factory=lambda: ["MF", "SIF", "BASKET", "PMS", "TRADING", "IPO"])
    valid_from: Optional[str] = None
    valid_to: Optional[str] = "2027-12-31"




