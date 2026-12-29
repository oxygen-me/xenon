"""Semantic feedback roles shared by presentation components."""

from enum import StrEnum


class FeedbackTone(StrEnum):
    NEUTRAL = "secondary"
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"
