# Run a P4 Program Compiled with T4P4S for DPDK #

[T4P4S](https://github.com/P4ELTE/t4p4s) compiles a P4 program to C code and builds a software switch on top of
[DPDK](https://www.dpdk.org/) from it.
This example runs such a switch inside a Docker host of ComNetsEmu and sends traffic through it.

For P4 programs on BMv2 (`P4Switch`, `P4RuntimeSwitch`) check the [P4 examples](../p4/).

## Topology ##

```text
client --- s1 --- server
          |  |
         relay
```

- `s1` is an Open vSwitch. Client and server are connected to it with 50ms delay per link.
- The relay has two ports. OpenFlow rules on `s1` redirect the UDP and TCP traffic between client and server through
  the relay: Packets from the client are sent to port 0 of the relay, packets from the server to port 1.
- The relay runs the switch that T4P4S generates from [xconnect.p4](./xconnect.p4). The program sends packets from port
  0 to port 1 and the other way around. It needs no table and no controller.
- [Sockperf](https://github.com/Mellanox/sockperf) measures the latency between client and server with under-load mode.

For comparison, the relay can also run the L2 forwarding sample application of DPDK (`--relay_func l2fwd`) or can be
left out (`--no_relay`).

**WARN**: This example is not performance-oriented. The ports of the relay are veth interfaces, which are used with the
pcap PMD of DPDK. It can not avoid the context switches and the copies between kernel and user space.
The example shows how a T4P4S switch is built and connected, the PMD has to be replaced for real measurements.

## Run the Example ##

1.  Build the Docker images:

    ```bash
    $ sudo bash ./build_docker_images.sh
    ```

    - `sockperf:latest`: Image for client and server.
    - `t4p4s:latest`: Image for the relay with T4P4S, DPDK 22.03, p4c and protobuf. All of them are compiled from
      source. The build takes about 15 minutes on a machine with 16 cores and the image has a size of about 8 GB.

2.  Run the topology:

    ```bash
    $ sudo python3 ./chain.py
    ```

    The relay compiles xconnect.p4 first, this takes about one minute. The output of the compilation and of the switch
    is in `/tmp/relay.log` inside the relay. Then sockperf runs for 10 seconds and prints the latency.
    At the end the packet counters of the relay ports are printed. They show that the traffic passed the relay.

    Options:

    ```bash
    $ sudo python3 ./chain.py --relay_func l2fwd  # DPDK l2fwd sample application on the relay
    $ sudo python3 ./chain.py --no_relay          # Without relay
    $ sudo python3 ./chain.py --cli               # Enter the CLI after the test
    ```

## Notes ##

- The base image of `t4p4s:latest` is Ubuntu 20.04. T4P4S has not been updated since January 2023 and its tool chain
  does not build with the compilers of newer Ubuntu releases. The image is independent of the OS that runs ComNetsEmu.
- T4P4S is pinned to a commit in the [Dockerfile](./Dockerfile). The versions of DPDK, p4c and protobuf are the ones
  that this commit of T4P4S defines. The gRPC/PI stage of the T4P4S bootstrap script is skipped, so P4Runtime is not
  available in the image.
- No huge pages are needed. The DPDK applications run with `--no-huge`, so nothing has to be configured on the host OS.
- The relay runs on CPU core 1, client and server on core 0. The DPDK application polls its ports and uses 100% of its
  core.
- The pcap ports are opened with `rx_iface_in`. Otherwise a port would also receive the packets that it has just sent.
- Broadcast traffic must not pass the relay, because the relay forwards everything from one port to the other. The
  flooding to the relay ports is disabled on `s1` and all packets from the relay except UDP and TCP are dropped.
- To run another P4 program, check [run_t4p4s.sh](./run_t4p4s.sh). It shows how a program outside of the T4P4S source
  tree is compiled and which options are required for veth ports.
