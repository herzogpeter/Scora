"""Private job storage. Only the explicit, single-use run endpoint opens Codex."""

import asyncio
import json
import re
import shutil
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import Field, StrictBool, ValidationError
from scipy.io import wavfile

from . import astra, audio, listening, reading_proposals, recognition, recordings, studio
from .audition import plan
from .ensemble import EnsembleScore, Record, uid
from .ultra import write_interval

router = APIRouter(prefix="/api/ensemble/transcriptions")
active = {}
review_lock = asyncio.Lock()


def root():
    return audio.DATA / "listening"


def directory(key):
    if not re.fullmatch("[a-f0-9]{32}", key) or not (root() / key / "job.json").is_file():
        raise HTTPException(404, "Listening session unavailable.")
    return root() / key


def stored(key):
    return listening.Job.model_validate_json((directory(key) / "job.json").read_bytes())


def read(key):
    j = stored(key)
    if j.state == "running" and key not in active:
        # Reserve any unaccounted in-flight turn after a process crash.
        j.elapsed += j.active
        j.state = "limit" if j.active else "paused"
        j.message = "Interrupted. The last saved readings are available."
        j.active = 0
        j.ticket = uid()
        j.save(directory(key))
    return j


def commit(tmp, job):
    job.save(tmp)
    tmp.rename(root() / job.id)
    return job.public()


def stage_reference(folder, job, score):
    seconds = job.passages[-1].end
    if abs(score.bars[-1].end - seconds) > 0.001 or score.bars[0].start < 0:
        raise ValueError("Supply an Ensemble score timed to the selection, starting from zero.")
    if [t.id for t in score.tracks] != [t.id for t in job.tracks]:
        raise ValueError("Use the same ordered parts as the supplied score or choose Auto.")
    if sum(len(b.notes) for b in score.bars) > 10000:
        raise ValueError("Supply at most 10,000 notes.")
    (folder / "reference.json").write_text(score.model_dump_json())
    if job.options.reference == "hint":
        ids = {t.id: i for i, t in enumerate(score.tracks)}
        events = plan(score)["events"]
        hints = []
        for p in job.passages:
            here = [
                dict(
                    staff=ids[e["track"]],
                    pitch=e["pitch"],
                    cents=e["cents"],
                    start=max(e["start"], p.start) - p.start,
                    end=min(e["end"], p.end) - p.start,
                )
                for e in events
                if e["start"] < p.end and e["end"] > p.start
            ]
            if len(here) > 512:
                raise ValueError("Limit the supplied hint to 512 events per passage.")
            hints.append(here)
        (folder / "hint.json").write_text(json.dumps(hints))


@router.post("/prepare")
def prepare(file: UploadFile, settings: str | UploadFile = File(...), test: bool = Form(False)):
    """Decode and display the exact scope. No model discovery or sign-in here."""
    if not file.size or file.size > recordings.LIMIT:
        raise HTTPException(413, "Choose one recording up to 1 GiB.")
    try:
        if not isinstance(settings, str):
            if not settings.size or settings.size > 13 * 1024**2:
                raise HTTPException(413, "Choose an Ensemble score up to 12 MiB.")
            settings = settings.file.read()
        selection = astra.Selection.model_validate_json(settings)
        opts = selection.options
        if test and (selection.end is None or selection.end > selection.start + 20):
            raise ValueError("Choose up to 20 seconds to test these settings.")
        if selection.start and not selection.end:
            raise ValueError("Specify the end of the excerpt.")
        if selection.end and selection.end - selection.start > astra.MAX_SECONDS:
            raise ValueError("Choose up to five minutes for Astra or transcribe locally.")
        clip = (selection.start, selection.end) if selection.end else None
        chosen = recognition.instrumentation(selection.profile, selection.parts)
        tracks = chosen
        preferred = []
        if opts.roster != "lock":
            tracks = recognition.instrumentation(selection.profile)
            if opts.roster == "hint":
                tracks += [t for t in chosen if t.id not in {r.id for r in tracks}]
                preferred = [i for i, t in enumerate(tracks) if t in chosen]
        root().mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root()) as td:
            folder = Path(td)
            with (folder / "upload").open("wb") as output:
                shutil.copyfileobj(file.file, output)
            mix, _ = recordings.pcm(
                folder, preserve=True, selection=clip, limit_seconds=astra.MAX_SECONDS, test=test
            )
            (folder / "upload").unlink()
            j = listening.make(
                selection.title.strip() or "Recording",
                selection.profile,
                opts,
                tracks,
                len(mix) / audio.SR,
                selection.start,
                preferred,
                test=test,
            )
            if selection.supplied:
                stage_reference(folder, j, selection.supplied)
            audio.save_wav(folder / "audio.wav", mix)
            return commit(folder, j)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors()[0]["msg"]) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(422, "Cannot prepare this recording. Try a local WAV.") from None


class Revisit(Record):
    project: str
    revision: int
    index: int = Field(ge=0)
    count: int = Field(ge=1, le=8)
    options: astra.Options


@router.post("/passage")
def revisit(req: Revisit):
    """Never include existing notes, predictions, staff names or a project identifier."""
    score = studio.load(req.project)
    if score.revision != req.revision:
        raise HTTPException(409, "Reopen the saved score before requesting another reading.")
    if (
        not score.audio
        or req.index + req.count > len(score.bars)
        or req.options.reference != "auto"
        or req.options.roster != "lock"
    ):
        raise HTTPException(422, "Choose recorded bars with their current instrument roster.")
    a, z = score.bars[req.index].start, score.bars[req.index + req.count - 1].end
    if not 0.25 <= z - a <= astra.WINDOW:
        raise HTTPException(422, f"Select up to eight bars lasting 0.25–{astra.WINDOW} seconds.")
    root().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root()) as td:
        folder = Path(td)
        try:
            write_interval(studio.directory(score.id) / "audio.wav", folder / "audio.wav", a, z)
            rate, pcm = wavfile.read(folder / "audio.wav", mmap=True)
            if abs(len(pcm) / rate - (z - a)) > 1 / rate:
                raise ValueError("Recording ends inside this selection.")
            j = listening.make(
                score.title,
                score.profile,
                req.options,
                score.tracks,
                len(pcm) / rate,
                a,
                project=score.id,
                revision=score.revision,
            )
            return commit(folder, j)
        except (ValueError, listening.codex.ReviewError) as exc:
            raise HTTPException(422, str(exc)) from None


# With the compiled UI mounted at /, StaticFiles consumes a trailing slash
# before the router can redirect it. Keep both list URLs on the API.
@router.get("/", include_in_schema=False)
@router.get("")
def jobs(project: str | None = None):
    out = []
    for path in sorted(root().glob("*/job.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        if not re.fullmatch("[a-f0-9]{32}", path.parent.name):
            continue
        j = read(path.parent.name)
        if (
            project is None
            and j.project
            or project
            and project not in (j.project, j.published, *j.opened.values())
        ):
            continue
        out.append(
            dict(
                id=j.id,
                title=j.title,
                state=j.state,
                mode=j.options.mode,
                offset=j.offset,
                end=j.offset + j.passages[-1].end,
                test=j.test,
            )
        )
    return out


@router.get("/{key}")
def status(key: str):
    return read(key).public()


@router.get("/{key}/listen/{passage}/{version}/{kind}")
def listen(key: str, passage: int, version: int, kind: Literal["original", "draft"], request: Request):
    """Audition one immutable, validated snapshot without opening or changing the job."""
    if request.headers.get("sec-fetch-site") in {"same-site", "cross-site"}:
        raise HTTPException(403, "Play this passage in Scora.")
    job = stored(key)
    if not 0 <= passage < len(job.passages):
        raise HTTPException(404, "Passage unavailable.")
    part = job.passages[passage]
    if len(part.readers) != job.options.listeners or not all(r.versions for r in part.readers):
        raise HTTPException(409, "Waiting for the independent drafts.")
    versions = part.readers[0].versions
    if not 0 <= version < len(versions):
        raise HTTPException(404, "Draft unavailable.")
    start, end = round(part.start * audio.SR), round(part.end * audio.SR)
    if start < 0 or not 0 < end - start <= astra.WINDOW * audio.SR:
        raise HTTPException(422, "Invalid passage length.")
    output = BytesIO()
    try:
        if kind == "original":
            rate, pcm = wavfile.read(directory(key) / "audio.wav", mmap=True)
            if rate != audio.SR or end > len(pcm):
                raise ValueError
            wavfile.write(output, rate, pcm[start:end])
        else:
            astra.render(versions[version].draft, job.tracks, part.end - part.start, output)
    except (OSError, ValueError, EOFError):
        raise HTTPException(422, "Unable to play this passage.") from None
    return Response(
        output.getvalue(),
        media_type="audio/wav",
        headers={"Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "same-origin"},
    )


class Permission(Record):
    ticket: str
    consent: StrictBool


@router.post("/{key}/run")
async def run(key: str, permission: Permission, request: Request):
    if (
        not permission.consent
        or request.headers.get("x-scora-listen") != "1"
        or request.headers.get("sec-fetch-site") in {"same-site", "cross-site"}
    ):
        raise HTTPException(403, "Confirm the selected material and included AI usage.")
    if review_lock.locked():
        raise HTTPException(409, "Another listening session is active.")
    async with review_lock:
        j = read(key)
        if j.ticket != permission.ticket or j.state not in ("ready", "paused"):
            raise HTTPException(409, "Review these settings again before starting.")
        if j.project and studio.load(j.project).revision != j.revision:
            raise HTTPException(409, "The saved score changed. Prepare another passage.")
        task = asyncio.create_task(listening.Journal(j, directory(key)).run())
        active[key] = task
        try:
            while not task.done():
                if await request.is_disconnected() and not task.cancelling():
                    task.cancel()
                    break
                await asyncio.wait([task], timeout=0.2)
            await asyncio.gather(task, return_exceptions=True)
        finally:
            if not task.done() and not task.cancelling():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            active.pop(key, None)
        return read(key).public()


@router.post("/{key}/stop")
async def stop(key: str):
    task = active.get(key)
    if task and not task.cancelling():
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    return read(key).public()


class Choice(Record):
    passage: int | None = Field(None, ge=0)
    reader: int = Field(0, ge=0, lt=3)
    version: int | None = Field(None, ge=0, le=5)

    def draft(self, passage):
        try:
            versions = passage.readers[self.reader].versions
            return versions[self.version if self.version is not None else -1].draft
        except IndexError:
            raise HTTPException(422, "No saved draft here yet. Choose a completed passage.") from None


def selected(j, choice):
    parts = []
    for i, p in enumerate(j.passages):
        if choice.passage is not None and i != choice.passage:
            continue
        draft = choice.draft(p)
        if choice.passage is not None:
            # Clip at the selected boundaries for isolated listening only.
            draft = astra.clipped(draft)
        base = j.offset if j.project else 0
        parts.append((base + p.start, base + p.end, draft))
    if not parts:
        raise HTTPException(422, "Choose a saved passage.")
    try:
        return astra.notation(parts, j.tracks, j.profile, j.title)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/{key}/preview")
def preview(key: str, choice: Choice):
    j = read(key)
    if not (j.project or j.published):
        raise HTTPException(422, "Open this draft in Ensemble first.")
    score = selected(j, choice)
    score.id = j.project or j.published
    return score


class ProposalRequest(Record):
    project: str
    revision: int = Field(strict=True, ge=0)
    choice: Choice


@router.post("/{key}/proposals")
def proposals(key: str, req: ProposalRequest):
    """Convert one independent, saved reading to local suggestions. Never open Codex or save."""
    j = stored(key)
    if not j.project or j.project != req.project or len(j.passages) != 1:
        raise HTTPException(409, "Comparison only. Choose a reading prepared for this score.")
    if j.state == "running" or key in active:
        raise HTTPException(409, "Wait for the reading to finish or stop listening first.")
    score = studio.load(j.project)
    if req.revision != j.revision or req.revision != score.revision:
        raise HTTPException(409, "Comparison only. The score changed. Prepare a new reading.")
    other = selected(j, req.choice)
    try:
        return reading_proposals.compare(score, other, req.choice.draft(j.passages[0]))
    except (ValueError, listening.codex.ReviewError) as exc:
        raise HTTPException(422, f"Comparison only. {exc}") from None


@router.post("/{key}/open")
def open_draft(key: str, choice: Choice):
    """Opening a new session creates a separate project, never overwrites a source."""
    with studio.lock:
        j = read(key)
        if j.state == "running" or key in active:
            raise HTTPException(409, "Stop listening before opening a saved version.")
        if j.project:
            raise HTTPException(409, "Compare this passage inside its original score.")
        folder = directory(key)
        score = selected(j, choice)
        # A partial or earlier rendering must never shadow a new completion.
        edition = choice.model_dump_json()
        if choice.version is None:
            edition += str([len(p.readers[choice.reader].versions) for p in j.passages])
        if j.options.reference != "auto":
            supplied = EnsembleScore.model_validate_json((folder / "reference.json").read_bytes())
            if j.options.reference == "lock" or any(n.locked for b in supplied.bars for n in b.notes):
                score = supplied
                edition = "protected"
            score.assisted = True
        if edition in j.opened:
            return studio.load(j.opened[edition])
        _, pcm = wavfile.read(folder / "audio.wav", mmap=True)
        if not (folder / "spectrum.png").exists():
            audio.spectrogram(folder, pcm.astype("float32") / 32768, score.tuning)
        created = studio.create(score, folder)
        j.opened[edition] = created.id
        j.published = created.id
        j.save(folder)
        return created


class Verify(Record):
    revision: int
    bar: int = Field(ge=0)
    verified: StrictBool


@router.post("/verified/{pid}")
def verification(pid: str, req: Verify):
    with studio.lock:
        p = studio.load(pid)
        if p.revision != req.revision or req.bar >= len(p.bars):
            raise HTTPException(409, "Reopen this score before marking a bar.")
        target = studio.directory(pid) / "verified.json"
        state = json.loads(target.read_text()) if target.exists() else {}
        marks = set(state.get("bars", [])) if state.get("revision") == p.revision else set()
        (marks.add if req.verified else marks.discard)(req.bar)
        result = dict(revision=p.revision, bars=sorted(marks))
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(result))
        tmp.replace(target)
        return result


@router.get("/verified/{pid}")
def marks(pid: str):
    path = studio.directory(pid) / "verified.json"
    return json.loads(path.read_text()) if path.exists() else dict(revision=0, bars=[])
