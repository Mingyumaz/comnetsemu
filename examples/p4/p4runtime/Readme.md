# P4Runtime Controller Example

Two hosts and one BMv2 switch (`simple_switch_grpc`) that is configured by a P4Runtime controller.
The other P4 examples add their table entries with `simple_switch_CLI` over Thrift. Here the
controller of ComNetsEmu, [comnetsemu/p4runtime.py](../../../comnetsemu/p4runtime.py), talks gRPC to
the switch:

1. It opens the stream channel and becomes the primary controller (arbitration).
2. It sends the pipeline: the P4Info file and the BMv2 JSON file that `p4c` wrote for
   [basic.p4](../single_switch/basic.p4).
3. It inserts one entry per host into the table `MyIngress.ipv4_lpm` and reads the table back.

```bash
cd ~/comnetsemu/examples/p4/p4runtime
sudo python3 ./topology.py
```

The script prints the entries that it read back from the switch and the result of the ping test:

```text
192.168.0.1/32 => MyIngress.direct_to_port, port 1
192.168.0.2/32 => MyIngress.direct_to_port, port 2
h1 -> h2
h2 -> h1
*** Results: 0% dropped (2/2 received)
```

The next examples are [p4runtime-learning](../p4runtime-learning) (packets between switch and
controller) and [p4runtime-routing](../p4runtime-routing) (one controller for several switches).
See the [overview](../Readme.md) for the other P4 examples and for the functions of the controller.
