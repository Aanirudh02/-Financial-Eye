"""Import a generated dataset through the API, for detection tests."""

from pathlib import Path

from fastapi.testclient import TestClient

from scripts.generate_data import ANSWER_KEY_COLUMNS, answer_key_rows, generate, write

FILES = [("parties", "parties"), ("invoices", "invoices"), ("payments", "payments")]


def import_generated(
    client: TestClient,
    headers: dict,
    seed: int,
    folder: Path,
    size: str = "large",
    admin: dict | None = None,
) -> list[dict]:
    """Imports the dataset into the headers' company and returns its answer key rows (as the CSV
    would read). With `admin` headers the dataset's approval limits are set too."""
    data = generate(seed=seed, size=size)
    write(data, folder)
    if admin and data.settings.get("approval_limits"):
        response = client.put(
            "/api/v1/settings/approval-limits", json=data.settings["approval_limits"], headers=admin
        )
        assert response.status_code == 200, response.text
    for entity, name in FILES:
        response = client.post(
            f"/api/v1/imports/{entity}",
            files={"file": (f"{name}.csv", (folder / f"{name}.csv").read_bytes())},
            headers=headers,
        )
        assert response.status_code == 201 and response.json()["status"] == "completed", (
            response.text
        )
    return [
        {
            column: "" if value is None else str(value)
            for column, value in zip(ANSWER_KEY_COLUMNS, row, strict=True)
        }
        for row in answer_key_rows(data)
    ]
