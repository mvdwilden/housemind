"""No text nothing shows, and no key twice (audit P3-20). Some fifty texts per language were of
screens that are gone: every one was translated four times, and the Help sent people to two of
those places. The search: a text's key stands in full in the program or in a knowledge file, or
it is put together from a part that changes – then its group is in ``PUT_TOGETHER`` below.

A new text that fails here is either not used yet (use it, or leave it out), or its key is put
together: then add its group, as narrow as it can be."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = ROOT / "knowledge" / "languages"
PLURAL = {"one", "other"}  # or only "other", where one is said another way

# The keys that are put together while running. ``*`` is one part that changes; ``{a,b}`` are
# the only words that can stand there.
GROUPS = """
action.* ai.status.* appliance.state.* appliance.signal.* appliance_kinds.* appliance_signals.*
ai.why.{off,not_configured,needs_consent,budget,too_soon,timeout,unreachable,bad_answer}
ai.why.{not_understood,cut_off,day_limit} area_roles.* ask.* ask.planned.* ask.planned.when.*
ask.stand_reason.* bedtime.item.{open,unlocked,light} daily_words.* days.kind.* days.line.*
days.said.* days.words.* device_kinds.* emergency.* energy.step.*_* energy.tip.*
energy.ui.after.{boiler,heat_pump,appliance,export} energy.why.* energy_words.* explain.days.*
explain.known.* explain.when.* gate.reason.* help.*.* house_outdoors.* later.how.*
later.moment.* later.unknown.* levels.* living_house.sun.* mind.saw.mode_* mind.short.*
naming.group.* notify.ai_budget_* notify.alarm.arm_* notify.alarm.self_*
notify.answer.{always,hour,softer_light,softer_close,softer_open}
notify.automation_* notify.camera.line.* notify.camera.mute.{person,vehicle,doorbell}
notify.camera.{person,vehicle,doorbell,package,glass,baby,bark,car_alarm,horn,siren}
notify.care.* notify.energy_rest.* notify.house.*
notify.knowledge.{measures,opening_yes,opening_no,status_led}
notify.knowledge.{covering_yes,covering_no,lamp_yes,lamp_no,button_yes,button_no}
notify.knowledge.{rolled_up_yes,rolled_up_no}
notify.knowledge.{senses_motion,senses_occupancy,leads_out_yes}
energy.ui.{saved_kwh_less,saved_kwh_more} notify.left_out.of_language.{vesta,names,manual,news}
notify.knowledge.{works_alarm,works_cooking,works_water,works_valve,works_gas}
notify.sunscreen_out.{wind,wet}
notify.left_out.part_{energy,speech,water,scenes,link,daylight,history} notify.link.*
notify.maintenance.{battery,battery_pct,offline,offline_safety,filter,lux_blind,problem}
notify.maintenance.{problem_danger,battery_safety,battery_safety_pct}
notify.phone_push.{key,environment} phone.call_over.*
notify.outside_* notify.tidy.found.* notify.tidy.update_*
notify.title.{emergency,important,learning} notify.voice_{key,free,budget_warn,budget_empty}
notify.{emergency,heard}_* orb.clause.*_*
orb.kind_name.* orb.kinds.* orb.never.* orb.when.*
orb.words.{on,off,open,close,stop,warmer,colder,brighter,dimmer,pause,play} play.condition.*
play.emergency.* play.jump.* play.panels.* play.price.* play.speed.slower* play.speed.x*
play.story.*.expect play.story.*.title play.story.*.what
privacy.{stored_title,stored,out_title,out,see_title,see,rights_title,rights} reason.*
report.domain.* report.line.learned_* rhythm.day.* rhythm.detail.*
rhythm.legend.{sleep,morning,away,home} rhythm.moment.* rhythm.now.how.* rhythm.now.part.*
rhythm.other.{vacation,guests} rhythm.sentence.* room_drawings.* rules.action.*
rules.action_device.* rules.skill_* rules.words.{on,off,open,close}
safe.{older,failed,newer,damaged,unwritable,full,start,connection}
say.{alarm_again,alarm_again_house,smoke_again,smoke_again_house,carbon_monoxide_again}
say.{carbon_monoxide_again_house,inactive,attention,learning}
scenes.name.{cooking,dinner,work,reading} scenes.words.*
show.part.{solar,battery,charger,garage} show.sky.* skills.* stands.colour.* stands.stand.*
steps.{off,left_alone} tabs.{home,energy} tabs_short.* talk.know.part.* talk.know.state.*
talk.know.work.* talk.know.{have,done,doing} ui.parts.does.*
talk.mode_name.*
talk.mode_* talk.settings.* talk.words.* test.play.state.{done,back,kept,left} test.pretend.*
orb.words.{show,camera,bell,outside,at_door,look_fill} phone.camera.*
test.phone.tone.* test.phone.who.* test.phone.{gone,no_phone,not_active}
ui.about_facts.*_label ui.automations.group.* ui.automations.state.* ui.automations.take_over.*
ui.camera.kind.* ui.day.camera.* ui.day.{light,cover,climate}
ui.devices.camera.{event,binary,count} ui.devices.group.{zigbee2mqtt,zha,hue,deconz,ha}
ui.devices.switch.{over,follows,follows_ours} ui.domain.*
ui.energy.basis.{set_market,set_all_in,market,all_in,no_extra,extra,unknown}
ui.energy.block.{preheat,precool,start} ui.energy.clock.doing.* ui.energy.day.* ui.energy.goals.*
ui.energy.limit.*
ui.energy.legend.{house,boiler,from_grid,to_grid,from_battery,to_battery,car,extra,gap}
ui.energy.now.{solar,from_grid,to_grid,battery,car,charging,giving,idle,plugged}
ui.energy.parts.{boiler,heat_pump,appliance,export} ui.energy.price_modes.* ui.energy.row.*
ui.energy.today.{solar_kwh,import_kwh,export_kwh,house_kwh,battery_in_kwh}
ui.energy.today.{battery_out_kwh,car_kwh} ui.energy.without.* ui.filter.cause.* ui.filter.kind.*
ui.filter.part.{lighting,covers,climate,air,media,cleaning,garden,water,security}
ui.filter.part.{messages} ui.filter.step.* ui.filter.title.{state} ui.function.* ui.gate_means.*
ui.gate_step.* ui.integration.state_* ui.intro.vesta.* ui.knowledge.detector.* ui.knowledge.empty.*
ui.knowledge.is.*
ui.knowledge.kind.* ui.knowledge.origin.{yes,no}
ui.knowledge.room.{guest_room,bedroom,bathroom,toilet,kitchen,dining,living,hall,office}
ui.knowledge.room.{utility,garage,outside} ui.knowledge.source.{behaviour,rules,person}
ui.knowledge.state.* ui.knowledge.switch.* ui.knowledge.tile.* ui.knowledge.what.*_*
ui.knowledge.why.{appliance,with_lamp,warms,damp,stuffy,sunset,opening_yes,opening_no}
ui.knowledge.why.{status_led_yes,status_led_no,one_door_yes,covering_yes,covering_no}
ui.knowledge.why.{detector_yes,detector_no,lamp_yes,lamp_no,button_yes,button_no}
ui.knowledge.why.{rolled_up_yes,rolled_up_no}
ui.knowledge.why.{senses,senses_yes,senses_no,leads_out_yes,leads_out_no}
ui.knowledge.senses.{motion,occupancy}
ui.knowledge.why.{works_alarm,works_cooking,works_water,works_valve,works_gas}
ui.knowledge.works.*
ui.list.as.* ui.list.{available}
ui.logbook.ai_purpose.* ui.logbook.alarm.mode.* ui.logbook.check_* ui.logbook.group.{room}
ui.logbook.periods.* ui.logbook.said.* ui.logbook.via.*
ui.logbook.{done,watched,others,notices,talks}
ui.logbook.by.* ui.logbook.other.*
ui.mic.steps.*
ui.mic.{insecure_ha_ios,insecure_ha_android,denied,frame,insecure,no_device,other}
ui.naming.fresh.* ui.naming.kind.* ui.naming.log.* ui.naming.nothing_now.* ui.naming.why.*.*
ui.naming.{keep,short,keep_note,short_note} ui.notice.later.* ui.notifications.*
ui.notifications.kind.*
ui.orb_legend.{open,calm,thinking,learning,attention,paused,sleeping,secured,emergency}
ui.outcome.* ui.prefs.address_* ui.prefs.amount_* ui.prefs.briefing_* ui.prefs.text_*
ui.prefs.timing_* ui.ready.count.* ui.ready.counter.* ui.ready.flag.* ui.ready.n.*
ui.ready.own.{goes,asks} ui.ready.proof.no_sensor* ui.ready.steer.own.*
ui.ready.steer.{left_on,kept_off,not_done}
ui.ready.{again_observe,again_propose} ui.rules.category.* ui.settings.ai_place.*
ui.settings.ai_task.* ui.settings.file.refused.{newer,damaged,failed} ui.settings.gemini.status.*
ui.settings.phone_app.status.{no_key,key,environment,no_phone,on}
ui.settings.phone_app.tried.{sent,no_key,no_phone,key,environment,failed}
ui.settings.phone_app.error.{key,key_id,team_id}
ui.settings.gemini.error.* ui.settings.gemini.{female,male,high,medium,low} ui.settings.provider.*
ui.settings.security.self_* ui.settings.themes.problem.* ui.settings.themes.role.*
ui.setup.steps.* ui.sheet.{orb,preferences,settings,about,room,readiness,tidy} ui.stands.can.*
ui.stands.keep.{stands,stands_hint,auto,auto_hint,on_hint,off_hint} ui.stands.source.*
ui.stands.tone.* ui.stands.wait.{line_learned,line_start,line_along_now,line_along}
ui.stands.what.* ui.state.*
ui.tablet.alarm.{burglary,burglary_advice,smoke,smoke_advice,carbon_monoxide}
ui.tablet.alarm.{carbon_monoxide_advice,gas,gas_advice}
ui.temps.from.{learned,start,start_away_heat,start_away_cool}
ui.temps.{home,home_sub,sleep,sleep_sub,away} ui.tidy.choice.*
ui.tidy.issue.{entity_not_defined,statistics_not_defined,entity_unavailable}
ui.tidy.issue.{entity_state_non_numeric,entity_negative_state}
ui.tidy.issue.{entity_unexpected_unit_energy,entity_unexpected_unit_gas}
ui.tidy.issue.{entity_unexpected_unit_water,entity_unexpected_state_class}
ui.tidy.issue.{entity_unexpected_device_class,recorder_untracked} ui.tidy.kind.*
ui.tidy.mark.{always,dark,hours} ui.tidy.missing.* ui.tidy.off_reason.* ui.tidy.role.*
ui.tidy.short.* ui.tidy.state.* ui.tidy.system.backup_* ui.tidy.system.disk_*
ui.tidy.system.ring.part.* ui.tidy.tab.* ui.tidy.update.after.* ui.tidy.update.error_kind.*
ui.tidy.update.part.{os,supervisor}
ui.tidy.what.{device_down,unavailable,not_provided,not_provided_group,unavailable_group}
ui.tidy.what.{meter_still_group,integration_silent} ui.tour.*.text ui.tour.*.title
ui.vesta.choice.* ui.vesta.now.* ui.view.{cards} ui.weekday.* weather.* when.*.ask when.*.do
when.*.would when.day.* when.detail.day_rhythm_* when.detail.measure.* when.detail.sleep_*
when.part.* when.thing.{covers,heating,fans,valve,tv,vacuum,mower} when.unknown.{wake,bed}
"""
PUT_TOGETHER = GROUPS.split()

# Texts only an earlier version put in the logbook or in a notification. Those stay readable
# after an update; remove them when nobody can come from such a version any more.
EARLIER = {
    "action.energy_battery_*": "HouseMind steered the home battery until 0.4.11",
    "energy.why.battery_*": "the same",
    "energy.why.car_*": "HouseMind steered the car charger until 0.4.11",
    "notify.restore_after_step": "until 0.4.26 a question; since then it goes by itself",
}
# Words that come from Home Assistant, not from this program.
FROM_HA = {"weather.exceptional"}


def _pattern(group: str) -> re.Pattern[str]:
    parts = re.split(r"(\*|\{[^}]*\})", group)
    return re.compile(
        "".join(
            "[a-zA-Z0-9_-]+"
            if part == "*"
            else f"(?:{'|'.join(map(re.escape, part[1:-1].split(',')))})"
            if part.startswith("{")
            else re.escape(part)
            for part in parts
        )
        + "$"
    )


def _keys(texts: dict[str, Any], before: str = "") -> Iterator[str]:
    """Every text by its key; one with a singular and a plural is one text."""
    if (set(texts) >= PLURAL and isinstance(texts["one"], str)) or set(texts) == {"other"}:
        yield before
        texts = {k: v for k, v in texts.items() if k not in PLURAL}
    for key, value in texts.items():
        name = f"{before}.{key}" if before else str(key)
        if isinstance(value, dict):
            yield from _keys(value, name)
        else:
            yield name


def _python(path: Path) -> Iterator[str]:
    """The strings in the program, without what only explains it."""
    tree = ast.parse(path.read_text())
    explains = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in explains:
                yield node.value
        elif isinstance(node, ast.keyword) and node.arg:
            yield node.arg
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            yield node.target.id


def _screen(path: Path) -> Iterator[str]:
    code = re.sub(r"(?m)^\s*//[^\n]*$|<!--[\s\S]*?-->", "", path.read_text())
    yield from re.findall(r"[\"']([^\"'\n]*)[\"']", code)
    yield from re.findall(r"\b([a-zA-Z_]\w*)\??:", code)  # the words of an object
    yield from re.findall(r"`([^`]*)`", code)  # also over ${…}


def _knowledge(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, inside in value.items():
            yield str(key)
            yield from _knowledge(inside)
    elif isinstance(value, list):
        for inside in value:
            yield from _knowledge(inside)
    elif isinstance(value, str):
        yield value


@cache
def _said() -> frozenset[str]:
    """Every string in the program, the screens and the knowledge files (not the texts)."""
    found: set[str] = set()
    for path in (ROOT / "src" / "housemind").rglob("*.py"):
        found.update(_python(path))
    for kind in ("*.ts", "*.svelte"):
        for path in (ROOT / "frontend" / "src").rglob(kind):
            if ".test." not in path.name:
                found.update(_screen(path))
    for path in (ROOT / "knowledge").rglob("*.yaml"):
        if path.parent != LANGUAGES:
            found.update(_knowledge(yaml.safe_load(path.read_text())))
    return frozenset(found)


def _texts() -> list[str]:
    return list(_keys(yaml.safe_load((LANGUAGES / "en.yaml").read_text())))


def test_every_text_is_used() -> None:
    """Named in full, or in a group of keys that are put together."""
    said = _said()
    groups = [_pattern(group) for group in (*PUT_TOGETHER, *EARLIER)]
    unused = [
        key for key in _texts() if key not in said and not any(group.match(key) for group in groups)
    ]
    assert unused == []


def test_the_part_that_changes_is_a_word_of_the_program() -> None:
    """In a group too, a text can be left over: then the word at its end stands nowhere."""
    said = _said()
    words = {word for text in said for word in re.split(r"[^A-Za-z]+", text)}
    groups = [_pattern(group) for group in PUT_TOGETHER]
    earlier = [_pattern(group) for group in EARLIER]
    left = [
        key
        for key in _texts()
        if key not in said
        and key not in FROM_HA
        and not any(group.match(key) for group in earlier)
        and any(group.match(key) for group in groups)
        and not key.startswith("help.")  # a question and an answer per number, all shown
        and any(word not in words for word in re.split(r"[^A-Za-z]+", key.rsplit(".", 1)[1]))
    ]
    assert left == []


@pytest.mark.parametrize("groups", [PUT_TOGETHER, list(EARLIER)], ids=["now", "earlier"])
def test_every_group_still_has_texts(groups: list[str]) -> None:
    """A group whose texts are gone goes too, or it hides the next one that is not used."""
    texts = _texts()
    assert [g for g in groups if not any(_pattern(g).match(key) for key in texts)] == []


def test_the_program_names_every_group() -> None:
    """The fixed beginning of a group stands in the program."""
    everything = "\n".join(_said())
    start = {group: re.split(r"[*{]", group)[0].rstrip("._") for group in PUT_TOGETHER}
    assert [group for group, name in start.items() if name not in everything] == []


class _Strict(yaml.SafeLoader):
    """A key twice in one part is a mistake: the first is lost without a word."""


def _no_double(loader: yaml.SafeLoader, node: yaml.MappingNode) -> dict[Any, Any]:
    seen: dict[Any, int] = {}
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=True)  # type: ignore[no-untyped-call]
        line = key_node.start_mark.line + 1
        assert key not in seen, f"“{key}” on line {seen[key]} and again on line {line}"
        seen[key] = line
    return yaml.SafeLoader.construct_mapping(loader, node, deep=True)


_Strict.add_constructor("tag:yaml.org,2002:map", _no_double)


@pytest.mark.parametrize(
    "path",
    sorted((ROOT / "knowledge").rglob("*.yaml")),
    ids=lambda p: p.relative_to(ROOT / "knowledge").as_posix(),
)
def test_no_key_stands_twice(path: Path) -> None:
    """The Dutch text for a filter to replace stood there twice."""
    yaml.load(path.read_text(), _Strict)


def test_a_double_key_is_found() -> None:
    with pytest.raises(AssertionError, match="again on line 3"):
        yaml.load("part:\n  filter: a\n  filter: b\n", _Strict)


def test_every_command_of_the_server_is_used_by_a_screen() -> None:
    """A command no screen sends is only a way in: ``thresholds`` was left from a card that is
    gone; the settings file sets them (E4.15)."""
    server = (ROOT / "src" / "housemind" / "server" / "web.py").read_text()
    commands = set(re.findall(r"async def on_(\w+)\(self, data", server))
    said = {
        word
        for kind in ("*.ts", "*.svelte")
        for path in (ROOT / "frontend" / "src").rglob(kind)
        if ".test." not in path.name
        for word in _screen(path)
    }
    assert commands - said == set()
