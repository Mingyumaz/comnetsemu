/* -*- P4_16 -*- */
/*
 * Program for test_p4runtime.py. Packets of the controller go to the port that the
 * controller gives. All other packets go to the controller.
 */
#include <core.p4>
#include <v1model.p4>

const bit<9> CPU_PORT = 510;

typedef bit<48> macAddr_t;
typedef bit<32> ip4Addr_t;

@controller_header("packet_in")
header packet_in_t {
    bit<16> ingress_port;
    bit<16> mark;
}

@controller_header("packet_out")
header packet_out_t {
    bit<16> egress_port;
}

header ethernet_t {
    macAddr_t dstAddr;
    macAddr_t srcAddr;
    bit<16>   etherType;
}

struct metadata {
    ip4Addr_t dstIP;
    bit<16>   mark;
}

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
    counter(4, CounterType.packets_and_bytes) packet_counter;

    action set_mark(bit<16> mark) {
        meta.mark = mark;
    }

    // One table for each type of match field.
    table exact_table {
        key = {
            hdr.ethernet.dstAddr: exact;
            hdr.ethernet.etherType: exact;
        }
        actions = { set_mark; NoAction; }
        default_action = NoAction();
    }

    table lpm_table {
        key = { meta.dstIP: lpm; }
        actions = { set_mark; NoAction; }
        default_action = NoAction();
    }

    table ternary_table {
        key = {
            hdr.ethernet.srcAddr: ternary;
            hdr.ethernet.etherType: exact;
        }
        actions = { set_mark; NoAction; }
        default_action = NoAction();
    }

    apply {
        packet_counter.count(2);
        exact_table.apply();
        lpm_table.apply();
        ternary_table.apply();
        if (hdr.packet_out.isValid()) {
            standard_metadata.egress_spec = (bit<9>)hdr.packet_out.egress_port;
            hdr.packet_out.setInvalid();
        } else {
            standard_metadata.egress_spec = CPU_PORT;
        }
    }
}

control MyEgress(inout headers hdr,
                 inout metadata meta,
                 inout standard_metadata_t standard_metadata) {
    apply {
        if (standard_metadata.egress_port == CPU_PORT) {
            hdr.packet_in.setValid();
            hdr.packet_in.ingress_port = (bit<16>)standard_metadata.ingress_port;
            hdr.packet_in.mark = meta.mark;
        }
    }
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
