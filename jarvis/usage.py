"""Monthly usage meter for Gemini Live: sessions, minutes and tokens.

No prices are built in. A cost estimate is shown only when the user writes
current prices into the private, Git-ignored file `local/usage-budget.json`:

    {"monthly_budget_usd": 7,
     "usd_per_million_prompt_tokens": 0.0,
     "usd_per_million_response_tokens": 0.0}

The estimate warns at 80 % of the budget. It is an estimate, not an invoice.
"""

from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = REPO / "local" / "usage-budget.json"
WARNING_SHARE = 0.8
PRICE_KEYS = ("usd_per_million_prompt_tokens", "usd_per_million_response_tokens")


def current_month():
    return datetime.now(ZoneInfo("Europe/Stockholm")).strftime("%Y-%m")


def token_count(usage, field):
    value = getattr(usage, field, None)
    return value if type(value) is int and value >= 0 else 0


class UsageMeter:
    def __init__(self, path, config_path=None):
        self.path = Path(path)
        self.config_path = Path(config_path) if config_path else DEFAULT_CONFIG

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=15)
        try:
            with connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS live_usage (
                        month TEXT PRIMARY KEY,
                        sessions INTEGER NOT NULL DEFAULT 0,
                        seconds REAL NOT NULL DEFAULT 0,
                        prompt_tokens INTEGER NOT NULL DEFAULT 0,
                        response_tokens INTEGER NOT NULL DEFAULT 0
                    )""")
                yield connection
        finally:
            connection.close()

    def add(self, month=None, sessions=0, seconds=0.0, prompt_tokens=0, response_tokens=0):
        month = month or current_month()
        with self.connect() as connection:
            connection.execute("INSERT OR IGNORE INTO live_usage (month) VALUES (?)", (month,))
            connection.execute(
                "UPDATE live_usage SET sessions = sessions + ?, seconds = seconds + ?, "
                "prompt_tokens = prompt_tokens + ?, response_tokens = response_tokens + ? WHERE month = ?",
                (sessions, max(0.0, seconds), prompt_tokens, response_tokens, month),
            )

    def record_session(self, seconds, month=None):
        self.add(month, sessions=1, seconds=seconds)

    def record_tokens(self, usage, month=None):
        """Store the token counts of one Gemini usage_metadata message."""
        prompt = token_count(usage, "prompt_token_count")
        response = token_count(usage, "response_token_count")
        if prompt or response:
            self.add(month, prompt_tokens=prompt, response_tokens=response)

    def budget(self):
        try:
            config = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        values = [config.get("monthly_budget_usd"), *(config.get(key) for key in PRICE_KEYS)]
        if not all(type(value) in (int, float) and value >= 0 for value in values) or values[0] <= 0:
            return None
        return config

    def summary(self, month=None):
        month = month or current_month()
        row = None
        if self.path.is_file():
            with self.connect() as connection:
                row = connection.execute(
                    "SELECT sessions, seconds, prompt_tokens, response_tokens FROM live_usage WHERE month = ?",
                    (month,)).fetchone()
        sessions, seconds, prompt, response = row or (0, 0.0, 0, 0)
        result = {"månad": month, "samtal": sessions, "minuter": round(seconds / 60, 1),
                  "prompt_tokens": prompt, "svar_tokens": response,
                  "uppskattning_usd": None, "budget_usd": None, "status": "priser_ej_angivna"}
        config = self.budget()
        if config:
            cost = (prompt * config[PRICE_KEYS[0]] + response * config[PRICE_KEYS[1]]) / 1_000_000
            share = cost / config["monthly_budget_usd"]
            result.update({"uppskattning_usd": round(cost, 2), "budget_usd": config["monthly_budget_usd"],
                           "status": "över_budget" if share >= 1 else "varning" if share >= WARNING_SHARE else "ok"})
        return result
