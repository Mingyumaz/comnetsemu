# P4Runtime Routing Example

One P4Runtime controller for three BMv2 switches:

```text
            h3
            |
            s3
          /    \
h1 --- s1 ----- s2 --- h2
```

The controller knows the whole network as a graph ([networkx](https://networkx.org/)). It calculates
the shortest path from every switch to every host and gives each switch its entries. All switches run
[routing.p4](./routing.p4).

```bash
cd ~/comnetsemu/examples/p4/p4runtime-routing
sudo python3 ./topology.py
```

Then the controller takes the link between s1 and s2 out of use. It calculates the paths again and
modifies only the two entries that are different, so h1 and h2 reach each other over s3. The P4 program
counts the packets that leave the switch on each port. The controller reads these counters to show
where the packets went:

```text
Packets between s1 and s2: 4, between s1 and s3: 0
*** Controller: do not use the link s1 - s2 any more
*** Controller: s1 sends 10.0.0.2 to port 3
*** Controller: s2 sends 10.0.0.1 to port 3
Packets between s1 and s2: 0, between s1 and s3: 4
```

The link itself stays up. Do not take it down with `link s1 s2 down` in the CLI: BMv2 then stopped to
forward packets on its other ports, too.

See the [overview](../Readme.md) for the other P4 examples.
