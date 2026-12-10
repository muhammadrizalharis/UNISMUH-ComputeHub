"""ORM models."""

from app.models.alert import Alert, AlertConfig
from app.models.access_request import AccessRequest
from app.models.assistant_usage import AssistantUsage
from app.models.audit import AuditLog
from app.models.classroom import ClassMaterial, ClassMaterialCopy, ClassMember, Classroom
from app.models.feedback import Feedback
from app.models.job import Job, JobSource, JobStatus
from app.models.llm_conn import LlmConnSample
from app.models.monitoring import ResourceSample, SampleScope
from app.models.notification import Notification
from app.models.ollama_key import OllamaApiKey
from app.models.ops_event import OpsEvent
from app.models.setting import SystemSetting
from app.models.storage_request import StorageQuotaRequest
from app.models.usage_history import OsUserSample
from app.models.user import User, UserRole
from app.models.user_policy import UserPolicy
from app.models.user_document import UserDocument
from app.models.web_app import WebApp

__all__ = [
    "WebApp",
    "User",
    "AccessRequest",
    "UserRole",
    "Job",
    "JobStatus",
    "JobSource",
    "ResourceSample",
    "SampleScope",
    "SystemSetting",
    "UserPolicy",
    "Alert",
    "AlertConfig",
    "AuditLog",
    "Notification",
    "Feedback",
    "OsUserSample",
    "AssistantUsage",
    "LlmConnSample",
    "OpsEvent",
    "OllamaApiKey",
    "UserDocument",
    "StorageQuotaRequest",
    "Classroom",
    "ClassMaterial",
    "ClassMaterialCopy",
    "ClassMember",
]
