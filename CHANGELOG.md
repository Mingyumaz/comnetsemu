# CHANGELOG

CHANGELOG is added until Beta v0.1.5, notable changes after this version MUST be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
And this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

### Changed

-   `P4Builder` names the P4Info file `<name>.p4info.txtpb` instead of `<name>.p4info.txt`: p4c gives a warning for
	the old extension. Use the path that `build()` returns.
-   A P4Switch or P4RuntimeSwitch that does not start is reported with the last lines of its log file.
-   README, setup.py and the documentation point to this fork where they describe this version.
-   CI: a run that fails or is stopped during the installation saves the deb packages that it has downloaded, and
	the installation is stopped after 15 minutes. Most of its time is the download of the P4 packages, which varies a lot.

### Added

-   The module `comnetsemu.p4runtime` with the class `P4RuntimeController`: table entries with exact, LPM and ternary
	match fields, counters, packet-in and packet-out. It replaces the controller.py of the example p4/p4runtime.
-   `P4RuntimeSwitch.connectController()` returns a connected controller for the switch, and the parameter `cpu_port`
	enables packet-in and packet-out.
-   The example p4/p4runtime-learning: a learning switch with a P4Runtime controller.
-   The example p4/p4runtime-routing: one P4Runtime controller for three switches.
-   Unit tests for P4Switch, P4RuntimeSwitch, P4DockerHost and the P4Runtime controller.

### Fixed

-   `APPContainerManager.removeContainer()` could wait forever: Docker also takes a name for the start of a container
	ID, so after "c2" was removed, it found e.g. the container c240d71b93be. This also blocked the unit tests now
	and then.
-   `P4RuntimeSwitch` did not start with `pcap_dump=True`.
-   `P4Switch` waited forever for a switch that runs but does not open its Thrift port.

## v0.4.0 - 2026-12-31

### Changed

-   The CI workflow runs on the Ubuntu 26.04 runner of GitHub. It installs ComNetsEmu with the installer, runs the
	quick unit tests and the examples of `make test-examples` (with the P4 examples) and builds the HTML documentation.
	It does not start for changes that it does not test (Markdown files outside of doc, app), a new run stops the
	one before (not on master), and the downloaded deb packages are cached. After the examples it prints the
	containers that are left, the memory and the errors of the kernel log.
-   `comnetsemu.tool` is replaced by `comnetsemu.util`. Mininet is patched directly instead of overrides.py.

-   The installer targets Ubuntu 26.04 LTS (Python 3.14, Docker 29, cgroup v2). Ubuntu 20.04 is no longer supported.
-   Mininet is updated to 2.3.1b4 and is built by the playbook itself. The install.sh of Mininet is not used any more.
-   BMv2, p4c and PI are installed from the p4lang repository for Ubuntu 26.04. The pip package p4runtime is not
	installed any more: p4lang-pi contains the Python modules.
-   Mininet and ComNetsEmu are installed with `pip --break-system-packages`, their dependencies with apt.
	setup.py only gives lower bounds for the versions of the dependencies.
-   Ryu is not installed any more: it does not run on Python 3.14. The applications in ./app that need a Ryu
	controller are not ported.
-   The command `controller` is provided by the test controller of Open vSwitch.
-   cgroup v2: a DockerHost and its APP containers are created in a cgroup of their own
	(`comnetsemu-<name>.slice` with the systemd cgroup driver). APP containers are siblings of the container of the
	DockerHost and no longer nested below it. Use the new `DockerHost.updateResources()` to limit a DockerHost
	together with its APP containers; `dins.update()` only limits the container of the DockerHost.
-   The interactive shell of a DockerHost is started with `--noediting`.
-   The test image dev_test is based on ubuntu:26.04.
-   The P4 examples basic, calculator and ip-routing use P4Switch and P4DockerHost instead of P4-Utils.
	They are part of `make test-examples`.

### Added

-   The nodes `P4Switch`, `P4RuntimeSwitch` and `P4DockerHost` for BMv2 switches and the example p4/single_switch.
-   The example t4p4s: a switch that T4P4S generates from a P4 program for DPDK runs inside a DockerHost.
-   `P4Switch.runCLI()` to run commands of simple_switch_CLI, e.g. from a file with table entries.
-   `P4DockerHost.setStaticRoute()` for a route through a gateway that does not answer ARP.
-   The example p4/p4runtime: a small P4Runtime controller sends the pipeline to a P4RuntimeSwitch and inserts and
	reads back table entries over gRPC. It is part of `make test-examples`.
-   `P4RuntimeSwitch` has the parameter `grpc_ip` for the address that the gRPC server listens on. The default is
	still 0.0.0.0; the example p4/p4runtime uses 127.0.0.1.

### Fixed

-   Every P4Switch got the device ID 0, so a second switch could not be started.
-   router.p4 of the ip-routing example only routes IPv4 packets and drops packets whose TTL is used up.
-   `monResourceStats()` raised a KeyError for a container that had stopped. It now reports the status of the
	container and returns the samples that it has.
-   The example dockerindocker.py lost its stress containers at the memory limit, so it measured nothing. The limit
	is 64MB instead of 10MB, and the Docker hosts and the stress containers get `oom_score_adj` -1000, so that the
	kernel only stops the memory worker of stress-ng. The example ends with an error if a container stops for
	another reason or uses more memory than the limit.
-   The playbook of the installer reads `ansible_facts` instead of the top-level fact variables, which
	ansible-core 2.24 no longer provides.

## v0.3.1 - 2022-04-23

### Changed

-   Use Ansible instead of BASH scripts for ComNetsEmu installation.

## v0.3.0 - 2022-01-02

### Changed

-   Fully rewrite the install.sh to use apt packages that are available and
	have proper version on Ubuntu 20.04. Minimize the usage of pip as much as possible.
-   Add ./util/run_cyclictest.sh (basic version) to use cyclictest for real-time performance evaluation.
-   Fix the wrong configuration in Vagrantfile for both Virtualbox and Libvirt
	provider (Remove the hack of using getoption, use the override as suggested
	by Vagrant documentation).

## v0.2.1 - 2021-12-30

### Changed

-   Remove broken dev dependencies in the install.sh. Also remove openflow1.3 reference switch from Mininet project. Just use openvswitch.
-   Add ./util/tmp_fix_deps.sh script to apply temporary fixes to broken upstream packages. For example, the Ryu SDN controller does not work with eventlet 0.31.0 yet.
-   Use iproute2 instead of ifconfig for IP configuring of the DockerHost.

## v0.2.0 - 2021-05-30

### Changed

-   Use Ubuntu 20.04 LTS as the base distribution for the VM.
-   Use the latest Mininet 2.3.0 from upstream (https://github.com/mininet/mininet).

## v0.1.12 - 2020-06-16

### Changed

-   Add a basic example of service migration based on signaling packets for state synchronization.
-   Fix the default value and sanity checking of docker_args in net.py and node.py.
-   Update README for the setup on Windows.

## v0.1.11 - 2020-05-13

### Changed

-   Fix encoder issues in app/network_coding_for_transport/.
-   Update app/machine_learning_for_congestion_control/
-   Fix makeTerm of Mininet in Virtualbox provider.

## v0.1.10 - 2020-05-07

### Changed

-   Fix branch issues and cgroup-tool issue in install.sh.
-   Remove ptype in install.sh.
-   Add SDN hands-on exercises in ./app/software_defined_networks_examples/.

## v0.1.9 - 2020-04-15

### Changed

-   Improve the main README.
-   Remove packages that are installed from the source from the ./util/requirements.txt and ./doc/requirements.txt.
-   Use latest version of Ryu (v4.34).

## v0.1.8 - 2020-01-10

### Added

-  Add REST APIs in APPContainerManager.
-  Add two built-in examples ./examples/dockerhost_manage_appcontainer.py and ./examples/network_measurement.py .

### Changed

-   Change the version of Mininet to v2.3.0d6.
-   Add the built-in test container rebuilding in the update function of the install.sh.
-   Rename DockerContainer class in node.py to APPContainer.
-   Improve the documentation and parameter names in ./comnetsemu/net.py.

## v0.1.7 - 2019-12-13

### Added

-   Vagrant development environment with Libvirt as provider.

### Changed

-   Use APPContainerManager as the base class for all types of sibling containers including VNFContainer.

## v0.1.6 - 2019-11-05

### Added


### Changed

-   Current DockerHost implementation (in node.py) is refactored to support Docker-py v3.7.2 API.
    Builtin examples are also updated.

## v0.1.5 - 2019-08-30

### Added

-   Use the [override.py](./comnetsemu/overrides.py) approach to override `makeIntfPair` in `mininet.util`.
    This approach replaces the patch-based approach in v0.1.4.

### Changed

-   Use relative path for ComNetsEmu's dependency directory (default name: comnetsemu_dependencies).
    The installer script uses the directory containing the comnetsemu's source code as TOP_DIR.
    All source dependencies are downloaded/managed into "$TOP_DIR/comnetsemu_dependencies".
