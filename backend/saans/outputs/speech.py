"""Polly voice for the family and a tiny Hindi page with the audio, both stored in S3."""

from __future__ import annotations

import base64
import hashlib
import html
import os
from datetime import timedelta
from typing import Any

import boto3

from saans.ids import utcnow
from saans.models.visit import Outputs

QR_VALID_DAYS = 7
QUESTION_URL_SECONDS = 3600
MAX_POLLY_CHARS = 2900  # Polly's plain-text limit is 3000


def _page(family_hi: list[str], care_hi: list[str], audio_b64: str | None, title: str) -> str:
    def items(lines: list[str]) -> str:
        return "".join(f"<li>{html.escape(x)}</li>" for x in lines)

    audio = (
        f'<audio controls preload="auto" src="data:audio/mpeg;base64,{audio_b64}"></audio>'
        if audio_b64
        else ""
    )
    care = f"<h2>देखभाल कैसे करें</h2><ul>{items(care_hi)}</ul>" if care_hi else ""
    return f"""<!DOCTYPE html>
<html lang="hi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
body{{font-family:system-ui,"Noto Sans Devanagari",sans-serif;margin:0;padding:16px;background:#fff;color:#111;font-size:22px;line-height:1.6}}
h1{{font-size:26px;margin:0 0 12px}} h2{{font-size:24px;margin:24px 0 8px}}
ul{{padding-left:22px}} li{{margin-bottom:10px}} audio{{width:100%;margin:12px 0}}
</style></head><body>
<h1>{html.escape(title)}</h1>
{audio}
<ul>{items(family_hi)}</ul>
{care}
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
        self._polly = polly or boto3.client("polly", region_name=region)
        self._s3 = s3 or boto3.client("s3", region_name=region)

    def synthesize(self, lines: list[str]) -> bytes:
        text = "\n".join(lines)[:MAX_POLLY_CHARS]
        resp = self._polly.synthesize_speech(
            Text=text, OutputFormat="mp3", VoiceId=self.voice, Engine="neural", LanguageCode="hi-IN"
        )
        return resp["AudioStream"].read()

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

    def render(self, visit_id: str, family_hi: list[str], care_hi: list[str]) -> Outputs:
        """Write ``visits/{visitId}/family.mp3`` and ``family.html``; return their keys and the QR expiry."""
        audio = self.synthesize([*family_hi, *care_hi])
        prefix = f"visits/{visit_id}"
        audio_key, page_key = f"{prefix}/family.mp3", f"{prefix}/family.html"
        self._s3.put_object(Bucket=self.bucket, Key=audio_key, Body=audio, ContentType="audio/mpeg")
        # The audio is inlined so the page works from a single presigned URL on a private bucket.
        page = _page(family_hi, care_hi, base64.b64encode(audio).decode(), "आपके बच्चे की जाँच")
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


def from_env() -> PollySpeech | None:
    bucket = os.environ.get("OUTPUT_BUCKET")
    if not bucket:
        return None
    return PollySpeech(bucket, os.environ.get("POLLY_VOICE", "Kajal"))
