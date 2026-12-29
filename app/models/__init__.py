"""SQLAlchemy models. Import every model module here so Alembic sees the whole schema."""

from app.models.agent import AgentAuditLog, AgentRun, Conversation, ConversationMessage
from app.models.app_settings import AppSettings
from app.models.application import Application
from app.models.audit import AuditEvent
from app.models.auth import RevokedToken, User
from app.models.base import Base
from app.models.career_memory import CareerMemory
from app.models.career_profile import CareerProfile, ProfileSnapshot
from app.models.company import Company
from app.models.interview import Interview
from app.models.interview_preparation import InterviewPreparation
from app.models.job import Job, JobSource
from app.models.job_feed import JobCollectionRun, JobFeed
from app.models.job_match import JobMatchScore
from app.models.learning import LearningActivity
from app.models.learning_roadmap import LearningRoadmap
from app.models.llm_call_log import LLMCallLog
from app.models.notification import Notification
from app.models.profile_optimizer import (
    ProfileApproval,
    ProfileRecommendation,
    ProfileUpdateQueueItem,
    ProfileUpdateVerification,
)
from app.models.project import Project
from app.models.question import Question
from app.models.question_attempt import QuestionAttempt
from app.models.recruiter import Recruiter, RecruiterInteraction
from app.models.skill import Skill, SkillEvidence
from app.models.sync import SyncEvent, SyncState
from app.models.telegram import TelegramState

__all__ = [
    "AgentAuditLog",
    "AgentRun",
    "AppSettings",
    "Application",
    "AuditEvent",
    "Base",
    "CareerMemory",
    "CareerProfile",
    "Company",
    "Conversation",
    "ConversationMessage",
    "Interview",
    "InterviewPreparation",
    "Job",
    "JobCollectionRun",
    "JobFeed",
    "JobMatchScore",
    "JobSource",
    "LLMCallLog",
    "LearningActivity",
    "LearningRoadmap",
    "Notification",
    "ProfileApproval",
    "ProfileRecommendation",
    "ProfileSnapshot",
    "ProfileUpdateQueueItem",
    "ProfileUpdateVerification",
    "Project",
    "Question",
    "QuestionAttempt",
    "Recruiter",
    "RecruiterInteraction",
    "RevokedToken",
    "Skill",
    "SkillEvidence",
    "SyncEvent",
    "SyncState",
    "TelegramState",
    "User",
]
