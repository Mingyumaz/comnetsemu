#
# About: T4P4S (P4 compiler for DPDK, https://github.com/P4ELTE/t4p4s) with DPDK, protobuf and p4c.
#
# The base image is Ubuntu 20.04 on purpose: T4P4S has not been updated since
# January 2023 and its tool chain (DPDK 22.03, p4c of 2022-05, protobuf 3.20)
# does not build with the compilers of newer releases. The image is independent
# of the OS that runs ComNetsEmu.
#
# The build compiles everything from source. It takes about 15 minutes on a
# machine with 16 cores. The image has a size of about 8 GB.
#

FROM ubuntu:20.04

# The commit of T4P4S that is built. The versions of DPDK, p4c and protobuf
# are set in bootstrap-t4p4s-tools-vsn.cfg of this commit.
ARG T4P4S_COMMIT=7cd5bacc7475892f4a1d8b22c2cf9c28e16e5781

ENV T4P4S_ROOT=/opt/t4p4s
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && \
	apt-get install -y --no-install-recommends \
	bash \
	build-essential \
	ca-certificates \
	clang \
	curl \
	ethtool \
	git \
	iproute2 \
	iputils-ping \
	libnuma-dev \
	libpcap-dev \
	lld \
	lsof \
	net-tools \
	netcat-openbsd \
	pciutils \
	psmisc \
	python3 \
	python3-pip \
	sudo \
	tcpdump \
	tzdata \
	wget \
	xz-utils && \
	rm -rf /var/lib/apt/lists/*

# The bootstrap script installs packages with sudo, which drops the environment.
# Without this the build waits forever for an answer to a package question.
RUN echo 'Defaults env_keep += "DEBIAN_FRONTEND"' > /etc/sudoers.d/keep-frontend

WORKDIR ${T4P4S_ROOT}

# T4P4S itself, at the pinned commit. The bootstrap script would skip the
# download in an empty directory, so the repository is cloned here.
RUN git clone -q https://github.com/P4ELTE/t4p4s && \
	git -C t4p4s checkout -q ${T4P4S_COMMIT} && \
	git -C t4p4s submodule update -q --init --recursive && \
	cp t4p4s/bootstrap-t4p4s.sh t4p4s/bootstrap-t4p4s-tools-vsn.cfg .

# The bootstrap script of T4P4S downloads and builds DPDK, protobuf and p4c.
# - The gRPC/PI stage is skipped: it clones unpinned upstream branches and is only
#   needed for a P4Runtime controller, which the example does not use.
# - The script does not stop when a step fails, so the results are checked afterwards.
# - The build directory of DPDK and the compiler cache are removed to reduce the
#   size of the image. DPDK is installed in /usr/local.
RUN apt-get update && \
	INSTALL_STAGE5_GRPC=no USE_OPTIONAL_PACKAGES=no PARALLEL_INSTALL=no CLEANUP=no \
	bash ./bootstrap-t4p4s.sh; \
	rm -rf /var/lib/apt/lists/* /root/.ccache ${T4P4S_ROOT}/dpdk-*/build && \
	test -x ${T4P4S_ROOT}/p4c/build/p4test && \
	pkg-config --exists libdpdk && \
	test -f ${T4P4S_ROOT}/t4p4s_envvars.sh

CMD ["bash"]
