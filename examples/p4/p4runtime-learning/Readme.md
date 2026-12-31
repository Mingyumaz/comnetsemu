# P4Runtime Learning Switch Example

Three hosts and one BMv2 switch. The P4 program [learning.p4](./learning.p4) forwards Ethernet
frames, but it does not learn addresses itself. It asks a P4Runtime controller:

1. **Packet-in.** A packet with an unknown source or destination goes to the CPU port, with the
   header `packet_in` in front of it. The controller gets the packet and the number of the port that
   it came from.
2. **Learning.** The controller adds the source address to the tables `known_sources` and
   `destinations`.
3. **Packet-out.** The controller sends the packet back with the header `packet_out`, which tells the
   switch where to send it: to the port of the destination, or to all other ports if the controller
   does not know the destination (or it is a broadcast, like an ARP request).

```bash
cd ~/comnetsemu/examples/p4/p4runtime-learning
sudo python3 ./topology.py
```

The script runs `pingall` twice. The first one needs the controller, for the second one the switch
has all entries. An example of the output:

```text
00:00:00:00:00:01 => port 1
00:00:00:00:00:02 => port 2
00:00:00:00:00:03 => port 3
Packets sent to the controller by the first pingAll: 5
Packets sent to the controller by the second pingAll: 0
```

The numbers vary: hosts repeat ARP requests, and these are broadcasts. There can also be more
addresses, because an interface has a random address until the emulator sets the one of the host.

In the P4 program, note the annotations `@controller_header("packet_in")` and
`@controller_header("packet_out")`, and that `CPU_PORT` is the `cpu_port` of the `P4RuntimeSwitch`.

The controller keeps an address forever. It does not notice when a host moves to another port.

See the [overview](../Readme.md) for the other P4 examples.
