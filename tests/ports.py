"""Ports for the tests, which run in several processes side by side.

Every process has its own block of 100 ports and never gives out a port twice. The blocks
are below 32768, because the systems use the ports above that for ordinary connections.
"""
import socket

BLOCKS = range(20000, 32000, 100)
_claims = []  # open sockets on the first port of our blocks: others skip these blocks
_next = _end = 0


def _bind(port):
    """A socket on this port, or None if something uses it."""
    s = socket.socket()
    try:
        s.bind(("", port))
        return s
    except OSError:
        s.close()
        return None


def free_port():
    global _next, _end
    while True:
        if _next >= _end:  # the first call, or the block is used up
            for start in BLOCKS:
                claim = _bind(start)
                if claim:
                    _claims.append(claim)  # kept until the process ends
                    break
            else:
                raise RuntimeError("no free ports for the tests")
            _next, _end = start + 1, start + 100
        port, _next = _next, _next + 1
        s = _bind(port)
        if s:
            s.close()
            return port
