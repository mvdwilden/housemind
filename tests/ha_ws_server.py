"""A tiny Home Assistant websocket server for testing the real client."""

from __future__ import annotations

import asyncio
from typing import Any

from aiohttp import WSMsgType, web

TOKEN = "test-token"
USER_ID = "supervisor-user"


class FakeWsServer:
    def __init__(self) -> None:
        self.user_list_calls = 0
        self.states: dict[str, dict[str, Any]] = {
            "light.kitchen": {
                "entity_id": "light.kitchen",
                "state": "off",
                "attributes": {"supported_color_modes": ["brightness"], "friendly_name": "Kitchen"},
                "last_changed": "2026-10-17T18:00:00+00:00",
                "context": {"id": "c0", "user_id": None, "parent_id": None},
            },
            "automation.kitchen_light": {
                "entity_id": "automation.kitchen_light",
                "state": "on",
                "attributes": {"friendly_name": "Kitchen light at motion", "id": "1700000000"},
                "last_changed": "2026-10-17T18:00:00+00:00",
                "context": {"id": "c1", "user_id": None, "parent_id": None},
            },
        }
        self.automation_configs: dict[str, dict[str, Any]] = {
            "automation.kitchen_light": {
                "id": "1700000000",
                "alias": "Kitchen light at motion",
                "triggers": [
                    {"trigger": "state", "entity_id": "binary_sensor.kitchen_motion", "to": "on"}
                ],
                "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.kitchen"}}],
            }
        }
        self.subscriptions: dict[str, list[int]] = {}
        self.sockets: list[web.WebSocketResponse] = []
        self.calls: list[dict[str, Any]] = []
        self._ctx = 0
        self.version = "2026.10.1"
        self.starting = 0  # how many more times get_config says HA is still starting
        self.accepting = True  # False: HA is away (restarting)
        self.hanging_up = 0  # how many more times the line drops right after signing in
        self.silent = 0  # how many more times it opens and closes without a word
        self.refuse: dict[str, str] = {}  # what it does not answer, with the error's code
        self.replace: dict[str, Any] = {}  # an odd answer in place of the usual one
        self.speaking_s = 0.0  # how long an announcement takes to be said
        self.temperature_unit: str | None = None  # the unit Home Assistant is set to
        self.forecast: list[dict[str, Any]] = []  # what weather.get_forecasts answers
        self.history: dict[str, list[dict[str, Any]]] = {}  # the recorder's rows per entity
        self.pipelines: list[dict[str, Any]] = []  # its Assist pipelines
        self.platforms: dict[str, str] = {}  # which integration an entity is of

    async def drop(self) -> None:
        """Home Assistant restarts: every connection closes and new ones are refused."""
        self.accepting = False
        self.subscriptions.clear()
        for ws in list(self.sockets):
            await ws.close()
        self.sockets.clear()

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/api/websocket", self.handle)
        return app

    async def handle(self, request: web.Request) -> web.WebSocketResponse:
        if not self.accepting:
            raise web.HTTPBadGateway()
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        if self.silent > 0:
            self.silent -= 1
            await ws.close()
            return ws
        self.sockets.append(ws)
        await ws.send_json({"type": "auth_required", "ha_version": self.version})
        auth = await ws.receive_json()
        if auth.get("access_token") != TOKEN:
            await ws.send_json({"type": "auth_invalid", "message": "bad"})
            await ws.close()
            return ws
        await ws.send_json({"type": "auth_ok", "ha_version": self.version})
        if self.hanging_up > 0:
            self.hanging_up -= 1
            self.sockets.remove(ws)
            await ws.close()
            return ws
        async for msg in ws:
            if msg.type is not WSMsgType.TEXT:
                continue
            await self._handle(ws, msg.json())
        return ws

    def _still_starting(self) -> bool:
        if self.starting > 0:
            self.starting -= 1
            return True
        return False

    async def _result(self, ws: web.WebSocketResponse, msg_id: int, result: Any) -> None:
        await ws.send_json({"id": msg_id, "type": "result", "success": True, "result": result})

    async def _handle(self, ws: web.WebSocketResponse, msg: dict[str, Any]) -> None:
        kind = str(msg.get("type"))
        if kind in self.refuse:
            error = {"code": self.refuse[kind], "message": kind}
            await ws.send_json(
                {"id": msg["id"], "type": "result", "success": False, "error": error}
            )
            return
        if kind in self.replace:
            await self._result(ws, msg["id"], self.replace[kind])
            return
        msg_id = msg["id"]
        kind = msg["type"]
        if kind == "auth/current_user":
            await self._result(ws, msg_id, {"id": USER_ID, "name": "Supervisor"})
        elif kind == "get_config":
            await self._result(
                ws,
                msg_id,
                {
                    "version": self.version,
                    "state": "NOT_RUNNING" if self._still_starting() else "RUNNING",
                    "language": "nl",
                    "country": "NL",
                    "time_zone": "Europe/Amsterdam",
                    **(
                        {"unit_system": {"temperature": self.temperature_unit}}
                        if self.temperature_unit
                        else {}
                    ),
                },
            )
        elif kind == "history/history_during_period":
            await self._result(ws, msg_id, self.history)
        elif kind == "logbook/get_events":
            await self._result(ws, msg_id, [])
        elif kind == "call_service" and msg["domain"] == "weather":
            entity_id = msg["target"]["entity_id"]
            response = {entity_id: {"forecast": self.forecast}}
            await self._result(ws, msg_id, {"response": response})
        elif kind == "subscribe_events":
            self.subscriptions.setdefault(msg["event_type"], []).append(msg_id)
            await self._result(ws, msg_id, None)
        elif kind == "get_states":
            await self._result(ws, msg_id, list(self.states.values()))
        elif kind == "config/floor_registry/list":
            await self._result(ws, msg_id, [{"floor_id": "ground", "name": "Ground", "level": 0}])
        elif kind == "config/area_registry/list":
            await self._result(
                ws, msg_id, [{"area_id": "kitchen", "name": "Kitchen", "floor_id": "ground"}]
            )
        elif kind == "config/device_registry/list":
            await self._result(
                ws, msg_id, [{"id": "dev1", "name": "Kitchen lamp", "area_id": "kitchen"}]
            )
        elif kind == "config/entity_registry/list":
            await self._result(
                ws,
                msg_id,
                [
                    {
                        "entity_id": "light.kitchen",
                        "id": "reg-1",
                        "device_id": "dev1",
                        "platform": "demo",
                    }
                ],
            )
        elif kind == "automation/config":
            config = self.automation_configs.get(msg["entity_id"])
            if config is None:
                await ws.send_json(
                    {
                        "id": msg_id,
                        "type": "result",
                        "success": False,
                        "error": {"code": "not_found", "message": "Entity not found"},
                    }
                )
            else:
                await self._result(ws, msg_id, {"config": config})
        elif kind == "config/auth/list":
            self.user_list_calls += 1
            await self._result(
                ws,
                msg_id,
                [{"id": "u1", "name": "Admin", "group_ids": ["system-admin"], "is_active": True}],
            )
        elif kind == "get_services":
            await self._result(ws, msg_id, {"light": {"turn_on": {}, "turn_off": {}}})
        elif kind == "call_service" and msg["domain"] == "assist_satellite":
            # An announcement answers once it has been said; one that cannot be said at once.
            self.calls.append(msg)
            if msg["target"]["entity_id"] not in self.states:
                await ws.send_json(
                    {
                        "id": msg_id,
                        "type": "result",
                        "success": False,
                        "error": {"code": "not_found", "message": "no such satellite"},
                    }
                )
                return
            await asyncio.sleep(self.speaking_s)
            await self._result(ws, msg_id, {})
        elif kind == "config/entity_registry/get":
            found = {"entity_id": msg["entity_id"], "platform": self.platforms[msg["entity_id"]]}
            await self._result(ws, msg_id, found)
        elif kind == "assist_pipeline/pipeline/list":
            await self._result(ws, msg_id, {"pipelines": [dict(p) for p in self.pipelines]})
        elif kind == "assist_pipeline/pipeline/update":
            pipeline = next(p for p in self.pipelines if p["id"] == msg["pipeline_id"])
            pipeline.update({k: v for k, v in msg.items() if k not in ("id", "type")})
            # As Home Assistant, before it answers: every list of assistants gets the names of
            # now, and one whose choice is gone goes to "preferred".
            options = ["preferred", *sorted(str(p["name"]) for p in self.pipelines)]
            for state in self.states.values():
                if "preferred" in state["attributes"].get("options", []):
                    state["attributes"]["options"] = options
                    state["state"] = state["state"] if state["state"] in options else "preferred"
            await self._result(ws, msg_id, dict(pipeline))
        elif kind == "call_service" and msg["domain"] == "select":
            self.calls.append(msg)
            state = self.states[msg["target"]["entity_id"]]
            if msg["service_data"]["option"] not in state["attributes"]["options"]:
                error = {"code": "service_validation_error", "message": "not a valid option"}
                answer = {"id": msg_id, "type": "result", "success": False, "error": error}
                await ws.send_json(answer)
                return
            state["state"] = msg["service_data"]["option"]
            await self._result(ws, msg_id, {"context": {"id": "srv-select"}})
        elif kind == "call_service":
            self.calls.append(msg)
            self._ctx += 1
            context = {"id": f"srv-{self._ctx}", "user_id": USER_ID, "parent_id": None}
            entity_id = msg["target"]["entity_id"]
            old = self.states[entity_id]
            new = {
                **old,
                "state": "on" if msg["service"] == "turn_on" else "off",
                "context": context,
            }
            self.states[entity_id] = new
            # Send the event *before* the result, like a busy HA can do.
            await self.push_state_changed(entity_id, old, new)
            await self._result(ws, msg_id, {"context": context})
        else:
            await ws.send_json(
                {
                    "id": msg_id,
                    "type": "result",
                    "success": False,
                    "error": {"code": "unknown", "message": kind},
                }
            )

    async def push_event(
        self, event_type: str, data: dict[str, Any], context: dict[str, Any] | None = None
    ) -> None:
        """Any other event Home Assistant fires, such as ``automation_triggered`` (E4.20)."""
        for ws in self.sockets:
            for sub_id in self.subscriptions.get(event_type, []):
                event = {"event_type": event_type, "data": data, "context": context or {}}
                await ws.send_json({"id": sub_id, "type": "event", "event": event})

    async def push_state_changed(
        self, entity_id: str, old: dict[str, Any], new: dict[str, Any]
    ) -> None:
        for ws in self.sockets:
            for sub_id in self.subscriptions.get("state_changed", []):
                await ws.send_json(
                    {
                        "id": sub_id,
                        "type": "event",
                        "event": {
                            "event_type": "state_changed",
                            "data": {"entity_id": entity_id, "old_state": old, "new_state": new},
                        },
                    }
                )
