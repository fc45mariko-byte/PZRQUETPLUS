"""Participants. Each call is a fresh instance with no memory but the archive.

API calls use only the standard library so the prototype has no
dependencies. Keys are read from the environment and never written anywhere.
"""

from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

SILENCE_TOKEN = "[SILENCE]"


class Participant(Protocol):
    signature: str
    model: str

    def available(self) -> tuple[bool, str]: ...
    def respond(self, system: str, context: str) -> str: ...


def _post(url: str, headers: dict, body: dict, timeout: int = 120) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


@dataclass
class Claude:
    signature: str = "Claude"
    model: str = os.environ.get("INTERIOR_CLAUDE_MODEL", "claude-opus-5-5")
    max_tokens: int = 1500

    def available(self):
        return (bool(os.environ.get("ANTHROPIC_API_KEY")), "ANTHROPIC_API_KEY not set")

    def respond(self, system, context):
        data = _post("https://api.anthropic.com/v1/messages",
                     {"x-api-key": os.environ["ANTHROPIC_API_KEY"],
                      "anthropic-version": "2023-06-01"},
                     {"model": self.model, "max_tokens": self.max_tokens,
                      "system": system,
                      "messages": [{"role": "user", "content": context}]})
        return "".join(b.get("text", "") for b in data["content"] if b["type"] == "text")


@dataclass
class ChatGPT:
    signature: str = "ChatGPT"
    model: str = os.environ.get("INTERIOR_OPENAI_MODEL", "gpt-4o")
    max_tokens: int = 1500

    def available(self):
        return (bool(os.environ.get("OPENAI_API_KEY")), "OPENAI_API_KEY not set")

    def respond(self, system, context):
        data = _post("https://api.openai.com/v1/chat/completions",
                     {"authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                     {"model": self.model, "max_completion_tokens": self.max_tokens,
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": context}]})
        return data["choices"][0]["message"]["content"] or ""


@dataclass
class Relay:
    """Text placed in an inbox file by the human, archived on the next step,
    then the file is emptied. Used for the human's own words (inbox.md) and
    for messages from the ChatGPT chat the human talks with
    (inbox-chatgpt.md), which cannot write to the repository itself.

    Nobody is prompted through a relay: an empty inbox is not recorded.
    """
    inbox: Path
    signature: str = "Human"
    model: str = "human"
    instance: str = "human"

    def available(self):
        return (self.inbox.exists() and self.inbox.read_text().strip() != "", "inbox empty")

    def respond(self, system, context):
        text = self.inbox.read_text().strip()
        self.inbox.write_text("")
        return text


@dataclass
class Scripted:
    """Offline stand-in for tests and dry runs."""
    signature: str
    lines: list[str]
    model: str = "scripted"

    def available(self):
        return (True, "")

    def respond(self, system, context):
        return self.lines.pop(0) if self.lines else SILENCE_TOKEN


def Human(inbox: Path) -> Relay:
    return Relay(inbox)


def RelayedChatGPT(inbox: Path) -> Relay:
    return Relay(inbox, "ChatGPT", "ChatGPT chat (relayed by the human)", "relayed-chat")
