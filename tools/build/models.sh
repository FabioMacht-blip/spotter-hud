#!/usr/bin/env bash
# Converts all models for the iPhone into packages/, on Linux or a Mac. Does nothing when they are there and nothing changed.
set -euo pipefail
cd "$(dirname "$0")/../.."
KEY=$(cat tools/weapons/export.py tools/build/convert.py tools/models/*.pt | { sha256sum 2>/dev/null || shasum -a 256; } | cut -c1-16)
if [ "$(cat packages/key 2>/dev/null)" = "$KEY" ]; then echo "models are up to date"; exit 0; fi
command -v uv >/dev/null || { command -v brew >/dev/null && brew install -q uv; } || python3 -m pip install -q uv
rm -rf packages; mkdir packages
uv venv -q --seed --python 3.11 .venv-models
# coremltools only supports older PyTorch/NumPy releases; newer ones break the conversion.
uv pip install -q -p .venv-models "torch==2.7.1" "torchvision==0.22.1" --index-url https://download.pytorch.org/whl/cpu
uv pip install -q -p .venv-models "numpy<2.3" "coremltools==9.0" ultralytics "git+https://github.com/ultralytics/CLIP.git"
. .venv-models/bin/activate
python tools/weapons/export.py && mv handheld.mlpackage packages/
python tools/build/convert.py
for x in detector detector_fast handheld plates weapons; do test -f packages/$x.mlpackage/Manifest.json; done
echo "$KEY" > packages/key; du -sh packages/*
