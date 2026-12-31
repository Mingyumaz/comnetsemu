#! /usr/bin/env python3
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""
About: One controller for three switches. It knows the whole network, so it calculates
       the shortest paths and gives every switch its part of them over P4Runtime. Then it
       takes a link out of use, moves the paths to the other links and shows with the
       counters of the switches where the packets went.

Topo:
            h3
            |
            s3
          /    \
h1 --- s1 ----- s2 --- h2

Port 1 of each switch leads to its host.
"""

import ipaddress
import os
import sys

import networkx as nx

from comnetsemu.builder import P4Builder
from comnetsemu.cli import CLI
from comnetsemu.log import info, setLogLevel
from comnetsemu.net import Containernet
from comnetsemu.node import P4DockerHost, P4RuntimeSwitch
from mininet.link import TCLink

AUTOTEST_MODE = os.environ.get("COMNETSEMU_AUTOTEST_MODE", 0)

TABLE = "MyIngress.ipv4_lpm"
FIELD = "hdr.ipv4.dstAddr"
COUNTER = "MyEgress.egress_counter"

SWITCHES = ["s1", "s2", "s3"]
# Host -> IP address
HOSTS = {"h1": "10.0.0.1", "h2": "10.0.0.2", "h3": "10.0.0.3"}
# (node1, node2, port of node1, port of node2). A host has only one port.
LINKS = [
    ("s1", "h1", 1, 0),
    ("s2", "h2", 1, 0),
    ("s3", "h3", 1, 0),
    ("s1", "s2", 2, 2),
    ("s1", "s3", 3, 2),
    ("s2", "s3", 3, 3),
]


class RoutingController:
    """Controller for all switches of the network.

    :param controllers: Name of a switch -> connected P4RuntimeController.
    """

    def __init__(self, controllers: dict):
        self.controllers = controllers
        self.graph = nx.Graph()
        for node1, node2, port1, port2 in LINKS:
            self.graph.add_edge(node1, node2, ports={node1: port1, node2: port2})
        # What the switches have: (switch, IP address) -> port
        self.routes = {}

    def updateRoutes(self):
        """Calculate the shortest paths and change the entries that are different."""
        for switch, controller in self.controllers.items():
            for host, ip in HOSTS.items():
                path = nx.shortest_path(self.graph, switch, host)
                port = self.graph.edges[path[0], path[1]]["ports"][switch]
                old_port = self.routes.get((switch, ip))
                if port == old_port:
                    continue
                entry = controller.buildTableEntry(
                    TABLE, {FIELD: (ip, 32)}, "MyIngress.forward", {"port": port}
                )
                if old_port is None:
                    controller.insertTableEntry(entry)
                else:
                    controller.modifyTableEntry(entry)
                info(f"*** Controller: {switch} sends {ip} to port {port}\n")
                self.routes[(switch, ip)] = port

    def removeLink(self, node1: str, node2: str):
        info(f"*** Controller: do not use the link {node1} - {node2} any more\n")
        self.graph.remove_edge(node1, node2)
        self.updateRoutes()

    def readRoutes(self) -> dict:
        """Read the entries of all switches, in the form of self.routes."""
        routes = {}
        for switch, controller in self.controllers.items():
            for entry in controller.readTableEntries(TABLE):
                entry = controller.parseTableEntry(entry)
                address, _ = entry["match"][FIELD]
                ip = str(ipaddress.IPv4Address(address))
                routes[(switch, ip)] = entry["params"]["port"]
        return routes

    def readLinkPackets(self, node1: str, node2: str) -> int:
        """Return the number of packets that two switches sent to each other."""
        ports = {(a, b): (p, q) for a, b, p, q in LINKS}[(node1, node2)]
        packets = 0
        for switch, port in zip((node1, node2), ports):
            packets += self.controllers[switch].readCounter(COUNTER, port)[0]
        return packets


def run_test_topo(p4info_path: str, json_path: str) -> bool:
    """Run the network.

    :return: True if the hosts always reach each other, the switches have the entries
        that the controller calculated, and the packets take the expected links.
    """
    net = None
    try:
        info("*** Create the test network\n")
        # The P4 program does not forward ARP packets.
        net = Containernet(link=TCLink, xterms=False, autoStaticArp=True)

        info("*** Adding hosts and switches\n")
        for name, ip in HOSTS.items():
            net.addHost(
                name,
                cls=P4DockerHost,
                dimage="dev_test",
                ip=f"{ip}/24",
                docker_args={"hostname": name},
            )
        for i, name in enumerate(SWITCHES):
            net.addSwitch(
                name,
                cls=P4RuntimeSwitch,
                json_path=json_path,
                # Each switch has servers of its own.
                thrift_port=9090 + i,
                grpc_port=50051 + i,
                # The gRPC server has no authentication: do not open it to the network.
                grpc_ip="127.0.0.1",
            )

        info("*** Creating links\n")
        for node1, node2, port1, port2 in LINKS:
            net.addLink(
                net.get(node1),
                net.get(node2),
                port1=port1,
                port2=port2,
                bw=10,
                delay="5ms",
            )

        info("*** Starting network\n")
        net.start()

        controllers = {}
        for name in SWITCHES:
            controllers[name] = net.get(name).connectController()
            controllers[name].setPipeline(p4info_path, json_path)
        routing = RoutingController(controllers)
        routing.updateRoutes()
        passed = net.pingAll() == 0 and routing.readRoutes() == routing.routes

        def ping_h1_h2() -> tuple:
            """Return if there was no loss, and the packets on the direct link s1 - s2
            and on the first link of the way over s3."""
            links = (("s1", "s2"), ("s1", "s3"))
            before = [routing.readLinkPackets(*link) for link in links]
            loss = net.ping(hosts=[net.get("h1"), net.get("h2")])
            after = [routing.readLinkPackets(*link) for link in links]
            direct, detour = (b - a for a, b in zip(before, after))
            print(f"Packets between s1 and s2: {direct}, between s1 and s3: {detour}")
            return loss == 0, direct, detour

        # Two pings with a request and a reply each.
        passed = ping_h1_h2() == (True, 4, 0) and passed

        routing.removeLink("s1", "s2")
        passed = ping_h1_h2() == (True, 0, 4) and passed
        passed = net.pingAll() == 0 and passed
        passed = routing.readRoutes() == routing.routes and passed

        if not AUTOTEST_MODE:
            info("*** Enter CLI\n")
            info("Use help command to get CLI usages\n")
            CLI(net)

        return passed
    finally:
        info("*** Stopping network\n")
        if net:
            net.stop()


def main():
    setLogLevel("info")
    p4_builder = P4Builder(p4_src="./routing.p4")
    json_out, p4info_out = p4_builder.build()
    try:
        passed = run_test_topo(p4info_out.as_posix(), json_out.as_posix())
    finally:
        p4_builder.clean()
    if not passed:
        sys.exit("The pings, the table entries or the counters are not as expected.")


if __name__ == "__main__":
    main()
