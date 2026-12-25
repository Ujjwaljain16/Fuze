from datetime import datetime, timezone
from typing import Dict, Any, Optional
from models import UserFeedback
from core.events import RecommendationFeedbackRecorded
from core.logging_config import get_logger

logger = get_logger(__name__)

VALID_FEEDBACK_TYPES = {"helpful", "not_relevant", "clicked", "saved", "like", "dislike", "completed"}
DEFAULT_LEARNING_STYLE = "adaptive"
# Keys a client may attach to feedback. Anything else is dropped before it is stored.
FEEDBACK_DATA_KEYS = {"source", "timestamp", "project_id", "task_id", "query", "position", "score"}


class ContentNotFound(LookupError):
    """The bookmark a judgment is about does not exist."""


class RecommendationService:
    """
    Service for managing recommendation persistence and feedback loops.
    Focuses strictly on pure persistence tasks without ML engine coupling.
    """

    def __init__(self, uow):
        self.uow = uow

    def record_feedback(
        self,
        user_id: int,
        content_id: int,
        feedback_type: str,
        recommendation_id: Optional[int] = None,
        feedback_data: Optional[Dict[str, Any]] = None
    ) -> UserFeedback:
        """
        Validate, verify ownership, and record user feedback to database.
        Emits RecommendationFeedbackRecorded event.
        """
        if not user_id or user_id <= 0:
            raise ValueError("Valid user_id is required")

        if not feedback_type or feedback_type.lower() not in VALID_FEEDBACK_TYPES:
            raise ValueError(f"Invalid feedback_type '{feedback_type}'. Must be one of {sorted(VALID_FEEDBACK_TYPES)}")

        clean_feedback_type = feedback_type.lower()

        # Ownership and existence verification
        content = self.uow.bookmarks.get_by_id(content_id)
        if not content:
            raise ContentNotFound(f"Content {content_id} not found")

        if content.user_id != user_id:
            raise PermissionError(f"Content {content_id} does not belong to user {user_id}")

        context = self._clean_feedback_data(user_id, feedback_data)
        # _clean_feedback_data keeps project_id only when this user owns that project
        project_id = int(context['project_id']) if 'project_id' in context else None

        # One current judgment per user, bookmark and project: rating again (or clicking twice) replaces it
        # instead of adding rows that would count the same opinion several times in an evaluation.
        feedback = self.uow.recommendations.find_feedback(user_id, content_id, project_id)
        if feedback is not None:
            feedback.recommendation_id = recommendation_id
            feedback.feedback_type = clean_feedback_type
            feedback.context_data = context
            feedback.timestamp = datetime.now(timezone.utc)
        else:
            feedback = UserFeedback(
                user_id=user_id,
                content_id=content_id,
                recommendation_id=recommendation_id,
                project_id=project_id,
                feedback_type=clean_feedback_type,
                context_data=context,
                timestamp=datetime.now(timezone.utc)
            )
            self.uow.recommendations.add_feedback(feedback)
        self.uow.flush()

        self.uow.emit(
            RecommendationFeedbackRecorded(
                user_id=user_id,
                content_id=content_id,
                recommendation_id=recommendation_id,
                feedback_type=clean_feedback_type,
            )
        )

        return feedback

    def _clean_feedback_data(self, user_id: int, feedback_data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Keep known keys with scalar values; drop project/task references the user doesn't own."""
        if not isinstance(feedback_data, dict):
            return {}
        clean = {k: v for k, v in feedback_data.items()
                 if k in FEEDBACK_DATA_KEYS and isinstance(v, (str, int, float, bool)) and len(str(v)) <= 500}
        if 'project_id' in clean:
            try:
                owned = self.uow.projects.get_by_id(int(clean['project_id']), user_id)
            except (TypeError, ValueError):
                owned = None
            if not owned:
                clean.pop('project_id')
        if 'task_id' in clean:
            try:
                owned = self.uow.projects.get_task_by_id(int(clean['task_id']), user_id=user_id)
            except (TypeError, ValueError):
                owned = None
            if not owned:
                clean.pop('task_id')
        return clean

    def get_analysis_stats(self, user_id: int) -> Dict[str, Any]:
        """Get aggregate statistics about content analysis for a user."""
        if not user_id:
            return {}

        stats = self.uow.recommendations.get_analysis_stats(user_id)
        total_user_content = stats.get('total_content', 0)
        analyzed_user_content = stats.get('analyzed_count', 0)
        pending_analysis = stats.get('pending_count', 0)

        if pending_analysis > 0 and total_user_content > 0:
            coverage_percentage = round((analyzed_user_content / total_user_content) * 100, 1)
            return {
                'total_content': total_user_content,
                'analyzed_content': analyzed_user_content,
                'pending_analysis': pending_analysis,
                'coverage_percentage': coverage_percentage,
                'analysis_percentage': coverage_percentage,
                'batch_processing_active': True,
                'batch_message': f"Processing {pending_analysis} items ({coverage_percentage}% complete)"
            }
        else:
            return {
                'total_content': total_user_content,
                'analyzed_content': analyzed_user_content,
                'pending_analysis': 0,
                'coverage_percentage': 100.0 if total_user_content > 0 else 0.0,
                'analysis_percentage': 100.0 if total_user_content > 0 else 0.0,
                'batch_processing_active': False,
                'batch_message': None
            }
