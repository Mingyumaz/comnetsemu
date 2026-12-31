# P4 examples

These examples run P4 programs on the BMv2 software switch inside ComNetsEmu.
They use the P4 nodes of the emulator:

| Class (`comnetsemu.node`) | Purpose |
|---|---|
| `P4Switch` | BMv2 `simple_switch`, configured with the runtime CLI (Thrift). |
| `P4RuntimeSwitch` | BMv2 `simple_switch_grpc`, additionally opens a P4Runtime (gRPC) port. |
| `P4DockerHost` | `DockerHost` prepared for P4 switches (offloading and IPv6 disabled). |

`comnetsemu.builder.P4Builder` compiles a P4 program with `p4c`.
No other framework is needed. Earlier versions of these examples were written for
[P4-Utils](https://github.com/nsg-ethz/p4-utils); they have been ported to the classes above.

## Requirements

The ComNetsEmu installer (`util/install.sh -a`) installs everything on Ubuntu 26.04:
`p4lang-bmv2`, `p4lang-p4c` and `p4lang-pi` from the
[package repository of p4lang](https://download.opensuse.org/repositories/home:/p4lang/), and the `dev_test`
image used by the hosts. To check the installation:

```bash
simple_switch --version
p4c --version
sudo docker image ls dev_test
```

## Examples

| Directory | Topology | Shows |
|---|---|---|
| [single_switch](./single_switch) | 2 hosts, 1 switch | The smallest example, with `P4Switch` or `P4RuntimeSwitch`. |
| [basic](./basic) | 4 hosts, 2 switches | IPv4 forwarding with table entries from command files. |
| [calculator](./calculator) | 2 hosts, 1 switch | A custom header: the switch calculates and answers. |
| [ip-routing](./ip-routing) | 6 hosts, 4 switches, 2 routers | Static IP routing with a second P4 program. |
| [p4runtime](./p4runtime) | 2 hosts, 1 switch | A P4Runtime controller sends the pipeline and the table entries over gRPC. |
| [p4runtime-learning](./p4runtime-learning) | 3 hosts, 1 switch | The switch sends packets to the controller, which learns addresses (packet-in, packet-out). |
| [p4runtime-routing](./p4runtime-routing) | 3 hosts, 3 switches | One controller calculates the paths for all switches, changes them and reads counters. |

Run an example from its own directory, as root:

```bash
cd ~/comnetsemu/examples/p4/basic
sudo python3 ./topology.py
```

Each script compiles its P4 programs into `./build`, starts the network, adds the table
entries, runs a test (`pingall` or a calculation) and opens the CLI. `exit` stops the network
and removes `./build`. If a run was interrupted, clean up with `sudo ce -c`.

`sudo make test-examples` in the top directory runs all of them without the CLI.

## How an example is built

```python
from comnetsemu.builder import P4Builder
from comnetsemu.net import Containernet
from comnetsemu.node import P4DockerHost, P4Switch
from mininet.link import TCLink

json_out, _ = P4Builder(p4_src="./basic.p4").build()

net = Containernet(link=TCLink, autoStaticArp=True)
h1 = net.addHost("h1", cls=P4DockerHost, dimage="dev_test",
                 ip="10.0.1.10/24", mac="00:00:0a:00:01:01", docker_args={"hostname": "h1"})
s1 = net.addSwitch("s1", cls=P4Switch, json_path=json_out.as_posix(), thrift_port=9081)
net.addLink(h1, s1, port1=0, port2=2, addr2="00:00:00:00:01:02", bw=10, delay="10ms")
net.start()

# Route to the other subnets through the port of the switch (static MAC, no ARP).
h1.setStaticRoute("10.0.0.0/16", "10.0.1.2", "00:00:00:00:01:02")
# Table entries, in the syntax of simple_switch_CLI.
s1.runCLI(commands_file="./s1-commands.txt")
```

Things to know:

- **Ports.** `port2=2` in `addLink` is the port number the P4 program sees, and the port number
  used in the command files. The interface is named `s1-eth2`.
- **Thrift ports.** Every switch needs its own `thrift_port`. To talk to a running switch:
  `simple_switch_CLI --thrift-port 9081`.
- **P4Runtime.** A `P4RuntimeSwitch` also needs its own `grpc_port`. The gRPC server has no
  authentication and listens on all addresses by default; `grpc_ip="127.0.0.1"` limits it to
  controllers on the same machine. See below for the controller.
- **ARP.** The P4 programs here do not answer ARP requests. `autoStaticArp=True` gives the hosts
  the MAC addresses of each other, and `setStaticRoute` sets the MAC address of the gateway.
- **Hosts are Docker containers.** They keep their default route to the Docker bridge (`eth0`);
  the example only adds a route for `10.0.0.0/16` on the emulated interface (`h1-eth0`).
- **Logs.** Each switch writes to `/tmp/p4s.<name>.log`.
- **Links that are down.** Do not use `link s1 s2 down` with BMv2 switches. In a test, the switches at
  both ends then did not forward packets on their other ports any more.
- **Link warnings.** `sch_htb: quantum of class 50001 is big` at start-up comes from Mininet's
  traffic shaping on links of 20 Mbit/s and more. It can be ignored.

## P4Runtime controller

`P4RuntimeSwitch.connectController()` returns a `P4RuntimeController`
([comnetsemu/p4runtime.py](../../comnetsemu/p4runtime.py)) for a running switch:

```python
json_out, p4info_out = P4Builder(p4_src="./routing.p4").build()
s1 = net.addSwitch("s1", cls=P4RuntimeSwitch, json_path=json_out.as_posix(),
                   thrift_port=9090, grpc_port=50051, grpc_ip="127.0.0.1")
...
net.start()

controller = s1.connectController()
controller.setPipeline(p4info_out.as_posix(), json_out.as_posix())
entry = controller.buildTableEntry(
    "MyIngress.ipv4_lpm", {"hdr.ipv4.dstAddr": ("10.0.0.1", 32)}, "MyIngress.forward", {"port": 1})
controller.insertTableEntry(entry)
```

| Function | Purpose |
|---|---|
| `buildTableEntry`, `parseTableEntry` | Translate between names and the IDs of P4Runtime. Fields with an exact, LPM or ternary match are supported. |
| `insertTableEntry`, `modifyTableEntry`, `deleteTableEntry`, `readTableEntries` | Change and read a table. |
| `readCounter` | Read a cell of an indirect counter. |
| `receivePacket`, `sendPacket` | Packet-in and packet-out. The switch needs a `cpu_port`. Up to 1024 packets wait for `receivePacket`, more are dropped. |

It is a small class to read and to extend, not a complete client. For more, see the
[P4Runtime specification](https://p4.org/specs/) and
[p4runtime-shell](https://github.com/p4lang/p4runtime-shell).

## References

- [P4 language specifications](https://p4.org/specs/)
- [BMv2 simple_switch](https://github.com/p4lang/behavioral-model/blob/main/docs/simple_switch.md)
- [p4lang tutorials](https://github.com/p4lang/tutorials) (source of the calculator exercise)
- [p4-learning](https://github.com/nsg-ethz/p4-learning) from the Networked Systems Group, ETH Zürich
- [p4-demos](https://github.com/osinstom/p4-demos) from Tomasz Osiński (source of the router program)
