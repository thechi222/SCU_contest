"""Docker API boundary fixtures; they never connect to a daemon."""
import importlib
import importlib.util
import json
import time
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch
from docker.errors import NotFound
from .test_docker_provision import Wire


class JupyterExecutorTests(TestCase):
    def test_actual_docker_restart_policy_normalization_is_accepted_without_auto_restart(self):
        executor=self.make()
        self.container.attrs['HostConfig']['RestartPolicy']={'Name':'no','MaximumRetryCount':0}
        self.assertTrue(self.start(executor).healthy)
        self.container.attrs['HostConfig']['RestartPolicy']['Name']='always'
        with self.assertRaises(RuntimeError): self.start(executor)
    def setUp(self):
        self.cid, self.wid, self.runtime = 'c' * 64, 'd' * 64, 'a' * 32
        self.iid='f'*64
        self.front_id, self.backend_id = '1'*64, '2'*64
        self.image, self.web_image = 'sha256:' + 'a' * 64, 'sha256:' + 'b' * 64
        self.network_name = 'gpu-rent-nb-tests-7-' + 'a' * 12
        labels = {'gpu-rent.managed': 'true', 'gpu-rent.namespace': 'nb-tests',
                  'gpu-rent.rental-id': '7', 'gpu-rent.profile': 'jupyter-cpu-v1',
                  'gpu-rent.runtime-id': self.runtime}
        self.client = Mock()
        self.client.api.base_url = 'http+docker://localnpipe'
        self.client.info.return_value = {'OSType': 'linux', 'ServerVersion': '28.5.2'}
        self.client.images.get.return_value = Mock(id=self.image)
        self.seccomp = (Path(__file__).resolve().parent.parent / 'docker/security/seccomp.json').read_text()
        self.web = Mock(id=self.wid, attrs={
            'Image': self.web_image,
            'Config': {'User': '10001:10001', 'Labels': {
                'gpu-rent.managed': 'true', 'gpu-rent.namespace': 'nb-tests', 'gpu-rent.role': 'web'}},
            'State': {'Running': True},
            'HostConfig': {'Privileged': False, 'ReadonlyRootfs': True, 'CapDrop': ['ALL'],
                           'NetworkMode': 'nb-tests-backend',
                           'SecurityOpt': ['no-new-privileges=true', 'seccomp=' + self.seccomp],
                           'PortBindings': {}},
            'Mounts': [{'Type': 'volume', 'Name': 'nb-tests-db', 'Destination': '/state', 'RW': True},
                       {'Type': 'volume', 'Name': 'nb-tests-secrets', 'Destination': '/secrets', 'RW': False}],
            'NetworkSettings': {'Ports': {},'Networks':{'nb-tests-backend':{'IPAddress':'172.29.0.2'}}},
        })
        self.web.exec_run.return_value = Mock(exit_code=0, output=json.dumps({
            'docker_installed': False, 'docker_socket': False, 'ip_forward': False}).encode())
        binding={'8443/tcp':[{'HostIp':'127.0.0.1','HostPort':'8443'}]}
        self.ingress=Mock(id=self.iid,attrs={'Image':self.web_image,'State':{'Running':True},
            'Config':{'User':'10001:10001','Labels':{'gpu-rent.managed':'true','gpu-rent.namespace':'nb-tests','gpu-rent.role':'ingress'},
                'Entrypoint':['python','-I','/app/docker/web/ingress.py'],'Cmd':[],
                'Env':['GPU_INGRESS_UPSTREAM=172.29.0.2']},
            'HostConfig':{'Privileged':False,'ReadonlyRootfs':True,'CapDrop':['ALL'],
                'SecurityOpt':['no-new-privileges=true','seccomp='+self.seccomp],
                'NetworkMode':'nb-tests-front','PortBindings':binding,
                'NanoCpus':250000000,'Memory':134217728,'MemorySwap':134217728,'PidsLimit':32},
            'Mounts':[],'NetworkSettings':{'Ports':binding,'Networks':{
                'nb-tests-front':{'IPAddress':'172.28.0.2'},'nb-tests-backend':{'IPAddress':'172.29.0.3'}}}})
        self.ingress.exec_run.return_value=self.web.exec_run.return_value
        self.backend=Mock(attrs={'Name':'nb-tests-backend','Driver':'bridge','Internal':True,'EnableIPv6':False,
            'Id':self.backend_id,
            'Options':{'com.docker.network.bridge.gateway_mode_ipv4':'isolated'},
            'IPAM':{'Config':[{'Subnet':'172.29.0.0/24'}]},
            'Labels':{'gpu-rent.managed':'true','gpu-rent.namespace':'nb-tests','gpu-rent.role':'backend'},
            'Containers':{self.wid:{},self.iid:{}}})
        self.front=Mock(attrs={'Name':'nb-tests-front','Driver':'bridge','Internal':False,'EnableIPv6':False,
            'Id':self.front_id,
            'Options':{'com.docker.network.bridge.gateway_mode_ipv4':'nat'},
            'Labels':{'gpu-rent.managed':'true','gpu-rent.namespace':'nb-tests','gpu-rent.role':'front'},
            'Containers':{self.iid:{}}})
        self.network = Mock(id='e' * 64, name=self.network_name, attrs={
            'Name': self.network_name, 'Driver': 'bridge', 'Internal': True, 'EnableIPv6': False,
            'Options': {'com.docker.network.bridge.gateway_mode_ipv4': 'isolated'},
            'Labels': labels, 'Containers': {self.wid: {}},
            'IPAM': {'Config': [{'Subnet': '172.30.0.0/29', 'Gateway': ''}]},
        })
        self.network.name = self.network_name
        self.client.networks.get.side_effect=lambda name: {'nb-tests-backend':self.backend,'nb-tests-front':self.front}.get(name,self.network)
        self.container = Mock(id=self.cid, attrs={
            'Name': '/gpu-rent-nb-tests-7', 'Image': self.image,
            'Config': {'User': '65532:65532', 'Labels': labels},
            'State': {'Running': True, 'Status': 'running', 'Health': {'Status': 'healthy'}},
            'HostConfig': {
                'NanoCpus': 1000000000, 'Memory': 1073741824, 'MemorySwap': 1073741824,
                'PidsLimit': 128, 'ReadonlyRootfs': True, 'Privileged': False,
                'CapDrop': ['ALL'], 'SecurityOpt': ['no-new-privileges=true'],
                'NetworkMode': self.network_name, 'Runtime': 'runc',
                'Dns': ['127.0.0.1'], 'Init': True,
                'Tmpfs': {'/workspace': 'rw,noexec,nosuid,nodev,size=67108864,nr_inodes=8192,uid=65532,gid=65532,mode=0700'},
                'RestartPolicy': {'Name': 'no'},
            },
            'NetworkSettings': {'Networks': {self.network_name: {'IPAddress': '172.30.0.3'}}},
            'Mounts': [],
        })
        self.container.exec_run.return_value = Mock(exit_code=0, output=json.dumps({
            'uid': 65532, 'gid': 65532, 'euid':65532, 'egid':65532, 'Seccomp': 2, 'NoNewPrivs': 1,
            'CapEff': 0, 'CapPrm': 0, 'CapBnd': 0, 'CapAmb': 0,
            'workspace_bytes': 67108864, 'workspace_inodes': 8192,
            'workspace_uid': 65532, 'workspace_mode': 448,
            'no_default_route': True, 'egress_denied': True,
        }).encode())
        self.client.api.exec_create.return_value = {'Id':'1' * 64}
        self.client.api.exec_start.side_effect = lambda *a, **k: Wire(b'\x01\0\0\0\0\0\0\x03ok\n')
        self.client.api.exec_inspect.return_value = {'Running':False, 'ExitCode':0}
        self.existing = None
        def lookup(name):
            if name == self.wid:
                return self.web
            if name == self.iid:
                return self.ingress
            if name in ('gpu-rent-nb-tests-7', self.cid) and self.existing is not None:
                return self.existing
            raise NotFound('missing')
        self.client.containers.get.side_effect = lookup
        self.client.containers.list.return_value = []
        def create(**kwargs):
            self.existing = self.container
            self.container.attrs['HostConfig']['SecurityOpt'] = kwargs['security_opt']
            self.network.attrs['Containers'][self.cid] = {}
            return self.container
        self.client.containers.create.side_effect = create
        self.web.attrs['NetworkSettings']['Networks']['nb-tests-backend']['NetworkID']=self.backend_id
        for role,nid in (('front',self.front_id),('backend',self.backend_id)):
            self.ingress.attrs['NetworkSettings']['Networks']['nb-tests-'+role]['NetworkID']=nid
        for container,cpus,memory,pids in ((self.web,2000000000,1073741824,128),
                                          (self.ingress,250000000,134217728,32)):
            container.attrs['HostConfig'].update({
                'Runtime':'runc','Init':True,'Dns':['127.0.0.1'],
                'Sysctls':{'net.ipv4.ip_forward':'0'},'NanoCpus':cpus,
                'Memory':memory,'MemorySwap':memory,'PidsLimit':pids,
                'AutoRemove':False,'RestartPolicy':{'Name':'no','MaximumRetryCount':0},
                'PidMode':'','IpcMode':'private'})

    def test_a_different_valid_loopback_port_is_not_the_registered_publication(self):
        self.ingress.attrs['HostConfig']['PortBindings']['8443/tcp'][0]['HostPort']='9443'
        with self.assertRaises(ValueError): self.make()

    def test_container_attachment_must_match_the_registered_network_id(self):
        self.ingress.attrs['NetworkSettings']['Networks']['nb-tests-front']['NetworkID']='3'*64
        with self.assertRaises(ValueError): self.make()

    def test_network_replacement_cannot_reuse_the_registered_name_and_labels(self):
        for network in (self.front,self.backend):
            original=network.attrs['Id']; network.attrs['Id']='3'*64
            with self.subTest(network=network.attrs['Name']),self.assertRaises(ValueError): self.make()
            network.attrs['Id']=original

    def test_ingress_and_web_require_fixed_runtime_dns_and_forwarding_setting(self):
        for container in (self.web,self.ingress):
            for key,value in (('Runtime','other-runtime'),('Dns',['8.8.8.8']),
                              ('Sysctls',{'net.ipv4.ip_forward':'1'}),('Init',False),
                              ('RestartPolicy',{'Name':'always'})):
                original=container.attrs['HostConfig'].get(key)
                container.attrs['HostConfig'][key]=value
                with self.subTest(role=container.id,key=key),self.assertRaises(ValueError): self.make()
                if original is None: container.attrs['HostConfig'].pop(key)
                else: container.attrs['HostConfig'][key]=original

    def test_declared_port_without_actual_publication_is_rejected(self):
        self.ingress.attrs['NetworkSettings']['Ports']={'8443/tcp':[]}
        with self.assertRaisesRegex(ValueError,'Ingress'):
            self.make()

    def test_ingress_cannot_mount_secrets_or_select_another_target(self):
        self.ingress.attrs['Mounts']=[{'Destination':'/secrets'}]
        with self.assertRaises(ValueError): self.make()
        self.ingress.attrs['Mounts']=[]
        self.ingress.attrs['Config']['Env']=['GPU_INGRESS_UPSTREAM=172.29.0.9']
        with self.assertRaises(ValueError): self.make()

    def test_web_cannot_join_ingress_front_and_backend_rejects_foreign_members(self):
        self.web.attrs['NetworkSettings']['Networks']['nb-tests-front']={'IPAddress':'172.28.0.9'}
        with self.assertRaises(ValueError): self.make()
        del self.web.attrs['NetworkSettings']['Networks']['nb-tests-front']
        self.backend.attrs['Containers']['9'*64]={}
        with self.assertRaises(ValueError): self.make()

    def test_ingress_public_bind_is_always_rejected(self):
        self.ingress.attrs['HostConfig']['PortBindings']['8443/tcp'][0]['HostIp']='0.0.0.0'
        with self.assertRaises(ValueError): self.make()

    def test_web_and_ingress_reject_added_capabilities_and_host_devices(self):
        for container in (self.web,self.ingress):
            for key,value in (('CapAdd',['NET_ADMIN']),('Devices',[{'PathOnHost':'/dev/example'}]),
                              ('DeviceRequests',[{'Count':-1}])):
                container.attrs['HostConfig'][key]=value
                with self.subTest(role=container.id,key=key),self.assertRaises(ValueError): self.make()
                del container.attrs['HostConfig'][key]

    def make(self):
        self.assertIsNotNone(importlib.util.find_spec('gpu_hosts.jupyter_executor'),
                             'Jupyter needs a profile-specific Docker executor')
        module = importlib.import_module('gpu_hosts.jupyter_executor')
        with patch.object(module, 'load_profile', return_value={'image_id': self.image}):
            return module.JupyterDockerExecutor(client=self.client, namespace='nb-tests',
                web_container_id=self.wid, web_image_id=self.web_image,
                ingress_container_id=self.iid,
                public_port=8443,front_network_id=self.front_id,backend_network_id=self.backend_id,
                db_volume='nb-tests-db', secret_volume='nb-tests-secrets')

    def start(self, executor):
        return executor.start_runtime(rental_id=7, runtime_id=self.runtime,
            token='t' * 43, hostname=self.runtime + '.nb.localhost', deadline=time.time() + 3600)

    def test_old_engine_is_rejected_before_container_or_network_creation(self):
        self.client.info.return_value['ServerVersion'] = '27.2.0'
        with self.assertRaises(ValueError):
            self.make()
        self.client.containers.create.assert_not_called()
        self.client.networks.create.assert_not_called()

    def test_jupyter_has_exact_limits_no_host_ports_and_stdin_secret_not_env(self):
        executor = self.make()
        state = self.start(executor)
        self.assertTrue(state.healthy)
        self.assertEqual(state.upstream, '172.30.0.3')
        kwargs = self.client.containers.create.call_args.kwargs
        self.assertEqual((kwargs['nano_cpus'], kwargs['mem_limit'], kwargs['pids_limit']),
                         (1000000000, 1073741824, 128))
        self.assertEqual(kwargs['user'], '65532:65532')
        self.assertTrue(kwargs['read_only'])
        self.assertEqual(kwargs['cap_drop'], ['ALL'])
        self.assertTrue(any(x.startswith('seccomp={') for x in kwargs['security_opt']))
        for key in ('ports', 'volumes', 'mounts', 'devices', 'device_requests', 'environment'):
            self.assertNotIn(key, kwargs)
        self.assertNotIn('t' * 43, repr(kwargs))
        self.assertNotIn('t' * 43, repr(state))

    def test_repeated_agent_reuses_one_runtime_without_reprovisioning(self):
        executor = self.make()
        first, second = self.start(executor), self.start(executor)
        self.assertEqual(first.container_id, second.container_id)
        self.assertEqual(self.client.containers.create.call_count, 1)
        self.assertEqual(self.container.start.call_count, 1)

    def test_web_docker_socket_or_public_bind_is_rejected(self):
        self.web.attrs['Mounts'].append({'Type': 'bind', 'Source': '/var/run/docker.sock',
                                        'Destination': '/var/run/docker.sock', 'RW': False})
        with self.assertRaises(ValueError):
            self.make()
        self.web.attrs['Mounts'].pop()
        self.web.attrs['HostConfig']['PortBindings']={'8443/tcp':[{'HostIp':'0.0.0.0','HostPort':'8443'}]}
        with self.assertRaises(ValueError):
            self.make()

    def test_unexpected_network_member_cannot_join_a_rental(self):
        executor = self.make()
        self.network.attrs['Containers']['f' * 64] = {}
        with self.assertRaises(ValueError):
            self.start(executor)
        self.client.containers.create.assert_not_called()

    def test_existing_limits_drift_is_not_reused_as_healthy(self):
        executor = self.make()
        self.start(executor)
        self.container.attrs['HostConfig']['Memory'] = 0
        with self.assertRaises(RuntimeError):
            self.start(executor)
        self.assertEqual(self.client.containers.create.call_count, 1)

    def test_container_from_another_runtime_is_never_stopped(self):
        executor = self.make()
        self.start(executor)
        with self.assertRaises(ValueError):
            executor.stop_runtime(7, 'b' * 32, self.cid)
        self.container.stop.assert_not_called()

    def test_kernel_security_probe_must_show_seccomp_and_no_privileges(self):
        executor = self.make()
        self.container.exec_run.return_value.output = b'{"uid":65532,"Seccomp":0}'
        with self.assertRaises(RuntimeError):
            self.start(executor)
