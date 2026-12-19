"""The knowledge base: skills, their categories and aliases, and new terms waiting for review.

Hierarchy is a DAG (a skill may have several parents: Kubernetes is devops and cloud).
`ancestors` is precomputed (nearest first) so "cloud" finds AWS with a plain indexed
match instead of walking the graph at search time.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class SkillKind(StrEnum):
    CATEGORY = "category"  # a recruiter-facing grouping, e.g. cloud
    GROUP = "group"  # a grouping from an imported taxonomy (O*NET software type); not a facet
    SKILL = "skill"


class SkillSource(StrEnum):
    CURATED = "curated"  # app/kb/*.toml
    ONET = "onet"  # O*NET Technology Skills import
    AUTO = "auto"  # LLM proposal accepted automatically (high confidence)
    REVIEWED = "reviewed"  # accepted by a person


class Skill(BaseModel):
    id: str = Field(description="Stable id, e.g. aws. Never renamed or deleted")
    name: str
    kind: SkillKind = SkillKind.SKILL
    domain: str = Field("tech", description="Field the skill belongs to; only tech for now")
    aliases: list[str] = Field([], description="Other names, lower case (k8s -> kubernetes)")
    parents: list[str] = []
    ancestors: list[str] = Field([], description="All parents up the hierarchy, nearest first")
    categories: list[str] = Field([], description="The category ids among itself and ancestors")
    source: SkillSource
    deprecated: bool = False
    replaced_by: str | None = Field(None, description="Use this skill instead, if deprecated")


class CandidateStatus(StrEnum):
    NEW = "new"  # seen in resumes, not yet looked at
    PENDING = "pending"  # proposal waiting for a person
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class Proposal(BaseModel):
    """Where the LLM thinks an unknown term belongs."""

    is_skill: bool
    name: str = ""
    parents: list[str] = []
    aliases: list[str] = []
    confidence: float = Field(0.0, ge=0.0, le=1.0)


class KbCandidate(BaseModel):
    term: str = Field(description="Normalised term as found in resumes")
    count: int = Field(description="How many times it has been seen")
    status: CandidateStatus
    proposal: Proposal | None = None
    skill_id: str | None = Field(None, description="The skill it became, once accepted")
    first_seen: datetime
    last_seen: datetime


class AcceptCandidate(BaseModel):
    """Reviewer's decision. Anything left out comes from the LLM proposal."""

    name: str | None = Field(None, min_length=1, max_length=100)
    parents: list[str] | None = Field(None, min_length=1, max_length=10)
    aliases: list[str] | None = Field(None, max_length=20)
