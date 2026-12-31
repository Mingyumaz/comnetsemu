#! /usr/bin/env python3
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""
About: Test the nodes for BMv2 switches in comnetsemu.node
"""

import contextlib
import os
import pathlib
import socket
import tempfile
import unittest

from comnetsemu.builder import P4Builder
from comnetsemu.clean import cleanup
from comnetsemu.log import setLogLevel
from comnetsemu.net import Containernet
from comnetsemu.node import P4DockerHost, P4RuntimeSwitch, P4Switch

UNIT_TEST_DIR = pathlib.Path(__file__).parent

THRIFT_PORT = 9190
GRPC_PORT = 50151

# The entries that connect h1 (port 1) and h2 (port 2), for test.p4.
COMMANDS = """
table_add MyIngress.ipv4_lpm MyIngress.direct_to_port 10.0.0.1/32 => 1

table_add MyIngress.ipv4_lpm MyIngress.direct_to_port 10.0.0.2/32 => 2
"""


def isListening(ip: str, port: int) -> bool:
    """Check if a TCP server accepts connections on the address."""
    try:
        with socket.create_connection((ip, port), timeout=1):
            return True
    except OSError:
        return False


class P4TestCase(unittest.TestCase):
    """Test case with the compiled test.p4"""

    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp_dir.cleanup)
        builder = P4Builder(
            p4_src=(UNIT_TEST_DIR / "test.p4").as_posix(),
            out_dir=os.path.join(cls.tmp_dir.name, "p4build"),
        )
        json_out, p4info_out = builder.build()
        cls.json_path = json_out.as_posix()
        cls.p4info_path = p4info_out.as_posix()


class TestP4SwitchNodes(P4TestCase):
    """Test switches without a network"""

    def _switch(self, cls, name, **kwargs):
        kwargs.setdefault("json_path", self.json_path)
        kwargs.setdefault("thrift_port", THRIFT_PORT)
        # Like Mininet.addSwitch(): the servers of the switch are reachable from here.
        kwargs["inNamespace"] = False
        switch = cls(name, **kwargs)
        self.addCleanup(switch.terminate)
        return switch

    @contextlib.contextmanager
    def _started(self, switch):
        try:
            switch.start([])
            yield switch
        finally:
            switch.stop()

    def test_device_id(self):
        s1 = self._switch(P4Switch, "s1")
        s2 = self._switch(P4Switch, "s2")
        self.assertEqual(s2.device_id, s1.device_id + 1)
        self.assertNotEqual(s1.dpid, s2.dpid)
        self.assertNotEqual(s1.nanomsg, s2.nanomsg)
        # The IDs after an explicit one do not repeat it.
        s3 = self._switch(P4Switch, "s3", device_id=s2.device_id + 5)
        s4 = self._switch(P4Switch, "s4")
        self.assertEqual(s3.device_id, s2.device_id + 5)
        self.assertEqual(s4.device_id, s3.device_id + 1)

    def test_missing_json(self):
        with self.assertRaises(SystemExit):
            P4Switch("s1", json_path="/nonexistent.json", thrift_port=THRIFT_PORT)

    def test_start_fails(self):
        """A switch that can not start is reported and not waited for."""
        broken = os.path.join(self.tmp_dir.name, "broken.json")
        with open(broken, "w", encoding="utf-8") as f:
            f.write("{}")
        for cls, kwargs in (
            (P4Switch, {}),
            (P4RuntimeSwitch, {"grpc_port": GRPC_PORT, "grpc_ip": "127.0.0.1"}),
        ):
            with self.subTest(cls=cls.__name__):
                switch = self._switch(cls, "s1", json_path=broken, **kwargs)
                with self.assertRaises(SystemExit), self._started(switch):
                    pass

    def test_start_timeout(self):
        """The binary runs but never opens the port of its server."""
        fake = os.path.join(self.tmp_dir.name, "fake_switch")
        with open(fake, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\nexec sleep 60\n")
        os.chmod(fake, 0o755)
        switch = self._switch(P4Switch, "s1", sw_path=fake)
        with self.assertRaises(SystemExit), self._started(switch):
            pass

    def test_pcap_dump(self):
        for cls, kwargs in (
            (P4Switch, {}),
            (P4RuntimeSwitch, {"grpc_port": GRPC_PORT, "grpc_ip": "127.0.0.1"}),
        ):
            with self.subTest(cls=cls.__name__):
                switch = self._switch(cls, "s1", pcap_dump=True, **kwargs)
                with self._started(switch):
                    self.assertTrue(isListening("127.0.0.1", THRIFT_PORT))

    def test_grpc_ip_invalid(self):
        for grpc_ip in ("localhost", "", "127.0.0.1:50051", "[::1]", "0.0.0.0; id"):
            with self.subTest(grpc_ip=grpc_ip), self.assertRaises(ValueError):
                self._switch(
                    P4RuntimeSwitch, "s1", grpc_port=GRPC_PORT, grpc_ip=grpc_ip
                )

    def test_grpc_ip(self):
        """The gRPC server is reachable on grpc_ip and only there."""
        # An address of the loopback network that is not grpc_ip.
        other = "127.0.0.2"
        for grpc_ip, ip, other_open in (
            ("127.0.0.1", "127.0.0.1", False),
            ("0.0.0.0", "127.0.0.1", True),
            ("::1", "::1", False),
        ):
            with self.subTest(grpc_ip=grpc_ip):
                switch = self._switch(
                    P4RuntimeSwitch, "s1", grpc_port=GRPC_PORT, grpc_ip=grpc_ip
                )
                with self._started(switch):
                    self.assertTrue(isListening(ip, GRPC_PORT))
                    self.assertEqual(isListening(other, GRPC_PORT), other_open)
                self.assertFalse(isListening(ip, GRPC_PORT))

    def test_grpc_port_in_use(self):
        kwargs = {"grpc_port": GRPC_PORT}
        with socket.create_server(("127.0.0.1", GRPC_PORT)):
            for grpc_ip in ("127.0.0.1", "0.0.0.0"):
                with self.subTest(grpc_ip=grpc_ip):
                    with self.assertRaises(ConnectionRefusedError):
                        self._switch(P4RuntimeSwitch, "s1", grpc_ip=grpc_ip, **kwargs)
            # The port is free on another address.
            self._switch(P4RuntimeSwitch, "s1", grpc_ip="127.0.0.2", **kwargs)


class TestP4Network(P4TestCase):
    """Test the nodes in a network: h1 --- s1 --- h2"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.addClassCleanup(cleanup)
        cls.net = Containernet(autoStaticArp=True)
        cls.addClassCleanup(cls.net.stop)
        cls.hosts = [
            cls.net.addHost(
                f"h{i}", cls=P4DockerHost, dimage="dev_test", ip=f"10.0.0.{i}/24"
            )
            for i in (1, 2)
        ]
        cls.switch = cls.net.addSwitch(
            "s1", cls=P4Switch, json_path=cls.json_path, thrift_port=THRIFT_PORT
        )
        for i, host in enumerate(cls.hosts, start=1):
            cls.net.addLink(cls.switch, host, port1=i)
        cls.net.start()

    def test_cli(self):
        # The default action of the table drops everything.
        self.assertEqual(self.net.ping(hosts=self.hosts, timeout="1"), 100.0)

        output = self.switch.runCLI(COMMANDS)
        self.assertEqual(output.count("Entry has been added"), 2)
        self.assertEqual(self.net.ping(hosts=self.hosts, timeout="1"), 0.0)

        with tempfile.NamedTemporaryFile("w", encoding="utf-8") as f:
            f.write("table_clear MyIngress.ipv4_lpm\n")
            f.flush()
            self.switch.runCLI(commands_file=f.name)
        self.assertEqual(self.net.ping(hosts=self.hosts, timeout="1"), 100.0)

        output = self.switch.runCLI("table_add no_such_table NoAction 10.0.0.1/32 =>")
        self.assertIn("Invalid", output)

    def test_host_config(self):
        h1 = self.hosts[0]
        intf = h1.defaultIntf().name
        features = h1.cmd(f"ethtool --show-offload {intf}")
        for feature in ("rx-checksumming", "tx-checksumming", "scatter-gather"):
            self.assertIn(f"{feature}: off", features)
        self.assertEqual(
            h1.cmd("sysctl -n net.ipv6.conf.all.disable_ipv6").strip(), "1"
        )

    def test_static_route(self):
        h1 = self.hosts[0]
        h1.setStaticRoute("10.1.0.0/16", "10.0.0.254", "00:00:00:00:01:fe")
        # A second call replaces the route and the MAC address.
        h1.setStaticRoute("10.1.0.0/16", "10.0.0.254", "00:00:00:00:01:ff")
        intf = h1.defaultIntf().name
        routes = h1.cmd("ip -color=never route show 10.1.0.0/16").splitlines()
        self.assertEqual(len(routes), 1)
        self.assertIn(f"via 10.0.0.254 dev {intf}", routes[0])
        neigh = h1.cmd(f"ip -color=never neigh show 10.0.0.254 dev {intf}")
        self.assertIn("00:00:00:00:01:ff PERMANENT", neigh)


if __name__ == "__main__":
    cleanup()
    setLogLevel("warning")
    unittest.main(verbosity=2)
