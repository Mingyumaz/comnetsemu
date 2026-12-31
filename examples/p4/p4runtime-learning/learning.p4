/* -*- P4_16 -*- */
/*
 * An Ethernet switch that does not learn addresses itself: packets with an unknown
 * source or destination go to the P4Runtime controller.
 */
#include <core.p4>
#include <v1model.p4>

// The port between this program and the controller, see cpu_port in topology.py.
const bit<9> CPU_PORT = 510;

typedef bit<48> macAddr_t;

// This header is in front of the packets for the controller (packet-in) ...
@controller_header("packet_in")
header packet_in_t {
    bit<16> ingress_port;
}

// ... and this one in front of the packets from the controller (packet-out).
@controller_header("packet_out")
header packet_out_t {
    bit<16> egress_port;
}

header ethernet_t {
    macAddr_t dstAddr;
    macAddr_t srcAddr;
    bit<16>   etherType;
}

struct metadata { }

struct headers {
    packet_in_t  packet_in;
    packet_out_t packet_out;
    ethernet_t   ethernet;
}

parser MyParser(packet_in packet,
                out headers hdr,
                inout metadata meta,
                inout standard_metadata_t standard_metadata) {
    state start {
        transition select(standard_metadata.ingress_port) {
            CPU_PORT: parse_packet_out;
            default: parse_ethernet;
        }
    }

    state parse_packet_out {
        packet.extract(hdr.packet_out);
        transition parse_ethernet;
    }

    state parse_ethernet {
        packet.extract(hdr.ethernet);
        transition accept;
    }
}

control MyVerifyChecksum(inout headers hdr, inout metadata meta) {
    apply { }
}

control MyIngress(inout headers hdr,
                  inout metadata meta,
                  inout standard_metadata_t standard_metadata) {

    action forward(bit<9> port) {
        standard_metadata.egress_spec = port;
    }

    action send_to_controller() {
        standard_metadata.egress_spec = CPU_PORT;
        hdr.packet_in.setValid();
        hdr.packet_in.ingress_port = (bit<16>)standard_metadata.ingress_port;
    }

    // The addresses that the controller has learned. Without this table it would never
    // see the packets of a host that only answers: their destination is known.
    table known_sources {
        key = { hdr.ethernet.srcAddr: exact; }
        actions = { NoAction; send_to_controller; }
        size = 1024;
        default_action = send_to_controller();
    }

    // The port that leads to an address.
    table destinations {
        key = { hdr.ethernet.dstAddr: exact; }
        actions = { forward; send_to_controller; }
        size = 1024;
        default_action = send_to_controller();
    }

    apply {
        if (hdr.packet_out.isValid()) {
            // The controller has already decided about this packet.
            standard_metadata.egress_spec = (bit<9>)hdr.packet_out.egress_port;
            hdr.packet_out.setInvalid();
        } else if (known_sources.apply().hit) {
            destinations.apply();
        }
    }
}

control MyEgress(inout headers hdr,
                 inout metadata meta,
                 inout standard_metadata_t standard_metadata) {
    apply { }
}

control MyComputeChecksum(inout headers hdr, inout metadata meta) {
    apply { }
}

control MyDeparser(packet_out packet, in headers hdr) {
    apply {
        packet.emit(hdr.packet_in);
        packet.emit(hdr.ethernet);
    }
}

V1Switch(
MyParser(),
MyVerifyChecksum(),
MyIngress(),
MyEgress(),
MyComputeChecksum(),
MyDeparser()
) main;
