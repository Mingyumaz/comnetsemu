/*
 * About: Cross-connect of two ports. Packets received on port 0 are sent to
 *        port 1 and the other way around. No table and no controller is needed.
 *
 * The program uses the boilerplate of the T4P4S examples (v1model).
 */

#include "common-boilerplate-pre.p4"

struct metadata {
}

struct headers {
    ethernet_t ethernet;
}

PARSER {
    state start {
        packet.extract(hdr.ethernet);
        transition accept;
    }
}

CTL_MAIN {
    apply {
        if (GET_INGRESS_PORT() == 0) {
            SET_EGRESS_PORT(1);
        } else {
            SET_EGRESS_PORT(0);
        }
    }
}

CTL_EMIT {
    apply {
        packet.emit(hdr.ethernet);
    }
}

#include "common-boilerplate-post.p4"
