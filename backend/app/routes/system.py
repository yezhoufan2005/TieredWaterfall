"""系统接口：健康检查、功能开关、标准目录、评估摘要、工作簿预览与业务倾向状态"""

import os
from pathlib import Path
from struct import error as StructError
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from fastapi import APIRouter, HTTPException, Request, UploadFile
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel
from xlrd import XLRDError
from xlrd.compdoc import CompDocError

from .. import __version__
from ..catalog import Catalog
from ..evaluation import EvaluationState, load_evaluation
from ..features import Features, load_features
from ..workbooks import MAX_BYTES, Preview, preview_excel

router = APIRouter()


class VersionInfo(BaseModel):
    version: str


class TendencyStatus(BaseModel):
    available: bool
    version: str = ""
    fields: int = 0
    terms: int = 0
    grades: int = 0
    # 未加载的原因，如未推导或与当前目录版本不符
    issue: str = ""


@router.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/version")
def version() -> VersionInfo:
    """应用版本，与 pyproject.toml 和发布标签保持一致"""
    return VersionInfo(version=__version__)


@router.get("/api/features")
def features() -> Features:
    return load_features()


@router.get("/api/catalog")
def catalog(request: Request) -> Catalog:
    """当前内置或本地标准目录，供标准与规则中心和首页展示使用"""
    return request.app.state.catalog


@router.get("/api/evaluation")
def evaluation() -> EvaluationState:
    """本地评估脚本输出的摘要，供模型与评估中心和首页展示使用"""
    folder = Path(os.environ.get("TW_EVALUATION_DIR", ".local/evaluation/reports"))
    return load_evaluation(folder)


@router.post("/api/preview")
def preview(file: UploadFile) -> Preview:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".xls", ".xlsx"}:
        raise HTTPException(415, "仅支持 XLS 和 XLSX")
    content = file.file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "文件超过 5 MB")
    try:
        return preview_excel(content, suffix)
    except (
        InvalidFileException,
        XLRDError,
        CompDocError,
        BadZipFile,
        KeyError,
        IndexError,
        StructError,
        ParseError,
        OSError,
        RuntimeError,
    ) as exc:
        raise HTTPException(422, "工作簿损坏、加密或格式不正确") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/tendencies")
def tendency_status(request: Request) -> TendencyStatus:
    tendencies = request.app.state.tendencies
    if tendencies is None:
        return TendencyStatus(available=False, issue=request.app.state.tendency_issue)
    return TendencyStatus(
        available=True,
        version=tendencies.version,
        fields=len(tendencies.fields),
        terms=len(tendencies.terms),
        grades=len(tendencies.grades),
    )
