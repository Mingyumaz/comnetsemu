# Basic IPv4 forwarding

Two BMv2 switches forward IPv4 packets between four hosts. Both switches run
[basic.p4](./basic.p4): one table (`ipv4_lpm`) matches the destination IP address with the
longest prefix, and the action `ipv4_forward` sets the output port, rewrites the MAC addresses
and decrements the TTL.

```
h1 (10.0.1.10) ---2                      2--- h3 (10.0.2.10)
                   s1 1 ------------ 1 s2
h2 (10.0.1.20) ---3                      3--- h4 (10.0.2.20)
```

The numbers are the ports of the switches. Host links: 10 Mbit/s, 10 ms. Link s1-s2: 20 Mbit/s.

| File | Content |
|---|---|
| `topology.py` | The network, built with `P4Switch` and `P4DockerHost`. |
| `basic.p4` | The P4 program of both switches. |
| `s1-commands.txt`, `s2-commands.txt` | Table entries, in the syntax of `simple_switch_CLI`. |

## Run

```bash
cd ~/comnetsemu/examples/p4/basic
sudo python3 ./topology.py
```

The script prints the result of `pingall` and opens the CLI:

```
mininet> h1 ping -c 3 h3
mininet> h1 iperf -c 10.0.2.10 -t 5
mininet> exit
```

To inspect a running switch from a second terminal:

```bash
simple_switch_CLI --thrift-port 9081   # s1, 9082 is s2
RuntimeCmd: table_dump ipv4_lpm
```

See the [overview](../Readme.md) for how the script works.
