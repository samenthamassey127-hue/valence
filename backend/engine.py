"""Voice-to-rights statutory analysis and regional coaching engine for VALENCE."""

from __future__ import annotations

import base64
import json
import os
import random
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from typing import Any

from db import list_statutes

CLARIFICATION_PROMPTS: dict[str, str] = {
    "en-IN": "Which office or service is this—electricity, water supply, traffic police, or municipal desk?",
    "hi-IN": "यह किस विभाग से जुड़ा मामला है—बिजली, पानी, ट्रैफिक पुलिस, या नगर निगम?",
    "hinglish": "Ye kis department ka matter hai—bijli, paani, traffic police, ya municipal office?",
    "ta-IN": "இது எந்தத் துறை சம்பந்தப்பட்டது—மின்சாரம், குடிநீர், போக்குவரத்து காவல், அல்லது நகராட்சி?",
    "mr-IN": "हे कोणत्या विभागाशी संबंधित आहे—वीज, पाणी, वाहतूक पोलीस, की महापालिका?",
    "te-IN": "ఇది ఏ విభాగానికి సంబంధించినది—విద్యుత్, నీరు, ట్రాఫిక్ పోలీస్, లేదా మున్సిపల్ ఆఫీస్?",
    "bn-IN": "এটি কোন দপ্তরের বিষয়—বিদ্যুৎ, জল সরবরাহ, ট্রাফিক পুলিশ, নাকি পৌরসভা?",
}

REGIONAL_SYNONYMS: dict[str, list[str]] = {
    "electricity-disconnection": [
        "bijli", "electricity", "power", "meter", "lineman", "current", "wire",
        "बिजली", "मीटर", "लाइनमैन", "तार", "மின்சாரம்", "वीज", "విద్యుత్", "বিদ্যুৎ",
    ],
    "municipal-water-cut": [
        "water", "paani", "pani", "pipeline", "tap", "nal", "valve", "tanker",
        "पानी", "नल", "पाइप", "குடிநீர்", "தண்ணீர்", "पाणी", "నీరు", "জল",
    ],
    "traffic-rto-extortion": [
        "traffic", "police", "rto", "license", "licence", "challan", "key", "keys",
        "chabi", "bike", "car", "vehicle", "gaadi", "helmet", "signal",
        "ट्रैफिक", "चाबी", "चालान", "लाइसेंस", "गाड़ी", "போக்குவரத்து", "सावी", "वाहतूक", "ట్రాఫిక్", "ট্রাফিক",
    ],
    "certificate-office-bribe": [
        "certificate", "bribe", "cash", "babu", "clerk", "tehsil", "passport",
        "income", "caste", "domicile", "birth", "delay", "pending", "rishwat",
        "ghoos", "रिश्वत", "बाबू", "प्रमाणपत्र", "பணம்", "लाच", "లంచం", "ঘুষ",
    ],
    "police-fir-refusal": [
        "fir", "thana", "station", "theft", "stolen", "assault", "scam", "fraud",
        "cyber", "refused", "थाना", "एफआईआर", "चोरी", "காவல்", "एफआयआर", "ఎఫ్ఐఆర్", "থানা",
    ],
    "civic-sanitation-road": [
        "pothole", "road", "garbage", "trash", "kachra", "drain", "gutter",
        "streetlight", "sadak", "सड़क", "कचरा", "गड्ढा", "சாலை", "रस्ता", "రోడ్డు", "রাস্তা",
    ],
}


def _extract_amount(text: str) -> str | None:
    patterns = [
        r"(?:₹|rs\.?|inr|rupees?|रुपये|रुपए)\s*([0-9][0-9,]{1,6})",
        r"([0-9][0-9,]{1,6})\s*(?:₹|rs\.?|inr|rupees?|cash|fine|bribe|रुपये|रुपए|नकद|कैश)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            digits = match.group(1).replace(",", "")
            return f"₹{int(digits):,}"
    return None


def _extract_location(text: str) -> str | None:
    match = re.search(
        r"\b(?:at|near|in|ward|sector|block|road|nagar|colony|chowk)\s+([A-Za-z0-9\-\s]{2,26})",
        text,
        flags=re.IGNORECASE,
    )
    if match:
        cleaned = re.split(r"[,.]| and | but | demanding | asking ", match.group(1), maxsplit=1)[0].strip()
        if cleaned:
            return cleaned[:36]
    return None


HIGH_SIGNAL_TERMS: dict[str, set[str]] = {
    "electricity-disconnection": {"electricity", "power", "meter", "bijli", "vidyut", "bijuli", "minsaaram", "बिजली", "मीटर", "மின்சாரம்", "वीज", "విద్యుత్", "বিদ্যুৎ"},
    "municipal-water-cut": {"water", "paani", "pani", "pipeline", "tap", "nal", "पानी", "नल", "पाइप", "குடிநீர்", "தண்ணீர்", "पाणी", "నీరు", "জল"},
    "traffic-rto-extortion": {"traffic", "rto", "challan", "license", "licence", "keys", "chabi", "ट्रैफिक", "चाबी", "चालान", "போக்குவரத்து", "वाहतूक", "ట్రాఫిక్", "ট্রাফিক"},
    "certificate-office-bribe": {"certificate", "tehsil", "passport", "income", "caste", "domicile", "तहसील", "प्रमाणपत्र"},
    "police-fir-refusal": {"fir", "thana", "stolen", "assault", "cyber", "थाना", "एफआईआर", "காவல்", "एफआयआर", "ఎఫ్ఐఆర్", "থানা"},
    "civic-sanitation-road": {"pothole", "road", "garbage", "kachra", "drain", "gutter", "streetlight", "सड़क", "कचरा", "சாலை", "रस्ता", "రోడ్డు", "রাস্তা"},
}


def _match_statute(text: str, statutes: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, int]:
    lowered = text.lower()
    best_statute = None
    best_score = 0

    for st in statutes:
        score = 0
        slug = st["slug"]
        high_terms = HIGH_SIGNAL_TERMS.get(slug, set())
        seen: set[str] = set()
        for term in list(st["keywords"]) + REGIONAL_SYNONYMS.get(slug, []):
            t = term.lower()
            if t in seen:
                continue
            seen.add(t)
            if t in lowered:
                score += 4 if t in high_terms else 1
        if score > best_score:
            best_score = score
            best_statute = st

    return best_statute, best_score


def _generate_case_code() -> str:
    return f"VLC-{random.randint(1000, 9999)}"


def _build_rti_draft(
    case_code: str,
    statute: dict[str, Any],
    transcript: str,
    amount: str | None,
    location: str | None,
) -> str:
    today_str = datetime.now().strftime("%d %B %Y")
    loc_line = f"\nIncident Location / Ward: {location}" if location else ""
    amt_line = f"\nAlleged Unreceipted Cash Demand: {amount}" if amount else ""

    questions = list(statute["rti_questions"])
    if amount:
        questions.append(
            f"Provide the official justification and legal receipt series for demanding {amount} in cash."
        )

    q_block = "\n".join(f"{idx}. {q}" for idx, q in enumerate(questions, start=1))

    return (
        f"FORM A — APPLICATION UNDER SECTION 6(1) OF THE RIGHT TO INFORMATION ACT, 2005\n"
        f"Date: {today_str} | Reference: {case_code}\n\n"
        f"To,\nThe Public Information Officer (PIO),\n{statute['pio_designation']}\n\n"
        f"Subject: Mandatory Record Disclosure — {statute['violation_title']} ({statute['statute_ref']})\n"
        f"Statutory Disposal Limit: 30 Days (Section 7(1)) | Personal Officer Fine: ₹250/day up to ₹25,000 (Section 20)\n\n"
        f"Respected Sir/Madam,\n"
        f"Under Section 6(1) of the Right to Information Act, 2005, please supply certified copies of the following official records:\n\n"
        f"{q_block}\n\n"
        f"Factual Summary Recorded:{loc_line}{amt_line}\n"
        f"\"{transcript.strip()}\"\n\n"
        f"Notice: Failure to furnish accurate records within 30 days (or 48 hours where life/liberty applies) attracts "
        f"personal financial penalty under Section 20(1) and disciplinary proceedings under Section 20(2) of the RTI Act, 2005."
    )


def _build_grievance_draft(
    case_code: str,
    statute: dict[str, Any],
    transcript: str,
    amount: str | None,
    location: str | None,
) -> str:
    today_str = datetime.now().strftime("%d %B %Y")
    amount_note = f" involving an informal cash demand of {amount}" if amount else ""
    location_note = f" at {location}" if location else ""

    return (
        f"CPGRAMS / STATE CITIZEN CHARTER GRIEVANCE [{case_code}]\n"
        f"Date: {today_str}\n"
        f"Department: {statute['department']}\n"
        f"Statutory Clause Invoked: {statute['statute_ref']}\n"
        f"Mandatory Citizen Charter SLA: {statute['sla_days']} Day(s)\n\n"
        f"Grievance Statement:\n"
        f"The citizen reports {statute['violation_title'].lower()}{location_note}{amount_note}.\n\n"
        f"Spoken Testimony:\n\"{transcript.strip()}\"\n\n"
        f"Action Requested:\n"
        f"1. Immediate restoration / service disposal within the {statute['sla_days']}-day Citizen Charter SLA.\n"
        f"2. Departmental inquiry into official non-compliance and prevention of informal cash demands.\n"
        f"3. Parallel RTI Form-A ({case_code}) logged for inspection log and work order verification."
    )


COUNTER_REBUTTALS: dict[str, dict[str, str]] = {
    "refuses": {
        "en-IN": "Under Right to Public Services rules, you must give any refusal in writing with your desk ID. My case {case_code} is already logged.",
        "hi-IN": "लोक सेवा कानून के तहत आप बिना लिखित कारण और डेस्क आईडी के मना नहीं कर सकते। मेरा केस {case_code} दर्ज हो चुका है।",
        "hinglish": "Public Services Act ke under aap bina written reason aur desk ID ke refuse nahi kar sakte. Mera case {case_code} logged hai.",
        "ta-IN": "பொது சேவை உரிமைச் சட்டத்தின் கீழ் எழுத்துப்பூர்வ காரணம் இல்லாமல் மறுக்க முடியாது. வழக்கு {case_code} பதிவாகியுள்ளது.",
        "mr-IN": "सेवा हक्क कायद्यानुसार लेखी कारणाशिवाय नकार देता येत नाही. माझा केस {case_code} नोंदवला आहे.",
        "te-IN": "ప్రజా సేవా చట్టం ప్రకారం లిఖితపూర్వక కారణం లేకుండా నిరాకరించలేరు. నా కేసు {case_code} నమోదైంది.",
        "bn-IN": "জনসেবা আইন অনুযায়ী লিখিত কারণ ছাড়া আপনি ফিরিয়ে দিতে পারেন না। আমার কেস {case_code} নথিভুক্ত হয়েছে।",
    },
    "cash": {
        "en-IN": "Asking for cash without an official receipt is a cognizable offence under Prevention of Corruption Act Section 7. Please issue a formal digital receipt.",
        "hi-IN": "बिना सरकारी रसीद के नकद पैसे मांगना भ्रष्टाचार निवारण अधिनियम धारा 7 के तहत अपराध है। कृपया आधिकारिक रसीद दें।",
        "hinglish": "Bina official receipt cash maangna Prevention of Corruption Act Section 7 ke under crime hai. Please digital receipt dijiye.",
        "ta-IN": "ரசீது இல்லாமல் பணம் கேட்பது ஊழல் தடுப்புச் சட்டம் பிரிவு 7-ன் கீழ் குற்றமாகும். அதிகாரப்பூர்வ ரசீது தாருங்கள்.",
        "mr-IN": "पावतीशिवाय रोख पैसे मागणे भ्रष्टाचार प्रतिबंधक कायदा कलम ७ अंतर्गत गुन्हा आहे. कृपया अधिकृत पावती द्या.",
        "te-IN": "రసీదు లేకుండా నగదు అడగడం అవినీతి నిరోధక చట్టం సెక్షన్ 7 ప్రకారం నేరం. అధికారిక రసీదు ఇవ్వండి.",
        "bn-IN": "রসিদ ছাড়া নগদ টাকা চাওয়া দুর্নীতি দমন আইন ধারা ৭ অনুযায়ী অপরাধ। অনুগ্রহ করে অফিসিয়াল রসিদ দিন।",
    },
    "server_down": {
        "en-IN": "Citizen Charters mandate manual General Diary acknowledgment when portals are down. Kindly note case {case_code} on record with a timestamp.",
        "hi-IN": "सर्वर डाउन होने पर भी सिटिजन चार्टर के तहत मैनुअल पावती देना अनिवार्य है। कृपया तारीख और समय के साथ केस {case_code} की रसीद दें।",
        "hinglish": "Server down hone par bhi Citizen Charter ke under manual acknowledgment dena mandatory hai. Please timestamp ke saath receipt dijiye.",
        "ta-IN": "சர்வர் பழுதானாலும் கையேடு ஒப்புதல் ரசீது வழங்குவது கட்டாயம். தயவுசெய்து தேதி நேரத்துடன் {case_code} பதிவு செய்யுங்கள்.",
        "mr-IN": "सर्व्हर बंद असला तरी लेखी पोचपावती देणे बंधनकारक आहे. कृपया तारीख आणि वेळेसह केस {case_code} ची पावती द्या.",
        "te-IN": "సర్వర్ పనిచేయకపోయినా మాన్యువల్ రసీదు ఇవ్వడం తప్పనిసరి. దయచేసి తేదీ సమయంతో కేసు {case_code} నమోదు చేయండి.",
        "bn-IN": "সার্ভার ডাউন থাকলেও ম্যানুয়াল রসিদ দেওয়া বাধ্যতামূলক। অনুগ্রহ করে তারিখ ও সময়সহ কেস {case_code} নথিভুক্ত করুন।",
    },
}


def _build_escalation_info(case_code: str, statute: dict[str, Any], language: str) -> dict[str, Any]:
    now = datetime.now()
    sla_date = (now + timedelta(days=int(statute["sla_days"]))).strftime("%d %b %Y")
    appeal_date = (now + timedelta(days=30)).strftime("%d %b %Y")

    first_appeal = (
        f"FIRST APPEAL — SECTION 19(1) OF THE RTI ACT, 2005 [{case_code}]\n"
        f"Filed On / After: {appeal_date} (Upon PIO non-response)\n"
        f"To: The First Appellate Authority (FAA), {statute['department']}\n\n"
        f"Grounds: The Public Information Officer failed to furnish records for Form-A RTI {case_code} "
        f"within the mandatory 30-day period under Section 7(1). Request immediate disclosure free of charge "
        f"under Section 7(6) and initiation of ₹250/day salary penalty proceedings under Section 20(1)."
    )

    counters = {
        key: tpl_map.get(language, tpl_map["en-IN"]).format(case_code=case_code)
        for key, tpl_map in COUNTER_REBUTTALS.items()
    }

    return {
        "sla_deadline": sla_date,
        "appeal_deadline": appeal_date,
        "filing_fee": "₹10 Statutory Fee (₹0 for BPL)",
        "filing_channel": "rtionline.gov.in or Speed Post",
        "first_appeal_draft": first_appeal,
        "counter_scripts": counters,
    }


def _try_gemini_enrichment(
    api_key: str,
    transcript: str,
    language: str,
    statute: dict[str, Any],
    case_code: str,
    amount: str | None,
) -> dict[str, str] | None:
    """Optionally refine the localized in-ear script & drafts with Gemini if user supplies a key."""
    try:
        from google import genai  # type: ignore

        client = genai.Client(api_key=api_key)
        prompt = (
            f"You are VALENCE, a civic legal shield for India. Return strictly valid JSON with keys "
            f"`in_ear_script`, `rti_draft`, `grievance_draft`.\n"
            f"User transcript: {transcript}\n"
            f"Target language code for in_ear_script ONLY: {language} (keep it natural, calm, under 40 words, "
            f"naming case code {case_code} and statute {statute['statute_ref']}).\n"
            f"Matched Statute: {statute['violation_title']} ({statute['statute_ref']}), PIO: {statute['pio_designation']}, "
            f"Amount mentioned: {amount or 'None'}.\n"
            f"Keep rti_draft as a concise Form-A RTI under Section 6(1) & Section 20 (₹250/day penalty). "
            f"Keep grievance_draft concise for CPGRAMS."
        )
        resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        raw = (resp.text or "").strip()
        raw = re.sub(r"^```json\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
        parsed = json.loads(raw)
        if all(k in parsed for k in ("in_ear_script", "rti_draft", "grievance_draft")):
            return {
                "in_ear_script": str(parsed["in_ear_script"]),
                "rti_draft": str(parsed["rti_draft"]),
                "grievance_draft": str(parsed["grievance_draft"]),
            }
    except Exception:
        return None
    return None


def analyze_voice_input(
    transcript: str,
    language: str = "en-IN",
    clarification: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Analyze spoken citizen input, request clarification if vague, or compile full statutory dossier."""
    combined = f"{transcript.strip()} {clarification.strip() if clarification else ''}".strip()
    statutes = list_statutes()
    matched, score = _match_statute(combined, statutes)

    if len(combined.split()) < 3 or matched is None or score == 0:
        return {
            "needs_clarification": True,
            "clarification_question": CLARIFICATION_PROMPTS.get(language, CLARIFICATION_PROMPTS["en-IN"]),
            "language": language,
            "combined_transcript": combined,
        }

    case_code = _generate_case_code()
    amount = _extract_amount(combined)
    location = _extract_location(combined)

    templates = matched["in_ear_templates"]
    in_ear_script = templates.get(language, templates["en-IN"]).format(case_code=case_code)
    rti_draft = _build_rti_draft(case_code, matched, combined, amount, location)
    grievance_draft = _build_grievance_draft(case_code, matched, combined, amount, location)
    engine_mode = "statutory-rag"

    effective_key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
    if effective_key:
        enriched = _try_gemini_enrichment(effective_key, combined, language, matched, case_code, amount)
        if enriched:
            in_ear_script = enriched["in_ear_script"]
            rti_draft = enriched["rti_draft"]
            grievance_draft = enriched["grievance_draft"]
            engine_mode = "gemini-statutory-rag"

    escalation = _build_escalation_info(case_code, matched, language)

    return {
        "needs_clarification": False,
        "case_code": case_code,
        "language": language,
        "transcript": combined,
        "department": matched["department"],
        "violation_title": matched["violation_title"],
        "statute_ref": matched["statute_ref"],
        "sla_days": matched["sla_days"],
        "penalty_note": matched["penalty_note"],
        "extortion_amount": amount,
        "location_hint": location,
        "in_ear_script": in_ear_script,
        "rti_draft": rti_draft,
        "grievance_draft": grievance_draft,
        "escalation": escalation,
        "engine_mode": engine_mode,
    }


WHISPER_LANG_MAP: dict[str, str] = {
    "en-IN": "en",
    "hi-IN": "hi",
    "hinglish": "hi",
    "ta-IN": "ta",
    "mr-IN": "mr",
    "te-IN": "te",
    "bn-IN": "bn",
}


def transcribe_audio_base64(
    audio_base64: str,
    mime_type: str = "audio/webm",
    language: str = "en-IN",
    groq_key: str | None = None,
    gemini_key: str | None = None,
) -> dict[str, Any]:
    """Transcribe spoken audio using Groq Whisper (whisper-large-v3-turbo) or Gemini Audio."""
    raw_b64 = audio_base64.split(",", 1)[-1].strip()
    audio_bytes = base64.b64decode(raw_b64)

    eff_groq = (groq_key or os.getenv("GROQ_API_KEY") or "").strip()
    if eff_groq:
        boundary = "----ValenceAudioBoundary7MA4YWxkTrZu0gW"
        ext = "mp4" if "mp4" in mime_type else "ogg" if "ogg" in mime_type else "webm"
        lang_iso = WHISPER_LANG_MAP.get(language, "en")
        parts = [
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nwhisper-large-v3-turbo\r\n".encode(),
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"language\"\r\n\r\n{lang_iso}\r\n".encode(),
            (
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"voice.{ext}\"\r\n"
                f"Content-Type: {mime_type}\r\n\r\n"
            ).encode()
            + audio_bytes
            + b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
        body = b"".join(parts)
        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            data=body,
            headers={
                "Authorization": f"Bearer {eff_groq}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "User-Agent": "valence-voice/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode())
            return {"transcript": data.get("text", "").strip(), "provider": "groq-whisper-v3-turbo"}

    eff_gemini = (gemini_key or os.getenv("GEMINI_API_KEY") or "").strip()
    if eff_gemini:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore

        client = genai.Client(api_key=eff_gemini)
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[
                f"Transcribe this spoken civic grievance accurately in {language}. Output ONLY the exact spoken words.",
                types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
            ],
        )
        return {"transcript": (resp.text or "").strip(), "provider": "gemini-audio"}

    return {
        "transcript": "",
        "provider": "none",
        "error": "No Groq or Gemini API key configured for cloud audio transcription.",
    }
