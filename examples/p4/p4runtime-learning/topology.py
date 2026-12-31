#! /usr/bin/env python3
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""
About: A learning Ethernet switch. The P4 program sends packets with unknown addresses
       to a P4Runtime controller (packet-in). The controller learns the port of the
       source, adds table entries and sends the packet on (packet-out).

Topo:  h1, h2 and h3 are connected to s1
"""

import os
import sys
import threading

from comnetsemu.builder import P4Builder
from comnetsemu.cli import CLI
from comnetsemu.log import info, setLogLevel
from comnetsemu.net import Containernet
from comnetsemu.node import P4DockerHost, P4RuntimeSwitch
from mininet.link import TCLink

AUTOTEST_MODE = os.environ.get("COMNETSEMU_AUTOTEST_MODE", 0)

# CPU_PORT in learning.p4
CPU_PORT = 510
HOST_NUM = 3


class LearningController(threading.Thread):
    """Handle the packets that the switch sends to the controller.

    :param controller: The connected P4RuntimeController.
    :param ports: The ports of the switch that lead to hosts.
    """

    def __init__(self, controller, ports: list):
        super().__init__(daemon=True)
        self.controller = controller
        self.ports = ports
        # Learned addresses: MAC address -> port of the switch.
        self.table = {}
        self.packet_num = 0

    def run(self):
        while True:
            try:
                payload, metadata = self.controller.receivePacket()
            except ConnectionError:
                # The network was stopped.
                return
            self.packet_num += 1
            self.handlePacket(payload, metadata["ingress_port"])

    def handlePacket(self, payload: bytes, in_port: int):
        dst = payload[0:6].hex(":")
        src = payload[6:12].hex(":")
        # More packets can arrive before the switch has the entries.
        if src not in self.table:
            info(f"*** Controller: {src} is at port {in_port}\n")
            self.table[src] = in_port
            self.addEntries(src, in_port)

        if dst in self.table:
            out_ports = [self.table[dst]]
        else:
            # Unknown, or a broadcast (ARP request).
            out_ports = [port for port in self.ports if port != in_port]
        for port in out_ports:
            self.controller.sendPacket(payload, {"egress_port": port})

    def addEntries(self, mac: str, port: int):
        # First the destination: as soon as the source is known, the controller does not
        # see the packets of this host any more.
        for table, field, action, params in (
            ("destinations", "dstAddr", "MyIngress.forward", {"port": port}),
            ("known_sources", "srcAddr", "NoAction", {}),
        ):
            self.controller.insertTableEntry(
                self.controller.buildTableEntry(
                    f"MyIngress.{table}", {f"hdr.ethernet.{field}": mac}, action, params
                )
            )


def run_test_topo(p4info_path: str, json_path: str) -> bool:
    """Run the network.

    :return: True if all hosts reach each other, the switch knows all of them, and it
        forwards packets between them without the controller.
    """
    net = None
    try:
        info("*** Create the test network\n")
        # No static ARP entries: the switch forwards ARP packets like all others.
        net = Containernet(link=TCLink, xterms=False)

        info("*** Adding hosts and the switch\n")
        s1 = net.addSwitch(
            "s1",
            cls=P4RuntimeSwitch,
            json_path=json_path,
            thrift_port=9090,
            grpc_port=50051,
            # The gRPC server has no authentication: do not open it to the network.
            grpc_ip="127.0.0.1",
            cpu_port=CPU_PORT,
        )
        # MAC address of a host -> port of the switch
        hosts = {f"00:00:00:00:00:{i:02x}": i for i in range(1, HOST_NUM + 1)}
        for mac, i in hosts.items():
            host = net.addHost(
                f"h{i}",
                cls=P4DockerHost,
                dimage="dev_test",
                ip=f"10.0.0.{i}/24",
                mac=mac,
                docker_args={"hostname": f"h{i}"},
            )
            net.addLink(s1, host, port1=i, bw=10, delay="5ms")

        info("*** Starting network\n")
        net.start()

        controller = s1.connectController()
        controller.setPipeline(p4info_path, json_path)
        learning = LearningController(controller, ports=list(hosts.values()))
        learning.start()

        loss = net.pingAll()
        entries = {}
        for entry in controller.readTableEntries("MyIngress.destinations"):
            entry = controller.parseTableEntry(entry)
            mac = entry["match"]["hdr.ethernet.dstAddr"].to_bytes(6, "big").hex(":")
            entries[mac] = entry["params"]["port"]
            print(f"{mac} => port {entries[mac]}")
        first_num = learning.packet_num
        print(f"Packets sent to the controller by the first pingAll: {first_num}")

        # Now the switch has all entries.
        loss += net.pingAll()
        second_num = learning.packet_num - first_num
        print(f"Packets sent to the controller by the second pingAll: {second_num}")

        if not AUTOTEST_MODE:
            info("*** Enter CLI\n")
            info("Use help command to get CLI usages\n")
            CLI(net)

        # The hosts repeat an ARP request now and then, and this is a broadcast. Each of
        # the pings has two packets.
        ping_packets = 2 * HOST_NUM * (HOST_NUM - 1)
        # There can be more entries: the interfaces of the hosts have a random address
        # until Mininet sets the one from above, and can send IPv6 packets with it.
        known = hosts.items() <= entries.items()
        return loss == 0 and known and second_num < ping_packets
    finally:
        info("*** Stopping network\n")
        if net:
            net.stop()


def main():
    setLogLevel("info")
    p4_builder = P4Builder(p4_src="./learning.p4")
    json_out, p4info_out = p4_builder.build()
    try:
        passed = run_test_topo(p4info_out.as_posix(), json_out.as_posix())
    finally:
        p4_builder.clean()
    if not passed:
        sys.exit("The ping test or the table entries are not as expected.")


if __name__ == "__main__":
    main()
