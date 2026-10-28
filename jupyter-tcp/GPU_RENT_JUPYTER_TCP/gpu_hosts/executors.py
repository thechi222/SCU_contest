"""Container boundary: deterministic fake and restricted, local CPU Docker."""

from dataclasses import dataclass
import os
import re
import time
from types import MappingProxyType
from typing import Protocol

from django.conf import settings


class ImageNotAllowed(ValueError):
    pass


class ContainerNotOwned(ValueError):
    pass


class ContainerStartError(RuntimeError):
    """A failed start, optionally identifying an owned container to stop."""

    def __init__(self, message, *, container_id=""):
        super().__init__(message)
        self.container_id = container_id


@dataclass(frozen=True)
class ContainerState:
    container_id: str
    image: str
    healthy: bool


class ContainerExecutor(Protocol):
    """Start returns health; stop must positively confirm termination."""

    mode: str

    def start(self, *, rental_id: int, framework: str, gpu_index: int) -> ContainerState: ...

    def status(self, rental_id: int, container_id: str) -> ContainerState: ...

    def stop(self, rental_id: int, container_id: str) -> None: ...


class FakeExecutor:
    """Deterministic simulator usable without a GPU or Docker daemon.

    No real process is started. The identifier is derived from the rental ID,
    so a later command process can safely simulate stopping the same rental.
    """

    mode = "fake"

    def __init__(self, images=None, *, fail_stop=False):
        self.images = images if images is not None else settings.GPU_ALLOWED_IMAGES
        self.fail_stop = fail_stop
        self._stopped = set()

    def start(self, *, rental_id, framework, gpu_index):
        image = self.images.get(framework)
        if not isinstance(image, str) or not image:
            raise ImageNotAllowed("Framework has no allowed image")
        if not isinstance(gpu_index, int) or gpu_index < 0:
            raise ValueError("Invalid GPU index")
        self._stopped.discard(rental_id)
        return ContainerState(f"fake-rental-{rental_id}", image, True)

    def status(self, rental_id, container_id):
        self._check_owned(rental_id, container_id)
        return ContainerState(container_id, "simulation", rental_id not in self._stopped)

    def stop(self, rental_id, container_id):
        self._check_owned(rental_id, container_id)
        if self.fail_stop:
            raise RuntimeError("Simulated stop failure")
        self._stopped.add(rental_id)

    @staticmethod
    def _check_owned(rental_id, container_id):
        if container_id != f"fake-rental-{rental_id}":
            raise ContainerNotOwned("Container does not belong to this rental")


# Deliberately independent of GPU_ALLOWED_IMAGES (the configurable simulator).
# 'pytorch' is the existing Rental framework key; this phase runs a CPU probe,
# not PyTorch or Jupyter. Only a code-reviewed profile can add a real workload.
CPU_IMAGES = MappingProxyType({"pytorch": "gpu-rent/cpu-smoke:1"})
CPU_PROFILE = "cpu-smoke-v1"


class DockerExecutor:
    """Local Linux-container executor with a fixed, CPU-only smoke profile.

    No pull, removal, arbitrary images/arguments, host ports, or host mounts.
    A stable namespace must be unique to this database + host installation.
    Docker is imported lazily so FakeExecutor works without the optional SDK.
    """

    mode = "docker"
    startup_seconds = 15
    stop_seconds = 10

    def __init__(self, *, client=None, namespace=None):
        namespace = namespace if namespace is not None else settings.GPU_DOCKER_NAMESPACE
        if not isinstance(namespace, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", namespace):
            raise ValueError("Set a stable GPU_DOCKER_NAMESPACE (1-40 lowercase letters/digits/hyphens)")
        endpoint = os.environ.get("DOCKER_HOST", "")
        if client is None and endpoint and not (
            endpoint.startswith("unix:///") or endpoint in (
                "npipe:////./pipe/docker_engine", "npipe:////./pipe/dockerDesktopLinuxEngine",
            )
        ):
            raise ValueError("DOCKER_HOST must use a local Unix socket or Docker Desktop named pipe")
        import docker

        self.namespace = namespace
        self._owns_client = client is None
        self.client = client if client is not None else docker.from_env(timeout=20)
        # Remote DOCKER_HOST is unsuitable: loopback and installation ownership
        # would refer to another host. Do not silently select an insecure TCP API.
        if self.client.api.base_url not in (
            "http+docker://localnpipe", "http+docker://localhost",
        ):
            self.close()
            raise ValueError("Only a local Docker named pipe or Unix socket is supported")
        try:
            if self.client.info().get("OSType") != "linux":
                raise ValueError("Switch Docker Desktop to Linux containers")
        except Exception:
            self.close()
            raise

    def close(self):
        """Close only a client this executor created; never stop containers here."""
        if self._owns_client:
            self.client.close()

    @staticmethod
    def _rental_id(rental_id):
        if type(rental_id) is not int or rental_id <= 0:
            raise ValueError("Rental ID must be a positive integer")
        return rental_id

    def _name(self, rental_id):
        return f"gpu-rent-{self.namespace}-{self._rental_id(rental_id)}"

    def _labels(self, rental_id):
        self._rental_id(rental_id)
        return {
            "gpu-rent.managed": "true", "gpu-rent.namespace": self.namespace,
            "gpu-rent.rental-id": str(rental_id),
        }

    def _check_owned(self, rental_id, container):
        labels = container.attrs.get("Config", {}).get("Labels") or {}
        if (any(labels.get(k) != v for k, v in self._labels(rental_id).items())
                or container.attrs.get("Name", "").lstrip("/") != self._name(rental_id)):
            raise ContainerNotOwned("Container does not belong to this rental and installation")

    def _lookup(self, rental_id, container_id=""):
        """Resolve full ID or recover by fixed name; absence is never guessed."""
        from docker.errors import NotFound

        name = self._name(rental_id)
        if not isinstance(container_id, str) or (container_id and not re.fullmatch(r"[a-f0-9]{64}", container_id)):
            raise ValueError("Use a full 64-character Docker container ID")
        try:
            container = self.client.containers.get(container_id or name)
        except NotFound:
            # An absent ID must not hide an unexpected container with the same
            # rental labels. Never stop an arbitrary result from a label search.
            matches = self.client.containers.list(
                all=True, filters={"label": [f"{k}={v}" for k, v in self._labels(rental_id).items()]},
            )
            if matches:
                raise RuntimeError("Rental container identity changed; manual reconciliation required")
            return None
        self._check_owned(rental_id, container)
        return container

    @staticmethod
    def _state(container):
        state = container.attrs.get("State", {})
        healthy = (state.get("Running") is True and state.get("Status") == "running"
                   and state.get("Health", {}).get("Status") == "healthy")
        return ContainerState(container.id, container.attrs.get("Config", {}).get("Image", ""), healthy)

    def _wait_healthy(self, rental_id, container):
        deadline = time.monotonic() + self.startup_seconds
        while True:
            container.reload()
            self._check_owned(rental_id, container)
            result = self._state(container)
            if result.healthy:
                return result
            state = container.attrs.get("State", {})
            if (state.get("Status") in ("exited", "dead", "removing")
                    or state.get("Health", {}).get("Status") == "unhealthy"
                    or time.monotonic() >= deadline):
                raise ContainerStartError("CPU container did not become healthy", container_id=container.id)
            time.sleep(0.2)

    def start(self, *, rental_id, framework, gpu_index):
        """Create once, or reuse the same running container; never restart it."""
        from docker.errors import APIError
        from docker.types import LogConfig

        self._rental_id(rental_id)
        if type(gpu_index) is not int or gpu_index < 0:
            raise ValueError("Invalid GPU index (CPU mode does not allocate a GPU)")
        image = CPU_IMAGES.get(framework)
        if image is None:
            raise ImageNotAllowed("Framework has no approved CPU profile")
        # Resolve an already-built allowlisted tag to an immutable local image ID.
        # Docker SDK create, unlike run, does not implicitly pull an image.
        image_id = self.client.images.get(image).id
        container = self._lookup(rental_id)
        if container is None:
            try:
                container = self.client.containers.create(
                    image=image_id, name=self._name(rental_id),
                    labels=self._labels(rental_id) | {"gpu-rent.profile": CPU_PROFILE},
                    entrypoint=["python", "/app/health_server.py"], command=[],
                    user="65532:65532", working_dir="/app",
                    nano_cpus=500_000_000, mem_limit=268_435_456,
                    memswap_limit=268_435_456, pids_limit=64,
                    privileged=False, cap_drop=["ALL"], read_only=True,
                    security_opt=["no-new-privileges:true"],
                    network_mode="none", runtime="runc", init=True,
                    tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m,mode=1777"},
                    auto_remove=False, restart_policy={"Name": "no"},
                    log_config=LogConfig(type="json-file", config={"max-size": "1m", "max-file": "2"}),
                    healthcheck={
                        "test": ["CMD", "python", "-c",
                                 "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=1).read()"],
                        "interval": 1_000_000_000, "timeout": 2_000_000_000,
                        "retries": 3, "start_period": 1_000_000_000,
                    },
                )
            except Exception as exc:
                # A create timeout may mean the daemon created it. Recover the
                # ID for Agent cleanup. A 409 winner is reused, never restarted.
                recovered = self._lookup(rental_id)
                if isinstance(exc, APIError) and exc.status_code == 409 and recovered is not None:
                    container = recovered
                else:
                    raise ContainerStartError(
                        "Docker create failed; reconcile the rental before retrying",
                        container_id=recovered.id if recovered is not None else "",
                    ) from exc
            else:
                try:
                    self._check_owned(rental_id, container)
                    container.start()
                except Exception as exc:
                    raise ContainerStartError("Docker start failed", container_id=container.id) from exc
        self._check_owned(rental_id, container)
        if (container.attrs.get("Config", {}).get("Labels", {}).get("gpu-rent.profile") != CPU_PROFILE
                or container.attrs.get("Image") != image_id):
            raise ContainerStartError("Existing rental container has a different CPU profile",
                                      container_id=container.id)
        try:
            return self._wait_healthy(rental_id, container)
        except ContainerStartError:
            raise
        except Exception as exc:
            raise ContainerStartError("Docker health inspection failed", container_id=container.id) from exc

    def status(self, rental_id, container_id):
        """Inspect only an owned container; no Docker calls create resources."""
        container = self._lookup(rental_id, container_id)
        if container is None:
            return ContainerState(container_id, "", False)
        return self._state(container)

    def stop(self, rental_id, container_id):
        """Stop without removing; unhealthy/running is never stop confirmation."""
        container = self._lookup(rental_id, container_id)
        if container is None:
            return  # A successful daemon lookup + label search confirmed absence.
        state = container.attrs.get("State", {})
        if state.get("Running") is True or state.get("Status") in ("running", "restarting", "paused"):
            try:
                container.stop(timeout=self.stop_seconds)
            except Exception as exc:
                raise RuntimeError("Docker stop failed; rental must remain reserved") from exc
        container.reload()
        self._check_owned(rental_id, container)
        state = container.attrs.get("State", {})
        if state.get("Running") is not False or state.get("Status") not in ("created", "exited", "dead"):
            raise RuntimeError("Docker termination is not confirmed; rental must remain reserved")
