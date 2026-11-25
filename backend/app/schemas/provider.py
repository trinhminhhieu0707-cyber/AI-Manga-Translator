from typing import Any, Dict, List
from pydantic import BaseModel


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
    models_root: str
    download_command: str = "backend\\.venv\\Scripts\\python.exe scripts\\download_models.py"

