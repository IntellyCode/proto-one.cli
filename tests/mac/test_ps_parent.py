import os
import subprocess

import pytest

from jarvis.mac.ps_parent import PsParent


def test_the_parent_of_this_process_is_its_ppid():
    assert PsParent()(os.getpid()) == os.getppid()


def test_a_missing_process_raises():
    with pytest.raises(subprocess.CalledProcessError):
        PsParent()(99999999)
