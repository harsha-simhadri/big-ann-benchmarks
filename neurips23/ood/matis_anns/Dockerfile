FROM neurips23

# matis_anns: the binaries (a shared library with a C interface and the tools of the index build) are taken from the
# public repository of the method. Two builds, matis_anns.py takes the one that fits the CPU of the run:
#   /home/app/matis_anns_bin/bin     AVX2
#   /home/app/matis_anns_bin/bin512  AVX-512 (F, BW, DQ, VL, VNNI) on 256-bit registers
# The directory neurips23/ of the host is mounted over /home/app/neurips23 at run time, so the binaries live outside of it.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y wget libgomp1
RUN cd /home/app && \
    wget -q https://gitlab.com/aliseychikpavel/matis_anns/-/raw/f6de273b361713fde611e653b6c7c809924a8116/matis_anns_bin.tar.gz && \
    echo "64151c1435e23cb90abf89d91bd602b7eac13cae6c62035b37996a7d3dea3823  matis_anns_bin.tar.gz" | sha256sum -c && \
    tar xzf matis_anns_bin.tar.gz && rm matis_anns_bin.tar.gz
WORKDIR /home/app
