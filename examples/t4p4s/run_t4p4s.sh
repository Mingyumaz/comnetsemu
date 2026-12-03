#!/bin/bash
#
# About: Compile xconnect.p4 with T4P4S and run the generated switch.
#        Runs inside the t4p4s container, started by chain.py.
#
# Usage: run_t4p4s.sh "<EAL options of DPDK>"
#

set -o errexit
set -o nounset

EAL_OPTS=$1
SRC_DIR=$(dirname "$(readlink -f "$0")")

cd "${T4P4S_ROOT}"
set +o nounset
# shellcheck disable=SC1091
source ./t4p4s_envvars.sh
set -o nounset
cd ./t4p4s

cp "${SRC_DIR}/xconnect.p4" ./examples/

# Options of the example. T4P4S reads them from its configuration files, because
# options with spaces can not be given on the command line.
# The variant has to be called veth: T4P4S selects its NIC code by this name.
# - hugepages=keep: do not change the huge pages of the host OS.
# - vethmode:       ports are virtual devices, no RSS and no checksum offloading.
# - ctr=off:        no controller, the program has no tables.
sed -i '/^cnse_eal /d' ./opts_dpdk.cfg
sed -i '/^xconnect@veth /d' ./examples.cfg
echo "cnse_eal -> ealopts += ${EAL_OPTS}" >>./opts_dpdk.cfg
echo "xconnect@veth arch=dpdk model=v1model hugepages=keep smem cnse_eal vethports vethmode ctr=off" \
	>>./examples.cfg

# DEBUGGER: T4P4S looks for a debugger otherwise. It is only used with autodbg.
DEBUGGER=gdb exec ./t4p4s.sh :xconnect variant=veth bw
