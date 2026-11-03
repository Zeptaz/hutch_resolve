"""Signed integration endpoints for phone calls (retail hotline pilot).

Voice's telephony worker calls these with the same HMAC scheme as the browser
Voice callbacks (``voice_security.verify_headers``):

* ``POST /api/v1/integrations/telephony/sessions``: open a call; returns the
  binding Voice uses for every later turn, keypad entry and lifecycle event.
* ``POST /api/v1/integrations/telephony/keypad``: digits the caller typed.

Spoken turns and lifecycle events of a phone call arrive on the existing
``/integrations/voice/turns`` and ``/integrations/voice/events`` routes;
``voice_api`` hands them to :func:`phone_turn` / :func:`phone_event` when the
binding belongs to a phone call.
"""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request

from .auth import ResolveError
from .voice_contracts import (KeypadInputRequest, TelephonySessionRequest, TelephonySessionResponse,
                              VoiceEventRequest, VoiceTurnRequest, VoiceTurnResponse)
from .voice_security import body_digest
from backend.resolve.services.retail_phone import PhoneCallNotFound, PhoneEventConflict, RetailPhoneService


def _service(request: Request) -> RetailPhoneService:
    service = getattr(request.app.state, "retail_phone", None)
    if service is None:
        raise ResolveError(503, "RETAIL_HOTLINE_DISABLED", "The retail hotline is not enabled", False)
    return service


def _uuid(value: str) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ResolveError(404, "NOT_FOUND", "Phone call is unavailable") from exc


async def _guard(coro_fn, *args, **kwargs):
    try:
        return await asyncio.to_thread(coro_fn, *args, **kwargs)
    except PhoneCallNotFound as exc:
        raise ResolveError(404, "NOT_FOUND", "Phone call is unavailable") from exc
    except PhoneEventConflict as exc:
        raise ResolveError(409, "IDEMPOTENCY_CONFLICT", "Event ID was reused with different content") from exc


def is_phone_binding(request: Request, binding_id: str) -> bool:
    service = getattr(request.app.state, "retail_phone", None)
    if service is None:
        return False
    try:
        return service.is_phone_binding(UUID(str(binding_id)))
    except (TypeError, ValueError):
        return False


async def phone_turn(request: Request, payload: VoiceTurnRequest, body: bytes) -> dict[str, Any]:
    service = _service(request)
    classifier = request.app.state.retail_classifier
    classification = await classifier.classify(payload.transcript)
    response = await _guard(service.handle_turn, binding_id=_uuid(payload.binding_id),
                            voice_session_id=payload.voice_session_id, event_id=payload.event_id,
                            language=payload.language, classification=classification,
                            request_hash=body_digest(body))
    return VoiceTurnResponse.model_validate(response).model_dump(mode="json")


async def phone_event(request: Request, payload: VoiceEventRequest, body: bytes) -> dict[str, Any]:
    return await _guard(_service(request).record_lifecycle, binding_id=_uuid(payload.binding_id),
                        voice_session_id=payload.voice_session_id, event_id=payload.event_id,
                        event_type=payload.event_type, details=payload.details, request_hash=body_digest(body))


def build_telephony_router(signed_body, verify_signed_body, parse_signed_model) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.post("/integrations/telephony/sessions", response_model=TelephonySessionResponse,
                 tags=["Telephony integration"])
    async def open_phone_session(request: Request) -> dict[str, Any]:
        body = await signed_body(request)
        event_id = verify_signed_body(request, body)
        payload = parse_signed_model(TelephonySessionRequest, body, event_id)
        result = await _guard(_service(request).open_call, event_id=payload.event_id, call_id=_uuid(payload.call_id),
                              caller_number=payload.caller_number, dialed_number=payload.dialed_number,
                              request_hash=body_digest(body))
        return TelephonySessionResponse.model_validate(result).model_dump(mode="json")

    @router.post("/integrations/telephony/keypad", response_model=VoiceTurnResponse, tags=["Telephony integration"])
    async def receive_keypad(request: Request) -> dict[str, Any]:
        body = await signed_body(request)
        event_id = verify_signed_body(request, body)
        payload = parse_signed_model(KeypadInputRequest, body, event_id)
        result = await _guard(_service(request).handle_keypad, binding_id=_uuid(payload.binding_id),
                              voice_session_id=payload.voice_session_id, event_id=payload.event_id,
                              purpose=payload.purpose, digits=payload.digits, proposal_id=payload.proposal_id,
                              proposal_hash=payload.proposal_hash, request_hash=body_digest(body))
        return VoiceTurnResponse.model_validate(result).model_dump(mode="json")

    return router
