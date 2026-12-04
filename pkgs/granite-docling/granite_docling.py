"""granite-docling: PDF pages or page images to DocLang with Granite Docling V2.

The reference runtime for the DocLang academic OCR trial (Tom, 2026-12-03):
Hugging Face Transformers on the gfx1151 ROCm PyTorch build, greedy decoding,
the model card's recipe (pypdfium2 at 144 DPI, the bare `<doclang>` prompt,
special tokens kept). It reads the borrowed catalog snapshot, never the Hub.

Outputs go to --out only, one directory per source:
  <out>/<source sha256>/<page:06d>.dclg   the model's DocLang, verbatim (master);
                                          written last and atomically, so its
                                          presence means the page is done
  <out>/<source sha256>/<page:06d>.md     readable Markdown derived from the
                                          master (doclang_md), with provenance
                                          front matter
  <out>/<source sha256>/<page:06d>.json   the DoclingDocument (docling-core)
  <out>/<source sha256>/<page:06d>.fail.json
                                          a recorded failure (token limit,
                                          repetition loop, repeated crash);
                                          skipped on resume unless --retry-failed
  <out>/receipts.jsonl                    one line per page: timings, tokens,
                                          finish reason, validation result
  <out>/status.json                       small live status for long runs
Source PDFs are read into memory once and never opened for writing.

Long runs (--until) stop by themselves, yield the GPU while another model or
GPU program is loaded or being loaded (the batch in flight is abandoned and the
weights are unloaded), wait out memory pressure and heat, and exit 0 when the
run ends normally: page failures are data in receipts and status, not an exit
status, so a systemd Restart=on-failure only restarts real crashes.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gc
import hashlib
import io
import json
import os
import re
import signal
import socket
import sys
import threading
import time
import urllib.request
import warnings
from pathlib import Path

DEFAULT_MODEL = "/var/lib/local-models/granite-docling-v2-2b-bf16"
DEFAULT_PROMPT = "<doclang>"
DEFAULT_DPI = 144
EOS = "<|end_of_text|>"
VERSION = "0.2.0"
LOCATION_TOKEN = re.compile(r'^<location value="\d+"/>$')
GPU_PROGRAMS = re.compile(r"(^|/)\.?(gufo[\w.-]*|loom[\w.-]*|llama-server|llama-cli|llama-mtmd-cli|vllm|qwen-speech[\w.-]*)$")


def log(message: str) -> None:
    stamp = dt.datetime.now().strftime("%H:%M:%S")
    print(f"granite-docling {stamp} {message}", file=sys.stderr, flush=True)


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def atomic_write(path: Path, data: str) -> None:
    """Write beside the target, fsync, then rename over it: a reader (or a
    resumed run) sees the old file or the whole new one, never a torn one."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def sd_notify(message: str) -> None:
    """systemd notification (WATCHDOG=1, STATUS=...); a no-op outside a unit."""
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.connect(address)
            sock.sendall(message.encode())
    except OSError:
        pass


def model_identity(model_dir: str) -> dict:
    """The catalog id and pinned revision of a borrowed model directory."""
    path = Path(model_dir)
    info = {"id": path.name, "dir": str(path)}
    catalog = os.environ.get("GRANITE_DOCLING_CATALOG")
    if catalog:
        try:
            row = json.loads(Path(catalog).read_text()).get(path.name) or {}
            source = row.get("source") or {}
            info["revision"] = source.get("revision")
            info["hf"] = source.get("hfUrl")
        except (OSError, ValueError):
            pass
    config = path / "config.json"
    if config.exists():
        info["config_sha256"] = sha256_bytes(config.read_bytes())
    return info


def runtime_identity() -> str:
    return os.environ.get("GRANITE_DOCLING_STORE") or f"granite-docling {VERSION} (unpackaged)"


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


def read_job_list(path: str) -> list[tuple[str, str | None, str | None]]:
    """A --jobs file: one PDF per line, optionally a TAB and its pages ('3-5,9'),
    optionally another TAB and the PDF's sha256. With both pages and sha256 the
    PDF is not read while planning (a long list over NFS starts at once); the
    sha256 is still checked when the PDF is opened to render."""
    entries = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        pdf, _, rest = line.partition("\t")
        pages, _, sha = rest.partition("\t")
        entries.append((pdf, pages.strip() or None, sha.strip().lower() or None))
    return entries


def collect_jobs(args: argparse.Namespace) -> list[dict]:
    """Every (source, page) to convert. PDF bytes are read to hash and count
    pages, then dropped; render() reads them again one document at a time."""
    import pypdfium2 as pdfium

    sources = [(pdf, args.pages, None) for pdf in args.pdf or []]
    if args.jobs:
        sources += read_job_list(args.jobs)
    jobs: list[dict] = []
    for pdf, spec, known_sha in sources:
        path = Path(pdf).resolve()
        if known_sha and spec:
            for page in parse_pages(spec, 10**9):
                jobs.append({"kind": "pdf", "path": str(path), "sha256": known_sha, "page": page})
            continue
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
        if known_sha and known_sha != source:
            log(f"SKIPPING {path}: sha256 {source} differs from the job list's {known_sha}")
            jobs.append({"kind": "unreadable", "path": str(path), "error": f"sha256 mismatch: job list {known_sha}, file {source}"})
            continue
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


class SourceMismatch(RuntimeError):
    """The PDF on disk is not the one the job names (a permanent page failure)."""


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
            raise SourceMismatch(f"{job['path']} does not hash to {job['sha256']}")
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


class DecodeGuard:
    """A stopping criterion run at every decode step. It stops a row that has
    fallen into a repetition loop, stops every row when the controller asks
    for the GPU back, and keeps the systemd watchdog fed while decoding.

    Loop test: with location tokens removed (a loop often repeats text at new
    coordinates), the row's last `window` tokens are exactly periodic with a
    period of at most `window // 4`, so the same span repeated at least four
    times. Rows that have already ended (EOS or padding) are left alone.
    """

    def __init__(self, prompt_len, eos_id, pad_id, drop_ids, controller=None, window=768, every=32):
        self.prompt_len = prompt_len
        self.eos_id = eos_id
        self.pad_id = pad_id
        self.drop_ids = drop_ids
        self.controller = controller
        self.window = window
        self.max_period = window // 4
        self.every = every
        self.steps = 0
        self.flagged: dict[int, dict] = {}
        self.aborted = False

    def periodic(self, tokens) -> int | None:
        import numpy as np

        row = np.asarray(tokens)
        if self.drop_ids is not None and len(self.drop_ids):
            row = row[~np.isin(row, self.drop_ids)]
        if len(row) < self.window:
            return None
        tail = row[-self.window :]
        last = tail[-1]
        for period in range(1, self.max_period + 1):
            if tail[-1 - period] == last and np.array_equal(tail[period:], tail[:-period]):
                return period
        return None

    def __call__(self, input_ids, scores, **kwargs):
        import torch

        self.steps += 1
        rows = input_ids.shape[0]
        if self.controller is not None:
            self.controller.tick()
            if self.controller.abort.is_set():
                self.aborted = True
                return torch.ones(rows, dtype=torch.bool, device=input_ids.device)
        generated = input_ids.shape[1] - self.prompt_len
        if self.steps % self.every == 0 and generated >= self.window:
            tail = input_ids[:, -min(generated, 2 * self.window) :].cpu().numpy()
            for row in range(rows):
                if row in self.flagged:
                    continue
                values = tail[row]
                if (values == self.eos_id).any() or (self.pad_id is not None and (values == self.pad_id).any()):
                    continue
                period = self.periodic(values)
                if period:
                    self.flagged[row] = {"period": period, "at_output_token": int(generated)}
        done = torch.zeros(rows, dtype=torch.bool, device=input_ids.device)
        if self.flagged:
            done[list(self.flagged)] = True
        return done


def location_token_ids(tokenizer):
    import numpy as np

    vocab = tokenizer.get_vocab()
    return np.array(sorted(i for t, i in vocab.items() if LOCATION_TOKEN.match(t)), dtype=np.int64)


def generate_batch(processor, model, images, prompt, max_new_tokens, fine_route, controller=None, drop_ids=None):
    import torch
    from transformers import StoppingCriteriaList

    device = model.device
    t0 = time.perf_counter()
    inputs = prepare(processor, images, prompt, device, fine_route)
    if torch.cuda.is_available():
        torch.cuda.synchronize()
    t_prepared = time.perf_counter()
    first = FirstToken()
    tokenizer = processor.tokenizer
    eos_id = tokenizer.convert_tokens_to_ids(EOS)
    pad_id = tokenizer.pad_token_id
    prompt_len = inputs["input_ids"].shape[1]
    guard = DecodeGuard(prompt_len, eos_id, pad_id, drop_ids, controller)
    with torch.inference_mode():
        output = model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=False,
            stopping_criteria=StoppingCriteriaList([first, guard]),
        )
    if torch.cuda.is_available():
        torch.cuda.synchronize()
    t_done = time.perf_counter()

    image_id = model.config.image_token_id
    results = []
    for row in range(output.shape[0]):
        generated = output[row, prompt_len:].tolist()
        finish = "length"
        if eos_id in generated:
            generated = generated[: generated.index(eos_id)]
            finish = "eos"
        elif row in guard.flagged:
            finish = "repetition"
        elif guard.aborted:
            finish = "aborted"
        while generated and generated[-1] == pad_id:
            generated.pop()
        text = tokenizer.decode(generated, skip_special_tokens=False)
        mask = inputs["attention_mask"][row]
        ids = inputs["input_ids"][row][mask.bool()]
        result = {
            "text": text,
            "finish": finish,
            "prompt_tokens": int(ids.numel()),
            "image_tokens": int((ids == image_id).sum().item()),
            "output_tokens": len(generated) + (1 if finish == "eos" else 0),
            "tiles": int(inputs["pixel_attention_mask"][row].sum().item())
            if "pixel_attention_mask" in inputs
            else None,
        }
        if row in guard.flagged:
            result["loop"] = guard.flagged[row]
        results.append(result)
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


def export(text: str, stem: Path, meta: dict | None = None) -> dict:
    """Readable Markdown (doclang_md, provenance in front matter) and the
    DoclingDocument JSON (docling-core), both derived from the DocLang page."""
    import doclang_md

    result: dict = {}
    try:
        markdown = doclang_md.to_markdown(text, meta)
        atomic_write(stem.with_suffix(".md"), markdown)
        result["markdown_chars"] = len(markdown)
    except Exception as error:
        result["markdown_error"] = f"{type(error).__name__}: {error}"
    try:
        from docling_core.transforms.deserializer.doclang import DocLangDocDeserializer

        document = DocLangDocDeserializer().deserialize_str(text)
        atomic_write(stem.with_suffix(".json"), json.dumps(document.export_to_dict(), ensure_ascii=False))
        result.update(tables=len(document.tables), pictures=len(document.pictures), texts=len(document.texts))
    except Exception as error:
        result["export_error"] = f"{type(error).__name__}: {error}"
    return result


def environment(model_dir: str, attn: str) -> dict:
    import torch
    import transformers

    info = {
        "granite_docling": VERSION,
        "runtime": runtime_identity(),
        "python": sys.version.split()[0],
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "hip": getattr(torch.version, "hip", None),
        "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
        "attn_implementation": attn,
        "model_dir": model_dir,
        "model": model_identity(model_dir),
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


def meminfo_available_gib() -> float | None:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 2**20
    except OSError:
        return None
    return None


def kfd_processes(own: int) -> list[dict]:
    """Other processes holding the GPU through ROCm (KFD), whoever owns them."""
    found = []
    try:
        pids = [int(p) for p in os.listdir("/sys/class/kfd/kfd/proc") if p.isdigit()]
    except OSError:
        return found
    for pid in pids:
        if pid == own:
            continue
        try:
            comm = Path(f"/proc/{pid}/comm").read_text().strip()
        except OSError:
            comm = "?"
        found.append({"pid": pid, "comm": comm})
    return found


def named_gpu_programs(own: int) -> list[dict]:
    """Model servers by program name (argv[0], or the script for an interpreter):
    catches a Vulkan server that KFD cannot see, and a server still starting."""
    found = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit() or int(entry) == own:
            continue
        try:
            argv = Path(f"/proc/{entry}/cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        names = [a.decode(errors="replace") for a in argv[:2] if a]
        if not names:
            continue
        if not GPU_PROGRAMS.search(names[0]) and not (
            len(names) > 1 and re.search(r"python", names[0]) and GPU_PROGRAMS.search(names[1].removesuffix(".py"))
        ):
            continue
        found.append({"pid": int(entry), "program": names[0][-80:]})
    return found


class Controller:
    """Run control for long runs: what blocks the GPU, the deadline, signals,
    the status file and the systemd watchdog. A monitor thread samples the host;
    the main thread decides between batches (and aborts a batch in flight
    through `abort`, which the DecodeGuard reads at every decode step)."""

    def __init__(self, args: argparse.Namespace, out: Path, planned: int) -> None:
        self.args = args
        self.out = out
        self.status_path = Path(args.status).resolve() if args.status else out / "status.json"
        self.planned = planned
        self.until = parse_until(args.until) if args.until else None
        self.abort = threading.Event()
        self.lock = threading.Lock()
        self.stop_reason: str | None = None
        self.blockers: dict = {}
        self.hot = False
        self.readings: dict = {}
        self.mem_gib: float | None = None
        self.llama_swap = "not checked"
        self.state = "starting"
        self.state_detail: dict | str | None = None
        self.state_since = now_iso()
        self.started = time.time()
        self.started_iso = now_iso()
        self.paused_seconds = 0.0
        self.pause_began: float | None = None
        self.yields = {"count": 0, "seconds": 0.0, "last": None}
        self.done = 0
        self.failed: dict[str, int] = {}
        self.invalid = 0
        self.prior_done = 0
        self.prior_failed = 0
        self.last_progress: dict | None = None
        self.batch_info: dict | None = None
        self.model_info: dict | None = None
        self.last_ping = 0.0
        self.last_heartbeat = 0.0
        self.batch_running = False
        self.sample()
        if not args.no_monitor:
            threading.Thread(target=self.monitor, name="monitor", daemon=True).start()
        signal.signal(signal.SIGTERM, self.on_signal)
        signal.signal(signal.SIGINT, self.on_signal)

    # -- host sampling ----------------------------------------------------
    def sample(self) -> None:
        args = self.args
        blockers: dict = {}
        if args.yield_gpu:
            if args.llama_swap:
                try:
                    with urllib.request.urlopen(args.llama_swap.rstrip("/") + "/running", timeout=5) as response:
                        running = json.load(response).get("running") or []
                    self.llama_swap = "ok"
                    if running:
                        blockers["llama-swap"] = [
                            {k: m.get(k) for k in ("model", "state") if isinstance(m, dict)} for m in running
                        ]
                except Exception as error:
                    self.llama_swap = f"unreachable ({type(error).__name__})"
            others = kfd_processes(os.getpid())
            if others:
                blockers["gpu-process"] = others
            programs = named_gpu_programs(os.getpid())
            if programs:
                blockers["gpu-program"] = programs
            if args.pause_file and Path(args.pause_file).exists():
                blockers["pause-file"] = args.pause_file
        self.mem_gib = meminfo_available_gib()
        if self.mem_gib is not None and self.mem_gib < args.min_mem_gib:
            blockers["memory"] = f"{self.mem_gib:.1f} GiB available < {args.min_mem_gib} GiB"
        self.readings = thermal()
        temps = [self.readings.get(k) for k in ("cpu_c", "gpu_c") if self.readings.get(k) is not None]
        if temps and max(temps) >= args.hot_c:
            self.hot = True
        elif self.hot and temps and max(temps) < args.cool_c:
            self.hot = False
        self.blockers = blockers
        if blockers and self.batch_running:
            self.abort.set()
        if self.until and time.time() > self.until + args.grace_seconds and self.batch_running:
            self.request_stop("deadline (batch in flight past the grace period)")

    def monitor(self) -> None:
        while True:
            time.sleep(self.args.poll_seconds)
            try:
                self.sample()
                if time.time() - self.last_heartbeat >= 60:
                    self.write_status()
            except Exception as error:  # the monitor must not die quietly
                log(f"monitor error: {type(error).__name__}: {error}")

    # -- control ----------------------------------------------------------
    def on_signal(self, signum, frame) -> None:
        self.request_stop(f"signal {signal.Signals(signum).name}")

    def request_stop(self, reason: str) -> None:
        if not self.stop_reason:
            self.stop_reason = reason
            log(f"stopping: {reason}")
        self.abort.set()

    def past_deadline(self) -> bool:
        if self.until and time.time() >= self.until and not self.stop_reason:
            self.stop_reason = "deadline"
            log(f"deadline {dt.datetime.fromtimestamp(self.until).astimezone().isoformat(timespec='seconds')} reached")
        return bool(self.stop_reason)

    def tick(self) -> None:
        """Feed the systemd watchdog from the main thread (a hang starves it)."""
        now = time.monotonic()
        if now - self.last_ping >= 20:
            self.last_ping = now
            sd_notify("WATCHDOG=1")

    def set_state(self, state: str, detail=None) -> None:
        if state != self.state or detail != self.state_detail:
            if state != self.state:
                log(f"state {self.state} -> {state}" + (f": {json.dumps(detail)}" if detail else ""))
            self.state = state
            self.state_detail = detail
            self.state_since = now_iso()
            self.write_status()
            sd_notify(f"STATUS={state}")

    def wait_until_clear(self, holder) -> bool:
        """Block until the GPU is ours again; False when the run must stop.
        Another tenant or memory pressure unloads the weights and needs a quiet
        period once clear; heat keeps the weights and needs only cooling."""
        yielded = False
        quiet_since = None
        while True:
            self.tick()
            if self.past_deadline():
                self.end_pause()
                return False
            if self.blockers:
                if not yielded:
                    yielded = True
                    self.yields["count"] += 1
                    self.yields["last"] = {"at": now_iso(), "why": self.blockers}
                if holder.loaded:
                    holder.unload()
                self.begin_pause()
                quiet_since = None
                self.set_state("yielding", self.blockers)
            elif self.hot:
                self.begin_pause()
                quiet_since = None
                self.set_state("cooling", self.readings)
            elif yielded and self.args.quiet_seconds > 0:
                if quiet_since is None:
                    quiet_since = time.time()
                    self.set_state("resuming", f"GPU clear; waiting {self.args.quiet_seconds}s of quiet")
                if time.time() - quiet_since >= self.args.quiet_seconds:
                    break
            else:
                break
            time.sleep(5)
        self.end_pause()
        if not self.stop_reason:
            self.abort.clear()
        return not self.stop_reason

    def begin_pause(self) -> None:
        if self.pause_began is None:
            self.pause_began = time.time()

    def end_pause(self) -> None:
        if self.pause_began is not None:
            spent = time.time() - self.pause_began
            self.paused_seconds += spent
            if self.yields["last"]:
                self.yields["seconds"] = round(self.yields["seconds"] + spent, 1)
            self.pause_began = None

    # -- status -----------------------------------------------------------
    def write_status(self, final: str | None = None) -> None:
        with self.lock:
            now = time.time()
            paused = self.paused_seconds + ((now - self.pause_began) if self.pause_began else 0)
            wall = max(now - self.started, 1e-6)
            active = max(wall - paused, 1e-6)
            done_total = self.prior_done + self.done
            failed_total = self.prior_failed + sum(self.failed.values())
            remaining = max(self.planned - done_total - failed_total, 0)
            rate_active = self.done / active * 3600
            status = {
                "state": final or self.state,
                "state_detail": self.state_detail,
                "state_since": self.state_since,
                "stop_reason": self.stop_reason,
                "pid": os.getpid(),
                "unit": os.environ.get("GRANITE_DOCLING_UNIT"),
                "started": self.started_iso,
                "until": dt.datetime.fromtimestamp(self.until).astimezone().isoformat(timespec="seconds")
                if self.until
                else None,
                "heartbeat_at": now_iso(),
                "planned_pages": self.planned,
                "done_pages": done_total,
                "failed_pages": failed_total,
                "remaining_pages": remaining,
                "this_run": {
                    "done": self.done,
                    "failed": self.failed,
                    "invalid_doclang": self.invalid,
                    "wall_hours": round(wall / 3600, 3),
                    "paused_hours": round(paused / 3600, 3),
                    "pages_per_hour_active": round(rate_active, 1),
                    "pages_per_hour_wall": round(self.done / wall * 3600, 1),
                },
                "eta_hours_at_active_rate": round(remaining / rate_active, 1) if rate_active > 0 else None,
                "last_progress": self.last_progress,
                "current_batch": self.batch_info,
                "yields": self.yields,
                "blockers": self.blockers,
                "thermal": self.readings,
                "mem_available_gib": round(self.mem_gib, 1) if self.mem_gib is not None else None,
                "llama_swap": self.llama_swap,
                "model": self.model_info,
                "runtime": runtime_identity(),
                "batch": self.args.batch,
                "max_new_tokens": self.args.max_new_tokens,
            }
            try:
                atomic_write(self.status_path, json.dumps(status, indent=1, ensure_ascii=False) + "\n")
            except OSError as error:
                log(f"status write failed: {error}")
            self.last_heartbeat = now


def parse_until(value: str) -> float:
    """--until: an ISO time ('2026-12-04T08:40'), or a span from now ('8h', '90m')."""
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([hm])", value.strip())
    if match:
        amount = float(match.group(1)) * (3600 if match.group(2) == "h" else 60)
        return time.time() + amount
    stamp = dt.datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        stamp = stamp.astimezone()
    return stamp.timestamp()


class ModelHolder:
    """The loaded weights, which a yield gives back to the GPU."""

    def __init__(self, args: argparse.Namespace, device: str) -> None:
        self.args = args
        self.device = device
        self.processor = None
        self.model = None
        self.drop_ids = None
        self.loads = 0

    @property
    def loaded(self) -> bool:
        return self.model is not None

    def load(self) -> float:
        t = time.perf_counter()
        self.processor, self.model = load_model(self.args.model, self.device, self.args.attn)
        self.drop_ids = location_token_ids(self.processor.tokenizer)
        self.loads += 1
        return round(time.perf_counter() - t, 2)

    def unload(self) -> None:
        import torch

        self.model = None
        self.processor = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        log("weights unloaded: GPU yielded")


def page_meta(receipt: dict, master_text: str) -> dict:
    """Provenance front matter of a page's readable rendering."""
    return {
        "pdf_sha256": receipt["sha256"],
        "page": receipt["page"],
        "source_pdf": receipt["source"],
        "master": f"{receipt['page']:06d}.dclg",
        "master_sha256": sha256_bytes(master_text.encode("utf-8")),
        "doclang_valid": (receipt.get("validation") or {}).get("valid"),
        "model": receipt.get("model"),
        "model_revision": receipt.get("model_revision"),
        "runtime": receipt.get("runtime"),
        "engine": receipt.get("engine"),
        "prompt": receipt.get("prompt"),
        "dpi": receipt.get("dpi"),
        "batch": receipt.get("batch"),
        "generated_at": receipt.get("at"),
        "rendering": f"doclang_md (granite-docling {VERSION}); the .dclg master is authoritative",
    }


def cmd_rerender(args: argparse.Namespace) -> int:
    """Re-derive every committed page's .md from its .dclg master and receipt
    (after a renderer change; no GPU, safe beside a running convert)."""
    import doclang_md

    out = Path(args.out).resolve()
    engines = {}
    for run in out.glob("run-*.json"):
        try:
            env = json.loads(run.read_text())["environment"]
            engines[run.stem[4:]] = f"transformers {env['transformers']}, torch {env['torch']}, {env['device']}"
        except (OSError, ValueError, KeyError):
            continue
    latest: dict = {}
    with (out / "receipts.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            try:
                receipt = json.loads(line)
            except ValueError:
                continue
            if receipt.get("error") or "page" not in receipt or "sha256" not in receipt:
                continue
            latest[(receipt["sha256"], receipt["page"])] = receipt
    count = 0
    for (sha, page), receipt in latest.items():
        dclg = out / sha / f"{page:06d}.dclg"
        if not dclg.exists():
            continue
        receipt.setdefault("engine", engines.get(receipt.get("run")))
        text = dclg.read_text(encoding="utf-8")
        atomic_write(dclg.with_suffix(".md"), doclang_md.to_markdown(text, page_meta(receipt, text)))
        count += 1
    print(json.dumps({"rerendered": count, "out": str(out)}))
    return 0


def page_key(job: dict) -> str:
    return f"{job['sha256']}:{job['page']}"


def page_stem(out: Path, job: dict) -> Path:
    return out / job["sha256"] / f"{job['page']:06d}"


def record_failure(out: Path, job: dict, reason: str, detail: dict) -> None:
    """A permanent page failure: the page is skipped on resume (--retry-failed
    redoes it), so a token limit or a loop is never retried blindly."""
    folder = out / job["sha256"]
    folder.mkdir(parents=True, exist_ok=True)
    body = {"at": now_iso(), "reason": reason, "source": job["path"], "sha256": job["sha256"], "page": job["page"], **detail}
    atomic_write(page_stem(out, job).with_suffix(".fail.json"), json.dumps(body, ensure_ascii=False, indent=1) + "\n")


class Attempts:
    """Pages that were in a batch that ended abnormally (a crash, a GPU error,
    out of memory). Such a page is next run alone; a second abnormal end makes
    it a recorded failure, so one poison page cannot loop the unit."""

    def __init__(self, out: Path) -> None:
        self.path = out / "attempts.json"
        self.inflight = out / "inflight.json"
        try:
            self.counts: dict = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.counts = {}

    def save(self) -> None:
        atomic_write(self.path, json.dumps(self.counts, indent=1) + "\n")

    def recover(self) -> list[str]:
        """Pages of a batch that was in flight when the last process died."""
        try:
            keys = json.loads(self.inflight.read_text())["pages"]
        except (OSError, ValueError, KeyError):
            return []
        for key in keys:
            entry = self.counts.setdefault(key, {"count": 0, "last": None})
            entry["count"] += 1
            entry["last"] = "process ended during the batch (crash, kill or watchdog)"
        self.save()
        self.inflight.unlink(missing_ok=True)
        return keys

    def bump(self, jobs: list[dict], why: str) -> None:
        for job in jobs:
            entry = self.counts.setdefault(page_key(job), {"count": 0, "last": None})
            entry["count"] += 1
            entry["last"] = why
        self.save()

    def count(self, job: dict) -> int:
        return self.counts.get(page_key(job), {}).get("count", 0)

    def begin(self, jobs: list[dict]) -> None:
        atomic_write(self.inflight, json.dumps({"at": now_iso(), "pid": os.getpid(), "pages": [page_key(j) for j in jobs]}) + "\n")

    def end(self) -> None:
        self.inflight.unlink(missing_ok=True)


def cmd_convert(args: argparse.Namespace) -> int:
    import torch

    out = Path(args.out).resolve()
    jobs = collect_jobs(args)
    guard_output(out, jobs)
    unreadable = [job for job in jobs if job["kind"] == "unreadable"]
    jobs = [job for job in jobs if job["kind"] != "unreadable"]
    out.mkdir(parents=True, exist_ok=True)
    receipts = out / "receipts.jsonl"

    def append_receipt(entry: dict) -> None:
        with receipts.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    for job in unreadable:
        append_receipt({"at": now_iso(), "source": job["path"], "error": job["error"]})
    if not jobs:
        raise SystemExit("granite-docling: nothing to convert (give --pdf, --jobs or --image)")

    attempts = Attempts(out)
    recovered = attempts.recover()
    if recovered:
        log(f"the last run ended during a batch: {len(recovered)} page(s) will run alone next")

    pending: list[dict] = []
    prior_done = prior_failed = 0
    seen: set[str] = set()
    for job in jobs:
        key = page_key(job)
        if key in seen:
            continue
        seen.add(key)
        stem = page_stem(out, job)
        if stem.with_suffix(".dclg").exists() and not args.force:
            prior_done += 1
            continue
        if stem.with_suffix(".fail.json").exists() and not (args.force or args.retry_failed):
            prior_failed += 1
            continue
        if attempts.count(job) >= args.max_attempts and not (args.force or args.retry_failed):
            last = attempts.counts[key]["last"]
            record_failure(out, job, "crash", {"attempts": attempts.count(job), "last": last})
            append_receipt({"at": now_iso(), "sha256": job["sha256"], "page": job["page"], "source": job["path"], "error": f"crash: {last}"})
            prior_failed += 1
            continue
        pending.append(job)

    controller = Controller(args, out, planned=len(seen))
    controller.prior_done, controller.prior_failed = prior_done, prior_failed
    log(f"{len(seen)} page(s) planned, {prior_done} done, {prior_failed} failed before, {len(pending)} to convert, output {out}")
    if not pending:
        controller.write_status(final="finished")
        return 0

    device = "cuda" if torch.cuda.is_available() and not args.cpu else "cpu"
    if device == "cpu" and not args.cpu:
        raise SystemExit("granite-docling: no GPU visible to torch; pass --cpu to run on the CPU anyway")
    holder = ModelHolder(args, device)
    env = environment(args.model, args.attn)
    identity = env["model"]
    controller.model_info = identity
    run_id = dt.datetime.now().strftime("%Y%m%dT%H%M%S") + f"-{os.getpid()}"
    atomic_write(
        out / f"run-{run_id}.json",
        json.dumps(
            {
                "started": now_iso(),
                "argv": sys.argv[1:],
                "prompt": args.prompt,
                "dpi": args.dpi,
                "batch": args.batch,
                "max_new_tokens": args.max_new_tokens,
                "until": args.until,
                "environment": env,
            },
            indent=2,
        )
        + "\n",
    )
    sd_notify("READY=1")

    render = Renderer(args.dpi)
    route_mode = args.fine_route
    engine = f"transformers {env['transformers']}, torch {env['torch']}, {env['device']}"

    def route_for(image) -> bool | None:
        has_router = getattr(holder.model.model, "density_router", None) is not None
        if route_mode == "on":
            return True
        if route_mode == "off" or not has_router:
            return None if route_mode == "auto" else False
        inputs = prepare(holder.processor, [image], args.prompt, holder.model.device, False)
        with torch.inference_mode():
            return bool(
                holder.model.model.predict_fine_route(inputs["pixel_values"], inputs["pixel_attention_mask"])[0]
            )

    def commit(job: dict, image, result: dict, timing: dict, route) -> None:
        """Write one finished page: derived files first, the .dclg master last."""
        folder = out / job["sha256"]
        folder.mkdir(parents=True, exist_ok=True)
        stem = page_stem(out, job)
        dclg = stem.with_suffix(".dclg")
        decode_rate = (
            round(max(result["output_tokens"] - 1, 0) / timing["seconds_decode"], 2)
            if timing["seconds_decode"] > 0
            else None
        )
        receipt = {
            "at": now_iso(),
            "run": run_id,
            "source": job["path"],
            "sha256": job["sha256"],
            "page": job["page"],
            "dpi": args.dpi if job["kind"] == "pdf" else None,
            "width": image.width,
            "height": image.height,
            "model": identity.get("id"),
            "model_revision": identity.get("revision"),
            "runtime": runtime_identity(),
            "prompt": args.prompt,
            "fine_route": route,
            "batch_configured": args.batch,
            **{k: v for k, v in result.items() if k != "text"},
            **timing,
            "decode_tokens_per_second": decode_rate,
            "thermal": thermal(),
        }
        if result["finish"] != "eos":
            reason = {"length": "token_limit", "repetition": "repetition_loop"}.get(result["finish"], result["finish"])
            record_failure(out, job, reason, {"receipt": receipt, "partial_text": result["text"]})
            receipt["error"] = reason
            append_receipt(receipt)
            controller.failed[reason] = controller.failed.get(reason, 0) + 1
            log(f"{job['sha256'][:12]} p{job['page']}: FAILED {reason} after {result['output_tokens']} tok")
            return
        tmp = dclg.with_name(f".{dclg.name}.{os.getpid()}.tmp")
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(result["text"])
            handle.flush()
            os.fsync(handle.fileno())
        if not args.no_validate:
            receipt["validation"] = validate_file(tmp)
        valid = receipt.get("validation", {}).get("valid")
        receipt["engine"] = engine
        meta = page_meta(receipt, result["text"])
        if not args.no_export:
            receipt["export"] = export(result["text"], stem, meta)
        os.replace(tmp, dclg)
        receipt["output"] = str(dclg)
        append_receipt(receipt)
        controller.done += 1
        if valid is False:
            controller.invalid += 1
        controller.last_progress = {"at": receipt["at"], "sha256": job["sha256"], "page": job["page"], "source": job["path"]}
        log(
            f"{job['sha256'][:12]} p{job['page']}: {result['output_tokens']} tok, "
            f"{result['finish']}, {timing['seconds_total']}s (batch {timing['batch']}), valid={valid}"
        )

    queue = list(pending)
    skipped_this_run: list[dict] = []
    consecutive_errors = 0
    exit_code = 0
    t_run = time.perf_counter()
    controller.set_state("running")
    while queue:
        if not controller.wait_until_clear(holder):
            break
        if not holder.loaded:
            controller.set_state("loading")
            seconds = holder.load()
            log(f"model loaded in {seconds}s on {env['device']} (load #{holder.loads})")
            if controller.blockers or controller.stop_reason:
                continue
        controller.set_state("running")
        # A page that was in an abnormal batch runs alone; others in fixed-size batches.
        if attempts.count(queue[0]) > 0:
            chunk = queue[:1]
        else:
            chunk = []
            for job in queue:
                if len(chunk) >= args.batch or attempts.count(job) > 0:
                    break
                chunk.append(job)
        del queue[: len(chunk)]
        controller.batch_info = {"started": now_iso(), "pages": [[j["sha256"][:12], j["page"]] for j in chunk]}
        controller.write_status()
        attempts.begin(chunk)
        try:
            images, ready = [], []
            t_render = time.perf_counter()
            for job in chunk:
                try:
                    images.append(render(job))
                    ready.append(job)
                except SourceMismatch as error:
                    record_failure(out, job, "source_mismatch", {"error": str(error)})
                    append_receipt({"at": now_iso(), "sha256": job["sha256"], "page": job["page"], "source": job["path"], "error": f"source_mismatch: {error}"})
                    controller.failed["source_mismatch"] = controller.failed.get("source_mismatch", 0) + 1
                except Exception as error:  # NFS hiccup, broken page: not permanent, retried by a later run
                    skipped_this_run.append(job)
                    append_receipt({"at": now_iso(), "sha256": job["sha256"], "page": job["page"], "source": job["path"], "error": f"render: {type(error).__name__}: {error}", "transient": True})
                    log(f"{job['sha256'][:12]} p{job['page']}: render failed, skipped this run: {type(error).__name__}: {error}")
            if not ready:
                attempts.end()
                continue
            render_seconds = round(time.perf_counter() - t_render, 4)
            routes = [route_for(image) for image in images]
            groups: dict = {}
            for job, image, route in zip(ready, images, routes):
                groups.setdefault(route, []).append((job, image))
            requeue: list[dict] = []
            controller.batch_running = True
            for route, members in groups.items():
                if controller.abort.is_set():
                    requeue += [job for job, _ in members]
                    continue
                results, timing = generate_batch(
                    holder.processor,
                    holder.model,
                    [image for _, image in members],
                    args.prompt,
                    args.max_new_tokens,
                    route,
                    controller,
                    holder.drop_ids,
                )
                timing["isolated"] = len(chunk) == 1 and attempts.count(chunk[0]) > 0
                timing["render_seconds"] = render_seconds
                for (job, image), result in zip(members, results):
                    if result["finish"] == "aborted":
                        requeue.append(job)
                    else:
                        commit(job, image, result, timing, route)
            controller.batch_running = False
            attempts.end()
            consecutive_errors = 0
            if requeue:
                log(f"batch abandoned to yield the GPU or stop: {len(requeue)} page(s) back in the queue")
                queue[:0] = requeue
        except torch.cuda.OutOfMemoryError as error:
            controller.batch_running = False
            attempts.end()
            attempts.bump(chunk, f"out of memory: {str(error)[:200]}")
            for job in chunk:
                append_receipt({"at": now_iso(), "sha256": job["sha256"], "page": job["page"], "source": job["path"], "error": "oom", "transient": True})
            log(f"OUT OF MEMORY on {[(j['sha256'][:12], j['page']) for j in chunk]}; unloading and waiting")
            holder.unload()
            queue[:0] = chunk
            controller.blockers = dict(controller.blockers, oom=now_iso())
            time.sleep(30)
        except Exception as error:
            controller.batch_running = False
            attempts.end()
            attempts.bump(chunk, f"{type(error).__name__}: {str(error)[:300]}")
            for job in chunk:
                append_receipt({"at": now_iso(), "sha256": job["sha256"], "page": job["page"], "source": job["path"], "error": f"{type(error).__name__}: {error}", "transient": True})
            log(f"FAILED batch {[(j['sha256'][:12], j['page']) for j in chunk]}: {type(error).__name__}: {error}")
            queue[:0] = chunk
            consecutive_errors += 1
            if args.stop_on_error or consecutive_errors >= 2:
                # A broken GPU context fails every batch: end the process and let
                # systemd start a fresh one (the pages run alone next time).
                controller.request_stop(f"{consecutive_errors} failed batch(es) in a row: {type(error).__name__}")
                exit_code = 3
                break
        finally:
            controller.batch_info = None
            controller.write_status()
    elapsed = time.perf_counter() - t_run
    peak = torch.cuda.max_memory_allocated() / 2**30 if torch.cuda.is_available() else 0
    if exit_code:
        final = "crashed"
    elif (controller.stop_reason or "").startswith("deadline"):
        final = "deadline"
    elif controller.stop_reason:
        final = "stopped"
    else:
        final = "finished"
    controller.state_detail = {"skipped_this_run": len(skipped_this_run), "peak_gib": round(peak, 2)}
    controller.write_status(final=final)
    log(
        f"{final}: {controller.done} page(s) done, {sum(controller.failed.values())} failed "
        f"{controller.failed}, {len(skipped_this_run)} skipped, {elapsed:.1f}s, peak {peak:.2f} GiB"
    )
    return exit_code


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
    convert.add_argument("--force", action="store_true", help="redo pages that already have a .dclg or a .fail.json")
    convert.add_argument("--retry-failed", action="store_true", help="redo pages with a recorded failure")
    convert.add_argument("--max-attempts", type=int, default=2, help="abnormal batch ends before a page is a recorded failure")
    convert.add_argument("--no-validate", action="store_true")
    convert.add_argument("--no-export", action="store_true")
    convert.add_argument("--stop-on-error", action="store_true")
    convert.add_argument("--cpu", action="store_true", help="allow running on the CPU")
    long_run = convert.add_argument_group("long runs")
    long_run.add_argument("--until", help="stop starting batches at this time: ISO ('2026-12-04T08:40') or a span ('8h')")
    long_run.add_argument("--grace-seconds", type=int, default=600, help="abandon a batch still running this long after --until")
    long_run.add_argument("--status", help="status JSON path (default <out>/status.json)")
    long_run.add_argument("--yield-gpu", action="store_true", help="pause and unload while another model or GPU program is loaded or starting")
    long_run.add_argument("--llama-swap", default="http://127.0.0.1:8731", help="llama-swap base URL whose /running is watched")
    long_run.add_argument("--pause-file", help="while this file exists, yield as if another tenant held the GPU")
    long_run.add_argument("--quiet-seconds", type=int, default=120, help="quiet time after a yield before reloading")
    long_run.add_argument("--min-mem-gib", type=float, default=8.0, help="yield while MemAvailable is below this")
    long_run.add_argument("--hot-c", type=float, default=95.0, help="pause between batches at this CPU or GPU temperature")
    long_run.add_argument("--cool-c", type=float, default=85.0, help="resume below this temperature")
    long_run.add_argument("--poll-seconds", type=float, default=10.0, help="monitor sampling interval")
    long_run.add_argument("--no-monitor", action="store_true", help=argparse.SUPPRESS)
    convert.set_defaults(func=cmd_convert)

    check = sub.add_parser("validate", help="validate .dclg files with the DocLang reference toolkit")
    check.add_argument("files", nargs="+")
    check.set_defaults(func=cmd_validate)

    derive = sub.add_parser("export", help="derive .md and .json from .dclg files")
    derive.add_argument("files", nargs="+")
    derive.add_argument("--out", help="directory for the derived files (default: beside each .dclg)")
    derive.set_defaults(func=cmd_export)

    rerender = sub.add_parser("rerender", help="re-derive .md (with provenance) for every committed page of a convert --out")
    rerender.add_argument("--out", required=True)
    rerender.set_defaults(func=cmd_rerender)

    args = parser.parse_args(argv)
    if getattr(args, "batch", 1) < 1:
        raise SystemExit("granite-docling: --batch must be at least 1")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
