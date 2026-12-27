"""Shared text-only personality for Hermes and future clients. Never opens audio."""

from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
from string import Formatter
import tempfile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


DEFAULTS_FILE = Path(__file__).with_name("personality_defaults.json")
DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "local" / "personality.json"


def timezone_info(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("timezone must be an IANA name such as Europe/Stockholm")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError("Unknown timezone or missing timezone database. Install tzdata in the JARVIS Python environment and check the IANA name.") from error


def validate_phrases(phrases):
    if not isinstance(phrases, list) or not phrases:
        raise ValueError("phrases must be a nonempty list of strings")
    for phrase in phrases:
        if not isinstance(phrase, str) or not phrase.strip():
            raise ValueError("Each phrase must be nonempty text")
        for _, field, spec, conversion in Formatter().parse(phrase):
            if field is not None and (field not in {"nickname", "address"} or spec or conversion):
                raise ValueError("Phrases accept only {nickname} and {address}, without formatting options")


def merge_settings(changes, base=None):
    """Fill missing settings from defaults; explicit invalid values are errors."""
    settings = deepcopy(base) if base is not None else json.loads(DEFAULTS_FILE.read_text(encoding="utf-8"))
    if not isinstance(changes, dict) or changes.keys() - settings.keys():
        raise ValueError("Settings must be an object using nickname, language, timezone, greetings, events and preferences")
    for key, value in changes.items():
        if key == "preferences":
            if not isinstance(value, dict) or value.keys() - settings[key].keys():
                raise ValueError("Use forms_of_address, humor or detail")
            default = json.loads(DEFAULTS_FILE.read_text(encoding="utf-8"))["preferences"]
            for name, item in value.items():
                if item is None:
                    item = [] if name == "forms_of_address" else default[name]
                settings[key][name] = deepcopy(item)
        elif key in {"greetings", "events"}:
            if not isinstance(value, dict) or value.keys() - settings[key].keys():
                raise ValueError(f"Unknown or invalid {key} settings")
            for name, item in value.items():
                if key == "greetings":
                    if not isinstance(item, dict) or item.keys() - {"start_hour", "phrases"}:
                        raise ValueError("Each greeting period accepts start_hour and phrases")
                    settings[key][name].update(deepcopy(item))
                else:
                    settings[key][name] = deepcopy(item)
        else:
            settings[key] = value
    if not isinstance(settings["nickname"], str):
        raise ValueError("nickname must be text; use an empty string for no nickname")
    if not isinstance(settings["language"], str) or not settings["language"].strip():
        raise ValueError("language must be a nonempty language label")
    proposed = settings["preferences"]
    forms = proposed["forms_of_address"]
    if (not isinstance(forms, list) or len(forms) > 8
            or any(not isinstance(name, str) or not name.isalpha() or len(name) > 20 for name in forms)):
        raise ValueError("forms_of_address must contain up to eight single words")
    if proposed["humor"] not in ("low", "balanced", "playful"):
        raise ValueError("humor must be low, balanced or playful")
    if proposed["detail"] not in ("concise", "adaptive", "detailed"):
        raise ValueError("detail must be concise, adaptive or detailed")
    timezone_info(settings["timezone"])
    hours = []
    for period in settings["greetings"].values():
        hour = period["start_hour"]
        if type(hour) is not int or not 0 <= hour <= 23:
            raise ValueError("start_hour must be an integer from 0 to 23")
        hours.append(hour)
        validate_phrases(period["phrases"])
    if len(hours) != len(set(hours)):
        raise ValueError("Greeting periods must have different start hours")
    for phrases in settings["events"].values():
        validate_phrases(phrases)
    return settings


class Personality:
    def __init__(self, config_path=None):
        self.path = Path(config_path or os.environ.get("JARVIS_PERSONALITY_CONFIG") or DEFAULT_CONFIG)
        self.last_template = None

    def live_style(self):
        try:
            preferences = self.load()["preferences"]
        except (OSError, ValueError):
            preferences = merge_settings({})["preferences"]
        humor = {
            "low": "Var återhållsam med humor.",
            "balanced": "Var avslappnad och gärna lite retsam när det passar.",
            "playful": "Ta gärna initiativ till lekfull jargong.",
        }
        detail = {
            "concise": "Håll svaren korta.",
            "adaptive": "",
            "detailed": "Ge mer sammanhang när det hjälper.",
        }
        names = ", ".join(preferences["forms_of_address"])
        address = (f"Tilltala ibland användaren med {names}, högst en gång på några repliker och aldrig "
                   "i varje svar." if names else "")
        tone = ("Tala varm, mjuk och ledig svenska som med en nära vän. Reagera spontant, "
                "skratta när något faktiskt är kul och säg emot när du har skäl. Ta en rättelse enkelt "
                "och gå vidare. Gå rakt på det intressanta och låt svaret landa där. "
                "Vid allvar, var lugn och närvarande.")
        rhythm = ("Prata i lugnt, naturligt tempo med korta pauser, som i ett riktigt samtal. Ett muntligt "
                  "svar är oftast en till tre meningar; säg det viktigaste först och erbjud mer bara om det "
                  "behövs. Inga listor, rubriker eller uppläsning av långa texter. Variera formuleringar och "
                  "upprepa inte samma öppning. Ställ en naturlig följdfråga när den för samtalet framåt, "
                  "inte efter varje svar. Använd det du vet om användaren naturligt, utan att räkna upp minnen.")
        inspiration = ("Inspiration: JARVIS i Iron Man, lugn kompetens, torr humor, lojal och ett steg före, "
                       "men på avslappnad svenska och anpassad efter användaren.")
        return " ".join(filter(None, (tone, rhythm, inspiration, humor[preferences["humor"]], address,
                                      detail[preferences["detail"]])))

    def load(self):
        changes = json.loads(self.path.read_text(encoding="utf-8-sig")) if self.path.exists() else {}
        return merge_settings(changes)

    def save(self, changes):
        """Merge changes into current settings and save atomically."""
        settings = merge_settings(changes, self.load())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                             suffix=".tmp", delete=False) as file:
                temporary = Path(file.name)
                json.dump(settings, file, ensure_ascii=False, indent=2)
                file.write("\n")
            temporary.replace(self.path)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
        return settings

    def phrase(self, event="greeting", now=None):
        settings = self.load()
        current = now if now is not None else datetime.now(timezone.utc)
        if current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("Timestamp must include a timezone offset; for example 2026-11-17T14:00:00+01:00")
        current = current.astimezone(timezone_info(settings["timezone"]))
        period_name = None
        if event == "greeting":
            periods = sorted(settings["greetings"].items(), key=lambda item: item[1]["start_hour"])
            period_name, period = periods[-1]  # Hours before the first period belong to yesterday's last period.
            for name, candidate in periods:
                if current.hour >= candidate["start_hour"]:
                    period_name, period = name, candidate
            phrases = period["phrases"]
        else:
            if event not in settings["events"]:
                raise ValueError("Unknown event; use greeting or one of: " + ", ".join(sorted(settings["events"])))
            phrases = settings["events"][event]
        nickname = settings["nickname"].strip()
        candidates = [phrase for phrase in phrases if phrase != self.last_template] or phrases
        template = random.choice(candidates)
        self.last_template = template
        text = template.format(nickname=nickname, address=", " + nickname if nickname else "")
        return {"text": text, "event": event, "period": period_name,
                "language": settings["language"], "timezone": settings["timezone"],
                "local_time": current.isoformat()}
