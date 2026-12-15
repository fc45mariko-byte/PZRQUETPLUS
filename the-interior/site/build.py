"""Embed prompts/system.md into the page so both stay identical."""
from pathlib import Path

here = Path(__file__).resolve().parent
system = (here.parent / "prompts" / "system.md").read_text()
assert "</script" not in system.lower()
html = (here / "template.html").read_text().replace("__SYSTEM_PROMPT__", system.strip())
(here / "index.html").write_text(html)
print("site/index.html written")
