FROM neurips23

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl gnupg \
    && curl -fsSL https://apt.llvm.org/llvm-snapshot.gpg.key | gpg --dearmor -o /usr/share/keyrings/llvm-archive-keyring.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/llvm-archive-keyring.gpg] https://apt.llvm.org/jammy/ llvm-toolchain-jammy-23 main" > /etc/apt/sources.list.d/llvm-23.list \
    && apt-get update && apt-get install -y --no-install-recommends cmake ninja-build clang-23 lld-23 libomp-23-dev \
    && echo "/usr/lib/llvm-23/lib" > /etc/ld.so.conf.d/llvm-23.conf \
    && ldconfig && rm -rf /var/lib/apt/lists/*

COPY sparse_c_api.cpp /tmp/sparse_c_api.cpp

RUN git clone --depth 1 https://github.com/vdaas/ArcFlare.git /home/app/ArcFlare \
    && cmake -S /home/app/ArcFlare -B /tmp/af-build -G Ninja \
       -DCMAKE_BUILD_TYPE=Release -DARCFLARE_BUILD_TESTS=OFF -DARCFLARE_BUILD_CLI=OFF \
       -DCMAKE_C_COMPILER=clang-23 -DCMAKE_CXX_COMPILER=clang++-23 \
       -DCMAKE_CXX_FLAGS="-fPIC -O3 -march=native" \
    && cmake --build /tmp/af-build --target arcflare \
    && clang++-23 -std=c++23 -O3 -march=native -shared -fPIC \
       -I/home/app/ArcFlare/include -fopenmp \
       /tmp/sparse_c_api.cpp /tmp/af-build/libarcflare.a \
       -fuse-ld=lld-23 -o /usr/local/lib/libarcflare_sparse.so \
    && ldconfig \
    && rm -rf /tmp/af-build /tmp/sparse_c_api.cpp \
    && python3 -c "import ctypes; lib = ctypes.CDLL('/usr/local/lib/libarcflare_sparse.so'); print('sparse lib OK:', lib.af_sparse_create_ex)"

WORKDIR /home/app
