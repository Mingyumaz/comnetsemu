#! /usr/bin/env python3
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""
About: Basic IPv4 forwarding with two BMv2 switches.

h1 ---+                    +--- h3
      s1 ---------------- s2
h2 ---+                    +--- h4

Both switches run basic.p4. The table entries are read from s1-commands.txt
and s2-commands.txt.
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
# The gateway is the port of the switch the host is connected to. basic.p4 does
# not answer ARP requests, so the MAC address of the gateway is set statically.
HOSTS = {
    "h1": ("10.0.1.10/24", "00:00:0a:00:01:01", "10.0.1.2", "00:00:00:00:01:02"),
    "h2": ("10.0.1.20/24", "00:00:0a:00:01:02", "10.0.1.3", "00:00:00:00:01:03"),
    "h3": ("10.0.2.10/24", "00:00:0a:00:01:03", "10.0.2.2", "00:00:00:00:02:02"),
    "h4": ("10.0.2.20/24", "00:00:0a:00:01:04", "10.0.2.3", "00:00:00:00:02:03"),
}

# name: Thrift port
SWITCHES = {"s1": 9081, "s2": 9082}

# (node1, node2, port1, port2, MAC1, MAC2, bandwidth in Mbit/s, delay)
# Port 0 of a host is its first interface in the emulated network (h1-eth0).
LINKS = [
    ("h1", "s1", 0, 2, "00:00:0a:00:01:01", "00:00:00:00:01:02", 10, "10ms"),
    ("h2", "s1", 0, 3, "00:00:0a:00:01:02", "00:00:00:00:01:03", 10, "10ms"),
    ("s1", "s2", 1, 1, "00:00:00:00:01:01", "00:00:00:00:02:01", 20, None),
    ("h3", "s2", 0, 2, "00:00:0a:00:01:03", "00:00:00:00:02:02", 10, "10ms"),
    ("h4", "s2", 0, 3, "00:00:0a:00:01:04", "00:00:00:00:02:03", 10, "10ms"),
]


def run_topo(json_path: str):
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

        info("*** Adding P4 switches\n")
        for name, thrift_port in SWITCHES.items():
            net.addSwitch(
                name, cls=P4Switch, json_path=json_path, thrift_port=thrift_port
            )

        info("*** Creating links\n")
        for node1, node2, port1, port2, mac1, mac2, bw, delay in LINKS:
            params = {"bw": bw}
            if delay:
                params["delay"] = delay
            net.addLink(
                net.get(node1),
                net.get(node2),
                port1=port1,
                port2=port2,
                addr1=mac1,
                addr2=mac2,
                **params,
            )

        info("*** Starting network\n")
        net.start()

        info("*** Add routes to the other subnets in hosts\n")
        for name, (_, _, gw_ip, gw_mac) in HOSTS.items():
            net.get(name).setStaticRoute("10.0.0.0/16", gw_ip, gw_mac)

        info("*** Add table entries in P4 switches\n")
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
    p4_builder = P4Builder(p4_src="./basic.p4")
    json_out, _ = p4_builder.build()
    try:
        run_topo(json_out.as_posix())
    finally:
        p4_builder.clean()


if __name__ == "__main__":
    main()
