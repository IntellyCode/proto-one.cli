import sys

from jarvis.config import JarvisConfig
from jarvis.machine.machine import Machine


def this_machine(config: JarvisConfig) -> Machine:
    """The drivers of the computer Jarvis runs on; building them loads no weights."""
    if sys.platform == "darwin":
        from jarvis.machine.macos.drivers import macos

        return macos(config)
    return Machine()
