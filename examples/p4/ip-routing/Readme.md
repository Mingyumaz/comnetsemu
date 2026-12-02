# Static IP routing

This demo shows how to implement basic IP routers with static routing entries using P4 and BMv2.

The basic functionality of an IP router is:

- determine the output port for a packet based on the destination IP (Longest Prefix Match)
- decrement the TTL value of the IP header
- update the destination MAC address based on the next-hop IP address
- update the source MAC address according to the output port

The router is the P4 program [router.p4](./router.p4):

- It uses the V1Model of P4_16 with an ingress and an egress control pipeline.
- The ingress pipeline has one table:
  - **routing_table** determines the output port with an IPv4 LPM. The action *ipv4_forward*
    stores the next-hop IP address in the metadata, decrements the TTL and sets the output port.
    Packets that are not IPv4, or whose TTL is used up, are dropped.
- The egress pipeline has two tables:
  - **switching_table** sets the destination MAC address based on the next-hop IP address.
  - **mac_rewriting_table** sets the source MAC address according to the output port.

The control plane of this demo is static: the entries are loaded from the command files.

## Topology

```
h1 (10.0.1.10) ---2                                              2--- h4 (10.0.3.10)
                   s1 1 ---- 2                        2 ---- 1 s3
h2 (10.0.1.20) ---3           r1 1 -------------- 1 r2           3--- h5 (10.0.3.20)
                             3    192.168.1.0/24    3
h3 (10.0.2.10) ---2 s2 1 ----+                      +---- 1 s4 2--- h6 (10.0.4.10)
```

The numbers are the ports. s1-s4 run `basic.p4` of the [basic example](../basic) and forward
inside their subnet; everything else goes to the router. r1 and r2 run `router.p4`.

| Subnet | Hosts | Gateway (router port) |
|---|---|---|
| 10.0.1.0/24 | h1, h2 | 10.0.1.5, `00:00:00:00:05:02` (r1 port 2) |
| 10.0.2.0/24 | h3 | 10.0.2.5, `00:00:00:00:05:03` (r1 port 3) |
| 10.0.3.0/24 | h4, h5 | 10.0.3.5, `00:00:00:00:06:02` (r2 port 2) |
| 10.0.4.0/24 | h6 | 10.0.4.5, `00:00:00:00:06:03` (r2 port 3) |

| File | Content |
|---|---|
| `topology.py` | The network, built with `P4Switch` and `P4DockerHost`. |
| `router.p4` | The P4 program of r1 and r2. |
| `r1-commands.txt`, `r2-commands.txt` | Table entries of the routers. |
| `s1-commands.txt` ... `s4-commands.txt` | Table entries of the switches. |

Thrift ports: s1-s4 use 9081-9084, r1 uses 9091, r2 uses 9092.

## Run

```bash
cd ~/comnetsemu/examples/p4/ip-routing
sudo python3 ./topology.py
```

The script prints the result of `pingall` and opens the CLI:

```
mininet> h1 ping -c 3 h6
mininet> h1 ping -c 1 -t 2 h6
mininet> exit
```

The first `ping` shows `ttl=60` between h1 and h6: the packet passes two switches and two
routers, and `basic.p4` decrements the TTL like `router.p4` does. The second `ping` starts
with a TTL of 2 and gets no answer: r1 drops the packet.

See the [overview](../Readme.md) for how the script works.

## Reference

The router program follows the IP routing demo of
[p4-demos](https://github.com/osinstom/p4-demos) from Tomasz Osiński.
