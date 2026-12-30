#! /usr/bin/env python3
# -*- coding: utf-8 -*-
# vim:fenc=utf-8

"""
About: A minimal P4Runtime controller for one BMv2 switch (simple_switch_grpc).

It only needs the Python modules of P4Runtime (installed with p4lang-pi) and
grpcio. The steps of a P4Runtime session are:

1. Open the stream channel and win the arbitration, to become the primary
   controller of the switch.
2. Send the pipeline: the P4Info file and the BMv2 JSON file of the P4 program.
3. Write and read table entries. Tables, match fields, actions and parameters
   are addressed by the IDs from the P4Info file.
"""

import queue
import threading

import grpc
from google.protobuf import text_format
from p4.config.v1 import p4info_pb2
from p4.v1 import p4runtime_pb2, p4runtime_pb2_grpc

# Seconds to wait for an answer of the switch.
TIMEOUT = 10


def encode(value: int, bitwidth: int) -> bytes:
    """Encode a number as P4Runtime expects it: big-endian, without leading
    zero bytes.

    :param value: The number.
    :param bitwidth: Width of the field in the P4 program, in bits.
    """
    if value < 0 or value >= 2**bitwidth:
        raise ValueError(f"{value} does not fit into {bitwidth} bits")
    return value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big")


class P4RuntimeController:
    """Controller for one P4Runtime switch.

    :param address: Address of the gRPC server of the switch, e.g. 127.0.0.1:50051.
    :param device_id: Device ID of the switch.
    :param election_id: The controller with the highest ID is the primary one.
    """

    def __init__(self, address: str, device_id: int, election_id: int = 1):
        self.device_id = device_id
        self.election_id = election_id
        self.p4info = None

        self.channel = grpc.insecure_channel(address)
        self.stub = p4runtime_pb2_grpc.P4RuntimeStub(self.channel)

        # The stream channel stays open for the whole session. Requests are
        # taken from a queue, the answers of the switch are put into another.
        self._requests = queue.Queue()
        self._responses = queue.Queue()
        self._stream = self.stub.StreamChannel(iter(self._requests.get, None))
        self._reader = threading.Thread(target=self._readStream, daemon=True)
        self._reader.start()

    def _readStream(self):
        try:
            for response in self._stream:
                self._responses.put(response)
        except grpc.RpcError as e:
            # Also raised when close() cancels the stream.
            self._responses.put(e)

    def becomePrimary(self):
        """Send the arbitration message and wait until the switch confirms
        this controller as the primary one."""
        request = p4runtime_pb2.StreamMessageRequest()
        request.arbitration.device_id = self.device_id
        request.arbitration.election_id.high = 0
        request.arbitration.election_id.low = self.election_id
        self._requests.put(request)

        try:
            response = self._responses.get(timeout=TIMEOUT)
        except queue.Empty:
            raise TimeoutError("No answer to the arbitration message") from None
        if isinstance(response, grpc.RpcError):
            raise response
        if not response.HasField("arbitration"):
            raise RuntimeError(f"Unexpected answer of the switch: {response}")
        if response.arbitration.status.code != grpc.StatusCode.OK.value[0]:
            raise RuntimeError(
                "Another controller is the primary one: "
                f"{response.arbitration.status.message}"
            )

    def setPipeline(self, p4info_path: str, json_path: str):
        """Send the P4 program to the switch.

        :param p4info_path: P4Info file in text format, written by p4c.
        :param json_path: BMv2 JSON file, written by p4c.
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
        self.stub.SetForwardingPipelineConfig(request, timeout=TIMEOUT)
        # Only now the switch runs this program.
        self.p4info = p4info

    def _find(self, entries, name: str):
        """Return the entry of the P4Info list with this name. Tables and
        actions have a preamble with the name, fields and parameters do not."""
        for entry in entries:
            entry_name = entry.preamble.name if hasattr(entry, "preamble") else entry.name
            if entry_name == name:
                return entry
        raise KeyError(f"{name} is not in the P4Info file")

    def buildLpmEntry(
        self,
        table: str,
        field: str,
        value: int,
        prefix_len: int,
        action: str,
        params: dict,
    ):
        """Build a table entry with one LPM match field.

        :param table: Full name of the table, e.g. MyIngress.ipv4_lpm.
        :param field: Name of the match field, e.g. hdr.ipv4.dstAddr.
        :param value: Value to match, as a number. The bits after the prefix
            must be zero.
        :param prefix_len: Length of the prefix in bits. 0 matches everything.
        :param action: Full name of the action, e.g. MyIngress.direct_to_port.
        :param params: Parameters of the action: name -> number.
        """
        if self.p4info is None:
            raise RuntimeError("Call setPipeline() first")
        p4_table = self._find(self.p4info.tables, table)
        p4_field = self._find(p4_table.match_fields, field)
        p4_action = self._find(self.p4info.actions, action)

        entry = p4runtime_pb2.TableEntry()
        entry.table_id = p4_table.preamble.id

        if not 0 <= prefix_len <= p4_field.bitwidth:
            raise ValueError(f"The prefix length {prefix_len} is out of range")
        if value & ((1 << (p4_field.bitwidth - prefix_len)) - 1):
            raise ValueError("The bits after the prefix must be zero")
        # P4Runtime wants a match on everything to be left out of the entry.
        if prefix_len > 0:
            match = entry.match.add()
            match.field_id = p4_field.id
            match.lpm.value = encode(value, p4_field.bitwidth)
            match.lpm.prefix_len = prefix_len

        entry.action.action.action_id = p4_action.preamble.id
        for name, param_value in params.items():
            p4_param = self._find(p4_action.params, name)
            param = entry.action.action.params.add()
            param.param_id = p4_param.id
            param.value = encode(param_value, p4_param.bitwidth)
        return entry

    def actionName(self, action_id: int) -> str:
        """Return the full name of the action with this ID."""
        if self.p4info is None:
            raise RuntimeError("Call setPipeline() first")
        for action in self.p4info.actions:
            if action.preamble.id == action_id:
                return action.preamble.name
        raise KeyError(f"The action {action_id} is not in the P4Info file")

    def insertTableEntry(self, entry):
        """Insert a table entry into the switch."""
        request = p4runtime_pb2.WriteRequest()
        request.device_id = self.device_id
        request.election_id.low = self.election_id
        update = request.updates.add()
        update.type = p4runtime_pb2.Update.INSERT
        update.entity.table_entry.CopyFrom(entry)
        self.stub.Write(request, timeout=TIMEOUT)

    def readTableEntries(self, table: str) -> list:
        """Read all entries of a table from the switch.

        :param table: Full name of the table.
        :return: A list of p4.v1.TableEntry messages.
        """
        if self.p4info is None:
            raise RuntimeError("Call setPipeline() first")
        request = p4runtime_pb2.ReadRequest()
        request.device_id = self.device_id
        entity = request.entities.add()
        entity.table_entry.table_id = self._find(self.p4info.tables, table).preamble.id

        entries = []
        for response in self.stub.Read(request, timeout=TIMEOUT):
            for entity in response.entities:
                entries.append(entity.table_entry)
        return entries

    def close(self):
        """End the session."""
        self._requests.put(None)
        self._stream.cancel()
        self.channel.close()
