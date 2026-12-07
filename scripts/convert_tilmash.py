"""Turn the downloaded Tilmash model into the small 8-bit copy that app/translate.py uses.

    python scripts/convert_tilmash.py <folder with the Tilmash files> [output folder]

Tilmash is the Kazakh-Russian-English-Turkish translation model of ISSAI (Nazarbayev
University), https://huggingface.co/issai/tilmash. Download its files there by hand (the
page asks you to accept ISSAI's conditions first): config.json, pytorch_model.bin (5.5 GB),
tokenizer.json, tokenizer_config.json, special_tokens_map.json.

This step needs its own libraries, only once and only on the computer that converts:
    pip install -r requirements-convert.txt
The result (about 1.4 GB) goes to models/tilmash-ct2 unless another folder is given; copy
that folder to the other computers instead of converting again.

The model is loaded in float16 so that a laptop with 8 GB of memory can convert it, and the
weights are read with torch's safe loader (tensors only, no other Python objects).
"""

import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = PROJECT / "models" / "tilmash-ct2"
TOKENIZER_FILES = ["tokenizer.json", "tokenizer_config.json", "special_tokens_map.json"]
NEEDED = ["config.json", "pytorch_model.bin", *TOKENIZER_FILES]


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    source = Path(sys.argv[1]).expanduser().resolve()
    output = Path(sys.argv[2]).expanduser().resolve() if len(sys.argv) > 2 else DEFAULT_OUTPUT
    missing = [name for name in NEEDED if not (source / name).is_file()]
    if missing:
        sys.exit(f"These files are missing in {source}: {', '.join(missing)}")

    import ctranslate2   # imported here: the site itself does not need the conversion libraries
    import torch

    major, minor = (int(part) for part in torch.__version__.split(".")[:2])
    if (major, minor) < (2, 6):
        sys.exit("torch 2.6 or newer is needed: older versions load .bin files unsafely.")

    print(f"Converting {source} -> {output} (int8). This takes a few minutes.")
    converter = ctranslate2.converters.TransformersConverter(
        str(source), copy_files=TOKENIZER_FILES, load_as_float16=True, low_cpu_mem_usage=True)
    converter.convert(str(output), quantization="int8", force=True)
    size = sum(path.stat().st_size for path in output.rglob("*") if path.is_file())
    print(f"Done: {output} ({size / 1024 ** 3:.2f} GB)")


if __name__ == "__main__":
    main()
