"""Polly playback and private bilingual family pages."""

from __future__ import annotations

import base64
import hashlib
import html
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any
from uuid import uuid4

import boto3
from botocore.config import Config

from saans.ids import utcnow
from saans.models.visit import Outputs

QR_VALID_DAYS = 7
QUESTION_URL_SECONDS = 3600
MAX_POLLY_CHARS = 2900  # Polly's plain-text limit is 3000


def _page(family_hi: list[str], care_hi: list[str], audio_hi: bytes,
          family_en: list[str], care_en: list[str], audio_en: bytes | None) -> str:
    def items(lines: list[str]) -> str:
        return "".join(f"<li>{html.escape(x)}</li>" for x in lines)

    def section(lang: str, family: list[str], care: list[str], mp3: bytes) -> str:
        heading = "आपके बच्चे की जाँच" if lang == "hi" else "Your child's check-up"
        care_heading = "देखभाल कैसे करें" if lang == "hi" else "Caring for your child"
        encoded = base64.b64encode(mp3).decode()
        return (
            f'<section id="{lang}" lang="{lang}"><h1>{heading}</h1>'
            f'<audio controls preload="none" src="data:audio/mpeg;base64,{encoded}"></audio>'
            f"<ul>{items(family)}</ul><h2>{care_heading}</h2><ul>{items(care)}</ul></section>"
        )

    nav = '<nav><a href="#hi" lang="hi">हिन्दी</a> · <a href="#en" lang="en">English</a></nav>' if audio_en else ""
    english = section("en", family_en, care_en, audio_en) if audio_en else ""
    hindi = section("hi", family_hi, care_hi, audio_hi)
    return f"""<!DOCTYPE html>
<html lang="hi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Saans · साँस</title>
<style>
body{{font-family:system-ui,"Noto Sans Devanagari",sans-serif;margin:0;padding:16px;background:#fff;color:#111;font-size:22px;line-height:1.6}}
h1{{font-size:26px;margin:0 0 12px}} h2{{font-size:24px;margin:24px 0 8px}}
ul{{padding-left:22px}} li{{margin-bottom:10px}} audio{{width:100%;margin:12px 0}}
nav{{margin-bottom:16px}} a{{display:inline-block;padding:8px;color:#075e57}}
#en{{display:none}} #en:target{{display:block}} #en:target ~ #hi{{display:none}}
section{{scroll-margin-top:90px}}
</style></head><body>{nav}{english}{hindi}
<script>addEventListener('hashchange',()=>document.querySelectorAll('audio').forEach(a=>a.pause()))</script>
</body></html>
"""


class PollySpeech:
    def __init__(
        self,
        bucket: str,
        voice: str = "Kajal",
        region: str | None = None,
        *,
        polly: Any = None,
        s3: Any = None,
    ) -> None:
        self.bucket = bucket
        self.voice = voice
        region = region or os.environ.get("AWS_REGION", "ap-southeast-2")
        config = Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1})
        self._polly = polly or boto3.client("polly", region_name=region, config=config)
        self._s3 = s3 or boto3.client("s3", region_name=region, config=config)

    def synthesize(self, lines: list[str]) -> bytes:
        return self.reply_mp3("\n".join(lines), "hi")

    def reply_mp3(self, text: str, language: str = "en") -> bytes:
        """One spoken reply as MP3 bytes. Engine from ``POLLY_ENGINE`` (default neural)."""
        if len(text) > MAX_POLLY_CHARS:
            raise ValueError("Reply too long for complete playback")
        resp = self._polly.synthesize_speech(
            Text=text,
            OutputFormat="mp3",
            VoiceId=self.voice,
            Engine=os.environ.get("POLLY_ENGINE", "neural"),
            LanguageCode="hi-IN" if language == "hi" else "en-IN",
        )
        audio = resp["AudioStream"].read()
        if not audio:
            raise ValueError("Polly returned empty audio")
        return audio

    def question_url(self, text_hi: str) -> str:
        """A short-lived link to Saans Didi speaking ``text_hi``. Each question is synthesized once and cached
        in S3 under a hash of the voice and text, so the fixed question bank costs one Polly call per question."""
        digest = hashlib.sha256(f"{self.voice}|{text_hi}".encode()).hexdigest()[:32]
        key = f"tts/{self.voice}/{digest}.mp3"
        try:
            self._s3.head_object(Bucket=self.bucket, Key=key)
        except self._s3.exceptions.ClientError as e:
            if e.response.get("Error", {}).get("Code") not in ("404", "403", "NoSuchKey", "NotFound"):
                raise
            audio = self.synthesize([text_hi])
            self._s3.put_object(Bucket=self.bucket, Key=key, Body=audio, ContentType="audio/mpeg")
        return self._s3.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=QUESTION_URL_SECONDS
        )

    def render(
        self, visit_id: str, family_hi: list[str], care_hi: list[str],
        family_en: list[str] | None = None, care_en: list[str] | None = None,
    ) -> Outputs:
        """Publish the family page with Polly audio. Any failure raises: the assessment records it and the nurse
        sees it (no text-only page is published in its place)."""
        # Rendering precedes the conditional visit commit. A slower losing request
        # must never replace files referenced by the winning assessment's QR.
        # Unreferenced attempts expire via the private output bucket lifecycle.
        prefix = f"visits/{visit_id}/{uuid4().hex}"
        page_key = f"{prefix}/family.html"
        audio_en = None
        if family_en or care_en:
            if not family_en or not care_en:
                raise ValueError("Incomplete English instructions")
            # Both syntheses must succeed before either artifact can be published.
            with ThreadPoolExecutor(max_workers=1) as pool:
                spoken_en = pool.submit(self.reply_mp3, "\n".join([*family_en, *care_en]), "en")
                audio = self.synthesize([*family_hi, *care_hi])
                audio_en = spoken_en.result()
        else:
            audio = self.synthesize([*family_hi, *care_hi])
        audio_key = f"{prefix}/family.mp3"
        self._s3.put_object(Bucket=self.bucket, Key=audio_key, Body=audio, ContentType="audio/mpeg")
        page = _page(family_hi, care_hi, audio, family_en or [], care_en or [], audio_en)
        self._s3.put_object(
            Bucket=self.bucket,
            Key=page_key,
            Body=page.encode("utf-8"),
            ContentType="text/html; charset=utf-8",
        )
        return Outputs(
            audio_key=audio_key,
            family_page_key=page_key,
            qr_expires_at=utcnow() + timedelta(days=QR_VALID_DAYS),
        )


def output_urls(outputs: Outputs, *, s3: Any = None, now=None) -> dict[str, str]:
    """Presigned HTTPS links (``familyPageUrl``, ``audioUrl``) for a visit's stored outputs.

    Valid for ``QR_VALID_DAYS`` (7, the SigV4 maximum) or until ``qrExpiresAt``, whichever is sooner. With
    temporary role credentials (Lambda) S3 stops honouring the link when those credentials expire, so it can be
    shorter in practice. Empty when no OUTPUT_BUCKET is set (local dev) or no keys were stored."""
    bucket = os.environ.get("OUTPUT_BUCKET")
    if not bucket or not (outputs.family_page_key or outputs.audio_key):
        return {}
    seconds = QR_VALID_DAYS * 86400
    if outputs.qr_expires_at is not None:
        left = int((outputs.qr_expires_at - (now or utcnow())).total_seconds())
        if left <= 0:
            return {}
        seconds = min(seconds, left)
    if s3 is None:
        region = os.environ.get("AWS_REGION", "ap-southeast-2")
        s3 = boto3.client("s3", region_name=region, config=Config(signature_version="s3v4"))
    out = {}
    for name, key in (("familyPageUrl", outputs.family_page_key), ("audioUrl", outputs.audio_key)):
        if key:
            out[name] = s3.generate_presigned_url(
                "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=seconds
            )
    return out


def from_env() -> PollySpeech | None:
    """Gnani credentials authorize recognition only. Playback always uses Polly."""
    return family_from_env()


def family_from_env() -> PollySpeech | None:
    """Family artifacts require S3 rendering."""
    bucket = os.environ.get("OUTPUT_BUCKET")
    if not bucket:
        return None
    return PollySpeech(bucket, os.environ.get("POLLY_VOICE", "Kajal"))


def reply_audio(
    text: str, language: str = "en", speech: PollySpeech | None = None
) -> bytes | None:
    """Saans Didi's spoken reply as MP3 bytes; None only when no voice is configured. Raises when the voice
    service fails, so the caller can report the failure instead of silently going quiet."""
    if not text:
        return None
    speech = speech or from_env()
    return speech.reply_mp3(text, language) if speech else None
