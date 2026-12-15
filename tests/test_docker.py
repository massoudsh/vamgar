from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_dockerfile_serves_frontend_and_uses_single_worker():
    dockerfile = (ROOT / "Dockerfile").read_text()

    assert "COPY frontend ./frontend" in dockerfile
    assert "COPY src ./src" in dockerfile
    assert '"--workers", "1"' in dockerfile
    assert "src.vamgar.main:app" in dockerfile
    assert "USER vamgar" in dockerfile
    assert "VAMGAR_DB_PATH=/data/vamgar.db" in dockerfile


def test_dockerignore_keeps_secrets_and_tests_out_of_the_image():
    ignored = {
        line.strip()
        for line in (ROOT / ".dockerignore").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    }

    assert {".git", ".env", "tests", ".noqte"} <= ignored
    assert "frontend" not in ignored
    assert "src" not in ignored


def test_compose_mounts_persistent_volume_and_requires_api_key():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    service = compose["services"]["vamgar"]

    assert service["volumes"] == ["vamgar-data:/data"]
    assert "vamgar-data" in compose["volumes"]
    assert service["environment"]["VAMGAR_DB_PATH"] == "/data/vamgar.db"
    # The :? form makes compose fail fast when the key is missing.
    assert "${VAMGAR_API_KEYS:?" in service["environment"]["VAMGAR_API_KEYS"]


def test_compose_does_not_pin_container_name():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    service = compose["services"]["vamgar"]

    # A pinned container_name makes `up` fail with "name is already in use"
    # whenever a container from an older run (or `docker run --name ...`)
    # exists, because Compose will not adopt a container it does not own.
    assert "container_name" not in service
    assert compose["name"] == "vamgar"
