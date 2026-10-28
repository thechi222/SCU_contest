import hashlib,io,json,os,signal,stat,sys,tarfile,time
MAX_DATA=64*1024*1024
MAX_ENTRIES=8192
MAX_ARCHIVE=80*1024*1024-33
DEADLINE=time.monotonic()+8
EXPECTED_START=849581
FAULT='none'
def emit(event,**data):print(json.dumps(dict(event=event,**data)),file=sys.stderr,flush=True)
def read(path,limit=16384):
 with open(path,'rb') as stream:return stream.read(limit)
def events(path):return dict(line.split() for line in read(path).decode().splitlines())
def frozen():
 assert events('/proc/1/root/sys/fs/cgroup/cgroup.events')['frozen']=='1','runtime not cgroup frozen'
 assert events('/sys/fs/cgroup/cgroup.events')['frozen']=='0','reader unexpectedly frozen'
def check_time():
 if time.monotonic()>DEADLINE:raise TimeoutError('reader deadline')
 frozen()
def counter():
 value=read('/proc/1/root/workspace/counter',9)
 assert len(value)==8
 return value.hex()
def identity():
 status=dict(line.split(':',1) for line in read('/proc/self/status').decode().splitlines() if ':' in line)
 assert os.getuid()==os.getgid()==65532
 assert all(int(status[key].strip(),16)==0 for key in ('CapEff','CapPrm','CapBnd','CapAmb'))
 assert status['Seccomp'].strip()=='2' and status['NoNewPrivs'].strip()=='1'
 raw=read('/proc/1/stat').decode();start=int(raw[raw.rfind(')')+2:].split()[19])
 assert start==EXPECTED_START,'PID1 lifetime changed'
 assert os.readlink('/proc/1/exe')=='/usr/sbin/docker-init'
 assert read('/proc/1/cmdline',4096).startswith(b'/sbin/docker-init\x00--\x00')
 ns={role:{kind:os.readlink('/proc/%s/ns/%s'%(pid,kind)) for kind in ('pid','mnt','cgroup','user')}
     for role,pid in (('target',1),('reader',os.getpid()))}
 assert ns['target']['pid']==ns['reader']['pid']
 assert ns['target']['mnt']!=ns['reader']['mnt'] and ns['target']['cgroup']!=ns['reader']['cgroup']
 frozen();workspace=os.stat('/proc/1/root/workspace');quota=os.statvfs('/proc/1/root/workspace')
 assert workspace.st_uid==65532 and stat.S_IMODE(workspace.st_mode)==0o700
 assert quota.f_blocks*quota.f_frsize==67108864 and quota.f_files==8192
 emit('identity',namespaces=ns,pid1_start=start,uid=os.getuid(),pid=os.getpid(),
      target_events=events('/proc/1/root/sys/fs/cgroup/cgroup.events'),reader_events=events('/sys/fs/cgroup/cgroup.events'),
      status={key:status[key].strip() for key in ('CapEff','CapPrm','CapBnd','CapAmb','Seccomp','NoNewPrivs')},
      workspace_bytes=quota.f_blocks*quota.f_frsize,workspace_inodes=quota.f_files)

READER_MARKER=True
class BoundedBuffer(io.BytesIO):
    def write(self, value):
        if self.tell() + len(value) > MAX_ARCHIVE:
            raise ValueError("archive bound exceeded")
        return super().write(value)


def collect():
    root = os.open("/proc/1/root/workspace", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    output = BoundedBuffer()
    seen, files, counters = set(), set(), [1, 0]
    manifest = {}
    try:
        with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            top = tarfile.TarInfo("workspace")
            top.type, top.mode = tarfile.DIRTYPE, 0o700
            tar.addfile(top)

            def walk(directory, prefix, depth):
                if depth > 64:
                    raise ValueError("depth limit exceeded")
                for name in sorted(os.listdir(directory)):
                    check_time()
                    relative = prefix + name
                    parts = relative.split("/")
                    if (len(relative) > 100 or "\\" in name or ":" in name
                            or any(ord(char) < 32 for char in name)
                            or any(part in ("", ".", "..") for part in parts)):
                        raise ValueError("unsafe or prototype USTAR path limit")
                    folded = relative.casefold()
                    if folded in seen:
                        raise ValueError("duplicate casefold path")
                    seen.add(folded)
                    counters[0] += 1
                    if counters[0] > MAX_ENTRIES:
                        raise ValueError("inode limit exceeded")
                    before = os.stat(name, dir_fd=directory, follow_symlinks=False)
                    info = tarfile.TarInfo("workspace/" + relative)
                    info.mode = stat.S_IMODE(before.st_mode) & 0o777
                    if stat.S_ISDIR(before.st_mode):
                        child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                        try:
                            opened = os.fstat(child)
                            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                                raise ValueError("directory changed")
                            info.type = tarfile.DIRTYPE
                            tar.addfile(info)
                            walk(child, relative + "/", depth + 1)
                        finally:
                            os.close(child)
                    elif stat.S_ISREG(before.st_mode) and before.st_nlink == 1:
                        counters[1] += before.st_size
                        if counters[1] > MAX_DATA:
                            raise ValueError("byte limit exceeded")
                        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                        with os.fdopen(descriptor, "rb") as stream:
                            opened = os.fstat(stream.fileno())
                            signature = lambda value: (value.st_dev, value.st_ino, value.st_mode,
                                value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
                            if signature(opened) != signature(before) or not stat.S_ISREG(opened.st_mode):
                                raise ValueError("file changed before open")
                            content = stream.read(before.st_size + 1)
                            if len(content) != before.st_size or signature(os.fstat(stream.fileno())) != signature(before):
                                raise ValueError("file changed while reading")
                            info.size = len(content)
                            tar.addfile(info, io.BytesIO(content))
                            manifest[relative] = {"size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
                    else:
                        raise ValueError("only single-link regular files/directories accepted")
            walk(root, "", 0)
    finally:
        os.close(root)
    return output.getvalue(), manifest, counters


try:
 assert sys.stdin.buffer.read(1)==b'R','fixed Host release byte required'
 identity()
 before=counter();time.sleep(1.6);after=counter();frozen()
 emit('hold',seconds=1.6,before=before,after=after,equal=before==after,
      target_events=events('/proc/1/root/sys/fs/cgroup/cgroup.events'))
 assert before==after,'writer progressed during cgroup freeze'
 if FAULT=='raise':raise RuntimeError('fixed injected reader exception')
 if FAULT=='selfkill':os.kill(os.getpid(),signal.SIGKILL)
 if FAULT=='selfstop':os.kill(os.getpid(),signal.SIGSTOP)
 raw,manifest,counters=collect();identity();frozen()
 emit('archive',bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),manifest=manifest,
      inodes=counters[0],data_bytes=counters[1])
 sys.stdout.buffer.write(raw);sys.stdout.buffer.flush()
except BaseException as error:
 emit('error',type=type(error).__name__,message=str(error));sys.exit(3)
