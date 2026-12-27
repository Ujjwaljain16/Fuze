"""
Events Blueprint: Multiplexed Server-Sent Events (SSE) Gateway for FUZE
Provides /api/realtime/stream with Last-Event-ID replay from Redis Streams.
"""

import json
import queue
import time
from typing import Generator
from flask import Blueprint, Response, request, jsonify, stream_with_context
from core.http_errors import error_response
from flask_jwt_extended import jwt_required, get_jwt_identity
from core.logging_config import get_logger
from middleware.rate_limiting import limiter
from utils.stream_tickets import mint_stream_ticket, consume_stream_ticket

logger = get_logger(__name__)

events_bp = Blueprint('events', __name__, url_prefix='/api')

HEARTBEAT_SECONDS = 15


@events_bp.route('/realtime/stream-ticket', methods=['POST'])
@jwt_required()
def mint_realtime_stream_ticket():
    """
    Mint a short-lived, single-use ticket for opening an SSE connection.

    EventSource can't send an Authorization header, so the stream endpoint
    below authenticates via a query param instead -- this endpoint lets the
    frontend get a purpose-specific, seconds-lived ticket via a normal
    Authorization-header request first, rather than putting the actual JWT
    access token in a URL (which would leak into access logs and browser
    history for the life of that token).
    """
    user_id = int(get_jwt_identity())
    ticket = mint_stream_ticket(user_id)
    if not ticket:
        return error_response('stream_ticket_unavailable', 'Failed to create stream ticket', 503)
    return jsonify({'ticket': ticket}), 200


# Counted per address, because EventSource sends no token, and a whole college can share one. Tickets are limited per user.
@events_bp.route('/realtime/stream', methods=['GET'])
@limiter.limit("300 per minute")
@jwt_required(optional=True)
def stream_realtime_events():
    """
    Multiplexed Server-Sent Events (SSE) stream for real-time pipeline & domain events.
    Supports Last-Event-ID header for automatic event replay upon reconnection.
    """
    user_id = get_jwt_identity()
    if not user_id:
        # SSE (EventSource) can't set an Authorization header, so fall back to
        # a single-use ticket minted via POST /api/realtime/stream-ticket.
        ticket_param = request.args.get('ticket')
        if ticket_param:
            user_id = consume_stream_ticket(ticket_param)

    if not user_id:
        return error_response('authorization_required', 'Authentication required for SSE stream', 401)

    try:
        user_id_int = int(user_id)
    except (ValueError, TypeError):
        return error_response('invalid_user_identity', 'Invalid user identity', 400)

    last_event_id = request.headers.get('Last-Event-ID') or request.args.get('last_event_id')

    @stream_with_context
    def generate_sse_stream() -> Generator[str, None, None]:
        connected = json.dumps({'status': 'connected', 'user_id': user_id_int, 'time': time.time()})

        # Each SSE id is the entry's id in the user's Redis stream, which producers write to
        # (utils.event_bus.publish_pipeline_event). The browser sends it back as Last-Event-ID when it reconnects,
        # and gets what it missed.
        from utils.event_bus import latest_stream_id, valid_stream_id
        from utils.live_events import live_events
        from utils.redis_utils import get_redis_client
        client = get_redis_client()
        if not client:
            yield f"event: system.connected\ndata: {connected}\n\n"
            yield f"event: system.warning\ndata: {json.dumps({'message': 'Redis unavailable for live stream'})}\n\n"
            return

        # A real entry id, not '$', so that the browser can resume from it before any event has come.
        cursor = last_event_id if valid_stream_id(last_event_id) else None
        try:
            cursor = cursor or latest_stream_id(client, user_id_int)
        except Exception as e:
            # Asked once more below. Starting from 0-0 instead would replay a day of old events as new.
            logger.warning(f"redis_stream_latest_failed: {e}", extra={"user_id": user_id_int})
        event_id = f"id: {cursor}\n" if cursor else ""
        yield f"{event_id}event: system.connected\ndata: {connected}\n\n"
        if not cursor:
            time.sleep(1)
            try:
                cursor = latest_stream_id(client, user_id_int)
            except Exception:
                return   # the browser reconnects, waiting longer each time

        stream_started = time.time()
        MAX_STREAM_SECONDS = 30 * 60  # the browser reconnects, with Last-Event-ID
        tab = live_events.open(user_id_int, cursor)
        try:
            while time.time() - stream_started <= MAX_STREAM_SECONDS:
                try:
                    item = tab.events.get(timeout=HEARTBEAT_SECONDS)
                except queue.Empty:
                    yield f": heartbeat {int(time.time())}\n\n"   # fails when the browser is gone
                    continue
                if item is None:
                    return
                stream_id, evt = item
                yield f"id: {stream_id}\nevent: {evt.get('type', 'message')}\ndata: {json.dumps(evt)}\n\n"
        finally:
            live_events.close(tab)

        yield f"event: system.reconnect\ndata: {json.dumps({'message': 'stream_ttl_reached'})}\n\n"

    sse_headers = {
        'Content-Type': 'text/event-stream',
        'Cache-Control': 'no-cache',
        'Connection': 'keep-alive',
        'X-Accel-Buffering': 'no',
    }

    return Response(
        generate_sse_stream(),
        mimetype='text/event-stream',
        headers=sse_headers
    )
