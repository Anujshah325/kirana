"""Prompts live in versioned text files (voice_order.v1.txt, ...) so a
change is a new version, and every AICall records which one it used.
Placeholders use $name (string.Template)."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from string import Template

_DIR = Path(__file__).parent


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    text: str

    @property
    def id(self) -> str:
        return f"{self.name}.{self.version}"

    def render(self, **values: str) -> str:
        return Template(self.text).safe_substitute(**values)


@lru_cache(maxsize=None)
def load_prompt(name: str, version: str = "v1") -> Prompt:
    path = _DIR / f"{name}.{version}.txt"
    return Prompt(name=name, version=version, text=path.read_text(encoding="utf-8"))
