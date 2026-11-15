from jarvis.show.artifact import Artifact


def test_an_artifact_reads_back_equal_from_json():
    artifact = Artifact(
        artifact_id="AR-1",
        title="Robot bracket",
        description="A bracket for the robot arm.",
        created_ts=100.0,
        task_id="T-1",
        main="bracket.svg",
        files=["bracket.svg", "notes.txt"],
    )

    assert Artifact.model_validate_json(artifact.model_dump_json()) == artifact
