"""
Recommendations Blueprint
Recommendations from the intent engine, the contexts to pick from, explanations and feedback.
"""

import json
import time
from datetime import datetime

from flask import Blueprint, jsonify
from core import cache_keys
from core.http_errors import error_response
from core.request_body import json_object, not_text_error
from flask_jwt_extended import jwt_required, get_jwt_identity
from middleware.rate_limiting import limiter
from models import Project, UserFeedback
from core.logging_config import get_logger
from uow.unit_of_work import UnitOfWork
from utils.redis_utils import redis_cache

logger = get_logger(__name__)

recommendations_bp = Blueprint('recommendations', __name__, url_prefix='/api/recommendations')


def invalidate_user_recommendations(user_id):
    """Invalidate all cached recommendations for a user"""
    try:
        from services.cache_invalidation_service import cache_invalidator
        return cache_invalidator.invalidate_recommendation_cache(user_id)
    except Exception as e:
        logger.error(f"Error invalidating user recommendations: {e}")
        return False


@recommendations_bp.route('/unified-orchestrator', methods=['POST'])
@jwt_required()
@limiter.limit("15 per minute")
def get_unified_orchestrator_recommendations():
    """Recommend the user's own bookmarks for a project, a task, their interests or a search text."""
    try:
        user_id = get_jwt_identity()
        data = json_object()
        if not data:
            return error_response('missing_body', 'No data provided', 400)
        if (invalid := not_text_error(data, 'title', 'description', 'technologies', 'user_interests')):
            return invalid
        
        # Input validation
        title = data.get('title', '')
        description = data.get('description', '')
        technologies = data.get('technologies', '')
        
        if title and len(title) > 500:
            return error_response('title_too_long', 'Title exceeds maximum length of 500 characters', 400)
        if description and len(description) > 5000:
            return error_response('description_too_long', 'Description exceeds maximum length of 5000 characters', 400)
        if technologies and len(technologies) > 1000:
            return error_response('technologies_too_long', 'Technologies exceeds maximum length of 1000 characters', 400)
        
        def _optional_int(key):
            value = data.get(key)
            try:
                return int(value) if value not in (None, '') else None
            except (TypeError, ValueError):
                return None

        project_id = _optional_int('project_id')
        task_id = _optional_int('task_id')
        subtask_id = _optional_int('subtask_id')
        try:
            limit = int(data.get('max_recommendations', 10))
        except (TypeError, ValueError):
            limit = 10

        # With a project/task, the stored context is the intent; the request's echo of it is not
        # repeated. Without one, the request text itself is what the user is looking for.
        if project_id or task_id:
            query = data.get('user_interests', '') or ''
        else:
            query = ". ".join(str(p).strip() for p in (title, description, technologies, data.get('user_interests', ''))
                              if p and str(p).strip())

        from ml.intent_engine.engine import clean_interests, recommend, recommend_interests
        started = time.perf_counter()
        # A list of interests (the "General" choice) is searched one interest at a time and the lists merged;
        # a project or task has its own stored context and ignores it.
        interests = clean_interests(data.get('interests')) if not (project_id or task_id) else []
        with UnitOfWork() as uow:
            if interests:
                outcome = recommend_interests(uow.session, int(user_id), interests, limit=limit)
            else:
                outcome = recommend(uow.session, int(user_id), query=query, project_id=project_id,
                                    task_id=task_id, subtask_id=subtask_id, limit=limit)

        return jsonify({
            'recommendations': outcome['results'],
            'total_recommendations': len(outcome['results']),
            'engine_used': 'intent_engine',
            'intent': outcome['intent'],
            'cached': outcome['cached'],
            'performance_metrics': {'response_time_ms': round((time.perf_counter() - started) * 1000, 1)},
            'request_processed': {'project_id': project_id, 'task_id': task_id, 'subtask_id': subtask_id},
        })

    except Exception:
        logger.exception("unified_orchestrator_recommendations_failed")
        return error_response('internal_error', 'Internal server error', 500)

@recommendations_bp.route('/generate-context', methods=['POST'])
@jwt_required()
@limiter.limit("10 per minute")
def generate_personalized_context():
    """Gemini explanation of how one of the user's items helps with their current context."""
    try:
        user_id = int(get_jwt_identity())
        data = json_object()
        recommendation, context = (value if isinstance(value, dict) else {}
                                   for value in (data.get('recommendation'), data.get('context')))
        content_id = data.get('recommendation_id') or recommendation.get('id')
        try:
            content_id = int(content_id)
        except (TypeError, ValueError):
            return error_response('missing_fields', 'Missing recommendation id', 400)

        def _opt_int(value):
            try:
                return int(value) if value not in (None, '') else None
            except (TypeError, ValueError):
                return None

        project_id, task_id, subtask_id = (_opt_int(context.get(k)) for k in ('project_id', 'task_id', 'subtask_id'))
        query = '' if (project_id or task_id) else ". ".join(
            str(context.get(k)).strip() for k in ('title', 'description', 'technologies', 'user_interests')
            if context.get(k) and str(context.get(k)).strip())

        from services.multi_user_api_manager import get_user_api_key
        user_api_key = get_user_api_key(user_id)
        if not user_api_key:
            return error_response('api_key_required', 'User API key not found. Please add your Gemini API key in settings.', 400)

        from ml.intent_engine.explain import build_explain_prompt, generate_explanation
        with UnitOfWork() as uow:
            prompt = build_explain_prompt(uow.session, user_id, content_id, query=query, project_id=project_id,
                                          task_id=task_id, subtask_id=subtask_id)
        # Gemini runs after the session is closed: a transaction held for the call pins a pooled
        # connection for seconds, and a few slow calls exhaust the pool for every other request.
        summary = generate_explanation(prompt, content_id, api_key=user_api_key) if prompt else None
        if summary is None:
            return error_response('explanation_unavailable', 'Could not generate an explanation for this item', 404)

        return jsonify({'success': True, 'context_summary': summary})

    except Exception:
        logger.exception("generate_personalized_context_failed")
        return error_response('internal_error', 'Internal server error', 500)

@recommendations_bp.route('/status', methods=['GET'])
@jwt_required()
def get_engine_status():
    """Whether recommendations can be asked for. The field name is the one the frontend reads."""
    return jsonify({'unified_orchestrator_available': True})


def _clear_context_cache(user_id) -> None:
    for key in (cache_keys.suggested_contexts(user_id), cache_keys.recent_contexts(user_id)):
        redis_cache.delete_cache(key)


@recommendations_bp.route('/cache/clear-context', methods=['POST'])
@jwt_required()
def clear_context_cache():
    """Forget the cached project suggestions, after a project or task changed."""
    user_id = int(get_jwt_identity())
    _clear_context_cache(user_id)
    return jsonify({'message': 'Context cache cleared successfully', 'user_id': user_id})


@recommendations_bp.route('/cache/clear-all-recommendations', methods=['POST'])
@jwt_required()
def clear_all_recommendation_caches():
    """Forget the cached recommendations and project suggestions, for the page's Refresh button."""
    user_id = int(get_jwt_identity())
    invalidate_user_recommendations(user_id)
    _clear_context_cache(user_id)
    return jsonify({'message': 'All recommendation caches cleared', 'user_id': user_id})


@recommendations_bp.route('/feedback', methods=['POST'])
@jwt_required()
def record_recommendation_feedback():
    """Record feedback for recommendations. Routes through RecommendationService for cache invalidation."""
    user_id = int(get_jwt_identity())
    data = json_object()
    if not data:
        return error_response('missing_body', 'JSON body required', 400)

    recommendation_id = data.get('recommendation_id')
    feedback_type = data.get('feedback_type')  # 'positive', 'negative', 'neutral'
    feedback_data = data.get('feedback_data', {})

    if not recommendation_id or not feedback_type:
        return error_response('missing_fields', 'Missing recommendation_id or feedback_type', 400)
    if (invalid := not_text_error(data, 'feedback_type')):
        return invalid
    try:
        content_id = int(recommendation_id)
    except (TypeError, ValueError):
        return error_response('invalid_input', 'recommendation_id must be a number', 400)

    # Map incoming types to canonical UserFeedback model types
    FEEDBACK_TYPE_MAP = {
        'positive': 'helpful',
        'negative': 'not_relevant',
        'neutral': 'clicked',
    }
    mapped_feedback_type = FEEDBACK_TYPE_MAP.get(feedback_type, feedback_type)

    from services.recommendation_service import ContentNotFound, RecommendationService
    try:
        from sqlalchemy.exc import IntegrityError
        for attempt in (1, 2):
            try:
                with UnitOfWork() as uow:
                    service = RecommendationService(uow)
                    feedback = service.record_feedback(
                        user_id=user_id,
                        content_id=content_id,
                        feedback_type=mapped_feedback_type,
                        recommendation_id=content_id,
                        feedback_data=feedback_data,
                    )
                    uow.flush()  # Obtain feedback.id before commit
                    feedback_id = feedback.id
                break
            except IntegrityError:
                # A request for the same judgment stored it between our lookup and our insert (the unique index
                # refused ours). Try once more: the lookup now finds that row and updates it.
                if attempt == 2:
                    raise

        logger.info("recommendation_feedback_recorded", extra={"user_id": user_id, "recommendation_id": content_id, "feedback_type": mapped_feedback_type})
        return jsonify({'message': 'Feedback recorded successfully', 'feedback_id': feedback_id})

    except (ContentNotFound, PermissionError):
        # The same answer for both, so ids of other people's bookmarks can't be probed.
        return error_response('bookmark_not_found', 'Bookmark not found', 404)
    except ValueError as e:
        return error_response('invalid_feedback', str(e), 400)
    except Exception:
        logger.exception("record_recommendation_feedback_failed", extra={"user_id": user_id})
        return error_response('internal_error', 'Internal server error', 500)

@recommendations_bp.route('/suggested-contexts', methods=['GET'])
@jwt_required()
def get_suggested_contexts():
    """Get smart suggestions based on user activity"""
    try:
        user_id = int(get_jwt_identity())

        # Check Redis cache first (5 minute TTL for context data)
        cache_key = cache_keys.suggested_contexts(user_id)
        try:
            cached_result = redis_cache.get_cache(cache_key)
            if cached_result:
                return jsonify(cached_result)
        except Exception:
            pass  # Continue without cache if Redis fails

        contexts = []
        
        # Get user's most recent activity
        try:
            recent_feedback = UserFeedback.query.filter_by(user_id=user_id)\
                .order_by(UserFeedback.timestamp.desc())\
                .limit(3).all()
            
            for feedback in recent_feedback:
                if feedback.context_data:
                    try:
                        context_info = json.loads(feedback.context_data) if isinstance(feedback.context_data, str) else feedback.context_data
                        project_id = context_info.get('project_id')
                        
                        if project_id:
                            project = Project.query.filter_by(id=project_id, user_id=user_id).first()
                            if project:
                                time_ago = _get_time_ago(feedback.timestamp)
                                contexts.append({
                                    'type': 'project',
                                    'id': project.id,
                                    'title': project.title,
                                    'subtitle': f'From: {project.title}',
                                    'description': project.description or '',
                                    'technologies': project.technologies or '',
                                    'timeAgo': time_ago
                                })
                    except Exception:
                        continue
        except Exception:
            pass
        
        # If no feedback, get most recent project
        if not contexts:
            recent_project = Project.query.filter_by(user_id=user_id)\
                .order_by(Project.created_at.desc())\
                .first()
            
            if recent_project:
                contexts.append({
                    'type': 'project',
                    'id': recent_project.id,
                    'title': recent_project.title,
                    'subtitle': 'Last updated project',
                    'description': recent_project.description or '',
                    'technologies': recent_project.technologies or '',
                    'timeAgo': _get_time_ago(recent_project.created_at)
                })
        
        # Remove duplicates
        seen = set()
        unique_contexts = []
        for ctx in contexts:
            key = f"{ctx['type']}_{ctx['id']}"
            if key not in seen:
                seen.add(key)
                unique_contexts.append(ctx)

        result = {
            'success': True,
            'contexts': unique_contexts[:2]
        }

        # Cache the result for 5 minutes
        try:
            redis_cache.set_cache(cache_key, result, ttl=300)  # 5 minutes
        except Exception:
            pass  # Continue without caching if Redis fails

        return jsonify(result)
    
    except Exception as e:
        logger.error(f"Error getting suggested contexts: {e}")
        return error_response('internal_error', 'Internal server error', 500)

@recommendations_bp.route('/recent-contexts', methods=['GET'])
@jwt_required()
def get_recent_contexts():
    """Get recent projects and tasks"""
    try:
        user_id = int(get_jwt_identity())

        # Check Redis cache first (5 minute TTL for context data)
        cache_key = cache_keys.recent_contexts(user_id)
        try:
            cached_result = redis_cache.get_cache(cache_key)
            if cached_result:
                return jsonify(cached_result)
        except Exception:
            pass  # Continue without cache if Redis fails

        recent_items = []
        
        # Get recent projects
        try:
            recent_projects = Project.query.filter_by(user_id=user_id)\
                .order_by(Project.created_at.desc())\
                .limit(5).all()
            
            for project in recent_projects:
                recent_items.append({
                    'type': 'project',
                    'id': project.id,
                    'title': project.title,
                    'description': project.description or '',
                    'technologies': project.technologies or '',
                    'timeAgo': _get_time_ago(project.created_at)
                })
        except Exception:
            pass

        result = {
            'success': True,
            'recent': recent_items[:5]
        }

        # Cache the result for 5 minutes
        try:
            redis_cache.set_cache(cache_key, result, ttl=300)  # 5 minutes
        except Exception:
            pass  # Continue without caching if Redis fails

        return jsonify(result)
    
    except Exception as e:
        logger.error(f"Error getting recent contexts: {e}")
        return error_response('internal_error', 'Internal server error', 500)

def _get_time_ago(timestamp):
    """Convert timestamp to readable time ago"""
    if not timestamp:
        return 'recently'
    
    now = datetime.utcnow()
    diff = now - timestamp
    seconds = diff.total_seconds()
    
    if seconds < 60:
        return 'just now'
    elif seconds < 3600:
        return f'{int(seconds / 60)}m ago'
    elif seconds < 86400:
        return f'{int(seconds / 3600)}h ago'
    elif seconds < 2592000:
        return f'{int(seconds / 86400)}d ago'
    else:
        return f'{int(seconds / 2592000)}mo ago'
