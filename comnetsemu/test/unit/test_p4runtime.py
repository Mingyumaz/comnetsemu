#! /usr/bin/env python3
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""
About: Test the P4Runtime controller in comnetsemu.p4runtime
"""

import gc
import os
import pathlib
import tempfile
import time
import unittest
import unittest.mock

import grpc

from comnetsemu.builder import P4Builder
from comnetsemu.clean import cleanup
from comnetsemu.log import setLogLevel
from comnetsemu.node import P4RuntimeSwitch
from comnetsemu.p4runtime import encode, toInt

UNIT_TEST_DIR = pathlib.Path(__file__).parent

THRIFT_PORT = 9191
GRPC_PORT = 50152
CPU_PORT = 510

MAC1 = "00:00:00:00:00:01"
MAC2 = "00:00:00:00:00:02"
ETH_TYPE = 0x88B5  # for local experiments
SET_MARK = "MyIngress.set_mark"
EXACT = "MyIngress.exact_table"
LPM = "MyIngress.lpm_table"
TERNARY = "MyIngress.ternary_table"
DST = "hdr.ethernet.dstAddr"
SRC = "hdr.ethernet.srcAddr"
TYPE = "hdr.ethernet.etherType"
DST_IP = "meta.dstIP"


class TestEncoding(unittest.TestCase):
    def test_to_int(self):
        for value, number in (
            (7, 7),
            (b"\x01\x00", 256),
            ("10.0.0.1", 0x0A000001),
            ("::ffff", 0xFFFF),
            ("00:00:0a:00:01:FF", 0x0A0001FF),
        ):
            with self.subTest(value=value):
                self.assertEqual(toInt(value), number)
        with self.assertRaises(ValueError):
            toInt("h1")

    def test_encode(self):
        self.assertEqual(encode(0, 9), b"\x00")
        self.assertEqual(encode(1, 32), b"\x01")
        self.assertEqual(encode(256, 9), b"\x01\x00")
        self.assertEqual(encode("10.0.0.1", 32), b"\x0a\x00\x00\x01")
        for value in (-1, 512):
            with self.subTest(value=value), self.assertRaises(ValueError):
                encode(value, 9)


class TestP4RuntimeController(unittest.TestCase):
    """One switch without interfaces. The controller sends its packets to itself."""

    @classmethod
    def setUpClass(cls):
        tmp_dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp_dir.cleanup)
        builder = P4Builder(
            p4_src=(UNIT_TEST_DIR / "test_p4runtime.p4").as_posix(),
            out_dir=os.path.join(tmp_dir.name, "p4build"),
        )
        json_out, p4info_out = builder.build()
        cls.pipeline = (p4info_out.as_posix(), json_out.as_posix())
        cls.addClassCleanup(cleanup)
        cls.switch = P4RuntimeSwitch(
            "s1",
            json_path=json_out.as_posix(),
            thrift_port=THRIFT_PORT,
            grpc_port=GRPC_PORT,
            grpc_ip="127.0.0.1",
            cpu_port=CPU_PORT,
            # Like Mininet.addSwitch(): the gRPC server is reachable from here.
            inNamespace=False,
        )
        cls.addClassCleanup(cls.switch.terminate)
        cls.addClassCleanup(cls.switch.stop)
        cls.switch.start()

    def setUp(self):
        self.controller = self.switch.connectController(election_id=2)
        self.addCleanup(self.controller.close)
        # Also deletes the entries of the test before.
        self.controller.setPipeline(*self.pipeline)

    def _parsed(self, table):
        c = self.controller
        return [c.parseTableEntry(e) for e in c.readTableEntries(table)]

    def _mark(self, dst=MAC2, src=MAC1):
        """Send a packet through the tables and return the mark that they set."""
        payload = b"".join(
            (toInt(dst).to_bytes(6, "big"), toInt(src).to_bytes(6, "big"))
        )
        payload += ETH_TYPE.to_bytes(2, "big") + b"test"
        self.controller.sendPacket(payload, {"egress_port": CPU_PORT})
        packet = self.controller.receivePacket(timeout=5)
        self.assertIsNotNone(packet)
        self.assertEqual(packet[0], payload)
        self.assertEqual(packet[1]["ingress_port"], CPU_PORT)
        return packet[1]["mark"]

    def test_table_entries(self):
        """Entries with each type of match field can be written and read back."""
        c = self.controller
        for table, match, priority, numbers in (
            (EXACT, {DST: MAC2, TYPE: ETH_TYPE}, 0, {DST: 2, TYPE: ETH_TYPE}),
            (LPM, {DST_IP: ("10.0.1.0", 24)}, 0, {DST_IP: (0x0A000100, 24)}),
            (LPM, {DST_IP: ("0.0.0.0", 0)}, 0, {}),
            (
                TERNARY,
                {SRC: ("00:00:00:00:00:01", "00:00:00:00:00:ff"), TYPE: ETH_TYPE},
                10,
                {SRC: (1, 0xFF), TYPE: ETH_TYPE},
            ),
            (TERNARY, {TYPE: ETH_TYPE}, 5, {TYPE: ETH_TYPE}),
        ):
            with self.subTest(table=table, match=match):
                expected = {
                    "table": table,
                    "match": numbers,
                    "action": SET_MARK,
                    "params": {"mark": 1},
                    "priority": priority,
                }
                c.insertTableEntry(
                    c.buildTableEntry(table, match, SET_MARK, {"mark": 1}, priority)
                )
                self.assertEqual(self._parsed(table), [expected])

                c.modifyTableEntry(
                    c.buildTableEntry(table, match, SET_MARK, {"mark": 2}, priority)
                )
                expected["params"] = {"mark": 2}
                self.assertEqual(self._parsed(table), [expected])

                c.deleteTableEntry(c.buildTableEntry(table, match, priority=priority))
                self.assertEqual(self._parsed(table), [])

    def test_refused_by_switch(self):
        c = self.controller
        entry = c.buildTableEntry(
            EXACT, {DST: MAC2, TYPE: ETH_TYPE}, SET_MARK, {"mark": 1}
        )
        with self.assertRaises(grpc.RpcError):
            c.modifyTableEntry(entry)
        with self.assertRaises(grpc.RpcError):
            c.deleteTableEntry(entry)
        c.insertTableEntry(entry)
        with self.assertRaises(grpc.RpcError):
            c.insertTableEntry(entry)

    def test_invalid_entries(self):
        c = self.controller
        mark = {"mark": 1}
        for error, args in (
            (KeyError, ("MyIngress.foo", {}, SET_MARK, mark)),
            (KeyError, (LPM, {"foo": 1}, SET_MARK, mark)),
            # An ID is not a name: this must not become an entry that matches all.
            (KeyError, (LPM, {1: ("10.0.1.0", 24)}, SET_MARK, mark)),
            (KeyError, (LPM, {}, "MyIngress.foo", mark)),
            (KeyError, (LPM, {}, SET_MARK, {"mark": 1, "foo": 1})),
            (ValueError, (LPM, {}, SET_MARK, {})),
            (ValueError, (LPM, {}, SET_MARK, {"mark": 2**16})),
            (ValueError, (LPM, {DST_IP: ("10.0.1.1", 24)}, SET_MARK, mark)),
            (ValueError, (LPM, {DST_IP: ("10.0.1.0", 33)}, SET_MARK, mark)),
            (ValueError, (EXACT, {DST: MAC2}, SET_MARK, mark)),
            (ValueError, (TERNARY, {SRC: (3, 1), TYPE: 1}, SET_MARK, mark, 1)),
        ):
            with self.subTest(args=args), self.assertRaises(error):
                c.buildTableEntry(*args)

    def test_packets(self):
        c = self.controller
        self.assertIsNone(c.receivePacket(timeout=0.2))
        self.assertEqual(self._mark(), 0)

        # The tables are applied in this order, so the last match sets the mark.
        c.insertTableEntry(
            c.buildTableEntry(EXACT, {DST: MAC2, TYPE: ETH_TYPE}, SET_MARK, {"mark": 1})
        )
        self.assertEqual(self._mark(), 1)
        self.assertEqual(self._mark(dst=MAC1), 0)
        for mark, priority in ((2, 10), (3, 5)):
            src = MAC1 if mark == 2 else "00:00:00:00:00:00"
            mask = "ff:ff:ff:ff:ff:ff" if mark == 2 else "ff:ff:00:00:00:00"
            c.insertTableEntry(
                c.buildTableEntry(
                    TERNARY,
                    {SRC: (src, mask), TYPE: ETH_TYPE},
                    SET_MARK,
                    {"mark": mark},
                    priority,
                )
            )
        self.assertEqual(self._mark(src=MAC1), 2)
        self.assertEqual(self._mark(src=MAC2), 3)

        with self.assertRaises(ValueError):
            c.sendPacket(b"test", {})

    def test_counter(self):
        c = self.controller
        name = "MyIngress.packet_counter"
        self.assertEqual(c.readCounter(name, 2), (0, 0))
        for _ in range(3):
            self._mark()
        packets, size = c.readCounter(name, 2)
        self.assertEqual(packets, 3)
        self.assertGreaterEqual(size, 3 * 18)
        self.assertEqual(c.readCounter(name, 1), (0, 0))
        with self.assertRaises(grpc.RpcError):
            c.readCounter(name, 4)

    def test_arbitration(self):
        self.assertTrue(self.controller.isPrimary())
        with self.assertRaises(RuntimeError):
            self.switch.connectController(election_id=1)
        # The ID of the first controller.
        with self.assertRaises(grpc.RpcError):
            self.switch.connectController(election_id=2)
        with self.switch.connectController(election_id=5) as other:
            other.setPipeline(*self.pipeline)
            # The first controller is not the primary one any more.
            self.assertFalse(self.controller.isPrimary())
            entry = self.controller.buildTableEntry(LPM, {}, SET_MARK, {"mark": 1})
            with self.assertRaises(grpc.RpcError):
                self.controller.insertTableEntry(entry)
            with self.assertRaises(RuntimeError):
                self.controller.becomePrimary()
            other.insertTableEntry(entry)
        # The other one is gone.
        self.controller.becomePrimary(wait=5)
        self.assertEqual(len(self._parsed(LPM)), 1)

    def test_close(self):
        # Also a packet that waits is not returned any more.
        self.controller.sendPacket(bytes(14), {"egress_port": CPU_PORT})
        deadline = time.monotonic() + 5
        while not self.controller._packets and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(len(self.controller._packets), 1)
        self.controller.close()
        self.controller.close()
        for _ in range(2):
            with self.assertRaises(ConnectionError):
                self.controller.receivePacket(timeout=5)
        with self.assertRaises(ConnectionError):
            self.controller.becomePrimary()
        with self.assertRaises(ConnectionError):
            self.controller.sendPacket(b"test", {"egress_port": CPU_PORT})
        with self.assertRaises(ConnectionError):
            self.controller.readTableEntries(LPM)
        entry = self.controller.buildTableEntry(LPM, {}, SET_MARK, {"mark": 1})
        with self.assertRaises(ConnectionError):
            self.controller.insertTableEntry(entry)

    def test_reconnect(self):
        """The switch has forgotten a controller when close() returns."""
        for _ in range(20):
            self.controller.close()
            self.controller = self.switch.connectController(election_id=2)
        self.addCleanup(self.controller.close)

    def test_new_pipeline_drops_packets(self):
        """Packets of the program before are not decoded with the new P4Info file."""
        c = self.controller
        c.sendPacket(bytes(14), {"egress_port": CPU_PORT})
        deadline = time.monotonic() + 5
        while not c._packets and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(len(c._packets), 1)
        c.setPipeline(*self.pipeline)
        self.assertIsNone(c.receivePacket(timeout=0))

    def test_packet_backlog(self):
        c = self.controller
        with unittest.mock.patch("comnetsemu.p4runtime.MAX_PACKETS", 2):
            for _ in range(5):
                c.sendPacket(bytes(14), {"egress_port": CPU_PORT})
            deadline = time.monotonic() + 5
            while c.dropped_packets < 3 and time.monotonic() < deadline:
                time.sleep(0.05)
        self.assertEqual(c.dropped_packets, 3)
        self.assertIsNotNone(c.receivePacket(timeout=0))
        self.assertIsNotNone(c.receivePacket(timeout=0))
        self.assertIsNone(c.receivePacket(timeout=0))

    def test_send_many_packets(self):
        """sendPacket() waits for space, and close() sends the packets that wait."""
        c = self.controller
        with unittest.mock.patch("comnetsemu.p4runtime.MAX_PACKETS", 3):
            for _ in range(200):
                c.sendPacket(bytes(14), {"egress_port": 1})
                self.assertLessEqual(len(c._requests), 3)
        c.close()
        with self.switch.connectController(election_id=2) as other:
            # The switch still runs the same program.
            other.p4info = c.p4info
            deadline = time.monotonic() + 5
            packets = 0
            while packets < 200 and time.monotonic() < deadline:
                packets, _ = other.readCounter("MyIngress.packet_counter", 2)
        self.assertEqual(packets, 200)

    def test_stop_closes_controllers(self):
        """The switch forgets a closed controller, and closes the others."""
        switch = P4RuntimeSwitch(
            "s2",
            json_path=self.pipeline[1],
            thrift_port=THRIFT_PORT + 1,
            grpc_port=GRPC_PORT + 1,
            grpc_ip="127.0.0.1",
            inNamespace=False,
        )
        self.addCleanup(switch.terminate)
        switch.start()
        try:
            with switch.connectController(election_id=1):
                self.assertEqual(len(switch._controllers), 1)
            gc.collect()
            self.assertEqual(len(switch._controllers), 0)
            controller = switch.connectController(election_id=2)
        finally:
            switch.stop()
        with self.assertRaises(ConnectionError):
            controller.receivePacket(timeout=5)

    def test_without_pipeline(self):
        with self.switch.connectController(election_id=3) as c:
            with self.assertRaises(RuntimeError):
                c.readTableEntries(LPM)

    def test_cpu_port_invalid(self):
        for cpu_port in (-1, 511):
            with self.subTest(cpu_port=cpu_port), self.assertRaises(ValueError):
                P4RuntimeSwitch(
                    "s2",
                    json_path=self.pipeline[1],
                    thrift_port=THRIFT_PORT + 1,
                    grpc_port=GRPC_PORT + 1,
                    cpu_port=cpu_port,
                )


if __name__ == "__main__":
    cleanup()
    setLogLevel("warning")
    unittest.main(verbosity=2)
