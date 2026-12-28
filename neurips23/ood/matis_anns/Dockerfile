FROM neurips23

# matis_anns: the binaries (a shared library with a C interface and the tools of the index build) are taken from the
# public repository of the method. Two builds, matis_anns.py takes the one that fits the CPU of the run:
#   /home/app/matis_anns_bin/bin     AVX2
#   /home/app/matis_anns_bin/bin512  AVX-512 (F, BW, DQ, VL, VNNI) on 256-bit registers
# The directory neurips23/ of the host is mounted over /home/app/neurips23 at run time, so the binaries live outside of it.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y wget libgomp1
RUN cd /home/app && \
    wget -q https://gitlab.com/aliseychikpavel/matis_anns/-/raw/10b584d55f11c3a63b88a60a6f732b2d00c7feb2/matis_anns_bin.tar.gz && \
    echo "114351a8e3220617c29e07060458ba84b92382d308f5816b7ab27c499aee0dd9  matis_anns_bin.tar.gz" | sha256sum -c && \
    tar xzf matis_anns_bin.tar.gz && rm matis_anns_bin.tar.gz
WORKDIR /home/app
