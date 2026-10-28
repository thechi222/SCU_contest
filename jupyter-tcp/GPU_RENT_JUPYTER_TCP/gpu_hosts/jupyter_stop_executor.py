"""Stop-only API for an independent watchdog, even when Web/profile is offline."""
from .executors import DockerExecutor,ContainerNotOwned
from .jupyter_profile import runtime_identity


class JupyterStopExecutor(DockerExecutor):
    def start(self,**kwargs):
        raise RuntimeError('Watchdog cannot create a runtime')

    def _check_runtime(self,rental_id,runtime_id,container):
        self._check_owned(rental_id,container)
        _,labels=runtime_identity(self.namespace,rental_id,runtime_id)
        actual=container.attrs.get('Config',{}).get('Labels') or {}
        if any(actual.get(k)!=v for k,v in labels.items()):
            raise ContainerNotOwned('Container is not this exact Jupyter runtime')

    def stop_runtime(self,rental_id,runtime_id,container_id):
        container=self._lookup(rental_id,container_id)
        if container is not None:
            self._check_runtime(rental_id,runtime_id,container)
            if container.attrs.get('State',{}).get('Paused'): container.unpause()
        super().stop(rental_id,container_id)
