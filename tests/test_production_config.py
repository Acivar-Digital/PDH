"""Unit tests parsing and validating production deployment configurations."""

from abc import ABC
from pathlib import Path


class SystemdUnitParser(ABC):
    """Parse a systemd service file into a structured dict."""

    def _is_ignored(self, stripped: str) -> bool:
        return not stripped or stripped.startswith("#") or stripped.startswith(";")

    def _is_section(self, stripped: str) -> bool:
        return stripped.startswith("[") and stripped.endswith("]")

    def _update_key_value(self, line: str, current_key: str, result: dict[str, dict[str, str]]) -> None:
        k, v = line.split("=", 1)
        result[current_key][k.strip()] = v.strip()

    def _parse_line(self, line: str, current_key: str | None, result: dict[str, dict[str, str]]) -> str | None:
        stripped = line.strip()
        if self._is_ignored(stripped):
            return current_key
        if self._is_section(stripped):
            new_key = stripped[1:-1]
            result[new_key] = {}
            return new_key
        if current_key is not None and "=" in stripped:
            self._update_key_value(stripped, current_key, result)
        return current_key

    def parse(self, content: str) -> dict[str, dict[str, str]]:
        result: dict[str, dict[str, str]] = {}
        current_key: str | None = None
        for line in content.splitlines():
            current_key = self._parse_line(line, current_key, result)
        return result


class DockerComposeParser(ABC):
    """Parse docker-compose.yml into structured service definitions."""

    def parse(self, content: str) -> dict[str, object]:
        import yaml

        data = yaml.safe_load(content)
        if isinstance(data, dict):
            return data
        return {}


class TestProductionConfig:
    def test_systemd_service_exists(self) -> None:
        path = Path("deploy/systemd/council.service")
        assert path.exists()

    def test_systemd_has_exec_start(self) -> None:
        content = Path("deploy/systemd/council.service").read_text(encoding="utf-8")
        assert "ExecStart=" in content
        assert "uvicorn" in content

    def test_systemd_has_restart_always(self) -> None:
        content = Path("deploy/systemd/council.service").read_text(encoding="utf-8")
        assert "Restart=always" in content

    def test_systemd_has_environment_file(self) -> None:
        content = Path("deploy/systemd/council.service").read_text(encoding="utf-8")
        assert "EnvironmentFile=" in content

    def test_systemd_has_hardening_flags(self) -> None:
        content = Path("deploy/systemd/council.service").read_text(encoding="utf-8")
        assert "NoNewPrivileges=true" in content
        assert "PrivateTmp=true" in content

    def test_systemd_parser(self) -> None:
        content = Path("deploy/systemd/council.service").read_text(encoding="utf-8")
        parser = SystemdUnitParser()
        result = parser.parse(content)
        assert "Unit" in result
        assert "Service" in result
        service: dict[str, str] = result.get("Service", {})
        assert isinstance(service, dict)
        assert service.get("ExecStart", "").startswith("/usr/bin/env uv run uvicorn")

    def test_docker_compose_exists(self) -> None:
        path = Path("deploy/docker/docker-compose.yml")
        assert path.exists()

    def test_docker_compose_has_council_service(self) -> None:
        content = Path("deploy/docker/docker-compose.yml").read_text(encoding="utf-8")
        parser = DockerComposeParser()
        data = parser.parse(content)
        assert isinstance(data, dict)
        assert "services" in data
        raw_services = data.get("services", {})
        assert isinstance(raw_services, dict)
        services = raw_services
        services = raw_services
        assert "council" in services and "cloudflared" in services

    def test_docker_compose_council_has_healthcheck(self) -> None:
        content = Path("deploy/docker/docker-compose.yml").read_text(encoding="utf-8")
        parser = DockerComposeParser()
        data = parser.parse(content)
        raw_services = data.get("services", {})
        assert isinstance(raw_services, dict)
        services = raw_services
        council_raw = services.get("council", {})
        assert isinstance(council_raw, dict)
        assert "healthcheck" in council_raw

    def test_docker_compose_cloudflared_has_restart(self) -> None:
        content = Path("deploy/docker/docker-compose.yml").read_text(encoding="utf-8")
        parser = DockerComposeParser()
        data = parser.parse(content)
        raw_services = data.get("services", {})
        assert isinstance(raw_services, dict)
        services = raw_services
        cloudflared_raw = services.get("cloudflared", {})
        assert isinstance(cloudflared_raw, dict)
        assert cloudflared_raw.get("restart") == "always"

    def test_dockerfile_exists(self) -> None:
        path = Path("Dockerfile")
        assert path.exists()

    def test_dockerfile_uses_uv(self) -> None:
        content = Path("Dockerfile").read_text(encoding="utf-8")
        assert "uv" in content

    def test_dockerfile_exposes_port_8000(self) -> None:
        content = Path("Dockerfile").read_text(encoding="utf-8")
        assert "EXPOSE 8000" in content

    def test_dockerfile_has_uvicorn_cmd(self) -> None:
        content = Path("Dockerfile").read_text(encoding="utf-8")
        assert "uvicorn" in content
        assert "main:app" in content
