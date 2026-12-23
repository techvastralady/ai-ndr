# ruff: noqa: E501  (notebook shell commands are long by nature)
"""Generate the Colab/Kaggle benchmark notebooks (keeps them consistent and reviewable as code).

python scripts/build_notebooks.py   ->  ai_lab/notebooks/*.ipynb
"""

import json
from pathlib import Path

REPO = "https://github.com/techvastralady/ai-ndr.git"
OUT = Path(__file__).resolve().parent.parent / "ai_lab" / "notebooks"


def md(*lines: str) -> dict:  # type: ignore[type-arg]
    return {"cell_type": "markdown", "metadata": {}, "source": [line + "\n" for line in lines]}


def code(*lines: str) -> dict:  # type: ignore[type-arg]
    return {
        "cell_type": "code",
        "metadata": {},
        "execution_count": None,
        "outputs": [],
        "source": [line + "\n" for line in lines],
    }


SETUP = [
    md(
        "## 1. Setup (free)",
        "Runtime → Change runtime type → **T4 GPU** (Colab) or Accelerator **GPU T4 x2 / P100** (Kaggle).",
        "Free GPU time is not guaranteed; if none is available, the CPU-friendly models still run (slowly).",
        "If the GitHub repository is **private**, the clone below fails: either make a read-only token, or upload",
        "a zip of the repository to the notebook and unzip it into `ai-ndr/` instead.",
    ),
    code(
        "!nvidia-smi || echo 'No GPU: CPU-only run'",
        f"!git clone --depth 1 {REPO} ai-ndr",
        "%cd ai-ndr",
        "!pip -q install -e backend psutil",
        "!which ffmpeg || (apt-get -qq update && apt-get -qq install -y ffmpeg)",
        "# Colab ships CUDA 13; faster-whisper (CTranslate2) needs the CUDA 12 cuBLAS/cuDNN libraries (tested 2026-12-23).",
        "!pip -q install nvidia-cublas-cu12 'nvidia-cudnn-cu12==9.*'",
        "import os, nvidia.cublas, nvidia.cudnn",
        "os.environ['LD_LIBRARY_PATH'] = f\"{nvidia.cublas.__path__[0]}/lib:{nvidia.cudnn.__path__[0]}/lib:\" + os.environ.get('LD_LIBRARY_PATH', '')",
        "os.environ['USE_TF'] = '0'  # transformers must not import Colab's TensorFlow (protobuf clash)",
    ),
    md(
        "## 2. Hugging Face login",
        "Some models (AI4Bharat) are free but **gated**: open each model page while logged in and click *Agree*,",
        "then give Colab a *read* token: key icon (Secrets) → add a secret named `HF_TOKEN` → turn on notebook access.",
        "(Outside Colab the cell asks for the token instead.) Never commit a token.",
    ),
    code(
        "import os",
        "try:",
        "    from google.colab import userdata",
        "    os.environ['HF_TOKEN'] = userdata.get('HF_TOKEN')",
        "except Exception:",
        "    from huggingface_hub import notebook_login",
        "    notebook_login()",
        "from huggingface_hub import whoami",
        "print('Hugging Face user:', whoami()['name'])",
    ),
    md(
        "## 3. Test data: FLEURS (CC-BY-4.0) Hindi and English",
        "Read speech baseline (not phone calls). The benchmark also simulates phone lines and noise.",
    ),
    code(
        "!pip -q install huggingface_hub",
        "!python scripts/prepare_fleurs.py --out data/fleurs --per-language 100",
    ),
]

DOWNLOAD = [
    md(
        "## Download results",
        "Download `results.zip`, then in the dashboard open **ASR Models** / **TTS Models** → *Import benchmark report*",
        "and upload each `*.json` (not the `.details.jsonl`, which stays with you).",
    ),
    code(
        "!cd results && zip -q -r ../results.zip . && cd .. && ls -la results",
        "try:\n    from google.colab import files\n    files.download('results.zip')\nexcept ImportError:\n"
        "    print('Kaggle: find results.zip in the Output panel')",
    ),
]

ASR = {
    "nbformat": 4,
    "nbformat_minor": 5,
    "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3"}, "accelerator": "GPU"},
    "cells": [
        md(
            "# NDR Voice AI: speech-to-text benchmark (Hindi, English, Hinglish)",
            "Measures **WER/CER** (lower is better), **real-time factor** and **memory** for open models on clean,",
            "telephone (8 kHz) and noisy versions of the same audio. Nothing here costs money.",
            "Models: Whisper small / large-v3-turbo (MIT), IndicConformer 600M (MIT, gated), IndicWhisper baseline.",
        ),
        *SETUP,
        md("## 4. Run benchmarks", "Each cell is independent; skip any model you don't want."),
        code(
            "CONDS = 'clean,telephone,noisy_snr10,telephone_snr10'",
            "!pip -q install faster-whisper",
            "!python -m app.lab.bench asr --engine faster-whisper --model Systran/faster-whisper-small \\",
            "    --manifest data/fleurs/manifest.jsonl --conditions $CONDS --out results/asr_whisper_small.json",
        ),
        code(
            "!python -m app.lab.bench asr --engine faster-whisper --model deepdml/faster-whisper-large-v3-turbo-ct2 \\",
            "    --manifest data/fleurs/manifest.jsonl --conditions $CONDS --out results/asr_whisper_turbo.json",
        ),
        md("IndicConformer needs AI4Bharat's NeMo build (see the model card). Installation takes ~10 minutes."),
        code(
            "!pip -q install 'nemo_toolkit[asr]' || echo 'Follow the install steps on the model card if this fails'",
            "!python -m app.lab.bench asr --engine nemo-indicconformer --model ai4bharat/indic-conformer-600m-multilingual \\",
            "    --manifest data/fleurs/manifest.jsonl --conditions $CONDS --out results/asr_indicconformer.json",
        ),
        *DOWNLOAD,
    ],
}

TTS = {
    "nbformat": 4,
    "nbformat_minor": 5,
    "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3"}, "accelerator": "GPU"},
    "cells": [
        md(
            "# NDR Voice AI: text-to-speech benchmark",
            "Measures **speed** (real-time factor, time to first audio) and **intelligibility** (a speech-to-text",
            "model listens to the generated audio; lower CER = clearer), on clean and phone-line playback.",
            "Naturalness needs people: `listening_test.csv` + the generated WAVs are for a native-speaker panel.",
            "Uses the synthetic NDR sentences (no personal data).",
        ),
        *SETUP[:4],
        md("## 3. Run benchmarks"),
        code(
            "!pip -q install faster-whisper git+https://github.com/huggingface/parler-tts.git",
            "# parler-tts pulls an old protobuf; the tokenizer needs a newer one (tested on Colab 2026-12-23)",
            "!pip -q install -U 'protobuf>=5.29'",
            "!python -m app.lab.bench tts --engine indic-parler-tts --model ai4bharat/indic-parler-tts \\",
            "    --manifest datasets/synthetic/nlu_ndr_v2.jsonl --limit 60 \\",
            "    --judge-engine faster-whisper --judge-model deepdml/faster-whisper-large-v3-turbo-ct2 \\",
            "    --out results/tts_indic_parler.json",
        ),
        md(
            "### Maya 2 Native (needs >= 12 GB VRAM)",
            "A free T4 has 15 GB, which may just fit one stream. Start Maya's local server as described on",
            "https://huggingface.co/maya-research/maya2-native, then run the cell below. The adapter is",
            "**unverified**: if the request format differs from the card, adjust `Maya2Native` in",
            "`backend/app/lab/bench/engines.py` and re-run.",
        ),
        code(
            "!python -m app.lab.bench tts --engine maya2-native --manifest datasets/synthetic/nlu_ndr_v2.jsonl \\",
            "    --limit 60 --option server_url=ws://127.0.0.1:8000/v1/tts/stream \\",
            "    --judge-engine faster-whisper --judge-model deepdml/faster-whisper-large-v3-turbo-ct2 \\",
            "    --out results/tts_maya2.json",
        ),
        *DOWNLOAD,
    ],
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, nb in (("asr_benchmark.ipynb", ASR), ("tts_benchmark.ipynb", TTS)):
        (OUT / name).write_text(json.dumps(nb, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
