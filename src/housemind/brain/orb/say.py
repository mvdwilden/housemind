"""What Vesta says back (E10.46, B-535): the answer first, short, in plain names.

A command is answered with what the devices show: "Klaar, het licht in de keuken is uit." What
does not react is never told as done (E10.46). What was already so, failed or is never done is
said too, in her own words – with variants in the je- and u-form, never the same twice in a row
(``knowledge/vesta``). Names come from the house's plain names (E10.7): "de lampen in de keuken",
never an id, a brand or a status light.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from housemind.brain.names import sentence_case, tidy

if TYPE_CHECKING:
    from housemind.brain.orb.act import Result, Step

MOVING = ("open", "closed")  # a cover is on its way after its command
# Which of the fixed limits it was, in words (orb.never): by what it is, else by the limit.
NEVER_DOMAIN = {"alarm_control_panel": "alarm", "scene": "scene", "script": "scene"}
NEVER_LIMIT = {
    "alarm_disarm": "alarm",
    "cooking_on": "cooking",
    "protected_by_admin": "protected",
    "valve_open": "tap",
}


class Words:
    def __init__(self, hm: Any) -> None:
        self.hm = hm

    def t(self, lang: str, key: str, **params: Any) -> str:
        return str(self.hm.languages.text(lang, key, **params))

    def fact(self, lang: str, topic: str, user_id: str | None, **facts: Any) -> str:
        return str(
            self.hm.vesta_fact(lang, topic, user_id, **{k: str(v) for k, v in facts.items()})
        )

    def names(self, entity_ids: list[str], lang: str, case: str = "nom") -> tuple[str, bool, str]:
        """How they are called together, whether that is more than one, and the gender."""
        names = self.hm.names
        leaves = names._leaves(entity_ids)
        said = (
            names.group(entity_ids, lang, case)
            if len(leaves) > 1
            else names.device(entity_ids[0], lang, case)
        )
        thing = names.thing(leaves[0], lang) if leaves else None
        return said, len(leaves) > 1, thing.gender if thing is not None else "m"

    def value(self, one: Step, lang: str) -> str:
        data = one.data
        if "temperature" in data:
            value = float(data["temperature"])
            return str(self.hm.languages.degrees(lang, value, 0 if value.is_integer() else 1))
        for key in ("brightness_pct", "position", "percentage"):
            if key in data:
                turned = key == "position" and self.hm._other_way(one.entity_id)
                return f"{100 - int(data[key]) if turned else int(data[key])}%"  # how far out
        return ""

    def clause(self, steps: list[Step], lang: str, already: bool = False) -> str:
        """ "het licht in de keuken is uit", "de rolluiken in de woonkamer gaan dicht"."""
        lexicon = self.hm.names._lexicon(lang)
        parts: list[str] = []
        by_state: dict[str, list[Step]] = {}
        for one in steps:
            key = f"set:{self.value(one, lang)}" if one.state == "set" else one.state
            by_state.setdefault(key, []).append(one)
        for key, group in by_state.items():
            ids = [s.entity_id for s in group]
            said, many, gender = self.names(ids, lang)
            number = "many" if many else "one"
            if key.startswith("set:"):
                parts.append(self.t(lang, f"orb.clause.set_{number}", thing=said, value=key[4:]))
                continue
            state = lexicon.state(key, gender, many) if lexicon is not None else key
            moving = not already and key in MOVING and group[0].entity_id.startswith("cover.")
            kind = "moving" if moving else "is"  # her sentence itself says it was already so
            parts.append(self.t(lang, f"orb.clause.{kind}_{number}", thing=said, state=state))
        joiner = self.t(lang, "ui.and")
        text = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} {joiner} {parts[-1]}"
        return tidy(lang, text)

    def result(self, result: Result, lang: str, user_id: str | None) -> str:
        """What happened, as the devices themselves show it."""
        sentences: list[str] = []
        if result.done:
            what = self.clause(result.done, lang)
            if result.failed:
                failed, _, _ = self.names([s.entity_id for s in result.failed], lang)
                sentences.append(self.fact(lang, "orb_partly", user_id, done=what, failed=failed))
            else:
                sentences.append(self.fact(lang, "orb_done", user_id, done=what))
            if any(s.state == "off" and s.entity_id.startswith("climate.") for s in result.done):
                sentences.append(self.t(lang, "orb.heating_stays_off"))
        elif result.failed:
            failed, _, _ = self.names([s.entity_id for s in result.failed], lang)
            sentences.append(self.fact(lang, "orb_failed", user_id, failed=failed))
        if result.waiting:
            thing, _, _ = self.names([s.entity_id for s in result.waiting], lang)
            sentences.append(self.fact(lang, "orb_waiting", user_id, thing=thing))
        if result.already and not result.done:
            what = self.clause(result.already, lang, already=True)
            sentences.append(self.fact(lang, "orb_already", user_id, done=what))
        refused = [r for _, r in result.refused]
        if refused:
            sentences.append(self.refused(refused[0], result.refused[0][0], lang, user_id))
        return " ".join(s for s in sentences if s) or self.fact(
            lang, "orb_failed", user_id, failed=""
        )

    def refused(self, reason: str, one: Step, lang: str, user_id: str | None) -> str:
        """Why the gate said no, in one sentence."""
        code, _, limit = reason.partition(":")
        if code == "hard_limit":
            domain = one.entity_id.split(".", 1)[0]
            kind = NEVER_DOMAIN.get(domain) or NEVER_LIMIT.get(limit, "door")
            return self.fact(lang, "orb_never", user_id, why=self.t(lang, f"orb.never.{kind}"))
        thing, _, _ = self.names([one.entity_id], lang)
        if code in ("action_not_allowed", "not_allowed", "unknown_device_kind") or code.startswith(
            "value"
        ):
            return self.fact(lang, "orb_cannot", user_id, thing=thing)
        said = self.t(lang, f"gate.reason.{code}")  # an alarm, not yet on, paused …: plainly
        if said.startswith("gate.reason."):
            return self.fact(lang, "orb_cannot", user_id, thing=thing)
        return sentence_case(said)
