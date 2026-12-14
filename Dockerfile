FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential ffmpeg libgl1 libglib2.0-0 libusb-1.0-0 linux-libc-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
      torch torchvision

RUN python -m pip install --no-cache-dir "lerobot[core_scripts,feetech]==0.7.1" \
    && python -m pip install --no-cache-dir --force-reinstall --no-deps \
      --index-url https://download.pytorch.org/whl/cpu "torchcodec==0.17.0" \
    && python -c "import torch, torchcodec; assert torch.version.cuda is None, 'Expected CPU-only PyTorch'"

ARG SO101_UID
RUN useradd --uid "${SO101_UID}" --create-home --shell /bin/bash lerobot

USER lerobot
WORKDIR /workspace
ENV HOME=/home/lerobot

CMD ["bash"]
