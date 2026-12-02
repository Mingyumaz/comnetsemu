#! /usr/bin/env python3
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""
About: Static IP routing with BMv2 switches.

h1 ---+
      s1 ---+              +--- s3 ---+--- h4
h2 ---+     |              |          +--- h5
            r1 ---------- r2
h3 --- s2 --+              +--- s4 ------- h6

s1-s4 run basic.p4 (forwarding inside a subnet), r1 and r2 run router.p4.
The table entries are read from the <name>-commands.txt files.
"""

import os

from comnetsemu.builder import P4Builder
from comnetsemu.cli import CLI
from comnetsemu.log import info, setLogLevel
from comnetsemu.net import Containernet
from comnetsemu.node import P4DockerHost, P4Switch
from mininet.link import TCLink

AUTOTEST_MODE = os.environ.get("COMNETSEMU_AUTOTEST_MODE", 0)

# name: (IP, MAC, gateway IP, gateway MAC)
# The gateway is the port of the router in the subnet of the host. The P4
# programs do not answer ARP requests, so its MAC address is set statically.
HOSTS = {
    "h1": ("10.0.1.10/24", "00:00:0a:00:01:01", "10.0.1.5", "00:00:00:00:05:02"),
    "h2": ("10.0.1.20/24", "00:00:0a:00:01:02", "10.0.1.5", "00:00:00:00:05:02"),
    "h3": ("10.0.2.10/24", "00:00:0a:00:02:01", "10.0.2.5", "00:00:00:00:05:03"),
    "h4": ("10.0.3.10/24", "00:00:0a:00:03:01", "10.0.3.5", "00:00:00:00:06:02"),
    "h5": ("10.0.3.20/24", "00:00:0a:00:03:02", "10.0.3.5", "00:00:00:00:06:02"),
    "h6": ("10.0.4.10/24", "00:00:0a:00:04:01", "10.0.4.5", "00:00:00:00:06:03"),
}

# name: (P4 program, Thrift port)
SWITCHES = {
    "s1": ("basic", 9081),
    "s2": ("basic", 9082),
    "s3": ("basic", 9083),
    "s4": ("basic", 9084),
    "r1": ("router", 9091),
    "r2": ("router", 9092),
}

# (node1, node2, port1, port2, MAC1, MAC2, bandwidth in Mbit/s, delay)
# Port 0 of a host is its first interface in the emulated network (h1-eth0).
LINKS = [
    ("h1", "s1", 0, 2, "00:00:0a:00:01:01", "00:00:00:00:01:02", 20, "10ms"),
    ("h2", "s1", 0, 3, "00:00:0a:00:01:02", "00:00:00:00:01:03", 20, "3ms"),
    ("h3", "s2", 0, 2, "00:00:0a:00:02:01", "00:00:00:00:02:02", 20, "10ms"),
    ("s1", "r1", 1, 2, "00:00:00:00:01:01", "00:00:00:00:05:02", 10, "3ms"),
    ("s2", "r1", 1, 3, "00:00:00:00:02:01", "00:00:00:00:05:03", 10, "3ms"),
    ("r2", "r1", 1, 1, "00:00:00:00:06:01", "00:00:00:00:05:01", 1000, "5ms"),
    ("s3", "r2", 1, 2, "00:00:00:00:03:01", "00:00:00:00:06:02", 10, "3ms"),
    ("s4", "r2", 1, 3, "00:00:00:00:04:01", "00:00:00:00:06:03", 20, "10ms"),
    ("h4", "s3", 0, 2, "00:00:0a:00:03:01", "00:00:00:00:03:02", 20, "3ms"),
    ("h5", "s3", 0, 3, "00:00:0a:00:03:02", "00:00:00:00:03:03", 20, "3ms"),
    ("h6", "s4", 0, 2, "00:00:0a:00:04:01", "00:00:00:00:04:02", 20, "3ms"),
]


def run_topo(json_paths: dict):
    net = None

    try:
        # autoStaticArp: hosts in the same subnet know the MAC address of each other.
        net = Containernet(link=TCLink, xterms=False, autoStaticArp=True)

        info("*** Adding hosts\n")
        for name, (ip, mac, _, _) in HOSTS.items():
            net.addHost(
                name,
                cls=P4DockerHost,
                dimage="dev_test",
                ip=ip,
                mac=mac,
                docker_args={"hostname": name},
            )

        info("*** Adding P4 switches and routers\n")
        for name, (program, thrift_port) in SWITCHES.items():
            net.addSwitch(
                name,
                cls=P4Switch,
                json_path=json_paths[program],
                thrift_port=thrift_port,
            )

        info("*** Creating links\n")
        for node1, node2, port1, port2, mac1, mac2, bw, delay in LINKS:
            net.addLink(
                net.get(node1),
                net.get(node2),
                port1=port1,
                port2=port2,
                addr1=mac1,
                addr2=mac2,
                bw=bw,
                delay=delay,
            )

        info("*** Starting network\n")
        net.start()

        info("*** Add routes to the other subnets in hosts\n")
        for name, (_, _, gw_ip, gw_mac) in HOSTS.items():
            net.get(name).setStaticRoute("10.0.0.0/16", gw_ip, gw_mac)

        info("*** Add table entries in P4 switches and routers\n")
        for name in SWITCHES:
            output = net.get(name).runCLI(commands_file=f"./{name}-commands.txt")
            info(output + "\n")

        loss = net.pingAll()
        print(f"The packet loss rate of pingAll: {loss}%")
        if AUTOTEST_MODE and loss != 0:
            raise RuntimeError("The hosts can not reach each other.")

        if not AUTOTEST_MODE:
            info("*** Enter CLI\n")
            info("Use help command to get CLI usages\n")
            CLI(net)

    finally:
        info("*** Stopping network\n")
        if net:
            net.stop()


def main():
    setLogLevel("info")
    # The switches use the same program as the example in ../basic
    builders = {
        "basic": P4Builder(p4_src="../basic/basic.p4"),
        "router": P4Builder(p4_src="./router.p4"),
    }
    json_paths = {}
    try:
        for program, builder in builders.items():
            json_out, _ = builder.build()
            json_paths[program] = json_out.as_posix()
        run_topo(json_paths)
    finally:
        builders["basic"].clean()


if __name__ == "__main__":
    main()
