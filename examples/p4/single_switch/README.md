# Single P4 Switch Example

The smallest P4 example: two hosts and one BMv2 switch running [basic.p4](./basic.p4).
The table entries are added with `simple_switch_CLI` from the script.

```bash
cd ~/comnetsemu/examples/p4/single_switch
sudo python3 ./topology.py                                # P4Switch (simple_switch)
sudo python3 ./topology.py --switch_type P4RuntimeSwitch  # simple_switch_grpc, gRPC port 50051
```

See the [overview](../Readme.md) for the other P4 examples.
