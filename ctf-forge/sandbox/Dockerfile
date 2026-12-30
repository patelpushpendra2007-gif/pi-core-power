# CTF-Forge sandbox image: every session runs in one container of this image.
# It holds tools only. No secrets, no Docker socket, no sudo, no setuid helpers.
#
# Build args
#   WITH_GHIDRA=0        skip Ghidra + JDK (saves about 1.3 GB)
#   WITH_ANGR=0          skip angr (saves about 1 GB)
#   WITH_VOL_SYMBOLS=1   bake Volatility 3 symbol packs in (the sandbox has no
#                        internet, so Windows/Linux dumps need them)
ARG BASE_IMAGE=ubuntu:24.04
FROM ${BASE_IMAGE}

ARG WITH_GHIDRA=1
ARG WITH_ANGR=1
ARG WITH_VOL_SYMBOLS=0
ARG GHIDRA_VERSION=11.4.2
ARG GHIDRA_DATE=20250826
ARG GHIDRA_SHA256=795a02076af16257bd6f3f4736c4fc152ce9ff1f95df35cd47e2adc086e037a6
ARG PWNDBG_VERSION=2026.10.28

ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 LC_ALL=C.UTF-8
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl wget git xz-utils unzip zip p7zip-full bzip2 gzip zstd \
      python3 python3-venv python3-dev build-essential gcc-multilib gdb gdbserver \
      patchelf ltrace strace nasm file xxd bsdextrautils jq less vim-tiny nano tmux procps \
      binutils binutils-multiarch radare2 \
      binwalk foremost sleuthkit testdisk pngcheck libimage-exiftool-perl \
      tshark tcpdump steghide stegseek outguess \
      imagemagick sox ffmpeg tesseract-ocr zbar-tools qrencode poppler-utils \
      john hashcat pocl-opencl-icd sqlmap ffuf nmap netcat-openbsd socat dnsutils \
      openssl ruby ruby-dev libgmp-dev libffi-dev upx-ucl \
 && rm -rf /var/lib/apt/lists/*

# zsteg (LSB stego in PNG/BMP)
RUN gem install --no-document zsteg

# Python tooling lives in a venv that comes first on PATH, so `python3` is it.
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --upgrade pip setuptools wheel \
 && EXTRA=""; if [ "$WITH_ANGR" = "1" ]; then EXTRA="angr"; fi \
 && /opt/venv/bin/pip install --no-cache-dir \
      pwntools pycryptodome sympy z3-solver gmpy2 volatility3 \
      pillow numpy requests beautifulsoup4 pyelftools capstone $EXTRA
ENV PATH=/opt/venv/bin:/opt/forge/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

# pwndbg, portable build. It is a separate `pwndbg` command; plain gdb stays plain.
RUN curl -fsSL -o /tmp/pwndbg.tar.xz \
      "https://github.com/pwndbg/pwndbg/releases/download/${PWNDBG_VERSION}/pwndbg_${PWNDBG_VERSION}_x86_64-portable.tar.xz" \
 && mkdir -p /opt/pwndbg && tar -xJf /tmp/pwndbg.tar.xz -C /opt/pwndbg --strip-components=1 \
 && ln -s /opt/pwndbg/bin/pwndbg /usr/local/bin/pwndbg && rm /tmp/pwndbg.tar.xz

RUN if [ "$WITH_GHIDRA" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends openjdk-21-jdk-headless \
      && rm -rf /var/lib/apt/lists/* \
      && curl -fsSL -o /tmp/ghidra.zip \
        "https://github.com/NationalSecurityAgency/ghidra/releases/download/Ghidra_${GHIDRA_VERSION}_build/ghidra_${GHIDRA_VERSION}_PUBLIC_${GHIDRA_DATE}.zip" \
      && echo "${GHIDRA_SHA256}  /tmp/ghidra.zip" | sha256sum -c - \
      && unzip -q /tmp/ghidra.zip -d /opt && mv /opt/ghidra_* /opt/ghidra && rm /tmp/ghidra.zip ; \
    fi

RUN if [ "$WITH_VOL_SYMBOLS" = "1" ]; then \
      SYM=$(/opt/venv/bin/python -c 'import volatility3,os;print(os.path.join(os.path.dirname(volatility3.__file__),"symbols"))') \
      && for os in windows linux mac; do \
           curl -fsSL -o "$SYM/$os.zip" "https://downloads.volatilityfoundation.org/volatility3/symbols/$os.zip"; done ; \
    fi

COPY forge/ /opt/forge/
RUN chmod -R a+rX /opt/forge && chmod a+x /opt/forge/bin/* /opt/forge/triage.py \
 && cat /opt/forge/bashrc >> /etc/bash.bashrc \
 && useradd -m -u 1000 -s /bin/bash ctf || (userdel -r ubuntu && useradd -m -u 1000 -s /bin/bash ctf)

# Remove every setuid/setgid bit: with no-new-privileges they are dead weight.
RUN find / -xdev \( -perm -4000 -o -perm -2000 \) -type f -exec chmod a-s {} + || true
RUN mkdir -p /challenge && chown ctf:ctf /challenge

USER ctf
WORKDIR /challenge
CMD ["sleep", "infinity"]
