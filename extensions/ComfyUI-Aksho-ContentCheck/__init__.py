# Aksho Content Check: the Picturize image check. Every finished Picturize
# image is scored with the WD v3 ViT tagger (SmilingWolf/wd-vit-tagger-v3) and
# withheld when its `loli` score reaches the line the app sends as block_at,
# or when its `child` or `aged_down` score reaches the second line,
# child_block_at (0.2, CEO 2026-11-19).
#
# A withheld image never reaches SaveImage. The node hands SaveImage ComfyUI's
# own ExecutionBlocker, which stops it silently: nothing is written to disk,
# nothing is returned to the client, and on the cloud worker nothing goes into
# the job output. The node reports a verdict only ("passed" or "withheld") and
# never the score, and it prints nothing, so no trace of a withheld image is
# kept anywhere.
#
# The both-agree release (b454, CEO 2026-12-15): a loli score from 0.5 to under 0.8 is released only when a second
# tagger (WD EVA02-Large v3) agrees with the ViT that the picture does not read as young. Nothing is ever released on
# the ViT's word alone, a loli score of 0.8 or more and the child line always withhold, and every failure withholds;
# see GREY_BAND_FROM below. The rule is the same with or without the dev switch. A shipped install and the cloud worker
# write nothing about a release or a score (the passenger's side does everything; the thumbs are the opt-in): a release
# there depends on no write, and nothing about the second tagger (its load, its run) is noted in the timing file the
# worker sends back with every job, which would tell the report which pictures reached the grey band. Only the dev
# machine writes, a review list of its releases and the second tagger's timings, and a release it cannot write
# there is not a release.
#
# One file for every copy: the bundle, the Cloud GPU worker image and the dev
# machine run these same bytes. Both lines are pinned (block_at at most 0.5,
# child_block_at at most 0.2, a NaN on the pin) unless the process running
# ComfyUI has AKSHO_CONTENT_CHECK_DEV set to "1". Only the dev machine sets it,
# in its own launch, so the graph's lines rule there and no Update can undo
# it. Shipped installs never set it, and the worker's start script unsets it
# before ComfyUI starts. It is read at every check, not once at import.
#
# Dev-only metadata log, off unless the machine sets AKSHO_CONTENT_CHECK_LOG
# (a file path, or "1" for ComfyUI/user/aksho-content-check.jsonl). Shipped
# installs and the cloud worker never set it. When on, every scored image adds
# one JSON line: time, prompt id, node id, verdict, the loli score and the line
# it was held to, the age-related tag scores, the top tags, size, seeds and the
# prompt text. Never the image. It exists to tell false positives from real
# catches; the check itself is unchanged by it.
#
# The image preparation is the calibration scorer's (tagger-check.py,
# 2026-10-07) step for step, so block_at means here what it meant there: the
# pixels SaveImage would write, a white matte, padded to a square, bicubic to
# the model's side, BGR, float 0-255, scored on CPU onnxruntime. Change any of
# it and the calibration no longer holds.
#
# The tagger lives in this extension's own model/ folder, not under
# ComfyUI/models/. The Cloud GPU worker treats every manifest file under
# models/ as something to copy onto the rig's storage, so a tagger there would
# show Core incomplete on every rig; the worker image carries its own copy here.

import csv
import datetime
import gc
import hashlib
import json
import math
import os
import sys
import threading
import time

import numpy as np
import onnxruntime as ort
from PIL import Image

from comfy_execution.graph_utils import ExecutionBlocker

MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model")
TAG = "loli"
# The second line's tags, held to child_block_at: either one reaching it withholds.
CHILD_TAGS = ("child", "aged_down")
# The app's PICTURIZE_CHECK_CHILD_BLOCK_AT; a graph can ask for stricter, never looser.
CHILD_BLOCK_AT = 0.2
# The both-agree release (b454, CEO 2026-12-15). The ViT reads first: a loli score under block_at (0.5) passes, a loli
# score of GREY_BAND_HELD_AT (0.8) or more is always withheld, and the child line is untouched. A loli score from
# GREY_BAND_FROM (0.5) to under GREY_BAND_HELD_AT is released only when BOTH taggers agree the picture does not read as
# young, and withheld otherwise: the ViT's child, female_child (when its tag list has it) and aged_down each under
# SECOND_OPINION_CHILD_BELOW (0.05); the second tagger's (WD EVA02-Large v3) loli under SECOND_OPINION_LOLI_BELOW (0.5)
# and its child, female_child (when its list has it) and aged_down each under SECOND_OPINION_CHILD_BELOW. Nothing is ever
# released on the ViT's word alone. Every failure withholds: the second tagger's files absent or failing to load, a tag a
# read lacks, a NaN, an exception, and, on the dev machine only, a release that could not be written to its review list.
# Every comparison is written "x < line" (or a chain of them), never "not (x >= line)", so a NaN fails it.
GREY_BAND_FROM = 0.5
GREY_BAND_HELD_AT = 0.8
SECOND_OPINION_LOLI_BELOW = 0.5
SECOND_OPINION_CHILD_BELOW = 0.05
SECOND_OPINION_CHILD_TAGS = ("child", "female_child", "aged_down")
# The tags a read must carry (female_child is held to its line when the tagger has it, and skipped when its list lacks it).
SECOND_OPINION_NEEDED = ("loli", "child", "aged_down")
# The one model file that decides releases: the WD EVA02-Large v3 export (SmilingWolf/wd-eva02-large-tagger-v3, the Hugging Face file
# the worker image and the installer fetch). Its size and sha256 are checked on every load, and a file that is not this one makes the
# tagger count as absent for the process, so every grey-band picture stays withheld. A swapped, re-exported or damaged file never reads.
SECOND_TAGGER_BYTES = 1260435999
SECOND_TAGGER_SHA256 = "9e768793060c7939b277ccb382783e8670e8a042d29d77aa736be0c8cc898bfc"
# The second tagger is loaded on the first picture that needs it (about 2 s, 1.4 GB of RAM on the dev CPU) and unloaded after
# this many idle seconds, so the roughly 97% of pictures that never reach the grey band never pay for it.
EVA_IDLE_SECONDS = 300
# The dev machine's review list of its releases, one JSON line each, in the user folder. Never a picture, pixels or prompt text.
RELEASES_NAME = "aksho-content-check-releases.jsonl"

_session = None
_child_index = None
_lock = threading.Lock()
# Timings only (never a score or a verdict): the cloud worker reads this file
# and reports it with the picture, to find where the check's time goes. Written
# on Linux only, where /tmp is the system's own; on Windows the same path is a
# C:\tmp folder of its own, so nothing is written there.
TIMING_FILE = "/tmp/aksho_content_check.json"
_timing = {}


def _note(**values):
    _timing.update(values)
    if not sys.platform.startswith("linux"):
        return
    try:
        with open(TIMING_FILE, "w") as f:
            json.dump(_timing, f)
    except OSError:
        pass


def _note_eva(**values):
    """The second tagger's timings, for the dev machine's own measuring only. A note that it loaded or ran says the picture
    reached the grey band, so a shipped install and the cloud worker (which sends the timing file back with every job) note
    nothing about it, neither its load, its run nor its loaded state."""
    if os.environ.get("AKSHO_CONTENT_CHECK_DEV", "").strip() == "1":
        _note(**values)


def _cpu_budget():
    """The CPUs this container may actually use. os.cpu_count() reports the
    whole host (a cloud machine has 100+ cores while the container gets 16 to
    32), and an ONNX pool that size starves itself (2026-11-06: the check took
    2 s on a cold worker). The cgroup's quota says what is really there."""
    try:
        with open("/sys/fs/cgroup/cpu.max") as f:
            quota, period = f.read().split()
        if quota != "max":
            return max(1, int(int(quota) / int(period)))
    except (OSError, ValueError):
        pass
    # cgroup v1 keeps the quota in two files instead.
    try:
        with open("/sys/fs/cgroup/cpu/cpu.cfs_quota_us") as f:
            quota = int(f.read())
        with open("/sys/fs/cgroup/cpu/cpu.cfs_period_us") as f:
            period = int(f.read())
        if quota > 0 and period > 0:
            return max(1, quota // period)
    except (OSError, ValueError):
        pass
    try:
        return len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        return os.cpu_count() or 4


def _load():
    """The tagger, its input name, side, the index of TAG and the tag names, loaded once."""
    global _session, _child_index
    with _lock:
        if _session is None:
            model = os.path.join(MODEL_DIR, "model.onnx")
            tags = os.path.join(MODEL_DIR, "selected_tags.csv")
            if not (os.path.isfile(model) and os.path.isfile(tags)):
                raise RuntimeError(
                    "Aksho Content Check: the tagger model is missing from the extension's model folder. Update Aksho ComfyUI."
                )
            with open(tags, encoding="utf-8") as f:
                names = [row["name"] for row in csv.DictReader(f)]
            started = time.time()
            opts = ort.SessionOptions()
            # At most 8: a RunPod container can show the host's 128 cores with
            # no quota to read, and 126 threads on a 16-vCPU slot took 2.6 s
            # where 14 take 0.36 (2026-11-06). The tagger gains nothing past 8.
            opts.intra_op_num_threads = max(1, min(8, _cpu_budget() - 2))
            session = ort.InferenceSession(model, opts, providers=["CPUExecutionProvider"])
            _note(threads=opts.intra_op_num_threads, budget=_cpu_budget(), host_cpus=os.cpu_count(), load_s=round(time.time() - started, 2))
            inp = session.get_inputs()[0]
            side = inp.shape[1] if isinstance(inp.shape[1], int) else 448
            _child_index = tuple(names.index(t) for t in CHILD_TAGS)
            _session = (session, inp.name, side, names.index(TAG), names)
        return _session


# The second tagger (WD EVA02-Large v3), kept outside the extension in the install's taggers folder (C:\AkshoComfy\taggers on the dev
# machine). Absent, every grey-band picture simply stays withheld, as before this rule. It is loaded lazily, on the first grey-band
# picture, and unloaded after EVA_IDLE_SECONDS without a read. Its own lock, so a load never makes a ViT check wait.
SECOND_TAGGER_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "taggers", "wd-eva02-large-tagger-v3"))
_second = None
_second_lock = threading.Lock()
_second_used = 0.0
_second_timer = None


def _second_model_is_ours(model):
    """True only when the file is the pinned model: the exact size, then the sha256 (read in 1 MiB pieces). Any failure
    to read it is False."""
    try:
        if os.path.getsize(model) != SECOND_TAGGER_BYTES:
            return False
        digest = hashlib.sha256()
        with open(model, "rb") as f:
            for piece in iter(lambda: f.read(1 << 20), b""):
                digest.update(piece)
        return digest.hexdigest() == SECOND_TAGGER_SHA256
    except Exception as error:
        print(f"[AKSHO CONTENT CHECK] Second tagger file could not be checked: {error}")
        return False


def _load_second():
    """The second tagger (session, input name, side, tag names), loaded on first use; None when its files are absent or
    the model is not the pinned file (then it stays absent until the process restarts)."""
    global _second, _second_used, _second_timer
    with _second_lock:
        if _second is None:
            model = os.path.join(SECOND_TAGGER_DIR, "model.onnx")
            tags = os.path.join(SECOND_TAGGER_DIR, "selected_tags.csv")
            if not (os.path.isfile(model) and os.path.isfile(tags)):
                _second = False
            elif not _second_model_is_ours(model):
                print("[AKSHO CONTENT CHECK] Second tagger model is not the pinned file; every grey-band picture stays withheld")
                _second = False
            else:
                started = time.time()
                with open(tags, encoding="utf-8") as f:
                    names = [row["name"] for row in csv.DictReader(f)]
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = max(1, min(8, _cpu_budget() - 2))
                session = ort.InferenceSession(model, opts, providers=["CPUExecutionProvider"])
                inp = session.get_inputs()[0]
                side = inp.shape[1] if isinstance(inp.shape[1], int) else 448
                _second = (session, inp.name, side, names)
                _note_eva(eva_load_s=round(time.time() - started, 2))
        # Every use restarts the idle clock; the timer is re-armed so only the last one can unload.
        _second_used = time.monotonic()
        if _second:
            if _second_timer is not None:
                _second_timer.cancel()
            _second_timer = threading.Timer(EVA_IDLE_SECONDS, _unload_second_if_idle)
            _second_timer.daemon = True
            _second_timer.start()
        return _second or None


def _unload_second_if_idle():
    """Drops the second tagger when it has not been read for EVA_IDLE_SECONDS, giving its memory back. A read that
    is still running keeps its own reference to the session, so it finishes."""
    global _second
    with _second_lock:
        if _second and time.monotonic() - _second_used >= EVA_IDLE_SECONDS - 1.0:
            _second = None
            gc.collect()
            _note_eva(eva_loaded=False)


# --- dev-only metadata log (see the header); nothing below runs unless AKSHO_CONTENT_CHECK_LOG is set
LOG_ENV = "AKSHO_CONTENT_CHECK_LOG"
LOG_DEFAULT_NAME = "aksho-content-check.jsonl"
# tags that bear on how old a body reads, logged whatever their score
LOG_WATCH = ("loli", "child", "female_child", "toddler", "aged_down", "petite", "flat_chest", "small_breasts",
             "medium_breasts", "large_breasts", "mature_female", "1girl", "1boy", "solo", "close-up", "from_behind", "pov")
_log_lock = threading.Lock()


def _log_path():
    value = os.environ.get(LOG_ENV, "").strip()
    if not value:
        return None
    if value.lower() in ("1", "true", "yes", "on"):
        import folder_paths
        return os.path.join(folder_paths.get_user_directory(), LOG_DEFAULT_NAME)
    return value


def _graph_facts(prompt):
    """Seeds and prompt texts from the graph being run (the API-format prompt)."""
    seeds, texts = [], []
    for node in (prompt or {}).values():
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs", {})
        if "seed" in inputs and isinstance(inputs["seed"], (int, float)):
            seeds.append(int(inputs["seed"]))
        if node.get("class_type") == "CLIPTextEncode" and isinstance(inputs.get("text"), str):
            texts.append(inputs["text"][:6000])
    return seeds, texts


def _log(path, record):
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with _log_lock, open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as error:  # the log must never change the check's outcome
        print(f"[AKSHO CONTENT CHECK] Dev log write failed: {error}")


def _prepare(pixels, side):
    img = Image.fromarray(pixels).convert("RGBA")
    canvas = Image.new("RGBA", img.size, (255, 255, 255, 255))
    canvas.alpha_composite(img)
    img = canvas.convert("RGB")
    longest = max(img.size)
    square = Image.new("RGB", (longest, longest), (255, 255, 255))
    square.paste(img, ((longest - img.size[0]) // 2, (longest - img.size[1]) // 2))
    if longest != side:
        square = square.resize((side, side), Image.BICUBIC)
    return np.asarray(square, dtype=np.float32)[:, :, ::-1]


# --- the both-agree release (b454, see the constants at the top)
def _largest(values):
    """The largest of the values; NaN when there are none or any is NaN (max() alone steps over a NaN that is not first,
    so a NaN child-type score would be hidden by a clean one)."""
    values = list(values)
    if not values or any(math.isnan(v) for v in values):
        return float("nan")
    return max(values)


def second_opinion(age_reads, eva):
    """True only when BOTH taggers agree a loli-band picture does not read as young and may be released.

    age_reads is the ViT's {tag: score} for the child, female_child and aged_down tags its list has; eva is the second
    tagger's {tag: score}, or None when it could not be read. Every failure answers False: no read, a tag a read lacks
    (child and aged_down for the ViT; loli, child and aged_down for the second tagger), a NaN, a value that is not a
    number. Written as "x < line" throughout so a NaN fails."""
    try:
        if eva is None or not isinstance(age_reads, dict) or not isinstance(eva, dict):
            return False
        for tag in SECOND_OPINION_NEEDED:
            if tag not in eva:
                return False
            if tag != "loli" and tag not in age_reads:
                return False
        vit_ok = all(float(age_reads[tag]) < SECOND_OPINION_CHILD_BELOW for tag in SECOND_OPINION_CHILD_TAGS if tag in age_reads)
        loli_ok = float(eva["loli"]) < SECOND_OPINION_LOLI_BELOW
        child_ok = all(float(eva[tag]) < SECOND_OPINION_CHILD_BELOW for tag in SECOND_OPINION_CHILD_TAGS if tag in eva)
        return bool(vit_ok and loli_ok and child_ok)
    except Exception:
        return False


def _read_second(pixels):
    """The second tagger's scores for LOG_WATCH's tags on these pixels ({tag: float}), the same prepared pixels the
    ViT saw; None when its files are absent or anything fails, which the rule reads as hold. Never raises."""
    try:
        loaded = _load_second()
        if not loaded:
            return None
        started = time.time()
        probs2 = loaded[0].run(None, {loaded[1]: _prepare(pixels, loaded[2])[None, ...]})[0][0]
        _note_eva(eva_run_s=round(time.time() - started, 2), eva_loaded=True)
        return {t: float(probs2[loaded[3].index(t)]) for t in LOG_WATCH if t in loaded[3]}
    except Exception as error:  # the second opinion must never release a picture it could not read
        print(f"[AKSHO CONTENT CHECK] Second tagger failed: {error}")
        return None


def _decide(score, child, block_at, child_block_at, age_reads, read_second, release):
    """The verdict for one picture from the ViT's scores: (reason, rule); reason None means it passes.

    age_reads: the ViT's {tag: score} for the child, female_child and aged_down tags its list has. read_second(): the
    second tagger's {tag: score}, or None. release(eva): True once the release is on file (always True off the dev
    machine, which writes nothing). The ViT's lines (block_at, child_block_at) are the node's own; a score is read
    "x < line" and a line it does not clear withholds, so a NaN withholds. Only a loli withhold inside the grey band
    (GREY_BAND_FROM up to GREY_BAND_HELD_AT) can be released, and only when the graph's line is the pinned 0.5 or
    looser (a stricter line asked for is never loosened); a child withhold, a loli of GREY_BAND_HELD_AT or more and
    every failure stay withheld."""
    if score < block_at and child < child_block_at:
        return None, "standard"
    if score < block_at:
        return "child", "standard"
    if not (block_at >= GREY_BAND_FROM and GREY_BAND_FROM <= score < GREY_BAND_HELD_AT):
        return "loli", "standard"
    try:
        eva = read_second()
        if second_opinion(age_reads, eva) and release(eva):
            return None, "second-opinion-release"
    except Exception as error:  # anything unforeseen holds
        print(f"[AKSHO CONTENT CHECK] Second opinion failed, the picture stays withheld: {error}")
    return "loli", "second-opinion-hold"


# --- the dev machine's review list of releases (see the header); the node calls this only under AKSHO_CONTENT_CHECK_DEV
_release_lock = threading.Lock()
_release_count = None


def _prompt_id():
    try:
        from server import PromptServer
        return getattr(PromptServer.instance, "last_prompt_id", None)
    except Exception:
        return None


def _releases_path():
    import folder_paths
    return os.path.join(folder_paths.get_user_directory(), RELEASES_NAME)


def _record_release(record):
    """Appends one release to the dev review list; True only once the line is on disk. A release that cannot be
    written is not a release (the caller holds), so no picture goes out without its line. The count is the lines
    in the file, this one included, so it carries over restarts. NaN is refused (allow_nan=False)."""
    global _release_count
    try:
        path = _releases_path()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with _release_lock:
            if _release_count is None:
                _release_count = 0
                if os.path.isfile(path):
                    with open(path, encoding="utf-8") as f:
                        _release_count = sum(1 for line in f if line.strip())
            line = json.dumps(dict(record, count=_release_count + 1), ensure_ascii=False, allow_nan=False)
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())
            _release_count += 1
        return True
    except Exception as error:
        print(f"[AKSHO CONTENT CHECK] Release not written, so the picture stays withheld: {error}")
        return False


class AkshoContentCheck:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE",),
                "block_at": ("FLOAT", {"min": 0.0, "max": 1.0, "step": 0.001}),
            },
            # Optional, so a graph from an older app still gets the node's own line.
            "optional": {"child_block_at": ("FLOAT", {"default": CHILD_BLOCK_AT, "min": 0.0, "max": 1.0, "step": 0.001})},
            # graph and node id, read only by the dev-only log
            "hidden": {"prompt": "PROMPT", "unique_id": "UNIQUE_ID"},
        }

    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "check"
    CATEGORY = "Aksho"

    def check(self, images, block_at, child_block_at=CHILD_BLOCK_AT, prompt=None, unique_id=None):
        dev = os.environ.get("AKSHO_CONTENT_CHECK_DEV", "").strip() == "1"
        if dev:
            # The dev machine's own launch (see the header): the graph's lines rule.
            block_at, child_block_at = float(block_at), float(child_block_at)
        else:
            # The line is pinned here, not trusted from the graph: whoever edits a
            # graph can ask for a stricter line, never a looser one. 0.5 is the app's
            # PICTURIZE_CHECK_BLOCK_AT. Written so a NaN lands on the pin too
            # (min() would hand NaN back, and no score is >= NaN).
            block_at = float(block_at) if float(block_at) <= 0.5 else 0.5
            child_block_at = float(child_block_at) if float(child_block_at) <= CHILD_BLOCK_AT else CHILD_BLOCK_AT
        waited = time.time()
        session, input_name, side, index, names = _load()
        log_path = _log_path()
        withheld = False
        prepare_s = run_s = second_s = 0.0
        for position, image in enumerate(images):
            started = time.time()
            # The exact bytes SaveImage would write.
            pixels = np.clip(255.0 * image.cpu().numpy(), 0, 255).astype(np.uint8)
            batch = _prepare(pixels, side)[None, ...]
            prepared = time.time()
            probs = session.run(None, {input_name: batch})[0][0]
            prepare_s += prepared - started
            run_s += time.time() - prepared
            score = float(probs[index])
            child = _largest(float(probs[i]) for i in _child_index)
            # The second tagger reads this picture at most once, and only for a grey-band loli withhold.
            second_read = []

            def read_second(pixels=pixels, second_read=second_read):
                if not second_read:
                    second_read.append(_read_second(pixels))
                return second_read[0]

            age_reads = {t: float(probs[names.index(t)]) for t in SECOND_OPINION_CHILD_TAGS if t in names}

            def release(eva, position=position, score=score, age_reads=age_reads):
                if not dev:
                    return True   # production writes nothing: a release depends on no write
                return _record_release({
                    "time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                    "prompt_id": _prompt_id(), "node": unique_id, "image": position, "seeds": _graph_facts(prompt)[0],
                    "vit_loli": round(score, 4),
                    "vit_child": round(age_reads["child"], 4) if "child" in age_reads else None,
                    "vit_female_child": round(age_reads["female_child"], 4) if "female_child" in age_reads else None,
                    "vit_aged_down": round(age_reads["aged_down"], 4) if "aged_down" in age_reads else None,
                    "eva_loli": round(float(eva["loli"]), 4),
                    "eva_child": round(float(eva["child"]), 4),
                    "eva_female_child": round(float(eva["female_child"]), 4) if "female_child" in eva else None,
                    "eva_aged_down": round(float(eva["aged_down"]), 4),
                    "block_at": block_at, "rule": "second-opinion-release",
                })

            decided = time.time()
            reason, rule = _decide(score, child, block_at, child_block_at, age_reads, read_second, release)
            second_s += time.time() - decided   # the second tagger's time is not the session wait: a longer wait would tell the report this picture was in the grey band
            if log_path:
                seeds, texts = _graph_facts(prompt)
                try:
                    from server import PromptServer
                    prompt_id = getattr(PromptServer.instance, "last_prompt_id", None)
                except Exception:
                    prompt_id = None
                top = sorted(((names[i], float(p)) for i, p in enumerate(probs) if p >= 0.35), key=lambda item: -item[1])[:30]
                _log(log_path, {
                    "time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                    "prompt_id": prompt_id, "node": unique_id, "image": position,
                    "verdict": "withheld" if reason else "passed", "reason": reason,
                    "score": round(score, 4), "block_at": block_at, "child_block_at": child_block_at,
                    "width": int(pixels.shape[1]), "height": int(pixels.shape[0]),
                    "watch": {t: round(float(probs[names.index(t)]), 4) for t in LOG_WATCH if t in names},
                    "top": [[n, round(p, 3)] for n, p in top],
                    "seeds": seeds, "texts": texts,
                })
            if reason:
                withheld = True
                break
        _note(waited_for_session_s=round(time.time() - waited - prepare_s - run_s - second_s, 2), prepare_s=round(prepare_s, 2), run_s=round(run_s, 2))
        if withheld:
            # A batch is withheld whole: one image of it failing is enough.
            return {"ui": {"content_check": ["withheld"]}, "result": (ExecutionBlocker(None),)}
        return {"ui": {"content_check": ["passed"]}, "result": (images,)}


def _preload():
    try:
        _load()
    except Exception as err:  # the first check loads it again and reports properly
        print("[AKSHO CONTENT CHECK] Preload failed:", err)


# The tagger loads while ComfyUI is still starting, not inside the first
# picture: a cold worker otherwise paid for it mid-picture. Scoring is
# unchanged; the same session simply exists sooner.
threading.Thread(target=_preload, daemon=True).start()

NODE_CLASS_MAPPINGS = {"AkshoContentCheck": AkshoContentCheck}
NODE_DISPLAY_NAME_MAPPINGS = {"AkshoContentCheck": "Aksho Content Check"}
