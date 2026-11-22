import hashlib

import yaml

from jarvis.character.probe_writer import ProbeWriter
from tests.character.samples import probe_items, reply


async def test_write_asks_once_and_keeps_a_file_that_fits_core_md(gateway, prompts, core, config):
    items = probe_items()
    gateway.script("personality", reply(items))
    writer = ProbeWriter(gateway, prompts, core, config)
    writer.path.unlink()
    assert await writer.write() is True
    text = writer.path.read_text()
    sha = hashlib.sha256(core.source().encode()).hexdigest()
    assert text.startswith(f"# Probe set of core.md sha256 {sha}\n")
    assert yaml.safe_load(text) == items
    assert gateway.sessions[0].prompts == [f"core.md:\n{core.text()}"]
    assert await writer.write() is False
    assert writer.path.read_text() == text
    assert len(gateway.opens) == 1
