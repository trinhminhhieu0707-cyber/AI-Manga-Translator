from typing import Any, Dict, List
from pydantic import BaseModel, Field


class ProviderInfoResponse(BaseModel):
    provider_type: str
    name: str
    version: str
    capabilities: List[str]
    supported_languages: List[str]
    requires_gpu: bool
    license: str
    status: str
    healthy: bool
    model_downloaded: bool
    loaded: bool
    message: str
    details: Dict[str, Any] = {}


class ProvidersListResponse(BaseModel):
    providers: List[ProviderInfoResponse]
    default_detection_provider: str
    default_ocr_provider_ja: str
    default_inpainting_provider: str = "opencv_inpaint"
    default_source_language: str = "ja"
    implemented_ocr_languages: List[str] = Field(default_factory=list)
    models_root: str
    worker_online: bool = False
    active_workers: int = 0
    worker_command: str = "cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker"
    download_command: str = "backend\\.venv\\Scripts\\python.exe scripts\\download_models.py"

