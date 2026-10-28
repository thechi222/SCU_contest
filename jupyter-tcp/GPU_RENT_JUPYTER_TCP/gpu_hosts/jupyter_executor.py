"""Host-only Jupyter Docker boundary. Legacy Fake/smoke are unchanged."""
import ipaddress
import json
import re
import time

from .executors import DockerExecutor, ContainerStartError, ContainerNotOwned
from .docker_provision import provision_runtime
from .jupyter_profile import (CPU, MEMORY, PIDS, PROFILE, RuntimeState, load_profile,
                              runtime_identity, seccomp_text, validate_engine)

WEB_PROBE = (
    "import importlib.util,json,pathlib; print(json.dumps({"
    "'docker_installed':importlib.util.find_spec('docker') is not None,"
    "'docker_socket':pathlib.Path('/var/run/docker.sock').exists(),"
    "'ip_forward':pathlib.Path('/proc/sys/net/ipv4/ip_forward').read_text().strip()!='0'}))"
)
WORKSPACE_OPTIONS = 'rw,noexec,nosuid,nodev,size=67108864,nr_inodes=8192,uid=65532,gid=65532,mode=0700'


class JupyterDockerExecutor(DockerExecutor):
    mode = PROFILE
    startup_seconds = 90

    def __init__(self, *, web_container_id, web_image_id, ingress_container_id, db_volume, secret_volume,
                 public_port, front_network_id, backend_network_id,
                 client=None, namespace=None):
        super().__init__(client=client, namespace=namespace)
        try:
            validate_engine(self.client.info())
            for value in (web_container_id,ingress_container_id,front_network_id,backend_network_id):
                if not isinstance(value, str) or not re.fullmatch(r'[a-f0-9]{64}', value):
                    raise ValueError('Use the registered full Web container ID')
            if type(public_port) is not int or not 1024 <= public_port <= 65535:
                raise ValueError('Use the registered exact loopback port')
            self.public_port = public_port
            self.network_ids = {'front':front_network_id, 'backend':backend_network_id}
            if not re.fullmatch(r'sha256:[a-f0-9]{64}', web_image_id):
                raise ValueError('Web needs its reviewed immutable image ID')
            if not all(re.fullmatch(r'[a-z0-9][a-z0-9-]{0,100}', x) for x in (db_volume, secret_volume)):
                raise ValueError('Use dedicated named Web volumes')
            self.profile = load_profile()
            self.seccomp = seccomp_text()
            self.web = self.client.containers.get(web_container_id)
            self.ingress = self.client.containers.get(ingress_container_id)
            if self.ingress.id==self.web.id: raise ValueError('Ingress and Web must be separate')
            self.web_image_id, self.db_volume, self.secret_volume = web_image_id, db_volume, secret_volume
            self._validate_web()
        except Exception:
            self.close()
            raise

    def _validate_web(self):
        self.web.reload()
        attrs, expected_labels = self.web.attrs, {
            'gpu-rent.managed': 'true', 'gpu-rent.namespace': self.namespace, 'gpu-rent.role': 'web',
        }
        config, host = attrs.get('Config', {}), attrs.get('HostConfig', {})
        labels = config.get('Labels') or {}
        ports = host.get('PortBindings') or {}
        mounts = attrs.get('Mounts') or []
        self._fixed_host(host, 2000000000, 1073741824, 128)
        networks=attrs.get('NetworkSettings',{}).get('Networks') or {}
        backend_name=self.namespace+'-backend'
        expected_mounts = {('/state', self.db_volume, True), ('/secrets', self.secret_volume, False)}
        if (attrs.get('Image') != self.web_image_id
                or attrs.get('State', {}).get('Running') is not True
                or any(labels.get(k) != v for k, v in expected_labels.items())
                or config.get('User') != '10001:10001'
                or host.get('Privileged') is not False or host.get('ReadonlyRootfs') is not True
                or host.get('CapDrop') != ['ALL']
                or host.get('CapAdd') or host.get('Devices') or host.get('DeviceRequests')
                or 'no-new-privileges=true' not in host.get('SecurityOpt', [])
                or 'seccomp=' + self.seccomp not in host.get('SecurityOpt', [])
                or host.get('NetworkMode') != backend_name
                or ports or any((attrs.get('NetworkSettings', {}).get('Ports') or {}).values())
                or backend_name not in networks or self.namespace+'-front' in networks
                or networks[backend_name].get('NetworkID')!=self.network_ids['backend']
                or any(m.get('Type') != 'volume' for m in mounts)
                or len(mounts) != 2
                or {(m.get('Destination'), m.get('Name'), m.get('RW')) for m in mounts} != expected_mounts):
            raise ValueError('Web isolation / identity / private backend is not verified')
        probe = self.web.exec_run(['python', '-I', '-c', WEB_PROBE])
        try:
            result = json.loads(probe.output) if probe.exit_code == 0 else None
        except (ValueError, UnicodeError):
            result = None
        if result != {'docker_installed': False, 'docker_socket': False, 'ip_forward': False}:
            raise ValueError('Web cannot have Docker libraries, socket access or IP forwarding')
        backend=self._deployment_bridge('backend',True,'isolated',{self.web.id,self.ingress.id})
        address=ipaddress.ip_address(networks[backend_name].get('IPAddress',''))
        if address.version!=4 or not any(address in ipaddress.ip_network(row['Subnet'])
                for row in backend.get('IPAM',{}).get('Config',[]) if row.get('Subnet')):
            raise ValueError('Web private backend address is not verified')
        for name in set(networks)-{backend_name}:
            if not re.fullmatch(re.escape('gpu-rent-'+self.namespace)+r'-[1-9][0-9]*-[a-f0-9]{12}',name):
                raise ValueError('Web joined an unregistered network')
            network=self.client.networks.get(name); network.reload(); data=network.attrs
            labels=data.get('Labels') or {}
            if (data.get('Internal') is not True or data.get('Driver')!='bridge' or data.get('EnableIPv6') is not False
                    or data.get('Options',{}).get('com.docker.network.bridge.gateway_mode_ipv4')!='isolated'
                    or labels.get('gpu-rent.namespace')!=self.namespace or labels.get('gpu-rent.profile')!=PROFILE
                    or labels.get('gpu-rent.managed')!='true' or len(data.get('Containers') or {})>2
                    or self.web.id not in (data.get('Containers') or {})):
                raise ValueError('Web rental network boundary changed')
            for cid in set(data.get('Containers') or {})-{self.web.id}:
                self._check_runtime(int(labels.get('gpu-rent.rental-id','0')),labels.get('gpu-rent.runtime-id',''),
                    self.client.containers.get(cid))
        self._validate_ingress(str(address))

    def _deployment_bridge(self,role,internal,mode,members):
        name=self.namespace+'-'+role
        network=self.client.networks.get(name); network.reload(); data=network.attrs
        labels=data.get('Labels') or {}
        if (data.get('Id')!=self.network_ids[role] or data.get('Name')!=name
                or data.get('Driver')!='bridge' or data.get('Internal') is not internal
                or data.get('EnableIPv6') is not False
                or data.get('Options',{}).get('com.docker.network.bridge.gateway_mode_ipv4')!=mode
                or any(labels.get(k)!=v for k,v in {'gpu-rent.managed':'true','gpu-rent.namespace':self.namespace,
                    'gpu-rent.role':role}.items()) or set(data.get('Containers') or {})!=members
                or internal and any(row.get('Gateway') for row in data.get('IPAM',{}).get('Config',[]))):
            raise ValueError('Ingress/Web deployment bridge identity or membership changed')
        return data

    @staticmethod
    def _fixed_host(host, cpus, memory, pids):
        expected = {'Runtime':'runc', 'Init':True, 'Dns':['127.0.0.1'],
                    'Sysctls':{'net.ipv4.ip_forward':'0'}, 'NanoCpus':cpus,
                    'Memory':memory, 'MemorySwap':memory, 'PidsLimit':pids}
        restart = host.get('RestartPolicy') or {}
        if (any(host.get(key)!=value for key,value in expected.items())
                or restart.get('Name')!='no' or restart.get('MaximumRetryCount',0)!=0
                or host.get('AutoRemove') is not False
                or host.get('PidMode') or host.get('IpcMode') in {'host','shareable'}
                or str(host.get('IpcMode','')).startswith('container:')):
            raise ValueError('Web/Ingress fixed process, network and resource settings changed')

    def _validate_ingress(self,upstream):
        self.ingress.reload(); data=self.ingress.attrs
        config=data.get('Config') or {}; host=data.get('HostConfig') or {}
        self._fixed_host(host, 250000000, 134217728, 32)
        labels=config.get('Labels') or {}; ports=host.get('PortBindings') or {}
        bindings=ports.get('8443/tcp') or []
        environment=dict(item.split('=',1) for item in config.get('Env',[]) if '=' in item)
        if (data.get('Image')!=self.web_image_id or data.get('State',{}).get('Running') is not True
                or any(labels.get(k)!=v for k,v in {'gpu-rent.managed':'true','gpu-rent.namespace':self.namespace,
                    'gpu-rent.role':'ingress'}.items()) or config.get('User')!='10001:10001'
                or config.get('Entrypoint')!=['python','-I','/app/docker/web/ingress.py'] or config.get('Cmd')
                or environment.get('GPU_INGRESS_UPSTREAM')!=upstream or environment.get('DOCKER_HOST')
                or data.get('Mounts') or host.get('Privileged') is not False or host.get('ReadonlyRootfs') is not True
                or host.get('CapDrop')!=['ALL'] or 'no-new-privileges=true' not in host.get('SecurityOpt',[])
                or host.get('CapAdd') or host.get('Devices') or host.get('DeviceRequests')
                or 'seccomp='+self.seccomp not in host.get('SecurityOpt',[])
                or host.get('NetworkMode')!=self.namespace+'-front'
                or set((data.get('NetworkSettings') or {}).get('Networks') or {})!={self.namespace+'-front',self.namespace+'-backend'}
                or any(data['NetworkSettings']['Networks'][self.namespace+'-'+role].get('NetworkID')!=nid
                       for role,nid in self.network_ids.items())
                or set(ports)!={'8443/tcp'} or len(bindings)!=1 or bindings[0].get('HostIp')!='127.0.0.1'
                or not str(bindings[0].get('HostPort','')).isdecimal()
                or int(bindings[0]['HostPort'])!=self.public_port
                or data.get('NetworkSettings',{}).get('Ports')!=ports
                or host.get('NanoCpus')!=250000000 or host.get('Memory')!=134217728
                or host.get('MemorySwap')!=134217728 or host.get('PidsLimit')!=32):
            raise ValueError('Ingress fixed target / identity / limits / loopback publication is not verified')
        self._deployment_bridge('front',False,'nat',{self.ingress.id})
        probe=self.ingress.exec_run(['python','-I','-c',WEB_PROBE])
        if probe.exit_code!=0 or json.loads(probe.output)!={'docker_installed':False,'docker_socket':False,'ip_forward':False}:
            raise ValueError('Ingress cannot have Docker libraries, socket or IP forwarding')

    def _check_runtime(self, rental_id, runtime_id, container):
        self._check_owned(rental_id, container)
        _, expected = runtime_identity(self.namespace, rental_id, runtime_id)
        labels = container.attrs.get('Config', {}).get('Labels') or {}
        if any(labels.get(k) != v for k, v in expected.items()):
            raise ContainerNotOwned('Container is not this exact Jupyter runtime')

    def _network(self, rental_id, runtime_id, container_id=''):
        from docker.errors import NotFound, APIError
        name, labels = runtime_identity(self.namespace, rental_id, runtime_id)
        network_name = name + '-' + runtime_id[:12]
        try:
            network = self.client.networks.get(network_name)
        except NotFound:
            try:
                network = self.client.networks.create(
                    network_name, driver='bridge', internal=True, enable_ipv6=False,
                    options={'com.docker.network.bridge.gateway_mode_ipv4': 'isolated'},
                    labels=labels, check_duplicate=True,
                )
            except APIError as exc:
                if exc.status_code != 409:
                    raise
                network = self.client.networks.get(network_name)
        network.reload()
        data = network.attrs
        if (data.get('Name') != network_name or data.get('Driver') != 'bridge'
                or data.get('Internal') is not True or data.get('EnableIPv6') is not False
                or data.get('Options', {}).get('com.docker.network.bridge.gateway_mode_ipv4') != 'isolated'
                or any(data.get('Labels', {}).get(k) != v for k, v in labels.items())
                or any(row.get('Gateway') for row in data.get('IPAM', {}).get('Config', []))
                or set(data.get('Containers') or {}) - {self.web.id, container_id}):
            raise ValueError('Rental network identity, isolation or membership is not verified')
        if self.web.id not in (data.get('Containers') or {}):
            network.connect(self.web)
            network.reload()
            if set(network.attrs.get('Containers') or {}) - {self.web.id, container_id}:
                raise ValueError('Unexpected member joined the rental network')
            if self.web.id not in (network.attrs.get('Containers') or {}):
                raise ValueError('Web network connection is not confirmed')
        return network

    def _provision(self, container, payload):
        provision_runtime(self.client.api, container.id, payload)

    def start_runtime(self, *, rental_id, runtime_id, token, hostname, deadline):
        from docker.errors import APIError
        from docker.types import LogConfig
        name, labels = runtime_identity(self.namespace, rental_id, runtime_id)
        if (not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43,128}', token)
                or hostname != runtime_id + '.nb.localhost'
                or type(deadline) not in (int, float) or not time.time() < deadline <= time.time() + 18000):
            raise ValueError('Invalid Jupyter private provisioning data')
        self._validate_web()
        image_id = self.profile['image_id']
        if self.client.images.get(image_id).id != image_id:
            raise ValueError('Reviewed Jupyter image is not available locally')
        container = self._lookup(rental_id)
        if container is not None:
            self._check_runtime(rental_id, runtime_id, container)
        network = self._network(rental_id, runtime_id, container.id if container is not None else '')
        if container is None:
            try:
                container = self.client.containers.create(
                    image=image_id, name=name, labels=labels,
                    entrypoint=['python', '-I', '/opt/runtime/runtime.py'], command=[],
                    user='65532:65532', working_dir='/workspace',
                    nano_cpus=CPU, mem_limit=MEMORY, memswap_limit=MEMORY, pids_limit=PIDS,
                    read_only=True, privileged=False, cap_drop=['ALL'],
                    security_opt=['no-new-privileges=true', 'seccomp=' + self.seccomp],
                    runtime='runc', init=True, network=network.name, dns=['127.0.0.1'],
                    tmpfs={
                        '/workspace': WORKSPACE_OPTIONS,
                        '/tmp': 'rw,noexec,nosuid,nodev,size=33554432,nr_inodes=4096,mode=1777',
                        '/home/runtime': 'rw,noexec,nosuid,nodev,size=16777216,nr_inodes=2048,uid=65532,gid=65532,mode=0700',
                        '/run/jupyter': 'rw,noexec,nosuid,nodev,size=4194304,nr_inodes=256,uid=65532,gid=65532,mode=0700',
                    }, auto_remove=False, restart_policy={'Name': 'no'},
                    log_config=LogConfig(type='json-file', config={'max-size': '1m', 'max-file': '2'}),
                    healthcheck={'test': ['CMD', 'python', '-I', '/opt/runtime/probe.py', '--health'],
                                 'interval': 2_000_000_000, 'timeout': 3_000_000_000,
                                 'retries': 3, 'start_period': 5_000_000_000},
                )
            except Exception as exc:
                recovered = self._lookup(rental_id)
                if recovered is not None:
                    self._check_runtime(rental_id, runtime_id, recovered)
                if isinstance(exc, APIError) and exc.status_code == 409 and recovered is not None:
                    container = recovered
                else:
                    raise ContainerStartError('Jupyter create requires reconciliation',
                        container_id=recovered.id if recovered else '') from exc
            else:
                try:
                    self._check_runtime(rental_id, runtime_id, container)
                    container.start()
                    public_port = self.ingress.attrs['HostConfig']['PortBindings']['8443/tcp'][0]['HostPort']
                    self._provision(container, {'token': token, 'hostname': hostname,
                        'origin': f'https://{hostname}:{int(public_port)}',
                        'runtime_id': runtime_id, 'rental_id': rental_id, 'deadline': deadline})
                except Exception as exc:
                    raise ContainerStartError('Jupyter start/provision failed', container_id=container.id) from exc
        try:
            self._check_runtime(rental_id, runtime_id, container)
            self._wait_healthy(rental_id, container)
            evidence = self.security_evidence(rental_id, runtime_id, container.id)
            return RuntimeState(container.id, runtime_id, evidence['upstream'], token, True, evidence)
        except Exception as exc:
            raise ContainerStartError('Jupyter health/security evidence failed', container_id=container.id) from exc

    def security_evidence(self, rental_id, runtime_id, container_id):
        container = self._lookup(rental_id, container_id)
        if container is None:
            raise RuntimeError('Runtime is absent')
        container.reload()
        self._check_runtime(rental_id, runtime_id, container)
        data, host = container.attrs, container.attrs.get('HostConfig', {})
        network = self._network(rental_id, runtime_id, container_id)
        if (data.get('Image') != self.profile['image_id'] or data.get('Config', {}).get('User') != '65532:65532'
                or any(host.get(k) != value for k, value in {
                    'NanoCpus': CPU, 'Memory': MEMORY, 'MemorySwap': MEMORY, 'PidsLimit': PIDS,
                    'ReadonlyRootfs': True, 'Privileged': False, 'CapDrop': ['ALL'],
                    'NetworkMode': network.name, 'Runtime': 'runc', 'Init': True,
                    'Dns': ['127.0.0.1'],
                }.items())
                or host.get('RestartPolicy',{}).get('Name')!='no'
                or host.get('RestartPolicy',{}).get('MaximumRetryCount',0)!=0
                or 'no-new-privileges=true' not in host.get('SecurityOpt', [])
                or 'seccomp=' + self.seccomp not in host.get('SecurityOpt', [])
                or any(host.get(k) for k in ('PortBindings', 'Binds', 'Devices', 'DeviceRequests', 'CapAdd'))
                or any(m.get('Type') != 'tmpfs' for m in data.get('Mounts', []))
                or host.get('Tmpfs', {}).get('/workspace') != WORKSPACE_OPTIONS):
            raise RuntimeError('Runtime restrictions differ from fixed CPU policy')
        networks = data.get('NetworkSettings', {}).get('Networks') or {}
        if set(networks) != {network.name}:
            raise RuntimeError('Runtime must have only its private network')
        address = networks[network.name].get('IPAddress', '')
        parsed = ipaddress.ip_address(address)
        subnets = [ipaddress.ip_network(x['Subnet']) for x in network.attrs.get('IPAM', {}).get('Config', [])]
        if parsed.version != 4 or not parsed.is_private or parsed.is_loopback or not any(parsed in s for s in subnets):
            raise RuntimeError('Invalid runtime private endpoint')
        probe = container.exec_run(['python', '-I', '/opt/runtime/probe.py', '--security'])
        if probe.exit_code != 0 or len(probe.output) > 8192:
            raise RuntimeError('Runtime security probe failed')
        actual = json.loads(probe.output)
        expected = {'uid': 65532, 'gid': 65532, 'euid':65532, 'egid':65532, 'Seccomp': 2, 'NoNewPrivs': 1,
                    'CapEff': 0, 'CapPrm': 0, 'CapBnd': 0, 'CapAmb': 0,
                    'workspace_bytes': 67108864, 'workspace_inodes': 8192,
                    'workspace_uid': 65532, 'workspace_mode': 448,
                    'no_default_route': True, 'egress_denied': True}
        if any(actual.get(k) != value for k, value in expected.items()):
            raise RuntimeError('Runtime process, storage or network isolation not verified')
        return {'profile': PROFILE, 'container_id': container_id, 'runtime_id': runtime_id,
                'image_id': self.profile['image_id'], 'source_sha256': self.profile.get('source_sha256', ''),
                'namespace': self.namespace, 'upstream': address, 'network_id': network.id,
                'security': expected, 'observed_at': time.time()}

    def stop_runtime(self, rental_id, runtime_id, container_id):
        container = self._lookup(rental_id, container_id)
        if container is not None:
            self._check_runtime(rental_id, runtime_id, container)
            if container.attrs.get('State', {}).get('Paused'):
                container.unpause()
        super().stop(rental_id, container_id)
