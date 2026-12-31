#! /usr/bin/env python3
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""
About: A BMv2 switch that gets its P4 program and its table entries from a
       P4Runtime controller (gRPC), not from simple_switch_CLI (Thrift).

Topo:  h1 --- s1 --- h2

The switch runs basic.p4 of the single_switch example.
"""

import ipaddress
import os
import sys

from comnetsemu.builder import P4Builder
from comnetsemu.cli import CLI
from comnetsemu.log import info, setLogLevel
from comnetsemu.net import Containernet
from comnetsemu.node import P4DockerHost, P4RuntimeSwitch
from mininet.link import TCLink

from controller import P4RuntimeController

AUTOTEST_MODE = os.environ.get("COMNETSEMU_AUTOTEST_MODE", 0)

GRPC_PORT = 50051
DEVICE_ID = 1
TABLE = "MyIngress.ipv4_lpm"
ACTION = "MyIngress.direct_to_port"
# IP address of a host -> port of the switch that leads to it.
ROUTES = {"192.168.0.1": 1, "192.168.0.2": 2}


def run_controller(p4info_path: str, json_path: str) -> dict:
    """Configure the switch over P4Runtime.

    :return: The entries read back from the table of the switch, in the form
        of ROUTES. Only entries with a prefix of 32 bits and the action
        ACTION are returned.
    """
    controller = P4RuntimeController(f"127.0.0.1:{GRPC_PORT}", DEVICE_ID)
    try:
        info("*** Controller: become the primary controller of s1\n")
        controller.becomePrimary()

        info("*** Controller: send the pipeline (P4Info and BMv2 JSON)\n")
        controller.setPipeline(p4info_path, json_path)

        for ip, port in ROUTES.items():
            info(f"*** Controller: insert {ip}/32 => port {port} into {TABLE}\n")
            entry = controller.buildLpmEntry(
                table=TABLE,
                field="hdr.ipv4.dstAddr",
                value=int(ipaddress.IPv4Address(ip)),
                prefix_len=32,
                action=ACTION,
                params={"port": port},
            )
            controller.insertTableEntry(entry)

        entries = controller.readTableEntries(TABLE)
        info(f"*** Controller: {len(entries)} entries read back from {TABLE}\n")
        routes = {}
        for entry in entries:
            # An entry that matches everything has no match field, and an
            # action like drop has no parameter: not one of the routes.
            if len(entry.match) != 1 or len(entry.action.action.params) != 1:
                print(f"Another entry in {TABLE}: {entry}")
                continue
            address = ipaddress.IPv4Address(
                int.from_bytes(entry.match[0].lpm.value, "big")
            )
            prefix_len = entry.match[0].lpm.prefix_len
            action = controller.actionName(entry.action.action.action_id)
            port = int.from_bytes(entry.action.action.params[0].value, "big")
            print(f"{address}/{prefix_len} => {action}, port {port}")
            if prefix_len == 32 and action == ACTION:
                routes[str(address)] = port
        return routes
    finally:
        controller.close()


def run_test_topo(p4info_path: str, json_path: str) -> bool:
    """Run the network.

    :return: True if the entries read back from the switch are the ones of
        ROUTES and the ping test had no loss.
    """
    net = None
    try:
        info("*** Create the test network\n")
        net = Containernet(link=TCLink, xterms=False)

        info("*** Adding hosts\n")
        h1 = net.addHost(
            "h1",
            cls=P4DockerHost,
            dimage="dev_test",
            ip="192.168.0.1/24",
            mac="10:00:00:00:00:01",
            docker_args={"hostname": "h1"},
        )
        h2 = net.addHost(
            "h2",
            cls=P4DockerHost,
            dimage="dev_test",
            ip="192.168.0.2/24",
            mac="10:00:00:00:00:02",
            docker_args={"hostname": "h2"},
        )

        info("*** Adding one P4RuntimeSwitch: s1\n")
        s1 = net.addSwitch(
            "s1",
            cls=P4RuntimeSwitch,
            json_path=json_path,
            thrift_port=9090,
            grpc_port=GRPC_PORT,
            # The controller runs on this machine. The gRPC server has no
            # authentication, so do not open it to the network.
            grpc_ip="127.0.0.1",
            device_id=DEVICE_ID,
        )

        info("*** Creating links\n")
        net.addLink(s1, h1)
        net.addLink(s1, h2)

        info("*** Starting network\n")
        net.start()
        s1.describe()

        # The ARP handling is not implemented in basic.p4.
        info("*** Add static ARP entries in hosts\n")
        h1.cmd("arp -s 192.168.0.2 10:00:00:00:00:02")
        h2.cmd("arp -s 192.168.0.1 10:00:00:00:00:01")

        routes = run_controller(p4info_path, json_path)

        loss = net.ping(hosts=[h1, h2])
        print(f"The loss rate between h1 and h2: {loss}")

        if not AUTOTEST_MODE:
            info("*** Enter CLI\n")
            info("Use help command to get CLI usages\n")
            CLI(net)

        return routes == ROUTES and loss == 0
    finally:
        info("*** Stopping network")
        if net:
            net.stop()


def main():
    setLogLevel("info")
    p4_builder = P4Builder(p4_src="../single_switch/basic.p4")
    json_out, p4info_out = p4_builder.build()
    try:
        passed = run_test_topo(p4info_out.as_posix(), json_out.as_posix())
    finally:
        p4_builder.clean()
    if not passed:
        sys.exit("The table entries or the ping test are not as expected.")


if __name__ == "__main__":
    main()
