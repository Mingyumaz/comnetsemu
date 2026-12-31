#! /usr/bin/env python3
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""

This module contains a P4Runtime controller for BMv2 switches (`P4RuntimeSwitch`).

It needs grpcio and the Python modules of P4Runtime (`p4.v1`, `p4.config.v1`), which
the installer provides with p4lang-pi. The other modules of ComNetsEmu do not import it
until it is used.

The steps of a P4Runtime session are:

1. Open the stream channel and win the arbitration, to become the primary controller of
   the switch.
2. Send the pipeline: the P4Info file and the BMv2 JSON file of the P4 program.
3. Write and read table entries, read counters, send and receive packets. The names of
   the P4 program are translated into the IDs of the P4Info file.
"""

import collections
import ipaddress
import re
import threading

import grpc
from google.protobuf import text_format
from p4.config.v1 import p4info_pb2
from p4.v1 import p4runtime_pb2, p4runtime_pb2_grpc

from comnetsemu.log import error

# Seconds to wait for an answer of the switch.
TIMEOUT = 10
# Packets that wait: of the switch for receivePacket(), of sendPacket() for the switch.
MAX_PACKETS = 1024


def toInt(value) -> int:
    """Convert a value of a header field into a number.

    :param value: A number, bytes (big-endian), or a string with an IPv4, IPv6 or MAC
        address.
    :rtype: int
    """
    if isinstance(value, int):
        return value
    if isinstance(value, bytes):
        return int.from_bytes(value, "big")
    if re.fullmatch(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}", value):
        return int(value.replace(":", ""), 16)
    return int(ipaddress.ip_address(value))


def encode(value, bitwidth: int) -> bytes:
    """Encode a value as P4Runtime expects it: big-endian, without leading zero bytes.

    :param value: The value, see `toInt`.
    :param bitwidth: Width of the field in the P4 program, in bits.
    :type bitwidth: int
    :raise ValueError: The value does not fit into the field.
    :rtype: bytes
    """
    value = toInt(value)
    if value < 0 or value >= 2**bitwidth:
        raise ValueError(f"{value} does not fit into {bitwidth} bits")
    return value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big")


class P4RuntimeController:
    """Controller for one P4Runtime switch.

    It can be used in a with statement, which closes the session at the end.

    :param address: Address of the gRPC server of the switch, e.g. 127.0.0.1:50051.
    :type address: str
    :param device_id: Device ID of the switch.
    :type device_id: int
    :param election_id: The controller with the highest ID is the primary one.
    :type election_id: int

    :var dropped_packets: Number of packets of the switch that were dropped, because too
        many of them waited for receivePacket().
    """

    def __init__(self, address: str, device_id: int, election_id: int = 1):
        self.device_id = device_id
        self.election_id = election_id
        self.p4info = None

        self.channel = grpc.insecure_channel(address)
        self.stub = p4runtime_pb2_grpc.P4RuntimeStub(self.channel)

        # The stream channel stays open for the whole session. gRPC takes the requests
        # from _nextRequest(). A thread handles the messages of the switch: packets wait
        # for receivePacket(), of the arbitration only the last message counts.
        self._closed = False
        self._requests = collections.deque()
        self._packets = collections.deque()
        self.dropped_packets = 0
        self._arbitration = None
        self._arbitration_sent = False
        self._end = None  # the exception that ended the stream channel
        # Protects the attributes above and tells about their changes.
        self._changed = threading.Condition()
        self._stream = self.stub.StreamChannel(self._nextRequest())
        self._reader = threading.Thread(target=self._readStream, daemon=True)
        self._reader.start()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def _checkOpen(self):
        if self._closed:
            raise ConnectionError("The controller is closed")

    def _nextRequest(self):
        """Give the requests to gRPC, until the session ends."""
        while True:
            with self._changed:
                self._changed.wait_for(
                    lambda: self._requests or self._closed or self._end is not None
                )
                if not self._requests or self._end is not None:
                    return
                request = self._requests.popleft()
                self._changed.notify_all()
            yield request

    def _sendRequest(self, request):
        """Wait until there is space for the request and add it."""
        with self._changed:
            space = self._changed.wait_for(
                lambda: self._closed
                or self._end is not None
                or len(self._requests) < MAX_PACKETS,
                TIMEOUT,
            )
            self._checkOpen()
            if self._end is not None:
                raise self._end
            if not space:
                raise TimeoutError("The switch does not take the packets")
            self._requests.append(request)
            self._changed.notify_all()

    def _readStream(self):
        end = ConnectionError("The switch closed the stream channel")
        try:
            for response in self._stream:
                kind = response.WhichOneof("update")
                if kind == "arbitration":
                    with self._changed:
                        self._arbitration = response.arbitration
                        self._changed.notify_all()
                elif kind == "packet":
                    with self._changed:
                        if len(self._packets) < MAX_PACKETS:
                            self._packets.append(response.packet)
                            self._changed.notify_all()
                        else:
                            self.dropped_packets += 1
                else:
                    # E.g. the switch did not accept a packet of sendPacket().
                    error(f"Message of the P4Runtime switch: {response}\n")
        except grpc.RpcError as e:
            end = e
        if self._closed:
            end = ConnectionError("The controller is closed")
        # Wake up everybody who waits for a message.
        with self._changed:
            self._end = end
            self._changed.notify_all()

    def isPrimary(self) -> bool:
        """Return if the switch accepts changes from this controller.

        :rtype: bool
        """
        with self._changed:
            return (
                self._end is None
                and self._arbitration is not None
                and self._arbitration.status.code == grpc.StatusCode.OK.value[0]
            )

    def becomePrimary(self, wait: float = 0):
        """Wait until the switch confirms this controller as the primary one.

        Another primary controller could have sent another P4 program to the switch. Call
        setPipeline() after it has left.

        :param wait: Seconds to wait for another primary controller to leave.
        :type wait: float
        :raise RuntimeError: Another controller has a higher election ID.
        :raise TimeoutError: The switch does not answer.
        :raise grpc.RpcError: The connection failed, or another controller has the same
            election ID.
        :raise ConnectionError: The session was closed.
        """
        # The switch answers once, and tells later when the primary controller changes.
        # BMv2 does not answer if the same message is sent again.
        if not self._arbitration_sent:
            self._arbitration_sent = True
            request = p4runtime_pb2.StreamMessageRequest()
            request.arbitration.device_id = self.device_id
            request.arbitration.election_id.high = 0
            request.arbitration.election_id.low = self.election_id
            self._sendRequest(request)

        with self._changed:
            if not self._changed.wait_for(
                lambda: self._end is not None or self._arbitration is not None, TIMEOUT
            ):
                raise TimeoutError("No answer to the arbitration message")
            self._changed.wait_for(
                lambda: self._end is not None or self.isPrimary(), wait
            )
            if self._end is not None:
                raise self._end
            if not self.isPrimary():
                raise RuntimeError(
                    "Another controller is the primary one: "
                    + self._arbitration.status.message
                )

    def setPipeline(self, p4info_path: str, json_path: str):
        """Send the P4 program to the switch. The tables of the switch are empty
        afterwards. Packets that wait for receivePacket() are dropped.

        :param p4info_path: P4Info file in text format, written by p4c.
        :type p4info_path: str
        :param json_path: BMv2 JSON file, written by p4c.
        :type json_path: str
        """
        p4info = p4info_pb2.P4Info()
        with open(p4info_path, "r", encoding="utf-8") as f:
            text_format.Merge(f.read(), p4info)

        request = p4runtime_pb2.SetForwardingPipelineConfigRequest()
        request.device_id = self.device_id
        request.election_id.low = self.election_id
        request.action = (
            p4runtime_pb2.SetForwardingPipelineConfigRequest.VERIFY_AND_COMMIT
        )
        request.config.p4info.CopyFrom(p4info)
        with open(json_path, "rb") as f:
            request.config.p4_device_config = f.read()
        self._checkOpen()
        self.stub.SetForwardingPipelineConfig(request, timeout=TIMEOUT)
        # Only now the switch runs this program. The packets that still wait came from the
        # program before, which can have other fields in their header.
        with self._changed:
            self.p4info = p4info
            self._packets.clear()

    def _entries(self, kind: str):
        """Return a list of the P4Info file, e.g. tables."""
        if self.p4info is None:
            raise RuntimeError("Call setPipeline() first")
        return getattr(self.p4info, kind)

    @staticmethod
    def _find(entries, key):
        """Return the entry of a P4Info list with this name (str) or ID (int). Tables,
        actions and counters have a preamble with both, fields and parameters do not."""
        for entry in entries:
            named = entry.preamble if hasattr(entry, "preamble") else entry
            if key == (named.id if isinstance(key, int) else named.name):
                return entry
        raise KeyError(f"{key} is not in the P4Info file")

    @staticmethod
    def _checkNames(names, entries, owner: str):
        """Check that all names are in the P4Info list."""
        for name in names:
            if name not in [entry.name for entry in entries]:
                raise KeyError(f"{owner} has no {name!r} in the P4Info file")

    @staticmethod
    def _encodeMatch(match, field, value):
        """Fill the match of one field.

        :return: False if the field matches everything. P4Runtime wants such a field to
            be left out of the entry.
        """
        types = p4info_pb2.MatchField
        width = field.bitwidth
        if field.match_type == types.EXACT:
            match.exact.value = encode(value, width)
        elif field.match_type == types.LPM:
            address, prefix_len = value
            if not 0 <= prefix_len <= width:
                raise ValueError(f"The prefix length {prefix_len} is out of range")
            if toInt(address) & ((1 << (width - prefix_len)) - 1):
                raise ValueError("The bits after the prefix must be zero")
            match.lpm.value = encode(address, width)
            match.lpm.prefix_len = prefix_len
            return prefix_len > 0
        elif field.match_type == types.TERNARY:
            address, mask = value
            if toInt(address) & ~toInt(mask):
                raise ValueError("The bits outside of the mask must be zero")
            match.ternary.value = encode(address, width)
            match.ternary.mask = encode(mask, width)
            return toInt(mask) != 0
        else:
            raise NotImplementedError(
                f"The match type of the field {field.name} is not supported"
            )
        return True

    def buildTableEntry(
        self,
        table: str,
        match: dict,
        action: str = None,
        params: dict = None,
        priority: int = 0,
    ):
        """Build a table entry.

        Values are numbers or strings with an IPv4, IPv6 or MAC address.

        :param table: Full name of the table, e.g. MyIngress.ipv4_lpm.
        :type table: str
        :param match: The match fields: name (e.g. hdr.ipv4.dstAddr) -> value. The value
            of an LPM field is a tuple (value, prefix length), the one of a ternary field
            a tuple (value, mask). LPM and ternary fields that are left out match
            everything.
        :type match: dict
        :param action: Full name of the action, e.g. MyIngress.direct_to_port. It is not
            needed to delete an entry.
        :type action: str
        :param params: The parameters of the action: name -> value.
        :type params: dict
        :param priority: Priority of the entry. Tables with a ternary field need it, the
            entry with the highest one wins. Other tables do not allow it.
        :type priority: int
        :rtype: p4.v1.TableEntry
        """
        p4_table = self._find(self._entries("tables"), table)
        entry = p4runtime_pb2.TableEntry()
        entry.table_id = p4_table.preamble.id
        entry.priority = priority

        self._checkNames(match, p4_table.match_fields, table)
        for field in p4_table.match_fields:
            if field.name not in match:
                if field.match_type == p4info_pb2.MatchField.EXACT:
                    raise ValueError(f"The exact match field {field.name} is missing")
                continue
            field_match = p4runtime_pb2.FieldMatch(field_id=field.id)
            if self._encodeMatch(field_match, field, match[field.name]):
                entry.match.append(field_match)

        if action is None:
            return entry
        p4_action = self._find(self._entries("actions"), action)
        params = params or {}
        self._checkNames(params, p4_action.params, action)
        missing = {p.name for p in p4_action.params} - set(params)
        if missing:
            raise ValueError(f"Parameters of {action} are missing: {sorted(missing)}")
        entry.action.action.action_id = p4_action.preamble.id
        for name, value in params.items():
            p4_param = self._find(p4_action.params, name)
            param = entry.action.action.params.add()
            param.param_id = p4_param.id
            param.value = encode(value, p4_param.bitwidth)
        return entry

    def parseTableEntry(self, entry) -> dict:
        """Translate a table entry of the switch back into names and numbers.

        :param entry: An entry of readTableEntries().
        :type entry: p4.v1.TableEntry
        :return: The arguments of buildTableEntry() for this entry, with numbers as
            values.
        :rtype: dict
        """
        p4_table = self._find(self._entries("tables"), entry.table_id)
        match = {}
        for field_match in entry.match:
            name = self._find(p4_table.match_fields, field_match.field_id).name
            kind = field_match.WhichOneof("field_match_type")
            value = getattr(field_match, kind)
            if kind == "exact":
                match[name] = toInt(value.value)
            elif kind == "lpm":
                match[name] = (toInt(value.value), value.prefix_len)
            elif kind == "ternary":
                match[name] = (toInt(value.value), toInt(value.mask))
            else:
                raise NotImplementedError(f"The match type {kind} is not supported")

        p4_action = self._find(self._entries("actions"), entry.action.action.action_id)
        return {
            "table": p4_table.preamble.name,
            "match": match,
            "action": p4_action.preamble.name,
            "params": {
                self._find(p4_action.params, p.param_id).name: toInt(p.value)
                for p in entry.action.action.params
            },
            "priority": entry.priority,
        }

    def _write(self, update_type, entry):
        request = p4runtime_pb2.WriteRequest()
        request.device_id = self.device_id
        request.election_id.low = self.election_id
        update = request.updates.add()
        update.type = update_type
        update.entity.table_entry.CopyFrom(entry)
        self._checkOpen()
        self.stub.Write(request, timeout=TIMEOUT)

    def insertTableEntry(self, entry):
        """Insert an entry of buildTableEntry() into the switch.

        :raise grpc.RpcError: E.g. there is an entry with the same match fields.
        """
        self._write(p4runtime_pb2.Update.INSERT, entry)

    def modifyTableEntry(self, entry):
        """Replace the action of the entry with the same match fields.

        :raise grpc.RpcError: E.g. there is no such entry.
        """
        self._write(p4runtime_pb2.Update.MODIFY, entry)

    def deleteTableEntry(self, entry):
        """Delete the entry with the same match fields. The action does not matter.

        :raise grpc.RpcError: E.g. there is no such entry.
        """
        self._write(p4runtime_pb2.Update.DELETE, entry)

    def _read(self, entity) -> list:
        request = p4runtime_pb2.ReadRequest()
        request.device_id = self.device_id
        request.entities.append(entity)
        self._checkOpen()
        return [
            entity
            for response in self.stub.Read(request, timeout=TIMEOUT)
            for entity in response.entities
        ]

    def readTableEntries(self, table: str) -> list:
        """Read all entries of a table from the switch, without the default action.

        :param table: Full name of the table.
        :type table: str
        :return: A list of p4.v1.TableEntry messages, see parseTableEntry().
        :rtype: list
        """
        entity = p4runtime_pb2.Entity()
        entity.table_entry.table_id = self._find(
            self._entries("tables"), table
        ).preamble.id
        return [e.table_entry for e in self._read(entity)]

    def readCounter(self, counter: str, index: int) -> tuple:
        """Read one cell of an indirect counter.

        :param counter: Full name of the counter, e.g. MyIngress.port_counter.
        :type counter: str
        :param index: Index of the cell.
        :type index: int
        :return: The number of packets and of bytes. The one that the counter does not
            count is 0.
        :rtype: tuple
        """
        entity = p4runtime_pb2.Entity()
        entity.counter_entry.counter_id = self._find(
            self._entries("counters"), counter
        ).preamble.id
        entity.counter_entry.index.index = index
        data = self._read(entity)[0].counter_entry.data
        return data.packet_count, data.byte_count

    def _packetMetadata(self, header: str):
        """Return the fields of the header of the P4 program with the annotation
        @controller_header(header)."""
        return self._find(self._entries("controller_packet_metadata"), header).metadata

    def sendPacket(self, payload: bytes, metadata: dict):
        """Send a packet to the switch (packet-out). The switch needs a CPU port, see the
        parameter cpu_port of P4RuntimeSwitch.

        :param payload: The packet, from the Ethernet header on.
        :type payload: bytes
        :param metadata: All fields of the header with the annotation
            @controller_header("packet_out"): name -> value.
        :type metadata: dict
        :raise ConnectionError: The session was closed.
        :raise grpc.RpcError: The connection failed.
        :raise TimeoutError: Too many packets wait for the switch.
        """
        fields = self._packetMetadata("packet_out")
        if set(metadata) != {field.name for field in fields}:
            raise ValueError(
                f"The metadata must be: {sorted(field.name for field in fields)}"
            )
        request = p4runtime_pb2.StreamMessageRequest()
        request.packet.payload = payload
        for field in fields:
            item = request.packet.metadata.add()
            item.metadata_id = field.id
            item.value = encode(metadata[field.name], field.bitwidth)
        self._sendRequest(request)

    def receivePacket(self, timeout: float = None):
        """Wait for a packet that the switch sends to the controller (packet-in).

        :param timeout: Seconds to wait. The default waits until there is a packet.
        :type timeout: float
        :return: A tuple of the packet (bytes, from the Ethernet header on) and the
            fields of the header with the annotation @controller_header("packet_in")
            (dict: name -> number), or None after the timeout.
        :rtype: tuple
        :raise ConnectionError: The session was closed.
        :raise grpc.RpcError: The connection failed.
        """
        with self._changed:
            self._changed.wait_for(
                lambda: self._packets or self._closed or self._end is not None, timeout
            )
            self._checkOpen()
            if not self._packets:
                if self._end is not None:
                    raise self._end
                return None
            packet = self._packets.popleft()
            fields = self._packetMetadata("packet_in")
        return packet.payload, {
            self._find(fields, item.metadata_id).name: toInt(item.value)
            for item in packet.metadata
        }

    def close(self):
        """End the session. The switch keeps its program and its table entries.

        After that, the methods that need the switch raise a ConnectionError.
        """
        with self._changed:
            if self._closed:
                return
            self._closed = True
            # This ends the requests. The switch handles the ones that wait, forgets
            # this controller and then ends the stream channel. Without waiting for
            # that, a new controller with the same election ID could be refused.
            self._changed.notify_all()
        self._reader.join(TIMEOUT)
        self._stream.cancel()
        self.channel.close()
        self._reader.join(TIMEOUT)
