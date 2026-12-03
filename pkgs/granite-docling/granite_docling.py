"""granite-docling: PDF pages or page images to DocLang with Granite Docling V2.

The reference runtime for the DocLang academic OCR trial (Tom, 2026-12-03):
Hugging Face Transformers on the gfx1151 ROCm PyTorch build, greedy decoding,
the model card's recipe (pypdfium2 at 144 DPI, the bare `<doclang>` prompt,
special tokens kept). It reads the borrowed catalog snapshot, never the Hub.

Outputs go to --out only, one directory per source:
  <out>/<source sha256>/<page:06d>.dclg   the model's DocLang, verbatim (master)
  <out>/<source sha256>/<page:06d>.md     derived by docling-core's deserializer
  <out>/<source sha256>/<page:06d>.json   the derived DoclingDocument
  <out>/receipts.jsonl                    one line per page: timings, tokens,
                                          finish reason, validation result
Source PDFs are read into memory once and never opened for writing.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import sys
import time
import warnings
from pathlib import Path

DEFAULT_MODEL = "/var/lib/local-models/granite-docling-v2-2b-bf16"
DEFAULT_PROMPT = "<doclang>"
DEFAULT_DPI = 144
EOS = "<|end_of_text|>"


def log(message: str) -> None:
    stamp = dt.datetime.now().strftime("%H:%M:%S")
    print(f"granite-docling {stamp} {message}", file=sys.stderr, flush=True)


def parse_pages(spec: str | None, count: int) -> list[int]:
    """1-based page numbers from '1-3,7' (all pages when spec is empty)."""
    if not spec:
        return list(range(1, count + 1))
    pages: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            low, high = part.split("-", 1)
            first, last = int(low), int(high) if high else count
            pages.extend(range(first, last + 1))
        else:
            pages.append(int(part))
    bad = [p for p in pages if p < 1 or p > count]
    if bad:
        raise SystemExit(f"granite-docling: pages {bad} are outside 1..{count}")
    return pages


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_job_list(path: str) -> list[tuple[str, str | None]]:
    """A --jobs file: one PDF per line, optionally a TAB and its pages ('3-5,9')."""
    entries = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        pdf, _, pages = line.partition("\t")
        entries.append((pdf, pages.strip() or None))
    return entries


def collect_jobs(args: argparse.Namespace) -> list[dict]:
    """Every (source, page) to convert. PDF bytes are read to hash and count
    pages, then dropped; render() reads them again one document at a time."""
    import pypdfium2 as pdfium

    sources = [(pdf, args.pages) for pdf in args.pdf or []]
    if args.jobs:
        sources += read_job_list(args.jobs)
    jobs: list[dict] = []
    for pdf, spec in sources:
        path = Path(pdf).resolve()
        try:
            data = path.read_bytes()  # read only; the file is never opened for writing
            document = pdfium.PdfDocument(data)
            count = len(document)
            document.close()
        except Exception as error:
            log(f"SKIPPING unreadable PDF {path}: {type(error).__name__}: {error}")
            jobs.append({"kind": "unreadable", "path": str(path), "error": f"{type(error).__name__}: {error}"})
            continue
        source = sha256_bytes(data)
        del data
        for page in parse_pages(spec, count):
            jobs.append({"kind": "pdf", "path": str(path), "sha256": source, "page": page})
    for image in args.image or []:
        path = Path(image).resolve()
        data = path.read_bytes()
        jobs.append(
            {
                "kind": "image",
                "path": str(path),
                "sha256": sha256_bytes(data),
                "page": 1,
                "data": data,
            }
        )
    return jobs


class Renderer:
    """Renders job pages, holding one open PDF (in memory) at a time."""

    def __init__(self, dpi: int) -> None:
        self.dpi = dpi
        self.path: str | None = None
        self.document = None

    def _open(self, job: dict):
        import pypdfium2 as pdfium

        if self.path == job["path"]:
            return self.document
        if self.document is not None:
            self.document.close()
        data = Path(job["path"]).read_bytes()
        if sha256_bytes(data) != job["sha256"]:
            raise RuntimeError(f"{job['path']} changed since it was hashed")
        self.document = pdfium.PdfDocument(data)
        self.path = job["path"]
        return self.document

    def __call__(self, job: dict):
        from PIL import Image

        if job["kind"] == "pdf":
            page = self._open(job)[job["page"] - 1]
            image = page.render(scale=self.dpi / 72.0).to_pil().convert("RGB")
            page.close()
            return image
        return Image.open(io.BytesIO(job["data"])).convert("RGB")


def thermal() -> dict:
    """GPU and CPU temperature and GPU power from hwmon, for long runs."""
    readings = {}
    for hwmon in Path("/sys/class/hwmon").glob("hwmon*"):
        try:
            name = (hwmon / "name").read_text().strip()
            if name == "amdgpu":
                readings["gpu_c"] = int((hwmon / "temp1_input").read_text()) / 1000
                power = hwmon / "power1_average"
                if not power.exists():
                    power = hwmon / "power1_input"
                if power.exists():
                    readings["gpu_w"] = int(power.read_text()) / 1e6
            elif name == "k10temp":
                readings["cpu_c"] = int((hwmon / "temp1_input").read_text()) / 1000
        except (OSError, ValueError):
            continue
    return readings


def guard_output(out: Path, jobs: list[dict]) -> None:
    """Refuse an output directory at or below a source's own directory."""
    for job in jobs:
        parent = Path(job["path"]).parent
        if out == parent or parent in out.parents:
            raise SystemExit(
                f"granite-docling: REFUSING --out {out}: it is inside the source directory {parent}"
            )


def load_model(model_dir: str, device: str, attn: str):
    import torch
    from transformers import AutoModelForImageTextToText, AutoProcessor

    processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
    processor.tokenizer.padding_side = "left"
    # No device_map: that path wants accelerate, which this closure leaves out.
    model = AutoModelForImageTextToText.from_pretrained(
        model_dir,
        dtype=torch.bfloat16,
        attn_implementation=attn,
        local_files_only=True,
    )
    model.to(device)
    model.eval()
    return processor, model


class FirstToken:
    """A stopping criterion that never stops: it timestamps the first decode step."""

    def __init__(self) -> None:
        self.at: float | None = None

    def __call__(self, input_ids, scores, **kwargs):
        import torch

        if self.at is None:
            if torch.cuda.is_available():
                torch.cuda.synchronize()
            self.at = time.perf_counter()
        return torch.zeros(input_ids.shape[0], dtype=torch.bool, device=input_ids.device)


def prepare(processor, images, prompt: str, device, fine_route: bool | None):
    import torch

    conversations = [
        [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": prompt}]}]
        for _ in images
    ]
    texts = [
        processor.apply_chat_template(c, add_generation_prompt=True, tokenize=False)
        for c in conversations
    ]
    kwargs = {}
    if fine_route is not None:
        kwargs["fine_route"] = fine_route
    inputs = processor(
        images=[[image] for image in images],
        text=texts,
        return_tensors="pt",
        padding=True,
        **kwargs,
    )
    return inputs.to(device, dtype=torch.bfloat16)


def generate_batch(processor, model, images, prompt, max_new_tokens, fine_route):
    import torch
    from transformers import StoppingCriteriaList

    device = model.device
    t0 = time.perf_counter()
    inputs = prepare(processor, images, prompt, device, fine_route)
    if torch.cuda.is_available():
        torch.cuda.synchronize()
    t_prepared = time.perf_counter()
    first = FirstToken()
    with torch.inference_mode():
        output = model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=False,
            stopping_criteria=StoppingCriteriaList([first]),
        )
    if torch.cuda.is_available():
        torch.cuda.synchronize()
    t_done = time.perf_counter()

    tokenizer = processor.tokenizer
    eos_id = tokenizer.convert_tokens_to_ids(EOS)
    pad_id = tokenizer.pad_token_id
    image_id = model.config.image_token_id
    prompt_len = inputs["input_ids"].shape[1]
    results = []
    for row in range(output.shape[0]):
        generated = output[row, prompt_len:].tolist()
        finish = "length"
        if eos_id in generated:
            generated = generated[: generated.index(eos_id)]
            finish = "eos"
        while generated and generated[-1] == pad_id:
            generated.pop()
        text = tokenizer.decode(generated, skip_special_tokens=False)
        mask = inputs["attention_mask"][row]
        ids = inputs["input_ids"][row][mask.bool()]
        results.append(
            {
                "text": text,
                "finish": finish,
                "prompt_tokens": int(ids.numel()),
                "image_tokens": int((ids == image_id).sum().item()),
                "output_tokens": len(generated) + (1 if finish == "eos" else 0),
                "tiles": int(inputs["pixel_attention_mask"][row].sum().item())
                if "pixel_attention_mask" in inputs
                else None,
            }
        )
    first_at = first.at or t_done
    timing = {
        "batch": len(images),
        "seconds_prepare": round(t_prepared - t0, 4),
        "seconds_to_first_token": round(first_at - t0, 4),
        "seconds_decode": round(t_done - first_at, 4),
        "seconds_total": round(t_done - t0, 4),
    }
    return results, timing


def validate_file(path: Path) -> dict:
    """DocLang reference validation (XSD and Schematron) of one .dclg file.

    The model writes DocLang in its token form, a bare <doclang> root with no
    xmlns, so the validator's own allow_empty_namespace option supplies the
    DocLang namespace in memory (the file is not modified).
    """
    from doclang import validate
    from doclang.validation import ValidationError

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            validate(str(path), allow_empty_namespace=True)
            result = {"valid": True}
        except ValidationError as error:
            result = {
                "valid": False,
                "xsd_errors": error.xsd_errors[:20],
                "schematron_errors": error.schematron_errors[:20],
                "error_count": len(error.xsd_errors) + len(error.schematron_errors),
            }
        except Exception as error:  # an unreadable document is invalid, not a crash
            result = {"valid": False, "exception": f"{type(error).__name__}: {error}"}
    notes = [str(w.message) for w in caught]
    if notes:
        result["notes"] = notes[:5]
    return result


def export(text: str, stem: Path) -> dict:
    """Markdown and DoclingDocument JSON derived from the DocLang page."""
    from docling_core.transforms.deserializer.doclang import DocLangDocDeserializer

    try:
        document = DocLangDocDeserializer().deserialize_str(text)
        markdown = document.export_to_markdown()
        stem.with_suffix(".md").write_text(markdown, encoding="utf-8")
        stem.with_suffix(".json").write_text(
            json.dumps(document.export_to_dict(), ensure_ascii=False), encoding="utf-8"
        )
        return {
            "markdown_chars": len(markdown),
            "tables": len(document.tables),
            "pictures": len(document.pictures),
            "texts": len(document.texts),
        }
    except Exception as error:
        return {"export_error": f"{type(error).__name__}: {error}"}


def environment(model_dir: str, attn: str) -> dict:
    import torch
    import transformers

    info = {
        "python": sys.version.split()[0],
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "hip": getattr(torch.version, "hip", None),
        "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
        "attn_implementation": attn,
        "model_dir": model_dir,
    }
    try:
        import docling_core
        import doclang

        info["doclang"] = getattr(doclang, "__version__", None)
        info["docling_core"] = getattr(docling_core, "__version__", None)
    except Exception:
        pass
    config = Path(model_dir) / "config.json"
    if config.exists():
        info["config_sha256"] = sha256_bytes(config.read_bytes())
    return info


def cmd_convert(args: argparse.Namespace) -> int:
    import torch

    out = Path(args.out).resolve()
    jobs = collect_jobs(args)
    guard_output(out, jobs)
    unreadable = [job for job in jobs if job["kind"] == "unreadable"]
    jobs = [job for job in jobs if job["kind"] != "unreadable"]
    if unreadable:
        out.mkdir(parents=True, exist_ok=True)
        with (out / "receipts.jsonl").open("a", encoding="utf-8") as handle:
            for job in unreadable:
                handle.write(json.dumps({"source": job["path"], "error": job["error"]}, ensure_ascii=False) + "\n")
    if not jobs:
        raise SystemExit("granite-docling: nothing to convert (give --pdf, --jobs or --image)")
    out.mkdir(parents=True, exist_ok=True)
    receipts = out / "receipts.jsonl"

    pending = []
    for job in jobs:
        target = out / job["sha256"] / f"{job['page']:06d}.dclg"
        if target.exists() and not args.force:
            continue
        pending.append(job)
    log(f"{len(jobs)} page(s) requested, {len(pending)} to convert, output {out}")
    if not pending:
        return 1 if unreadable else 0

    device = "cuda" if torch.cuda.is_available() and not args.cpu else "cpu"
    if device == "cpu" and not args.cpu:
        raise SystemExit("granite-docling: no GPU visible to torch; pass --cpu to run on the CPU anyway")
    t_load = time.perf_counter()
    processor, model = load_model(args.model, device, args.attn)
    load_seconds = round(time.perf_counter() - t_load, 2)
    env = environment(args.model, args.attn)
    env["load_seconds"] = load_seconds
    (out / "run.json").write_text(
        json.dumps(
            {
                "started": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                "argv": sys.argv[1:],
                "prompt": args.prompt,
                "dpi": args.dpi,
                "batch": args.batch,
                "max_new_tokens": args.max_new_tokens,
                "environment": env,
            },
            indent=2,
        )
        + "\n"
    )
    log(f"model loaded in {load_seconds}s on {env['device']} (torch {env['torch']}, transformers {env['transformers']})")

    render = Renderer(args.dpi)
    has_router = getattr(model.model, "density_router", None) is not None
    route_mode = args.fine_route

    def route_for(image) -> bool | None:
        if route_mode == "on":
            return True
        if route_mode == "off" or not has_router:
            return None if route_mode == "auto" else False
        inputs = prepare(processor, [image], args.prompt, model.device, False)
        with torch.inference_mode():
            return bool(
                model.model.predict_fine_route(inputs["pixel_values"], inputs["pixel_attention_mask"])[0]
            )

    failures = 0
    done = 0
    t_run = time.perf_counter()
    index = 0
    while index < len(pending):
        chunk = pending[index : index + args.batch]
        index += len(chunk)
        try:
            t_render = time.perf_counter()
            images = [render(job) for job in chunk]
            render_seconds = round(time.perf_counter() - t_render, 4)
            routes = [route_for(image) for image in images]
            # One route per generate call; a mixed chunk is split.
            groups: dict = {}
            for job, image, route in zip(chunk, images, routes):
                groups.setdefault(route, []).append((job, image))
            for route, members in groups.items():
                results, timing = generate_batch(
                    processor,
                    model,
                    [image for _, image in members],
                    args.prompt,
                    args.max_new_tokens,
                    route,
                )
                for (job, image), result in zip(members, results):
                    folder = out / job["sha256"]
                    folder.mkdir(parents=True, exist_ok=True)
                    stem = folder / f"{job['page']:06d}"
                    dclg = stem.with_suffix(".dclg")
                    dclg.write_text(result["text"], encoding="utf-8")
                    receipt = {
                        "at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                        "source": job["path"],
                        "sha256": job["sha256"],
                        "page": job["page"],
                        "dpi": args.dpi if job["kind"] == "pdf" else None,
                        "width": image.width,
                        "height": image.height,
                        "model": Path(args.model).name,
                        "prompt": args.prompt,
                        "fine_route": route,
                        "render_seconds": render_seconds,
                        **{k: v for k, v in result.items() if k != "text"},
                        **timing,
                        "decode_tokens_per_second": round(
                            max(result["output_tokens"] - 1, 0) / timing["seconds_decode"], 2
                        )
                        if timing["seconds_decode"] > 0
                        else None,
                        "output": str(dclg),
                        "thermal": thermal(),
                    }
                    if not args.no_validate:
                        receipt["validation"] = validate_file(dclg)
                    if not args.no_export:
                        receipt["export"] = export(result["text"], stem)
                    with receipts.open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps(receipt, ensure_ascii=False) + "\n")
                    done += 1
                    valid = receipt.get("validation", {}).get("valid")
                    log(
                        f"{job['sha256'][:12]} p{job['page']}: {result['output_tokens']} tok, "
                        f"{result['finish']}, {timing['seconds_total']}s (batch {timing['batch']}), valid={valid}"
                    )
        except torch.cuda.OutOfMemoryError as error:
            failures += len(chunk)
            log(f"OUT OF MEMORY on {[(j['sha256'][:12], j['page']) for j in chunk]}: {error}")
            torch.cuda.empty_cache()
            with receipts.open("a", encoding="utf-8") as handle:
                for job in chunk:
                    handle.write(
                        json.dumps(
                            {"sha256": job["sha256"], "page": job["page"], "source": job["path"], "error": "oom"}
                        )
                        + "\n"
                    )
            if args.stop_on_error:
                break
        except Exception as error:  # record and continue: one bad page must not end a night
            failures += len(chunk)
            log(f"FAILED {[(j['sha256'][:12], j['page']) for j in chunk]}: {type(error).__name__}: {error}")
            with receipts.open("a", encoding="utf-8") as handle:
                for job in chunk:
                    handle.write(
                        json.dumps(
                            {
                                "sha256": job["sha256"],
                                "page": job["page"],
                                "source": job["path"],
                                "error": f"{type(error).__name__}: {error}",
                            }
                        )
                        + "\n"
                    )
            if args.stop_on_error:
                break
    elapsed = time.perf_counter() - t_run
    peak = torch.cuda.max_memory_allocated() / 2**30 if torch.cuda.is_available() else 0
    failures += len(unreadable)
    log(
        f"done: {done} page(s), {failures} failure(s), {elapsed:.1f}s, "
        f"{(elapsed / done) if done else 0:.2f} s/page, peak {peak:.2f} GiB"
    )
    return 1 if failures else 0


def cmd_validate(args: argparse.Namespace) -> int:
    bad = 0
    for name in args.files:
        result = validate_file(Path(name))
        print(json.dumps({"file": name, **result}, ensure_ascii=False))
        bad += 0 if result["valid"] else 1
    return 1 if bad else 0


def cmd_export(args: argparse.Namespace) -> int:
    out = Path(args.out).resolve() if args.out else None
    status = 0
    for name in args.files:
        source = Path(name)
        stem = (out / source.stem) if out else source.with_suffix("")
        if out:
            out.mkdir(parents=True, exist_ok=True)
        result = export(source.read_text(encoding="utf-8"), stem)
        print(json.dumps({"file": name, **result}, ensure_ascii=False))
        status |= 1 if "export_error" in result else 0
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="granite-docling", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    convert = sub.add_parser("convert", help="convert PDF pages or page images to DocLang")
    convert.add_argument("--model", default=os.environ.get("GRANITE_DOCLING_MODEL", DEFAULT_MODEL))
    convert.add_argument("--pdf", action="append", help="a PDF to read (repeatable)")
    convert.add_argument("--pages", help="1-based pages of each --pdf, e.g. 1-3,7 (default: all)")
    convert.add_argument("--jobs", help="file of PDFs, one per line, optionally TAB and pages")
    convert.add_argument("--image", action="append", help="a page image (repeatable)")
    convert.add_argument("--out", required=True, help="output directory (never a source directory)")
    convert.add_argument("--prompt", default=DEFAULT_PROMPT, help="exact DocLang prompt, e.g. '<doclang> [<table>]'")
    convert.add_argument("--dpi", type=int, default=DEFAULT_DPI)
    convert.add_argument("--batch", type=int, default=1, help="pages per generate call")
    convert.add_argument("--max-new-tokens", type=int, default=16384)
    convert.add_argument("--attn", default="sdpa", help="attention implementation (sdpa, eager)")
    convert.add_argument(
        "--fine-route",
        choices=["auto", "on", "off"],
        default="auto",
        help="500M density router: auto asks the router per page (the 2B has none)",
    )
    convert.add_argument("--force", action="store_true", help="redo pages that already have a .dclg")
    convert.add_argument("--no-validate", action="store_true")
    convert.add_argument("--no-export", action="store_true")
    convert.add_argument("--stop-on-error", action="store_true")
    convert.add_argument("--cpu", action="store_true", help="allow running on the CPU")
    convert.set_defaults(func=cmd_convert)

    check = sub.add_parser("validate", help="validate .dclg files with the DocLang reference toolkit")
    check.add_argument("files", nargs="+")
    check.set_defaults(func=cmd_validate)

    derive = sub.add_parser("export", help="derive .md and .json from .dclg files")
    derive.add_argument("files", nargs="+")
    derive.add_argument("--out", help="directory for the derived files (default: beside each .dclg)")
    derive.set_defaults(func=cmd_export)

    args = parser.parse_args(argv)
    if getattr(args, "batch", 1) < 1:
        raise SystemExit("granite-docling: --batch must be at least 1")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
