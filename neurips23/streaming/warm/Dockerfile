FROM neurips23

RUN apt-get update && apt-get install -y curl build-essential
RUN curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain 1.99.0
ENV PATH="/root/.cargo/bin:${PATH}"
RUN pip3 install maturin

# WARM (WritersLogic Adaptive Retention & Memory), pinned to one commit. This ARG is the only
# place the revision is set; change it here and rebuild.
ARG WARM_COMMIT=7db3d7f05009dc41ff71801dbebaaab48cf92f0e
RUN GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/writerslogic/warm.git /home/app/warm \
    && cd /home/app/warm && git checkout ${WARM_COMMIT} \
    && maturin build --release --features python,experimental -i python3 -o /home/app/wheels \
    && pip3 install /home/app/wheels/*.whl
WORKDIR /home/app

# The warm-python wheel depends on numpy>=1.26, so the wheel install above pulls NumPy 2.x over the
# harness image's pinned numpy 1.24.2, and scipy 1.10.1 (built against NumPy 1.x) then fails to import
# with "_ARRAY_API not found". Re-pin NumPy 1.x after the wheel install; keep this layer last.
RUN pip3 install "numpy>=1.26,<2"
