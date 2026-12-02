from jarvis.app.data_folder import DataFolder
from jarvis.config import JarvisConfig


def test_pending_names_the_folders_init_still_has_to_create(config: JarvisConfig):
    folder = DataFolder(config)
    assert folder.pending() == ["folders"]
    folder.create()
    assert folder.pending() == []
