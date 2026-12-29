"""The smart home, through Home Assistant: free, runs in your own house, and knows nearly every brand. Locks, alarms, garage doors
and the like always wait for your click."""

from __future__ import annotations

import os
import re
from typing import Any

import httpx

from ultron.system import likeness
from ultron.tools import ToolError, tool

SAFE = {"light", "switch", "fan", "climate", "cover", "scene", "script", "media_player", "input_boolean", "humidifier", "vacuum"}
GUARDED = {"lock", "alarm_control_panel", "valve", "siren"}
DOORS = {"garage", "door", "gate"}
WHEN = r"light|lamp|fan|heat|thermostat|\bac\b|plug|switch|blind|curtain|door|lock|garage|alarm|scene|home|house|room|turn (?:on|off)|vacuum|tv"


def ready() -> bool:
    return bool(os.environ.get("HOME_ASSISTANT_URL") and os.environ.get("HOME_ASSISTANT_TOKEN"))


def _ask(path: str, body: dict[str, Any] | None = None) -> Any:
    if not ready():
        raise ToolError("Your smart home isn't connected. Add HOME_ASSISTANT_URL and HOME_ASSISTANT_TOKEN to the settings file.")
    url = f"{os.environ['HOME_ASSISTANT_URL'].rstrip('/')}/api/{path}"
    try:
        with httpx.Client(timeout=10, headers={"Authorization": f"Bearer {os.environ['HOME_ASSISTANT_TOKEN']}"}) as http:
            r = http.get(url) if body is None else http.post(url, json=body)
    except httpx.HTTPError:
        raise ToolError("I can't reach Home Assistant. Is it running, and are you at home?") from None
    if r.status_code in (401, 403):
        raise ToolError("Home Assistant doesn't accept the token. Make a new one in your profile there.")
    if r.status_code >= 400:
        raise ToolError(f"Home Assistant answered with error {r.status_code}.")
    return r.json()


def _name(d: dict[str, Any]) -> str:
    return str(d["attributes"].get("friendly_name") or d["entity_id"].partition(".")[2].replace("_", " "))


def _guarded(d: dict[str, Any]) -> bool:
    return d["entity_id"].partition(".")[0] in GUARDED or d["attributes"].get("device_class") in DOORS


def find(name: str) -> list[dict[str, Any]]:
    """The device somebody means. "Bedroom lights" can be several."""
    known = [d for d in _ask("states") if d["entity_id"].partition(".")[0] in SAFE | GUARDED]
    want = re.sub(r"^(?:the|my|all(?: the)?) ", "", name.strip().lower())
    fit = [(likeness(want, _name(d)), d) for d in known]
    if want.endswith("s") and len(want) > 3:
        room, kind = want[:-1], want[:-1].split()[-1]
        many = [d for d in known if all(w in f"{_name(d)} {d['entity_id']}".lower() for w in room.split())] or (
            [d for d in known if d["entity_id"].startswith(kind + ".")] if room == kind else [])
        if many:
            return many
    top = max((f for f, _ in fit), default=0)
    found = [d for f, d in fit if f == top and top >= 0.6]
    if not found:
        raise ToolError(f"I can't find {name} in your smart home.")
    if len(found) > 1:
        raise ToolError(f"Which one: {', '.join(_name(d) for d in found[:5])}?")
    return found


def _do(d: dict[str, Any], action: str, value: float | None) -> None:
    kind, body = d["entity_id"].partition(".")[0], {"entity_id": d["entity_id"]}
    if action in ("on", "off", "toggle"):
        opens = {"on": "open_cover", "off": "close_cover", "toggle": "toggle"}
        service = opens[action] if kind == "cover" else "start" if kind == "vacuum" and action == "on" else "return_to_base" if kind == "vacuum" else (
            "turn_on" if kind in ("scene", "script") else "toggle" if action == "toggle" else f"turn_{action}")
    elif action in ("open", "close", "lock", "unlock"):
        service = action if kind == "lock" else f"{action}_{kind}"
    elif action == "set" and value is not None:
        service, key = {"light": ("turn_on", "brightness_pct"), "climate": ("set_temperature", "temperature"), "fan": ("set_percentage", "percentage"),
                        "cover": ("set_cover_position", "position"), "humidifier": ("set_humidity", "humidity")}.get(kind, ("", ""))
        if kind == "media_player":
            service, key, value = "volume_set", "volume_level", value / 100
        if not service:
            raise ToolError(f"{_name(d)} can only go on and off.")
        body[key] = value
    else:
        raise ToolError("I can turn it on or off, open or close it, or set it to a number.")
    _ask(f"services/{kind}/{service}", body)


@tool("Control a device in the user's smart home: lights, plugs, fans, heating, blinds, scenes. action is on, off, toggle, open, close or set (with value: percent, or degrees).",
      {"device": "string", "action": "string", "value": "number?"}, effect=True, when=WHEN)
def smart_home(device: str, action: str, value: float | None = None) -> str:
    found, action = find(device), action.strip().lower()
    if any(map(_guarded, found)):
        raise ToolError(f"{_name(next(d for d in found if _guarded(d)))} is a lock or a door. Use smart_lock, which waits for the user's click.")
    for d in found:
        _do(d, action, value)
    done = f"set to {value:g}" if action == "set" and value is not None else {"open": "open", "close": "closed", "toggle": "switched"}.get(action, action)
    return f"{_name(found[0]) if len(found) == 1 else f'{len(found)} devices'}: {done}."


@tool("Lock, unlock, open or close a lock, door, gate, garage or valve in the user's smart home. action is lock, unlock, open or close.",
      {"device": "string", "action": "string"}, effect=True, confirm=True, when=WHEN,
      preview=lambda device, action: {"title": f"{action.strip().capitalize()} {_name(find(device)[0])}?", "body": "", "action": action.strip().capitalize()})
def smart_lock(device: str, action: str) -> str:
    d = find(device)[0]
    if action.strip().lower() not in ("lock", "unlock", "open", "close"):
        raise ToolError("I can lock, unlock, open or close it.")
    if d["entity_id"].partition(".")[0] not in ("lock", "cover", "valve"):
        raise ToolError(f"I leave {_name(d)} to you: use its own app.")
    _do(d, action.strip().lower(), None)
    return f"{_name(d)}: asked to {action.strip().lower()}."


@tool("What a device or sensor in the user's smart home is doing, such as whether a light is on or how warm a room is. Empty lists what is on.", {"device": "string?"}, untrusted=True, when=WHEN + r"|warm|cold|sensor|temperature")
def home_state(device: str = "") -> str:
    every = _ask("states")
    if not device.strip():
        on = [_name(d) for d in every if d["entity_id"].partition(".")[0] in SAFE and d["state"] in ("on", "open", "playing", "heat", "cool")]
        return f"On right now: {', '.join(on[:12])}." if on else "Nothing is on."
    best = sorted(((likeness(device, _name(d)), d) for d in every), key=lambda x: -x[0])[:3]
    said = [f"{_name(d)}: {d['state']}{d['attributes'].get('unit_of_measurement') or ''}" for f, d in best if f >= 0.6]
    if not said:
        raise ToolError(f"I can't find {device} in your smart home.")
    return "; ".join(said) + "."
