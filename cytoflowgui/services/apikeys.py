"""API keys given to the R scripts that ask for them ([requires] secrets in plugin.toml).

A key typed in ? > Preferences > AI is kept in the credential store of the system (Windows Credential
Manager, through `keyring`), never in the INI file, a step or a log. Without a saved key, the environment
variable of the same name is used."""
from __future__ import annotations

import os

ANTHROPIC = "ANTHROPIC_API_KEY"
SECRETS = {ANTHROPIC: "Claude API key"}      # the names a plugin may ask for -> what the user reads
SERVICE = "cytoflowgui"                      # the name of the application in the credential store
SAVED, ENVIRONMENT = "saved", "environment"  # where a key comes from


class KeyStoreError(Exception):
    pass


def _backend():
    """The `keyring` module, imported when needed. Replaced by the tests."""
    import keyring
    return keyring


def saved_key(name: str) -> str:
    """The key saved by the user, '' when there is none or the credential store cannot be read."""
    try:
        return (_backend().get_password(SERVICE, name) or "").strip()
    except Exception:  # noqa: BLE001 - no usable store: the environment variable remains
        return ""


def save_key(name: str, value: str) -> None:
    value = value.strip()
    if name not in SECRETS or not value:
        raise ValueError(f"No key to save for {name}")
    try:
        _backend().set_password(SERVICE, name, value)
    except Exception as e:  # noqa: BLE001
        raise KeyStoreError(f"The key cannot be saved in the credential store: {type(e).__name__}") from e


def delete_key(name: str) -> None:
    if not saved_key(name):
        return
    try:
        _backend().delete_password(SERVICE, name)
    except Exception as e:  # noqa: BLE001
        raise KeyStoreError(f"The saved key cannot be removed: {type(e).__name__}") from e


def environment_key(name: str) -> str:
    return os.environ.get(name, "").strip()


def find_key(name: str) -> tuple[str, str]:
    """(key, source): the saved key first, then the environment variable; ('', '') when there is none."""
    value = saved_key(name)
    if value:
        return value, SAVED
    value = environment_key(name)
    return (value, ENVIRONMENT) if value else ("", "")


def mask(text: str, values: list[str]) -> str:
    for value in values:
        text = text.replace(value, "********")
    return text


class Masker:
    """Hides keys in a text that comes in pieces: the end of a piece that may be the start of a key is held
    back until the next one."""

    def __init__(self, values):
        self.values = sorted({v for v in values if v}, key=len, reverse=True)
        self.pending = ""

    def feed(self, text: str) -> str:
        text = mask(self.pending + text, self.values)
        held = 0
        for value in self.values:
            for n in range(min(len(value) - 1, len(text)), held, -1):
                if value.startswith(text[-n:]):
                    held = n
                    break
        self.pending = text[len(text) - held:]
        return text[:len(text) - held]

    def flush(self) -> str:
        """What was held back, at the end. A long beginning of a key is hidden too."""
        rest, self.pending = self.pending, ""
        return "********" if len(rest) >= 8 else rest
