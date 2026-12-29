"""The phone app in House settings (E11.65, design 180.5): the key of the Apple account the app
belongs to, whether notices work, and one to try it with. Only in a house where somebody uses
the app; everywhere else there is nothing to see of it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from housemind.brain.notify import Kind

if TYPE_CHECKING:
    from housemind.runtime import HouseMind

TOPIC = "phone_push"


def status(hm: HouseMind) -> str:
    if hm.push.key is None:
        return "no_key"
    if hm.push.trouble:
        return hm.push.trouble
    return "on" if hm.push.phones() else "no_phone"


def view(hm: HouseMind, user_id: str) -> dict[str, Any] | None:
    """For the administrator, never the key itself. None: nobody here has the app."""
    key = hm.push.key
    if key is None and not hm.chat.anybody():
        return None
    return {
        "status": status(hm),
        "hasKey": key is not None,
        "keyId": key.key_id if key is not None else "",
        "teamId": key.team_id if key is not None else "",
        "phones": hm.push.phones(),
        "mine": hm.push.phones(user_id),
        # Which phones, so that one that is lost or sold can go (E11.62).
        "list": [
            {
                "person": who,
                "phone": name,
                "name": next((p.name for p in hm._people if p.user_id == who), ""),
                "seen": seen.isoformat() if (seen := hm.chat.seen(who, name)) else None,
            }
            for who, name in hm.push.listed()
        ],
    }


async def remove(hm: HouseMind, user_id: str, phone: str) -> bool:
    """A phone that is lost or sold: nothing goes there any more. Whoever can still sign in on it
    is Home Assistant's to say."""
    if (user_id, phone) not in hm.push.listed():
        return False
    await hm.chat.signed_out(user_id, phone)
    return True


async def look(hm: HouseMind) -> None:
    """Apple does not take the key, or takes it again: the administrators hear it once."""
    if hm.push.key is not None and hm.push.trouble:
        if TOPIC not in hm._raised and hm.world is not None:
            await hm._raise(
                Kind.IMPORTANT,
                TOPIC,
                f"notify.phone_push.{hm.push.trouble}",
                {},
                hm.world.look(hm.clock.now()),
                concerns="admins",
            )
    else:
        await hm._resolve(TOPIC)
    await hm._notify()


async def try_out(hm: HouseMind, user_id: str, lang: str) -> str:
    """A notice to the phones of whoever asks for it, also while the app is open: which way it
    went, as a word for the window."""
    if hm.push.key is None:
        return "no_key"
    if not hm.push.phones(user_id):
        return "no_phone"
    number = hm.chat.add(user_id, hm.languages.text(lang, "phone.push_test"))
    return await hm.push.try_out(number, hm.vesta_name(lang))


__all__ = ["TOPIC", "look", "remove", "status", "try_out", "view"]
