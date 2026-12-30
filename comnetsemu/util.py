#! /usr/bin/env python
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""

This module contains utility/helper functions for ComNetsEmu.
"""

import os
import re
import psutil

from mininet.log import error


def parsePing(pingOutput):
    "Parse ping output and return packets sent, received."
    # Check for downed link
    if "connect: Network is unreachable" in pingOutput:
        return 1, 0
    r = r"(\d+) packets transmitted, (\d+)( packets)? received"
    m = re.search(r, pingOutput)
    if m is None:
        error("*** Error: could not parse ping output: %s\n" % pingOutput)
        return 1, 0
    sent, received = int(m.group(1)), int(m.group(2))
    return sent, received


def checkListeningOnPort(port, kind="inet"):
    # net_connections returns a list of system-wide socket connections
    for c in psutil.net_connections(kind=kind):
        # laddr: (ip, port)
        if c.status == "LISTEN" and c.laddr.port == port:
            return True
    return False


def checkListeningOnAddr(ip, port, kind="inet"):
    """Check if a server listens on the port, on an address that overlaps
    with ip: the same address, or all addresses on one of the two sides."""
    wildcards = ("0.0.0.0", "::")
    for c in psutil.net_connections(kind=kind):
        if c.status != "LISTEN" or c.laddr.port != port:
            continue
        # An IPv4 address of a socket for both IP versions: ::ffff:127.0.0.1
        laddr = c.laddr.ip.removeprefix("::ffff:")
        if ip in wildcards or laddr in wildcards or laddr == ip:
            return True
    return False


def checkListeningOnIPPort(ip, port, kind="inet"):
    for c in psutil.net_connections(kind=kind):
        if c.laddr.ip == ip and c.laddr.port == port and c.status == "LISTEN":
            return True
    return False


def dpidToStr(id: int):
    """Compute a string dpid from the given integer id.

    :param id:
    :type id: int
    :return: The DPID
    :rtype: str
    """
    strDpid = hex(id)[2:]
    if len(strDpid) > 16:
        raise ValueError("Invalid ID. The maximal length of the DPID is 16.")
    if len(strDpid) < 16:
        return "0" * (16 - len(strDpid)) + strDpid
    return strDpid


CGROUP_ROOT = "/sys/fs/cgroup"


def dockerCgroupParent(dclient, name: str) -> str:
    """Get the name of the parent cgroup for a DockerHost and its APP containers.

    Each DockerHost gets a cgroup of its own. The DockerHost container and all
    APP containers deployed on it are created inside this cgroup, so resource
    limits set on this cgroup apply to all of them together.

    The format depends on the cgroup driver of the Docker daemon: the systemd
    driver (default on Ubuntu with cgroup v2) only accepts slice names.

    :param dclient: Docker client created by docker.from_env()
    :param name: Name of the DockerHost.
    :type name: str
    :return: The value for the cgroup_parent argument of Docker.
    :rtype: str
    """
    # "-" is the hierarchy separator in the names of systemd slices.
    safe_name = re.sub(r"[^A-Za-z0-9_]", "_", name)
    driver = dclient.info().get("CgroupDriver", "cgroupfs")
    if driver == "systemd":
        return f"comnetsemu-{safe_name}.slice"
    return f"/comnetsemu/{safe_name}"


def cgroupPathOfPid(pid: int) -> str:
    """Get the path of the cgroup (v2) of the given process in the cgroup file system.

    :param pid: PID of the process.
    :type pid: int
    :return: Absolute path of the cgroup directory.
    :rtype: str
    """
    with open(f"/proc/{pid}/cgroup", encoding="utf-8") as f:
        for line in f:
            # cgroup v2 entry: 0::/path
            if line.startswith("0::"):
                return os.path.join(CGROUP_ROOT, line.strip()[3:].lstrip("/"))
    raise RuntimeError(
        f"Can not find the cgroup v2 entry of the process {pid}. "
        "ComNetsEmu requires the unified cgroup hierarchy (cgroup v2)."
    )
