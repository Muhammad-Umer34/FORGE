# D:\FYP\FORGE-1\agents\content_merge\injector.py
"""
"Update my site" (D-260): the owner's business details go into the site's pages by code, never through a model.

1. Images become /uploads/<field>-<id>.<ext> files; every value that names an uploaded image gets its path.
2. The site is compiled again with the details (compile_site looks them up by the same content keys as the samples,
   so every section and custom part's props pick them up); the model-written parts are kept as they are; the
   stock photos stay the same (same business type and seed as the first build).
3. The pages and images go into the running preview, the pages into the file store.
4. The integration checks (I1-I12) run on the whole site, and the production build when asked. The details are only
   data, so a failure here is a FORGE bug.
"""
import json
import re
from typing import Callable

from agents.state import BuildPlan

EXTENSION = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


def upload_paths(assets: dict[str, tuple[str, str, bytes | str]]) -> tuple[dict[str, str], dict[str, bytes]]:
    """({image id: public path}, {site file path: bytes}) for the owner's images. `assets`: id -> (key, mime, bytes
    or the picture's Storage link). A link is used as it is (D-270); bytes become a file under public/uploads/."""
    paths, files = {}, {}
    for image_id, (key, mime, data) in assets.items():
        if isinstance(data, str):
            paths[image_id] = data
            continue
        name = f"{re.sub(r'[^a-z0-9]+', '-', key.lower()).strip('-')}-{image_id[:8]}.{EXTENSION.get(mime, 'img')}"
        paths[image_id], files[f"public/uploads/{name}"] = f"/uploads/{name}", data
    return paths, files


def resolve(value, paths: dict[str, str]):
    """The details with every uploaded image's id replaced by its public path (ids are uuids, so no text clashes)."""
    if isinstance(value, dict):
        return {k: resolve(v, paths) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, paths) for v in value]
    return paths.get(value, value) if isinstance(value, str) else value


def kept_parts(plan: BuildPlan, business_type: str | None, request_id: str, model_files: dict[str, str]) -> dict:
    """The model-written parts that passed the first build's gate (their files are in the store), so the new pages
    import them again instead of their fallback sections."""
    from agents.frontend_generator.compiler import Site
    from agents.frontend_generator.custom_writer import parts_to_write
    parts = parts_to_write(plan, Site(plan, business_type, request_id))
    return {p.section_id: {"module": p.module, "export_name": p.export_name}
            for p in parts if any(path.startswith(p.folder) for path in model_files)}


def merge_business_facts_into_artifacts(plan: BuildPlan, request_id: str, business_type: str | None, values: dict,
                                        assets: dict[str, tuple[str, str, bytes]], model_files: dict[str, str],
                                        progress: Callable[[str], None] = lambda m: None,
                                        build: bool = True) -> dict:
    from agents import build_worker, preview
    from agents.content_merge.form_handler import filled
    from agents.file_store import active_store
    from agents.frontend_generator.compiler import compile_site
    from agents.integration.checks import failures, run_checks

    paths, images = upload_paths(assets)
    details = resolve(values, paths)
    progress("Putting your details into the pages")
    pages = compile_site(plan, business_type, request_id, kept_parts(plan, business_type, request_id, model_files),
                         details)
    live = preview.get(request_id)
    if live:
        live.write({**pages, **images})
        progress("Live preview updated")
    store = active_store()
    store.put(request_id, pages, "code")
    from agents.integration.join import ENV_EXAMPLE      # sites built before the Integration Agent lack it
    site = {".env.example": ENV_EXAMPLE, **store.read(request_id), **pages}
    checks = run_checks(site, plan, set(model_files))
    bad = failures(checks)
    progress(f"{len(checks) - len(bad)}/{len(checks)} links checked")
    result = {"ok": not bad, "checks": len(checks), "failed": [c.message for c in bad[:3]], "built": None,
              "images": len(paths)}
    if build and not bad:
        # no model-written code: the template is known to build, so the type check is enough (D-404)
        only_types = not model_files
        progress("Checking the site: type check" if only_types else "Checking the site: type check, then a production build")
        built = build_worker.build({**site, **images}, build_id=f"details-{request_id[-12:]}", typecheck_only=only_types,
                                   cache=request_id)
        result["built"] = built.ok
        result["ok"] = built.ok
        progress(("Type check passed" if only_types else "Production build passed") if built.ok else "The site did not build. This is a FORGE bug, not yours.")
    from agents.backend_generator.site_lists import owner_fields
    done, total = filled(owner_fields(plan), details)
    result.update(required_filled=done, required_total=total,
                  sample_banner=json.loads(pages["content/site.json"])["sample_content"])
    return result
