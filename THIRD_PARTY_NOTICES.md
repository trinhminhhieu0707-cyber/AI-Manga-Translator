# Third-Party Notices

This project (**AI Comic Translator**) is licensed under the **GNU General Public License v3.0 (GPL-3.0)**.
See [`LICENSE`](./LICENSE) for the full license text and [`docs/MODEL_LICENSES.md`](./docs/MODEL_LICENSES.md) for detailed license, dataset, and redistribution notes on AI models and fonts.

---

## 1. AI Models (Downloaded Separately by User — Not Bundled in Repository)

1. **`ogkalu/comic-text-and-bubble-detector`** (ONNX)
   - Source: https://huggingface.co/ogkalu/comic-text-and-bubble-detector
   - License: **Apache License 2.0**
   - Architecture: RT-DETR-v2 (`r50vd`)

2. **`kha-white/manga-ocr-base`** and **`mayocream/manga-ocr-onnx`**
   - Source (upstream PyTorch): https://huggingface.co/kha-white/manga-ocr-base / https://github.com/kha-white/manga-ocr
   - Source (ONNX export): https://huggingface.co/mayocream/manga-ocr-onnx
   - License: **Apache License 2.0**
   - Note: Upstream model card tags `Manga109-s` (`hal-utokyo/Manga109-s`), which prohibits dataset redistribution; weights are downloaded directly by the user via `scripts/download_models.py` and are not bundled in this repository.

---

## 2. Fonts (Sample & Test Asset Generation)

1. **Noto Sans JP** (`assets/fonts/NotoSansJP.ttf`)
   - Source: https://github.com/google/fonts/tree/main/ofl/notosansjp
   - License: **SIL Open Font License 1.1** (see [`assets/fonts/OFL.txt`](./assets/fonts/OFL.txt))

---

## 3. Core Backend Python Dependencies (Declared in `backend/pyproject.toml`)

- **FastAPI** — MIT License
- **Uvicorn** — BSD-3-Clause License
- **SQLAlchemy** — MIT License
- **Alembic** — MIT License
- **Pydantic / Pydantic-Settings** — MIT License
- **Pillow** — HPND (Historical Permission Notice and Disclaimer) / MIT-CMU
- **NumPy** — BSD-3-Clause License
- **ONNX Runtime (`onnxruntime`)** — MIT License
- **Hugging Face `tokenizers` / `huggingface-hub`** — Apache License 2.0
- **OpenCV (`opencv-python-headless`)** — Apache License 2.0 / BSD-3-Clause (binary wheels may bundle LGPL components per PyPI notice)
- **psutil** — BSD-3-Clause License

### Optional Evaluation / Test Dependencies (`[project.optional-dependencies]`: `dev`, `eval`)
- **pytest / pytest-asyncio / httpx** — MIT / Apache-2.0 / BSD-3-Clause
- **PyTorch (`torch`)** — BSD-3-Clause License
- **Hugging Face `transformers`** — Apache License 2.0
- **jaconv** — MIT License
- **fugashi** — MIT License (wraps MeCab under BSD/LGPL/GPL tri-license)
- **unidic-lite** — MIT / WTFPL (packaging code); UniDic 2.1.2 dictionary data under BSD License

*(Note: `ultralytics` (AGPL-3.0) is intentionally excluded from this project.)*

---

## 4. Core Frontend Dependencies (Declared in `frontend/package.json`)

- **React / React DOM / React Router** — MIT License
- **Vite / TypeScript / Tailwind CSS / Zustand / TanStack Query / Lucide Icons** — MIT / Apache-2.0
- **@fontsource/be-vietnam-pro / @fontsource/shantell-sans** — SIL Open Font License 1.1 (fonts) & MIT (Fontsource packaging)

