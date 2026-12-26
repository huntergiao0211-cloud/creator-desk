"""Validated local CSV uploads and batch rollback."""
import json
from pathlib import PurePosixPath

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from app.auth.security import require_roles
from app.auth.service import resolve_db_path
from app.csv_validation import MAX_BYTES, csv_download, validate_csv
from app.models.import_batch import BatchStore
from app.models.user import UserStore
from app.video_channels import VideoChannelsCSVAdapter
from app.xiaohongshu import XiaohongshuCSVAdapter

router = APIRouter(prefix="/import", tags=["imports"])
importer = require_roles("admin", "operator")
reader = require_roles("admin", "operator", "viewer")
PLATFORMS = {"video-channels": "video_channels", "video_channels": "video_channels", "xiaohongshu": "xiaohongshu"}


def platform_for(name):
    if name not in PLATFORMS:
        raise HTTPException(404, "\u672a\u77e5\u5e73\u53f0")
    return PLATFORMS[name]


def adapter_for(platform, column_mapping):
    try:
        mapping = json.loads(column_mapping) if column_mapping else None
        if mapping is not None and not isinstance(mapping, dict):
            raise ValueError()
        return XiaohongshuCSVAdapter(mapping) if platform == "xiaohongshu" else VideoChannelsCSVAdapter()
    except (ValueError, TypeError):
        raise HTTPException(400, "\u5217\u540d\u6620\u5c04\u5fc5\u987b\u662f\u6807\u51c6\u5b57\u6bb5\u5230\u5217\u540d\u6570\u7ec4\u7684 JSON \u5bf9\u8c61")


async def preflight(file, platform, column_mapping):
    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(400, "\u53ea\u63a5\u53d7 .csv \u6587\u4ef6")
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "\u6587\u4ef6\u5927\u5c0f\u4e0d\u80fd\u8d85\u8fc7 10MB")
    adapter = adapter_for(platform, column_mapping)
    aliases = adapter.column_mapping if platform == "xiaohongshu" else adapter.aliases
    try:
        validation, clean_csv = validate_csv(data, aliases)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return adapter, validation, clean_csv


def download(rows, filename):
    return Response(
        csv_download(rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


@router.get("/templates/{filename}")
def template(filename: str, user=reader):
    if filename not in ("video_channels.csv", "xiaohongshu.csv"):
        raise HTTPException(404, "\u6a21\u677f\u4e0d\u5b58\u5728")
    views = "\u9605\u8bfb\u91cf" if filename == "xiaohongshu.csv" else "\u64ad\u653e\u91cf"
    return download(
        [["\u6807\u9898", "\u53d1\u5e03\u65f6\u95f4", views, "\u70b9\u8d5e\u6570", "\u8bc4\u8bba\u6570", "\u5206\u4eab\u6570"],
         ["\u793a\u4f8b\u4f5c\u54c1\uff08\u5bfc\u5165\u524d\u8bf7\u66ff\u6362\uff09", "2026-01-01 12:00:00", 1200, 30, 5, 2]],
        filename,
    )


@router.get("/history")
def history(user=reader):
    return BatchStore(resolve_db_path()).history(user)


@router.post("/batches/{batch_id}/rollback")
def rollback(batch_id: str, request: Request, user=reader):
    ip = request.client.host if request.client else None
    if user is None:
        raise HTTPException(401, "login required")
    try:
        return BatchStore(resolve_db_path()).rollback(batch_id, user, ip)
    except HTTPException as exc:
        UserStore(resolve_db_path()).audit(user.id, "import_rollback", batch_id, f"rejected:{exc.status_code}", ip)
        raise


@router.post("/{platform}/validate")
async def validate(platform: str, file: UploadFile = File(...), column_mapping: str | None = Form(None), user=importer):
    _, result, _ = await preflight(file, platform_for(platform), column_mapping)
    return result


@router.post("/{platform}/errors.csv")
async def error_report(platform: str, file: UploadFile = File(...), column_mapping: str | None = Form(None), user=importer):
    _, result, _ = await preflight(file, platform_for(platform), column_mapping)
    return download(
        [["\u884c\u53f7", "\u5217\u540d", "\u539f\u56e0"]] + [[e["row"], e["column"], e["reason"]] for e in result["errors"]],
        "import-errors.csv",
    )


@router.post("/{platform}")
async def import_csv(
    platform: str,
    request: Request,
    file: UploadFile = File(...),
    column_mapping: str | None = Form(None),
    skip_errors: bool = Form(False),
    user=importer,
):
    platform = platform_for(platform)
    ip = request.client.host if request.client else None
    try:
        adapter, result, clean_csv = await preflight(file, platform, column_mapping)
    except HTTPException as exc:
        UserStore(resolve_db_path()).audit(user.id, "import_csv", platform, f"rejected:{exc.status_code}", ip)
        raise
    if (result["errors"] and not skip_errors) or result["valid"] == 0:
        UserStore(resolve_db_path()).audit(user.id, "import_csv", platform, "validation_failed", ip)
        return JSONResponse(
            status_code=422,
            content={
                **result,
                "imported": 0,
                "skipped": result["total"] - result["valid"],
                "warnings": ["\u6821\u9a8c\u672a\u901a\u8fc7\uff0c\u672a\u5199\u5165\u6570\u636e"],
                "import_batch_id": None,
            },
        )
    # Always parse the preflight-filtered CSV; skip_errors means only valid
    # rows continue to storage, never the original invalid rows.
    try:
        metrics = adapter.parse(clean_csv)
    except Exception:
        UserStore(resolve_db_path()).audit(user.id, "import_csv", platform, "failure:parse", ip)
        raise HTTPException(400, "CSV parsing failed; check the validation report")
    if len(metrics) != result["valid"]:
        UserStore(resolve_db_path()).audit(user.id, "import_csv", platform, "failure:row_count_mismatch", ip)
        raise HTTPException(400, "\u89e3\u6790\u7ed3\u679c\u4e0e\u6821\u9a8c\u7ed3\u679c\u4e0d\u4e00\u81f4\uff0c\u672a\u5199\u5165\u6570\u636e")
    filename = PurePosixPath((file.filename or "upload.csv").replace("\\", "/")).name[:200]
    try:
        batch_id = BatchStore(resolve_db_path()).commit(platform, filename, metrics, result, adapter.warnings, user, ip)
    except Exception:
        # If the DB itself is unavailable, the HTTP failure is the monitoring signal.
        try:
            UserStore(resolve_db_path()).audit(user.id, "import_csv", platform, "failure:persistence", ip)
        except Exception:
            pass
        raise HTTPException(503, "Import storage unavailable; contact the administrator")
    return {
        **result,
        "imported": len(metrics),
        "skipped": result["total"] - result["valid"],
        "warnings": adapter.warnings,
        "import_batch_id": batch_id,
    }

