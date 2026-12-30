# P4Runtime Controller Example

Two hosts and one BMv2 switch (`simple_switch_grpc`) that is configured by a P4Runtime controller.
The other P4 examples add their table entries with `simple_switch_CLI` over Thrift. Here
[controller.py](./controller.py) talks gRPC to the switch:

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

`controller.py` only uses `grpcio` and the Python modules of P4Runtime (`p4.v1`, `p4.config.v1`),
which the installer provides with `p4lang-pi`. It is a small class to read and to extend, not a
complete client: it builds entries with one LPM match field. For more, see the
[P4Runtime specification](https://p4.org/specs/) and
[p4runtime-shell](https://github.com/p4lang/p4runtime-shell).

See the [overview](../Readme.md) for the other P4 examples.
