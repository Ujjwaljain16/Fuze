from typing import List, Optional, Dict, Any
from sqlalchemy import func
from sqlalchemy.orm import Session
from models import SavedContent, ContentAnalysis, UserFeedback


class RecommendationRepository:
    """Repository for managing saved bookmarks and their ML analyses"""

    def __init__(self, session: Session):
        self.session = session

    def delete_bookmark(self, bookmark: SavedContent):
        """Remove a bookmark."""
        self.session.delete(bookmark)

    def add_feedback(self, feedback: UserFeedback) -> UserFeedback:
        """Persist user feedback."""
        self.session.add(feedback)
        return feedback

    def find_feedback(self, user_id: int, content_id: int, project_id: Optional[int]) -> Optional[UserFeedback]:
        """The user's current judgment of this bookmark for this project (or for no project), if any."""
        query = self.session.query(UserFeedback).filter(
            UserFeedback.user_id == user_id, UserFeedback.content_id == content_id)
        if project_id is None:
            query = query.filter(UserFeedback.project_id.is_(None))
        else:
            query = query.filter(UserFeedback.project_id == project_id)
        return query.order_by(UserFeedback.id.desc()).first()

    def get_user_bookmarks(self, user_id: int, limit: int = 50, offset: int = 0) -> List[SavedContent]:
        """Fetch paginated user bookmarks with limit and offset."""
        limit = max(1, min(limit, 100))
        return (
            self.session.query(SavedContent)
            .filter_by(user_id=user_id)
            .order_by(SavedContent.saved_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

    def get_analysis_stats(self, user_id: int) -> Dict[str, Any]:
        """Get total, analyzed (using distinct count), and pending content counts for user analysis stats."""
        total_content = self.session.query(SavedContent).filter_by(user_id=user_id).count()

        analyzed_count = (
            self.session.query(func.count(func.distinct(SavedContent.id)))
            .join(ContentAnalysis, SavedContent.id == ContentAnalysis.content_id)
            .filter(SavedContent.user_id == user_id)
            .scalar() or 0
        )

        pending_count = max(0, total_content - analyzed_count)
        return {
            'total_content': total_content,
            'analyzed_count': analyzed_count,
            'pending_count': pending_count
        }
