"""PDF embedded image extractor storing curated assets cleanly in per-document asset folders."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("Hyperflow.RAG.PdfAssets")


def extract_pdf_images(
    pdf_blob: bytes,
    out_dir: Path,
    *,
    min_dim: int = 24,
    max_images: int = 120,
    url_prefix: str = "",
) -> List[Dict[str, Any]]:
    """Extract unique embedded images from PDF bytes into `out_dir` cleanly.

    Skips tiny mask/spacer pixels (`< min_dim`), deduplicates via SHA-256 content hash,
    converts CMYK/alpha images to clean RGB PNGs via PyMuPDF + Pillow, and writes `manifest.json`.
    """
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest: List[Dict[str, Any]] = []
    seen_hashes: set[str] = set()

    try:
        import fitz  # PyMuPDF
    except Exception as exc:
        logger.warning("PyMuPDF (fitz) unavailable; skipping PDF image extraction: %s", exc)
        return []

    try:
        doc = fitz.open(stream=pdf_blob, filetype="pdf")
    except Exception as exc:
        logger.warning("Failed opening PDF stream for image extraction: %s", exc)
        return []

    try:
        idx = 0
        for page_no in range(len(doc)):
            if len(manifest) >= max_images:
                break
            page = doc[page_no]
            images = page.get_images(full=True) or []
            for img_info in images:
                if len(manifest) >= max_images:
                    break
                xref = int(img_info[0])
                try:
                    base = doc.extract_image(xref)
                except Exception:
                    continue
                if not base or not base.get("image"):
                    continue
                width = int(base.get("width") or 0)
                height = int(base.get("height") or 0)
                if width < min_dim or height < min_dim:
                    continue

                raw_bytes = bytes(base["image"])
                digest = hashlib.sha256(raw_bytes).hexdigest()
                if digest in seen_hashes:
                    continue
                seen_hashes.add(digest)

                ext = str(base.get("ext") or "png").lower()
                if ext not in ("png", "jpg", "jpeg", "webp"):
                    ext = "png"
                # Re-encode non-standard CMYK / weird colorspaces to clean RGB PNG if needed
                final_bytes = raw_bytes
                if base.get("cs-name", "").lower().startswith("devicecmyk") or ext == "png":
                    try:
                        import io
                        from PIL import Image

                        im = Image.open(io.BytesIO(raw_bytes))
                        if im.mode not in ("RGB", "RGBA"):
                            im = im.convert("RGB")
                        buf = io.BytesIO()
                        im.save(buf, format="PNG")
                        final_bytes = buf.getvalue()
                        ext = "png"
                    except Exception:
                        pass

                idx += 1
                fname = f"page_{page_no + 1:03d}_img_{idx:03d}.{ext}"
                target = out_dir / fname
                target.write_bytes(final_bytes)
                rec: Dict[str, Any] = {
                    "id": f"ast_{digest[:12]}",
                    "index": idx,
                    "page_number": page_no + 1,
                    "filename": fname,
                    "width": width,
                    "height": height,
                    "size_bytes": len(final_bytes),
                    "mime_type": f"image/{'jpeg' if ext == 'jpg' else ext}",
                    "sha256": digest,
                }
                if url_prefix:
                    rec["url"] = f"{url_prefix.rstrip('/')}/{fname}"
                manifest.append(rec)
    finally:
        try:
            doc.close()
        except Exception:
            pass

    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return manifest


def load_assets_manifest(assets_dir: Path, *, url_prefix: str = "") -> List[Dict[str, Any]]:
    assets_dir = Path(assets_dir)
    mp = assets_dir / "manifest.json"
    if not mp.is_file():
        return []
    try:
        items = json.loads(mp.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return []
        for it in items:
            if isinstance(it, dict) and it.get("filename") and url_prefix:
                it["url"] = f"{url_prefix.rstrip('/')}/{it['filename']}"
        return items
    except Exception:
        return []


def safe_asset_file(assets_dir: Path, filename: str) -> Optional[Path]:
    clean = Path(filename.replace("\\", "/")).name
    if not clean or clean != filename or clean == "manifest.json":
        return None
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", clean):
        return None
    p = (Path(assets_dir).resolve() / clean).resolve()
    if Path(assets_dir).resolve() not in p.parents:
        return None
    return p if p.is_file() else None


def copy_assets_dir(src_dir: Path, dst_dir: Path) -> List[Dict[str, Any]]:
    src = Path(src_dir)
    dst = Path(dst_dir)
    if not src.is_dir():
        return []
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.is_file():
            shutil.copy2(str(item), str(dst / item.name))
    return load_assets_manifest(dst)
