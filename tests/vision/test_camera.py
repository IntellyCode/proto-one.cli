from jarvis.vision.camera import Camera


def test_close_of_an_unopened_camera_returns():
    camera = Camera(0)
    camera.close()
    assert camera._capture is None
