"""Everything that leaves the house, in one list (E15.2, E15.4, 20.19).

Ten flows: the AI, knowledge updates, notifications on a phone, the phone app, its notices
through Apple, speech, Vesta's Gemini voice, talking freely with her, forwarding a question to
a conversation agent, and the diagnostics package; the anonymous count is gone (E15.3).
For each: what goes, when, what turns it off, which code sends it, and the word the privacy
statement uses for it in every language. ``tests/test_outbound.py`` keeps the code, this list
and the privacy statement the same: a new way out without a flow here, or a flow the
statement does not name, fails the test.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Flow:
    key: str
    what: str
    when: str
    off: str  # what turns it off
    code: tuple[str, ...]  # where it is sent: a module, a class or a function in it
    privacy: dict[str, str]  # a word the privacy statement uses for it, per language


FLOWS = (
    Flow(
        "ai",
        "a short question with neutral names, never people's names, address or recordings",
        "only after an administrator turned the AI on and said yes",
        "House settings › Vesta › AI",
        ("housemind.ai.providers",),
        {"nl": "AI", "en": "AI", "de": "KI", "fr": "IA"},
    ),
    Flow(
        "updates",
        "a request for Home Assistant's public release notes before an update of it (E14.16); "
        "nothing about the house. New knowledge comes with a new version of HouseMind",
        "once for each new version of Home Assistant",
        "House settings › Upkeep and privacy › release notes",
        ("housemind.knowledge.updates", "housemind.knowledge.release_notes"),
        {
            "nl": "Release-notes",
            "en": "Release notes",
            "de": "Versionshinweise",
            "fr": "Notes de version",
        },
    ),
    Flow(
        "push",
        "the text of a notification, through Home Assistant's notifications to a phone",
        "when a notification goes to someone's phone",
        "My preferences › About me › Notifications",
        (
            "housemind.brain.notify.NotificationRouter",
            "housemind.starting.Start._tell_safe",  # after a failed update (E13.13)
        ),
        {
            "nl": "Meldingen op je telefoon",
            "en": "Messages on your phone",
            "de": "Meldungen auf deinem Telefon",
            "fr": "messages sur ton téléphone",
        },
    ),
    Flow(
        "phone",
        "the conversation of whoever signed in to the phone app, and the sound of a call with "
        "Vesta, over the house's own Home Assistant address to their phone (E11.59, E11.66)",
        "only after someone signs in with the app",
        "sign out in the app, or take the phone off the list in Home Assistant › your profile",
        ("housemind.server.phone",),
        {
            "nl": "De telefoonapp van HouseMind",
            "en": "The HouseMind phone app",
            "de": "Die Telefon-App von HouseMind",
            "fr": "L'app de HouseMind pour téléphone",
        },
    ),
    Flow(
        "apple",
        "a notice of the phone app while it is closed, through Apple: which phone, when, how "
        "urgent and a number; its text and buttons are locked, and only that phone can open them "
        "(E11.65)",
        "only after an administrator filled in a key from Apple and someone allowed notices",
        "House settings › Phone app, or the notifications of the app on the phone itself",
        ("housemind.support.apple",),
        {
            "nl": "Een melding van de telefoonapp",
            "en": "A notice from the phone app",
            "de": "Eine Meldung der Telefon-App",
            "fr": "Une notification de l'app pour téléphone",
        },
    ),
    Flow(
        "speech",
        "what Vesta says and what you say to her, through Home Assistant's speech pipeline; "
        "with a cloud engine there, it goes to that service",
        "when Vesta speaks or listens",
        "House settings › Vesta (her voice and pipeline)",
        (
            "housemind.brain.speech.Speech",
            "housemind.parts.vesta.VestaPart.hear",
            "housemind.parts.vesta.VestaPart.vesta_audio",
        ),
        {"nl": "Spraak", "en": "Speech", "de": "Sprache", "fr": "Parole"},
    ),
    Flow(
        "voice",
        "each sentence Vesta says aloud, without people's names – first names only after a yes "
        "of its own –, to Google Gemini to be spoken; "
        "the warnings for an emergency once, beforehand (E15.12)",
        "only after an administrator filled in a key from Google and said yes",
        "House settings › Vesta › Voice from Google Gemini",
        ("housemind.ai.voice",),
        {
            "nl": "Stem van Google Gemini",
            "en": "Voice from Google Gemini",
            "de": "Stimme von Google Gemini",
            "fr": "Voix de Google Gemini",
        },
    ),
    Flow(
        "conversation",
        "while somebody talks freely with Vesta: what they say, as sound, and what she answers, "
        "with first names only after a yes of its own, to Google Gemini (E10.52, E15.12)",
        "only after a yes of its own from an administrator, and only after a tap on her, or when "
        "somebody calls her in the phone app",
        "House settings › Vesta › Voice from Google Gemini, or My preferences › Talk freely",
        ("housemind.ai.live",),
        {
            "nl": "Vrij praten met",
            "en": "Talking freely with",
            "de": "Frei mit",
            "fr": "Parler librement avec",
        },
    ),
    Flow(
        "forward",
        "a question HouseMind cannot answer itself, to the agent the administrator chose",
        "only when forwarding is on",
        "House settings › Vesta › Assist",
        ("housemind.ha.integration.IntegrationLink._forward",),
        {"nl": "Doorsturen", "en": "Forwarding", "de": "Weiterleiten", "fr": "Transmettre"},
    ),
    Flow(
        "diagnostics",
        "the diagnostics package, with labels instead of names",
        "only when someone shares the file themselves",
        "it is never sent by itself",
        ("housemind.support.diagnostics",),
        {
            "nl": "diagnosepakket",
            "en": "diagnostics package",
            "de": "Diagnosepaket",
            "fr": "paquet de diagnostic",
        },
    ),
)

# Connections that stay in the house: Home Assistant and its Supervisor.
INSIDE = ("housemind.ha.websocket", "housemind.ha.supervisor")
