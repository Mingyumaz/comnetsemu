#! /usr/bin/env python3
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""
About: A calculator implemented in the data plane of a BMv2 switch.

h1 ---+
      s1
h2 ---+

With --program calc (default) the switch runs calc.p4: it answers P4calc
packets (Ethernet type 0x1234) and drops everything else.
With --program basic the switch runs basic.p4 with the entries of
s1-commands.txt: plain IPv4 forwarding, without the calculator.
"""

import argparse
import os

from comnetsemu.builder import P4Builder
from comnetsemu.cli import CLI
from comnetsemu.log import info, setLogLevel
from comnetsemu.net import Containernet
from comnetsemu.node import P4DockerHost, P4Switch
from mininet.link import TCLink

AUTOTEST_MODE = os.environ.get("COMNETSEMU_AUTOTEST_MODE", 0)
THIS_DIR = os.path.dirname(os.path.abspath(__file__))
# This directory inside the hosts, to run calc.py there.
HOST_DIR = "/calculator"

# name: (IP, MAC, port of s1, MAC of the port of s1)
HOSTS = {
    "h1": ("10.0.1.10/24", "00:00:0a:00:01:01", 1, "00:00:00:00:01:02"),
    "h2": ("10.0.1.20/24", "00:00:0a:00:01:02", 2, "00:00:00:00:01:03"),
}


def run_topo(program: str, json_path: str):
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
                docker_args={
                    "hostname": name,
                    "volumes": {THIS_DIR: {"bind": HOST_DIR, "mode": "ro"}},
                    "working_dir": HOST_DIR,
                },
            )

        info("*** Adding one P4 switch: s1\n")
        s1 = net.addSwitch("s1", cls=P4Switch, json_path=json_path, thrift_port=9081)

        info("*** Creating links\n")
        for name, (_, mac, port, port_mac) in HOSTS.items():
            # Port 0 of a host is its first interface in the emulated network (h1-eth0).
            net.addLink(
                net.get(name),
                s1,
                port1=0,
                port2=port,
                addr1=mac,
                addr2=port_mac,
                bw=10,
            )

        info("*** Starting network\n")
        net.start()

        h1 = net.get("h1")
        if program == "calc":
            info("*** Send calculations from h1 to the switch\n")
            output = h1.cmd("python3 ./calc.py '1+2' '7-4' '5|6' '5&6' '5^6'")
            print(output)
            if AUTOTEST_MODE and "1+2 = 3" not in output:
                raise RuntimeError("The switch did not answer the calculation.")
        else:
            info("*** Add table entries in the P4 switch\n")
            info(s1.runCLI(commands_file="./s1-commands.txt") + "\n")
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
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--program",
        default="calc",
        choices=["calc", "basic"],
        type=str,
        help="The P4 program of the switch",
    )
    args = parser.parse_args()

    setLogLevel("info")
    p4_src = "./calc.p4" if args.program == "calc" else "../basic/basic.p4"
    p4_builder = P4Builder(p4_src=p4_src)
    json_out, _ = p4_builder.build()
    try:
        run_topo(args.program, json_out.as_posix())
    finally:
        p4_builder.clean()


if __name__ == "__main__":
    main()
