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

