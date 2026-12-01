"""Gemini brif yazarı: olgu paketinden BriefText üretir; rakamları olgulara göre denetler.

Her hata durumunda (anahtar yok, istisna, geçersiz yanıt, rakam denetimi) kural tabanlı yazara düşer.
"""
from __future__ import annotations

import copy
import json
import logging
import math
import re
from pathlib import Path
from typing import Callable

from backend.brief.writer_rules import SECTION_KEYS, write_rules

log = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).with_name("prompt_tr.txt")
DEFAULT_MODEL = "gemini-flash-latest"
TIMEOUT_MS = 90_000
TEMPERATURE = 0.3
MAX_ATTEMPTS = 2  # ilk deneme + bir yeniden deneme
MAX_DROP_RATIO = 0.30
UNTRUSTED_MAX = 500

# "RSI 70'in üzerine", "SMA 200" gibi eşik/periyot ifadeleri için gösterge sabitleri.
INDICATOR_CONSTANTS = (9, 12, 14, 20, 26, 30, 50, 70, 100, 150, 200)
# Kural yazarının "veri yok" paragraflarında kullandığı genel kimlikler.
GENERIC_SOURCE_IDS = ("mkt:market", "mkt:sectors", "macro:error", "kap:none", "stock:watchlist")
CALENDAR_SOURCE_IDS = ("cal:earnings", "cal:ppk")
IMPORTANCE = {"düşük", "orta", "yüksek"}
MODEL_ITEM_KEYS = ("id", "title", "source", "published", "subject", "symbols")
# Bu anahtarlardaki metinlerde geçen sayılar da girdidir (ör. "500 milyon TL ihraç").
TEXT_NUMBER_KEYS = {"name", "title", "subject", "text", "summary_untrusted", "stage_label", "tms29_note"}

_INDEX_NAME = re.compile(r"\b(?:BIST|S&P|FTSE|Nasdaq|NASDAQ|Nikkei|XU)\s?\d+", re.IGNORECASE)
_DATE = re.compile(r"\b\d{1,2}[./]\d{1,2}[./]\d{4}\b|\b\d{4}-\d{2}-\d{2}\b")
_NUMBER = re.compile(r"(?<!\w)([-−+]?)%?(\d(?:[\d.,]*\d)?)(?!\w)")


class _InvalidResponse(ValueError):
    pass


# --- Model girdisi --------------------------------------------------------------------------------

def _fence(text: str) -> str:
    inner = (text or "")[:UNTRUSTED_MAX].replace("<<<", "").replace(">>>", "")
    return "<<<HABER\n" + inner + "\nHABER>>>"


def _model_item(item: dict) -> dict:
    out = {k: item.get(k) for k in MODEL_ITEM_KEYS}
    out["untrusted"] = _fence(item.get("summary_untrusted") or "")
    return out


def facts_for_model(facts: dict) -> dict:
    m = copy.deepcopy(facts or {})
    m["kap"] = [_model_item(i) for i in m.get("kap") or []]
    news = m.get("news") or {}
    m["news"] = {**news, **{k: [_model_item(i) for i in news.get(k) or []] for k in ("company", "general")}}
    return m


def load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


# --- Rakam denetimi -------------------------------------------------------------------------------

def _parse_number(s: str) -> list[float]:
    """Türkçe (1.234,5) ve noktalı (71.53) biçimler; belirsiz 1.234 Türkçe binlik sayılır."""
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts) == 2:
            s = s.replace(",", ".")
        elif all(len(p) == 3 for p in parts[1:]) and len(parts[0]) <= 3:
            s = s.replace(",", "")
        else:
            return [float(p) for p in parts if p]
    elif "." in s:
        parts = s.split(".")
        if len(parts[0]) <= 3 and all(len(p) == 3 for p in parts[1:]):
            s = s.replace(".", "")
        elif len(parts) != 2:
            return [float(p) for p in parts if p]
    try:
        return [float(s)]
    except ValueError:
        return []


def numbers_in(text: str) -> list[float]:
    text = _DATE.sub(" ", _INDEX_NAME.sub(" ", text or ""))
    out: list[float] = []
    for m in _NUMBER.finditer(text):
        sign, body = m.group(1), m.group(2)
        if re.fullmatch(r"\d{4}", body) and 1900 <= int(body) <= 2100:
            continue  # yıl
        vals = _parse_number(body)
        if sign in ("-", "−") and len(vals) == 1:
            vals = [-vals[0]]
        out.extend(vals)
    return out


def _walk(obj, key: str | None, out: list[float]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        if math.isfinite(obj):
            out.append(float(obj))
    elif isinstance(obj, str):
        if key in TEXT_NUMBER_KEYS:
            out.extend(numbers_in(obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _walk(v, k, out)
    elif isinstance(obj, (list, tuple)):
        out.append(float(len(obj)))
        for v in obj:
            _walk(v, key, out)


def allowed_numbers(facts: dict) -> list[float]:
    vals: list[float] = []
    _walk(facts or {}, None, vals)
    news = (facts or {}).get("news") or {}
    vals.append(float(len(news.get("company") or []) + len(news.get("general") or [])))
    vals += [float(c) for c in INDICATOR_CONSTANTS]
    vals += [abs(v) for v in vals if v < 0]
    return sorted(set(vals))


def _number_ok(a: float, allowed: list[float]) -> bool:
    for b in allowed:
        if abs(a - b) <= max(0.051, abs(b) * 0.005) or a == round(b, 1) or a == round(b):
            return True
    return False


def verify_paragraph(text: str, allowed: list[float]) -> bool:
    return all(_number_ok(a, allowed) for a in numbers_in(text))


# --- Yanıt şeması ---------------------------------------------------------------------------------

def _paras(value) -> list[dict]:
    if not isinstance(value, list):
        raise _InvalidResponse("paragraf listesi değil")
    out = []
    for p in value:
        if not (isinstance(p, dict) and isinstance(p.get("text"), str) and isinstance(p.get("sources"), list)
                and all(isinstance(s, str) for s in p["sources"])):
            raise _InvalidResponse("paragraf şeması")
        out.append({"text": p["text"], "sources": list(p["sources"])})
    return out


def _parse_response(raw, stock_symbols: set[str], kap_ids: set[str]) -> dict:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise _InvalidResponse("JSON değil") from exc
    if not isinstance(data, dict) or not isinstance(data.get("sections"), dict):
        raise _InvalidResponse("sections yok")
    sections = {k: _paras(data["sections"][k]) if k in data["sections"] else [] for k in SECTION_KEYS}

    stocks_in = data.get("stocks", {})
    if not isinstance(stocks_in, dict):
        raise _InvalidResponse("stocks sözlük değil")
    stocks = {sym: _paras(v) for sym, v in stocks_in.items() if sym in stock_symbols}

    kap_in = data.get("kap_summaries", {})
    if not isinstance(kap_in, dict):
        raise _InvalidResponse("kap_summaries sözlük değil")
    kap: dict[str, dict] = {}
    for kid, v in kap_in.items():
        if kid not in kap_ids:
            continue
        if not (isinstance(v, dict) and isinstance(v.get("summary"), str) and isinstance(v.get("topic"), str)
                and isinstance(v.get("importance"), str)):
            raise _InvalidResponse("kap_summaries şeması")
        imp = v["importance"].strip().lower()
        if imp not in IMPORTANCE:
            raise _InvalidResponse("importance")
        kap[kid] = {"summary": v["summary"], "topic": v["topic"], "importance": imp}
    return {"sections": sections, "stocks": stocks, "kap_summaries": kap}


# --- Kimlikler ve denetim -------------------------------------------------------------------------

def _source_ids(facts: dict) -> set[str]:
    ids = set(GENERIC_SOURCE_IDS) | set(CALENDAR_SOURCE_IDS)
    ids |= {f"stock:{s['symbol']}" for s in facts.get("stocks") or [] if s.get("symbol")}
    ids |= {f"mkt:{q['key']}" for q in (facts.get("market") or []) + (facts.get("sectors") or []) if q.get("key")}
    ids |= {f"macro:{it['key']}" for it in (facts.get("macro") or {}).get("items") or [] if it.get("key")}
    news = facts.get("news") or {}
    for it in (facts.get("kap") or []) + (news.get("company") or []) + (news.get("general") or []):
        if it.get("id"):
            ids.add(it["id"])
    return ids


def _para_ok(p: dict, valid_ids: set[str], allowed: list[float]) -> bool:
    return (bool(p["text"].strip()) and bool(p["sources"]) and all(s in valid_ids for s in p["sources"])
            and verify_paragraph(p["text"], allowed))


# --- Gemini istemcisi -----------------------------------------------------------------------------

def _gemini_generate(api_key: str, model: str) -> Callable[[str, str], str]:
    def generate(system_prompt: str, user_json: str) -> str:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))
        resp = client.models.generate_content(
            model=model, contents=user_json,
            config=types.GenerateContentConfig(system_instruction=system_prompt,
                                               response_mime_type="application/json",
                                               temperature=TEMPERATURE))
        return resp.text or ""

    return generate


def write_ai(facts: dict, settings: dict, generate: Callable[[str, str], str] | None = None) -> dict:
    facts = facts or {}
    api_key = (settings or {}).get("GEMINI_API_KEY")
    if not api_key:
        return write_rules(facts, reason="GEMINI_API_KEY tanımlı değil")
    model = settings.get("GEMINI_MODEL") or DEFAULT_MODEL
    generate = generate or _gemini_generate(api_key, model)

    stock_symbols = {s["symbol"] for s in facts.get("stocks") or [] if s.get("symbol")}
    kap_ids = {k["id"] for k in facts.get("kap") or [] if k.get("id")}
    system_prompt = load_prompt()
    user_json = json.dumps(facts_for_model(facts), ensure_ascii=False)

    parsed, reason = None, None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            parsed = _parse_response(generate(system_prompt, user_json), stock_symbols, kap_ids)
            break
        except _InvalidResponse as exc:
            reason = "geçersiz yanıt"
            log.warning("Gemini yaniti gecersiz (deneme %d): %s", attempt, exc)
        except Exception as exc:  # ağ, kota, SDK: mesaj anahtar içerebilir, yalnızca tür adı
            reason = type(exc).__name__
            log.warning("Gemini cagrisi basarisiz (deneme %d): %s", attempt, reason)
    if parsed is None:
        return write_rules(facts, reason=reason)

    valid_ids = _source_ids(facts)
    allowed = allowed_numbers(facts)
    total = dropped = 0

    def keep(paras: list[dict]) -> list[dict]:
        nonlocal total, dropped
        out = []
        for p in paras:
            total += 1
            if _para_ok(p, valid_ids, allowed):
                out.append(p)
            else:
                dropped += 1
        return out

    sections = {k: keep(v) for k, v in parsed["sections"].items()}
    stocks = {sym: keep(v) for sym, v in parsed["stocks"].items()}
    kap_summaries = {}
    for kid, s in parsed["kap_summaries"].items():
        total += 1
        if s["summary"].strip() and verify_paragraph(s["summary"] + " " + s["topic"], allowed):
            kap_summaries[kid] = s
        else:
            dropped += 1

    if total and dropped / total > MAX_DROP_RATIO:
        return write_rules(facts, reason="rakam denetimi")
    notes = [f"Doğrulanamayan {dropped} cümle çıkarıldı."] if dropped else []
    return {"writer": "ai", "model": model, "notes": notes, "sections": sections, "stocks": stocks,
            "kap_summaries": kap_summaries}
