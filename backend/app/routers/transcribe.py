"""Speech-to-text: turn a recording into a transcript (and optionally a library document), or dictate a short clip."""
import logging
import uuid

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..database import SessionLocal
from ..deps import DB, CurrentUser
from ..services import extraction, ingest, jobs, storage, transcribe

log = logging.getLogger("readvibe.transcribe")
router = APIRouter(prefix="/transcribe", tags=["transcribe"])

DICTATION_MAX_MB = 6


def _flag(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


def _require_setup() -> None:
    if not transcribe.configured():
        raise HTTPException(status_code=503, detail="Transcription isn’t set up on this server yet. It needs a GPU server running the "
                                                    "Nemotron Transcribe model (set READVIBE_TRANSCRIBE_BASE_URL).")


def _check_type(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in transcribe.SUPPORTED:
        raise HTTPException(status_code=415, detail=f"Unsupported audio type. Supported: {', '.join(transcribe.SUPPORTED)}")
    return ext


@router.get("/status")
def transcribe_status(_: CurrentUser):
    return transcribe.status()


@router.post("", status_code=202)
async def start_transcription(
    user: CurrentUser, db: DB, file: UploadFile = File(...),
    style: str = Form("readable"), translate_to: str = Form(""), context: str = Form(""),
    timestamps: str = Form("false"), save: str = Form("true"), title: str = Form(""),
):
    """Queue a transcription job. The job's result holds the transcript and, with `save`, the new document's id."""
    _require_setup()
    filename = file.filename or "recording.wav"
    _check_type(filename)
    limit = get_settings().transcribe_max_mb * 1024 * 1024
    try:
        rel, _size = await storage.save_stream(user.id, f"transcribe/{uuid.uuid4().hex}", filename, file, limit)
    except storage.TooLarge as exc:
        raise HTTPException(status_code=413, detail=f"Recordings must be {get_settings().transcribe_max_mb} MB or smaller") from exc
    name = title.strip()[:200] or filename.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip() or "Recording"
    config = {"upload": rel, "filename": filename, "owner_id": user.id, "title": name, "style": style, "translate_to": translate_to,
              "context": context, "timestamps": _flag(timestamps), "save": _flag(save)}
    job = jobs.create_job(db, user.id, "transcribe", f"Transcribing {filename}", config=config)
    jobs.submit(job.id, _transcribe_runner(config))
    return {"job_id": job.id}


def _transcribe_runner(config: dict):
    """Build the job function from its saved settings, so it can be retried or resumed after a restart."""

    def work(ctx: jobs.JobContext) -> dict:
        rel = config["upload"]
        try:
            ctx.update("Sending the recording to the speech model", 10)
            result = transcribe.transcribe(storage.fetch(rel), config["filename"], style=config["style"], translate_to=config["translate_to"] or None,
                                           context=config["context"] or None, timestamps=config["timestamps"])
            ctx.update("Transcribed", 85)
            out = {"text": result["text"], "turns": result["turns"], "words": result["words"], "style": result["style"], "title": config["title"]}
            if config["save"]:
                with SessionLocal() as session:
                    try:
                        doc = ingest.create_from_text(session, config["owner_id"], f"Transcript: {config['title']}", "Transcription", result["text"], "DOCUMENT", ["transcript"])
                    except extraction.ExtractionError as exc:
                        raise transcribe.TranscribeError(str(exc), 422) from exc
                    out["document_id"], out["title"] = doc.id, doc.title
        except storage.Missing as exc:
            raise RuntimeError("The recording is no longer on the server. Please upload it again.") from exc
        storage.delete(rel)  # only the transcript is kept. After a failure the recording stays for "Try again", for a week at most (jobs.py)
        return out

    return work


jobs.register("transcribe", _transcribe_runner)


@router.post("/dictate")
async def dictate(user: CurrentUser, file: UploadFile = File(...)):
    """A short clip (a few seconds to a minute, up to 6 MB) turned into text straight away — for the voice button in chat."""
    _require_setup()
    filename = file.filename or "clip.webm"
    _check_type(filename)
    try:
        rel, _size = await storage.save_stream(user.id, f"transcribe/{uuid.uuid4().hex}", filename, file, DICTATION_MAX_MB * 1024 * 1024)
    except storage.TooLarge as exc:
        raise HTTPException(status_code=413, detail=f"Voice clips must be {DICTATION_MAX_MB} MB or smaller") from exc
    try:
        result = await run_in_threadpool(transcribe.transcribe, storage.resolve(rel), filename, style="readable")
    except transcribe.TranscribeError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        storage.delete(rel)
    return {"text": result["text"]}
