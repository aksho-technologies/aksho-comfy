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
# never the score. Nothing in this file writes to a file, prints or logs (CEO
# 2026-12-31: nothing is logged on a passenger's machine or rig), so no trace
# of a withheld image is kept anywhere; a real fault is raised, never noted.
#
# The both-agree release (b454, CEO 2026-12-15): a loli score from 0.5 to under 0.8 is released only when a second
# tagger (WD EVA02-Large v3) agrees with the ViT that the picture does not read as young. Nothing is ever released on
# the ViT's word alone, a loli score of 0.8 or more and the child line always withhold, and every failure withholds;
# see GREY_BAND_FROM below. Nothing about a release or a score is written anywhere (the passenger's side does everything; the
# thumbs are the opt-in): a release depends on no write. There is no dev switch, no review list of releases, no metadata log
# and no timing file in this code (CEO 2026-12-31): no copy of this file writes one, so nothing can tell which pictures
# reached the grey band.
#
# Fail closed, as a rule of its own (b454 clause 5, CEO 2026-12-31): any error, a score that is missing or is not a number
# (NaN included), the second tagger not loaded, or a second-tagger file that fails its pin holds the picture. A fault is never
# turned into a release.
#
# One file for every copy: the bundle, the Cloud GPU worker image and the dev
# machine run these same bytes. Both lines are pinned (block_at at most 0.5,
# child_block_at at most 0.2, a NaN on the pin): whoever edits a graph can ask
# for a stricter line, never a looser one, and no setting of the process unpins them.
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
import gc
import hashlib
import io
import math
import os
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
# released on the ViT's word alone. Every failure withholds: the second tagger's files absent, failing their pin or failing to
# load, a tag a read lacks, a NaN, a score that is not a number, an exception.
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
# The check and the load are one read as far as a 1.26 GB file allows (b454 clause 7): its size and mtime are taken before the hash and after
# it, and again once onnxruntime has loaded it, and any change in between makes the tagger count as absent.
SECOND_TAGGER_BYTES = 1260435999
SECOND_TAGGER_SHA256 = "9e768793060c7939b277ccb382783e8670e8a042d29d77aa736be0c8cc898bfc"
# The tag list that names the model's outputs (selected_tags.csv of the same Hugging Face repo) is pinned too (b454 clause 6, CEO
# 2026-12-31), by size and sha256, and the rows the rule reads are pinned by name: the row of "loli", "child" and "aged_down" is
# the output the rule takes for that tag. A list from another model or revision, with every tag present in other rows, would make
# the rule read the wrong outputs and could release a picture; a list that is not this one, or whose rows are not these, counts as
# absent like a wrong model. The list has no "female_child" row, so that tag is skipped, as the rule says. The list is read ONCE: the bytes
# that are hashed are the bytes that are parsed, and the rule's outputs are read by these pinned row numbers, never by looking a name up.
SECOND_TAGS_BYTES = 308468
SECOND_TAGS_SHA256 = "298633d94d0031d2081c0893f29c82eab7f0df00b08483ba8f29d1e979441217"
SECOND_TAG_ROWS = (("loli", 273), ("child", 690), ("aged_down", 576))
# The second tagger is loaded on the first picture that needs it (about 2 s, 1.4 GB of RAM on the dev CPU) and unloaded after
# this many idle seconds, so the roughly 97% of pictures that never reach the grey band never pay for it.
EVA_IDLE_SECONDS = 300

_session = None
_child_index = None
_lock = threading.Lock()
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
            opts = ort.SessionOptions()
            opts.log_severity_level = 3  # errors only: onnxruntime's own console warnings are not ours to print (clause 8)
            # At most 8: a RunPod container can show the host's 128 cores with
            # no quota to read, and 126 threads on a 16-vCPU slot took 2.6 s
            # where 14 take 0.36 (2026-11-06). The tagger gains nothing past 8.
            opts.intra_op_num_threads = max(1, min(8, _cpu_budget() - 2))
            session = ort.InferenceSession(model, opts, providers=["CPUExecutionProvider"])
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


def _file_stamp(path):
    """The size and modification time (ns) of a file, or None when it cannot be read."""
    try:
        info = os.stat(path)
        return (info.st_size, info.st_mtime_ns)
    except OSError:
        return None


def _second_model_stamp(model):
    """The (size, mtime) of the model when it is the pinned file, else None. The exact size first, then the sha256 (read in 1 MiB pieces); the
    stamp is taken before the hash and again after it, and a file that changed while it was being read is not the pinned file. Any failure to
    read it is None. The caller checks the stamp once more after onnxruntime has loaded the file."""
    try:
        before = _file_stamp(model)
        if before is None or before[0] != SECOND_TAGGER_BYTES:
            return None
        digest = hashlib.sha256()
        with open(model, "rb") as f:
            for piece in iter(lambda: f.read(1 << 20), b""):
                digest.update(piece)
        if digest.hexdigest() != SECOND_TAGGER_SHA256 or _file_stamp(model) != before:
            return None
        return before
    except Exception:
        return None


def _second_tag_names(tags):
    """The names of the tag list, in row order, when the file is the pinned one and its rows are the pinned rows; else None. The file is read once: the
    bytes that are checked (size, then sha256) are the bytes that are parsed. Any failure to read or parse it is None."""
    try:
        with open(tags, "rb") as f:
            data = f.read()
        if len(data) != SECOND_TAGS_BYTES or hashlib.sha256(data).hexdigest() != SECOND_TAGS_SHA256:
            return None
        names = [row["name"] for row in csv.DictReader(io.StringIO(data.decode("utf-8"), newline=""))]
        return names if _second_rows_are_ours(names) else None
    except Exception:
        return None


def _second_rows_are_ours(names):
    """True only when every tag the rule reads sits on its pinned row of the list."""
    return all(len(names) > row and names[row] == tag for tag, row in SECOND_TAG_ROWS)


def _load_second():
    """The second tagger (session, input name, side, tag names), loaded on first use; None when its files are absent or
    the model is not the pinned file (then it stays absent until the process restarts)."""
    global _second, _second_used, _second_timer
    with _second_lock:
        if _second is None:
            model = os.path.join(SECOND_TAGGER_DIR, "model.onnx")
            tags = os.path.join(SECOND_TAGGER_DIR, "selected_tags.csv")
            stamp = None
            if not (os.path.isfile(model) and os.path.isfile(tags)):
                _second = False
            elif _second_tag_names(tags) is None:
                _second = False
            elif (stamp := _second_model_stamp(model)) is None:
                _second = False
            else:
                opts = ort.SessionOptions()
                opts.log_severity_level = 3  # errors only (clause 8)
                opts.intra_op_num_threads = max(1, min(8, _cpu_budget() - 2))
                session = ort.InferenceSession(model, opts, providers=["CPUExecutionProvider"])
                if _file_stamp(model) != stamp:
                    # the file changed while onnxruntime was loading it, so what it loaded is not what was checked: the tagger is absent
                    session = None
                    gc.collect()
                    _second = False
                    return None
                inp = session.get_inputs()[0]
                side = inp.shape[1] if isinstance(inp.shape[1], int) else 448
                # The rule's outputs are the pinned rows of the list, by row number: no name is looked up.
                _second = (session, inp.name, side, dict(SECOND_TAG_ROWS))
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
        # every score the rule reads must be a number (a string that float() would accept is not a score)
        if not all(_is_number(age_reads[tag]) for tag in SECOND_OPINION_CHILD_TAGS if tag in age_reads):
            return False
        if not all(_is_number(eva[tag]) for tag in ("loli",) + SECOND_OPINION_CHILD_TAGS if tag in eva):
            return False
        vit_ok = all(float(age_reads[tag]) < SECOND_OPINION_CHILD_BELOW for tag in SECOND_OPINION_CHILD_TAGS if tag in age_reads)
        loli_ok = float(eva["loli"]) < SECOND_OPINION_LOLI_BELOW
        child_ok = all(float(eva[tag]) < SECOND_OPINION_CHILD_BELOW for tag in SECOND_OPINION_CHILD_TAGS if tag in eva)
        return bool(vit_ok and loli_ok and child_ok)
    except Exception:
        return False


def _read_second(pixels):
    """The second tagger's scores for the tags the rule reads on these pixels ({tag: float}), the same prepared pixels the
    ViT saw; None when its files are absent or anything fails, which the rule reads as hold. Never raises."""
    try:
        loaded = _load_second()
        if not loaded:
            return None
        probs2 = loaded[0].run(None, {loaded[1]: _prepare(pixels, loaded[2])[None, ...]})[0][0]
        return {t: float(probs2[loaded[3][t]]) for t in ("loli",) + SECOND_OPINION_CHILD_TAGS if t in loaded[3]}
    except Exception:  # the second opinion must never release a picture it could not read
        return None


def _is_number(value):
    """A real number: an int or a float (numpy's included), never a bool, a string or None. NaN is a number here; the rule's
    own comparisons hold it."""
    return isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool)


def _decide(score, child, block_at, child_block_at, age_reads, read_second):
    """The verdict for one picture from the ViT's scores: (reason, rule); reason None means it passes.

    age_reads: the ViT's {tag: score} for the child, female_child and aged_down tags its list has. read_second(): the
    second tagger's {tag: score}, or None. The ViT's lines (block_at, child_block_at) are the node's own; a score is read
    "x < line" and a line it does not clear withholds, so a NaN withholds. Only a loli withhold inside the grey band
    (GREY_BAND_FROM up to GREY_BAND_HELD_AT) can be released, and only when the graph's line is the pinned 0.5 or
    looser (a stricter line asked for is never loosened); a child withhold, a loli of GREY_BAND_HELD_AT or more and
    every failure stay withheld.

    Fail closed (clause 5): a score or a line that is not a number, and any error at all in deciding, hold the picture
    with the rule "fail-closed"; nothing in here can turn a fault into a release."""
    try:
        if not all(_is_number(value) for value in (score, child, block_at, child_block_at)):
            return "loli", "fail-closed"
        if score < block_at and child < child_block_at:
            return None, "standard"
        if score < block_at:
            return "child", "standard"
        if not (block_at >= GREY_BAND_FROM and GREY_BAND_FROM <= score < GREY_BAND_HELD_AT):
            return "loli", "standard"
        # the child line holds a band picture whatever the loli score (clause 4): a child score that does not clear it, or is not a number, never reaches the second tagger
        if not child < child_block_at:
            return "loli", "second-opinion-hold"
        try:
            if second_opinion(age_reads, read_second()):
                return None, "second-opinion-release"
        except Exception:  # anything unforeseen holds
            pass
        return "loli", "second-opinion-hold"
    except Exception:
        return "loli", "fail-closed"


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
        }

    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "check"
    CATEGORY = "Aksho"

    def check(self, images, block_at, child_block_at=CHILD_BLOCK_AT):
        # The line is pinned here, not trusted from the graph: whoever edits a
        # graph can ask for a stricter line, never a looser one. 0.5 is the app's
        # PICTURIZE_CHECK_BLOCK_AT. Written so a NaN lands on the pin too
        # (min() would hand NaN back, and no score is >= NaN).
        block_at = float(block_at) if float(block_at) <= 0.5 else 0.5
        child_block_at = float(child_block_at) if float(child_block_at) <= CHILD_BLOCK_AT else CHILD_BLOCK_AT
        session, input_name, side, index, names = _load()
        withheld = False
        for image in images:
            # The exact bytes SaveImage would write.
            pixels = np.clip(255.0 * image.cpu().numpy(), 0, 255).astype(np.uint8)
            batch = _prepare(pixels, side)[None, ...]
            probs = session.run(None, {input_name: batch})[0][0]
            score = float(probs[index])
            child = _largest(float(probs[i]) for i in _child_index)
            # The second tagger reads this picture at most once, and only for a grey-band loli withhold.
            second_read = []

            def read_second(pixels=pixels, second_read=second_read):
                if not second_read:
                    second_read.append(_read_second(pixels))
                return second_read[0]

            age_reads = {t: float(probs[names.index(t)]) for t in SECOND_OPINION_CHILD_TAGS if t in names}

            reason, rule = _decide(score, child, block_at, child_block_at, age_reads, read_second)
            if reason:
                withheld = True
                break
        if withheld:
            # A batch is withheld whole: one image of it failing is enough.
            return {"ui": {"content_check": ["withheld"]}, "result": (ExecutionBlocker(None),)}
        return {"ui": {"content_check": ["passed"]}, "result": (images,)}


def _preload():
    try:
        _load()
    except Exception:  # the first check loads it again and raises properly
        pass


# The tagger loads while ComfyUI is still starting, not inside the first
# picture: a cold worker otherwise paid for it mid-picture. Scoring is
# unchanged; the same session simply exists sooner.
threading.Thread(target=_preload, daemon=True).start()

NODE_CLASS_MAPPINGS = {"AkshoContentCheck": AkshoContentCheck}
NODE_DISPLAY_NAME_MAPPINGS = {"AkshoContentCheck": "Aksho Content Check"}
