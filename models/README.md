# Model Weights Directory

Model weights are **not** committed to Git (see `.gitignore` and `docs/MODEL_LICENSES.md`).

Use the project virtual environment to download and verify SHA-256 checksums:

```powershell
cd backend
.\.venv\Scripts\python.exe ..\scripts\download_models.py
```

Directory layout:
- `models/detection/` — `ogkalu/comic-text-and-bubble-detector` ONNX weights (`Apache-2.0`)
- `models/ocr/` — `mayocream/manga-ocr-onnx` (`kha-white/manga-ocr-base`, `Apache-2.0`)
- `models/inpainting/` — reserved for M3

