#!/usr/bin/env python3

"""
About: Driver program for the P4 calculator. Run it on a host of the topology.

    python3 calc.py            Interactive prompt.
    python3 calc.py '1+2' ...  Evaluate the given expressions and exit.
"""

import os
import re
import sys

from scapy.all import (
    Ether,
    IntField,
    Packet,
    StrFixedLenField,
    XByteField,
    bind_layers,
    srp1,
)


# Define custom packet class for P4calc
class P4calc(Packet):
    name = "P4calc"
    # Define fields for the P4calc packet
    fields_desc = [
        StrFixedLenField("P", "P", length=1),
        StrFixedLenField("Four", "4", length=1),
        XByteField("version", 0x01),
        StrFixedLenField("op", "+", length=1),
        IntField("operand_a", 0),
        IntField("operand_b", 0),
        IntField("result", 0xDEADBABE),
    ]


# Bind custom packet class to Ethernet type 0x1234
bind_layers(Ether, P4calc, type=0x1234)


# Custom exception for number parsing error
class NumParseError(Exception):
    pass


# Custom exception for operator parsing error
class OpParseError(Exception):
    pass


# Token class for representing parsed tokens
class Token:
    def __init__(self, type, value=None):
        self.type = type
        self.value = value


# Parser function for parsing number literals
def num_parser(s, i, ts):
    pattern = r"^\s*([0-9]+)\s*"
    match = re.match(pattern, s[i:])
    if match:
        ts.append(Token("num", match.group(1)))
        return i + match.end(), ts
    raise NumParseError("Expected number literal.")


# Parser function for parsing binary operators
def op_parser(s, i, ts):
    pattern = r"^\s*([-+&|^])\s*"
    match = re.match(pattern, s[i:])
    if match:
        ts.append(Token("op", match.group(1)))
        return i + match.end(), ts
    raise OpParseError("Expected binary operator '-', '+', '&', '|', or '^'.")


# Function to create a sequence of parsers
def make_seq(p1, p2):
    def parse(s, i, ts):
        i, ts2 = p1(s, i, ts)
        return p2(s, i, ts2)

    return parse


def find_iface():
    """Find the interface of this host in the emulated network, e.g. h1-eth0."""
    for iface in sorted(os.listdir("/sys/class/net")):
        if re.match(r"^.+-eth[0-9]+$", iface):
            return iface
    raise RuntimeError("Can not find an interface like h1-eth0 on this host.")


def calculate(s, parser, iface):
    """Send the expression to the switch and return the result, or None without an answer."""
    _, ts = parser(s, 0, [])
    # Construct packet using parsed tokens.
    # The switch sends the packet back to the port it came from, whatever the
    # destination MAC address is.
    pkt = Ether(dst="00:00:00:00:01:02", type=0x1234) / P4calc(
        op=ts[1].value, operand_a=int(ts[0].value), operand_b=int(ts[2].value)
    )
    pkt = pkt / " "

    # Send packet and receive response
    resp = srp1(pkt, iface=iface, timeout=1, verbose=False)
    if not resp:
        return None
    if P4calc not in resp:
        raise RuntimeError("cannot find P4calc header in the packet")
    return resp[P4calc].result


def main():
    # Create parser for number and operator sequence
    parser = make_seq(num_parser, make_seq(op_parser, num_parser))
    iface = find_iface()

    if len(sys.argv) > 1:
        for s in sys.argv[1:]:
            result = calculate(s, parser, iface)
            if result is None:
                print(f"{s}: Didn't receive response")
            else:
                print(f"{s} = {result}")
        return

    while True:
        s = input("> ")
        if s == "quit":
            break
        print("The message send to switch is : ", s)
        try:
            result = calculate(s, parser, iface)
            if result is None:
                print("Didn't receive response")
            else:
                print("The result send back from server : ", result)
        except Exception as error:
            # Print any exceptions that occur during parsing or packet handling
            print(error)


if __name__ == "__main__":
    main()
