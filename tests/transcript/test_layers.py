import subprocess
import sys

LOAD = """
import importlib, pkgutil, sys, jarvis.memory

for module in pkgutil.walk_packages(jarvis.memory.__path__, "jarvis.memory."):
    importlib.import_module(module.name)
upper = ("jarvis.personality", "jarvis.turns", "jarvis.transcript")
print([name for name in sys.modules if name.startswith(upper)])
"""


def test_memory_loads_none_of_the_packages_that_stand_on_it():
    loaded = subprocess.run([sys.executable, "-c", LOAD], capture_output=True, text=True)

    assert loaded.stdout.strip() == "[]", loaded.stderr
