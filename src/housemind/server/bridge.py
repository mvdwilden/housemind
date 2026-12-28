"""The bridge for the small HouseMind integration in Home Assistant (B-06, E3.10, E10.23).

Only Home Assistant itself can reach it: from the Supervisor's internal network, with the
secret the App put next to the integration. No port opens to the outside (E15.9). Every action
goes through exactly the same checks as in the app (E9.1).
"""

from __future__ import annotations

import hmac
from ipaddress import ip_address, ip_network
from typing import Any

from aiohttp import web

from housemind.ai.voice import VoiceUnavailable, wav_header
from housemind.parts import own_voice
from housemind.runtime import HouseMind

HASSIO_NETWORK = ip_network("172.30.32.0/23")
MODES = ("home", "away", "sleep", "vacation", "guests")
PREFIX = "/integration/"


def from_home_assistant(request: web.Request) -> bool:
    try:
        return ip_address(request.remote or "") in HASSIO_NETWORK
    except ValueError:
        return False


async def _authorised(request: web.Request, hm: HouseMind) -> bool:
    header = request.headers.get("Authorization", "")
    secret = await hm.integration_secret()
    return header.startswith("Bearer ") and hmac.compare_digest(header[7:], secret)


def _text(value: Any, limit: int) -> str | None:
    return value[:limit] if isinstance(value, str) and value.strip() else None


def routes(app: web.Application, key: web.AppKey[HouseMind]) -> None:
    async def guard(request: web.Request) -> HouseMind:
        hm = request.app[key]
        ok = await _authorised(request, hm)
        # So the link step knows HA really reaches it (20.23), and whether the integration that
        # runs there has a speech entity (E10.50).
        await hm.bridge_contact(ok, "X-HouseMind-Speaks" in request.headers)
        if not ok:
            raise web.HTTPUnauthorized(text="wrong or missing secret")
        return hm

    async def state(request: web.Request) -> web.Response:
        hm = await guard(request)
        if request.query.get("fallback_done"):
            hm.watchdog_done()  # B-204: what HouseMind had set is no longer its own
        return web.json_response(await hm.bridge_state())

    async def action(request: web.Request) -> web.Response:
        hm = await guard(request)
        data = await request.json()
        if not isinstance(data, dict):
            raise web.HTTPBadRequest()
        name = data.get("action")
        result: dict[str, Any] = {"ok": True}
        if name == "pause":
            minutes = data.get("minutes")
            if not (minutes is None or (isinstance(minutes, int) and 0 <= minutes <= 7 * 24 * 60)):
                raise web.HTTPBadRequest()
            # Longer than an hour only for an administrator (QA 3, gat 3): a person HA names
            # and knows as one; an automation, Assist without a person or anyone else: an hour.
            who = _text(data.get("user_id"), 64)
            held = await hm.pause(0 if minutes is None else minutes, who, await hm.admin_user(who))
            result["minutes"] = held
        elif name == "resume":
            await hm.pause(None, _text(data.get("user_id"), 64))
        elif name == "house_mode" and data.get("mode") in MODES:
            result["ok"] = await hm.set_house_mode(str(data["mode"]))
        elif name == "house_rule" and (text := _text(data.get("text"), 300)):
            lang = hm.languages.resolve(_text(data.get("language"), 16) or hm._language())
            # Only someone HouseMind knows, as in the app (E4.31, E10.21): a speaker or an
            # automation without a user cannot make a house rule.
            user_id = _text(data.get("user_id"), 64)
            understood = None
            if (key := await hm.rule_refused(user_id, None)) is None:
                understood = await hm.understand_rule_text(text, lang)
                if not understood["ok"]:
                    return web.json_response({"ok": False, "message": understood["message"]})
                key = await hm.rule_refused(user_id, understood)
            if key is not None or understood is None:
                said = hm.languages.text(lang, key or "talk.rule_where")
                return web.json_response({"ok": False, "message": said})
            result = {"ok": True, "read_back": understood["read_back"], "saved": False}
            if data.get("confirm") is True:
                await hm.save_rule(understood["rule"], user_id, understood["conflicts"])
                result["saved"] = True
        elif name == "ask" and (question := _text(data.get("question"), 500)):
            reply = await hm.assist(
                question,
                _text(data.get("language"), 16) or hm._language(),
                None,
                _text(data.get("user_id"), 64),
            )
            result = {"ok": True, "answer": reply["text"]}
        else:
            raise web.HTTPBadRequest()
        return web.json_response(result)

    async def converse(request: web.Request) -> web.Response:
        hm = await guard(request)
        data = await request.json()
        text = _text(data.get("text") if isinstance(data, dict) else None, 500)
        if text is None:
            raise web.HTTPBadRequest()
        language = _text(data.get("language"), 16) or hm._language()
        reply = await hm.assist(
            text,
            language,
            _text(data.get("conversation_id"), 64),
            _text(data.get("user_id"), 64),
            _text(data.get("device_id"), 64),  # a voice satellite: its room is here (E10.44)
        )
        return web.json_response(
            {**reply, "text": own_voice.for_assist(hm, str(reply.get("text") or ""), language)}
        )

    async def speak(request: web.Request) -> web.StreamResponse:
        """A sentence in Vesta's Gemini voice for a speaker in Home Assistant (E10.51), as it
        comes. 409 when there is none now, at once: then Home Assistant takes another voice.
        ``engine``: that other voice, from a cloud, asks what it may have of it (E10.12)."""
        hm = await guard(request)
        data = await request.json()
        text = data.get("text") if isinstance(data, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise web.HTTPBadRequest()
        if (engine := _text(data.get("engine"), 120)) is not None:
            said = own_voice.aloud(hm, text, _text(data.get("language"), 16), [engine])
            return web.json_response({"text": said or ""})
        try:
            take = await hm.gemini.say(
                text,
                _text(data.get("language"), 16) or hm._language(),
                _text(data.get("voice"), 80),
            )
        except VoiceUnavailable as why:
            return web.json_response({"reason": why.reason}, status=409)
        response = web.StreamResponse(headers={"Content-Type": "audio/wav"})
        await response.prepare(request)
        await response.write(wav_header(take.length))
        try:
            async for piece in take.sound():
                await response.write(piece)
        except VoiceUnavailable:
            # Cut off, so Home Assistant sees it is not whole and does not keep it.
            if request.transport is not None:
                request.transport.close()
        return response

    app.router.add_get(f"{PREFIX}state", state)
    app.router.add_post(f"{PREFIX}speak", speak)
    app.router.add_post(f"{PREFIX}action", action)
    app.router.add_post(f"{PREFIX}converse", converse)
