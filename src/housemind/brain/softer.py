"""An answer between yes and no (E10.56, B-617): "Zal ik het licht uitdoen?" – dim it; "Zal ik de
gordijnen sluiten?" – half. Only where the device can, so no button promises what does not
happen."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from housemind.brain.shade import SCREEN
from housemind.world.coverings import AWNING_CLASS

if TYPE_CHECKING:
    from housemind.brain.levels import LightLevels
    from housemind.brain.proposals import Proposal
    from housemind.core.model import HouseModel

SET_POSITION = 4  # cover feature: a position
HALF = 50  # %


@dataclass(frozen=True, slots=True)
class Softer:
    """What it does instead, and the word on its button: ``notify.answer.<word>``."""

    action: str
    data: dict[str, Any]
    word: str


def softer(proposal: Proposal, model: HouseModel, levels: LightLevels) -> Softer | None:
    """The milder way for this question, or None: a lamp that only goes on and off, a cover
    without a position, a sunscreen (it is in or out), or something else altogether."""
    entity = model.entities.get(proposal.entity_id)
    if entity is None or proposal.facts.get("planned_for"):
        return None
    if proposal.action == "light.turn_off" and entity.domain == "light":
        if levels.can(entity.entity_id) == "onoff":
            return None
        pct = levels.standen(entity.entity_id).pct[0]  # its own Gedimd (E5.11)
        return Softer("light.turn_on", {"brightness_pct": pct}, "softer_light")
    if proposal.action in ("cover.close_cover", "cover.open_cover") and entity.domain == "cover":
        sunscreen = proposal.skill == SCREEN or entity.device_class == AWNING_CLASS
        if sunscreen or not entity.supported_features & SET_POSITION:
            return None
        word = "softer_close" if proposal.action == "cover.close_cover" else "softer_open"
        return Softer("cover.set_cover_position", {"position": HALF}, word)
    return None
