"""A guard rail for running edited code.

micro-viva executes deliberately broken versions of your functions. One of them might compute the
wrong path and then delete it. So before any mutant runs, this installs a PEP 578 audit hook that
refuses writes outside a scratch directory, subprocesses, and connections to other machines.

It is a guard rail, not a sandbox: it stops accidents, not an attacker. Only point micro-viva at
code you would be willing to run yourself.

Runs inside the target project's interpreter: standard library only, Python 3.9+.
"""

import os
import sys

WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
PATH_EVENTS = {
    "os.remove": (0, 1), "os.rmdir": (0, 1), "os.mkdir": (0, 2), "os.truncate": (0, None),
    "os.chmod": (0, 2), "os.chown": (0, 3), "os.utime": (0, 3), "shutil.rmtree": (0, 1),
}
PAIR_EVENTS = {"os.rename", "os.link", "os.symlink", "shutil.move"}
FORBIDDEN = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.kill",
             "os.killpg", "os.startfile", "ftplib.connect", "smtplib.connect", "pty.spawn"}
LOCAL = {"localhost", "127.0.0.1", "::1", "", None}


class Blocked(PermissionError):
    """Raised in place of the operation a mutant attempted."""


def install(scratch):
    scratch = os.path.realpath(scratch)
    realpath, join, readlink = os.path.realpath, os.path.join, os.readlink
    busy = []

    def inside(path, dir_fd=None):
        if isinstance(path, int):
            return True   # an already-open descriptor; opening it was the audited step
        path = os.fsdecode(path)
        if path in (os.devnull, "/dev/tty", ":memory:"):
            return True
        if isinstance(dir_fd, int) and dir_fd >= 0 and not os.path.isabs(path):
            try:
                path = join(readlink("/proc/self/fd/%d" % dir_fd), path)
            except OSError:
                return False
        path = realpath(path)
        return path == scratch or path.startswith(scratch + os.sep)

    def refuse(event, args):
        raise Blocked("micro-viva blocked %s%r while running a modified copy of your code"
                      % (event, tuple(args)[:2]))

    def hook(event, args):
        if busy:
            return
        busy.append(1)
        try:
            if event == "open":
                path, mode, flags = args
                writes = bool((flags or 0) & WRITE_FLAGS) or \
                    (isinstance(mode, str) and any(c in mode for c in "wax+"))
                if writes and not inside(path):
                    refuse(event, args)
            elif event in PATH_EVENTS:
                at, fd = PATH_EVENTS[event]
                dir_fd = args[fd] if fd is not None and len(args) > fd else None
                if not inside(args[at], dir_fd):
                    refuse(event, args)
            elif event in PAIR_EVENTS:
                if not inside(args[1]) or (event != "os.symlink" and not inside(args[0])):
                    refuse(event, args)
            elif event == "sqlite3.connect":
                if not inside(args[0]):
                    refuse(event, args)
            elif event in FORBIDDEN:
                refuse(event, args)
            elif event in ("socket.connect", "socket.sendto"):
                address = args[1]
                if isinstance(address, tuple) and address[0] not in LOCAL:
                    refuse(event, args)
            elif event == "socket.getaddrinfo":
                host = args[0].decode() if isinstance(args[0], bytes) else args[0]
                if host not in LOCAL:
                    refuse(event, args)
        finally:
            busy.pop()

    sys.addaudithook(hook)
