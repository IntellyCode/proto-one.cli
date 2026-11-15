from pydantic import BaseModel


class Artifact(BaseModel):
    """One saved artifact: what the owner kept from a panel, with its files.

    `main` names the file the panel shows on reopen; `files` names every file in the artifact's
    folder, `main` first.
    """

    artifact_id: str
    title: str
    description: str
    created_ts: float
    task_id: str
    main: str
    files: list[str]
