#!/usr/bin/env python3
"""Build a self-contained Claude Wrapped from an account export. Python 3.9+."""

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
import zipfile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


ROOT = Path(__file__).resolve().parent
WORDS = re.compile(r"\b[^\W_]+(?:['’\-][^\W_]+)*\b", re.UNICODE)
PLACEHOLDER = re.compile(r"```[^`]*This block is not supported on your current device yet[^`]*```", re.I)
# Keyword lists per theme. A trailing * matches any word starting with that stem,
# so "eserciz*" covers esercizio, esercizi and esercitazione-like inflections.
TOPICS = {
    "Codice e tecnologia": "python javascript typescript coding code codice debug* api sql github react software programm* function funzion* algoritm* html css script bug docker excel database dbms app iphone android windows mac macbook pc computer portatile laptop wifi wi-fi ethernet lan router smartphone telefono tv monitor ram ssd stampante bluetooth chatgpt prompt automazion* server cloud backup password sito website",
    "Scrittura e comunicazione": "scrivi riscriv* rewrite copywriting linkedin post email newsletter articol* article tradu* translat* comunicazion* testo testi caption copy lettera frase frasi rima rime poesia discorso",
    "Studio e ricerca": "studi* study* esam* exam* universit* thesis tesi ricerca research paper riassunt* sintesi lezion* spiegami explain matematic* fisica eserciz* quiz* slide appello laurea corso corsi professore dimostrazion* definizion* teorema formula equazion* derivat* integral* statistic* economia probabilit* voto voti cfu master capitolo manuale",
    "Lavoro e strategia": "business strateg* marketing consulen* consulting curriculum cv colloquio interview aziend* impresa imprese startup mercato market carriera career revenue fatturato stipendio internship stage tirocinio lavoro job cliente clienti social competitor analisi vendite investiment* finanz* pitch",
    "Design e creatività": "design grafic* graphic brand branding logo palette font typography tipografi* immagin* image poster creativ* video fotograf* layout template canva figma illustra* disegn* animazion* render blender pattern",
    "Viaggi e spostamenti": "viaggi* travel itinerar* volo voli aereo treno treni ferroviari* biglietto biglietti hotel airbnb ostello vacanz* aeroporto stazione noleggio auto macchina pneumatic* gomme motore olio patente benzina diesel parcheggi* metro tram bus taxi trasporti visto passaporto leasing officina tagliando chilometr* km",
    "Tempo libero e acquisti": "prezzo acquist* comprare negozi* shopping orologio giacca giacche vestit* abbigliamento scarpe taglia taglie ordine spedizion* rimborso amazon vinted nike buono sconto regalo film cinema teatro serie netflix musica concerto gioco giochi videogioc* calcio nba f1 sport partita discoteca cocktail festa steam",
    "Vita e organizzazione": "ricett* recipe allenament* workout palestra gym organizz* organize routine calendari* calendar casa spesa impegni agenda giornata salute medic* farmac* sonno dieta cucina torta pulizi* bolletta documenti",
}
TOPIC_WORDS = {label: {word for word in text.split() if not word.endswith("*")} for label, text in TOPICS.items()}
TOPIC_STEMS = {label: tuple(word[:-1] for word in text.split() if word.endswith("*")) for label, text in TOPICS.items()}
OTHER_TOPIC = "Altri temi"
TITLE_WEIGHT = 3
# Identical single-message chats repeated this often are treated as automated (scheduled tasks).
AUTOMATED_MIN_REPEATS = 5

# First-party API list prices in USD per million tokens, as of November 2026:
# input, output, 5-minute cache write, 1-hour cache write, cache read.
# Update this table when prices change; models missing here are counted but not priced.
PRICES = {
    "claude-fable-5-2": (8.00, 40.00, 10.00, 16.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 5.00, 8.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 4.00, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 2.50, 4.00, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.20, 0.01),
}
# Claude Haiku 5.5 switches to a 5x rate card when the prompt exceeds 100K tokens.
LONG_PROMPT_PRICES = {"claude-haiku-5-5": (100_000, 5.0)}
# Synthetic Claude Code figures shown only by --demo.
DEMO_CLAUDE_CODE = {
    "responses": 2140, "prompts": 412, "sessions": 28, "projects": 9, "active_days": 41,
    "first_day": "2026-09-14", "last_day": "2026-12-18",
    "favorite_model": "Opus 5.5",
    "models": [{"id": "claude-opus-5-5", "name": "Opus 5.5", "responses": 1520, "share": 71.0,
                "output_tokens": 2480000, "cost_usd": 231.4},
               {"id": "claude-sonnet-5-5", "name": "Sonnet 5.5", "responses": 480, "share": 22.4,
                "output_tokens": 610000, "cost_usd": 38.9},
               {"id": "claude-haiku-5-5", "name": "Haiku 5.5", "responses": 140, "share": 6.5,
                "output_tokens": 95000, "cost_usd": 0.6}],
    "tokens": {"total": 612400000, "input": 52000, "output": 3185000, "cache_write": 17300000,
               "cache_read": 591863000},
    "cost_usd": 270.9, "unpriced_responses": 0,
}


class ExportError(ValueError):
    """An export cannot be interpreted reliably."""


def read_export(path):
    """Read conversation JSON directly. ZIP members are never extracted."""
    path = Path(path)
    if path.is_dir():
        parts = sorted(path.glob("conversations*.zip")) or sorted(path.glob("conversations*.json"))
        if not parts:
            raise ExportError("La cartella non contiene archivi conversations o conversations.json.")
        return [conversation for part in parts for conversation in read_export(part)]
    if not path.is_file():
        raise ExportError("File di export non trovato.")
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                names = sorted(name for name in archive.namelist()
                               if re.fullmatch(r"conversations(?:[._-]\d+)?\.json", PurePosixPath(name).name, re.I)
                               and "__MACOSX" not in PurePosixPath(name).parts)
                if not names:
                    raise ExportError("Lo ZIP non contiene conversations.json.")
                documents = []
                for name in names:
                    with archive.open(name) as stream:
                        documents.append(json.load(stream))
        else:
            with path.open(encoding="utf-8-sig") as stream:
                documents = [json.load(stream)]
    except (OSError, UnicodeError, json.JSONDecodeError, zipfile.BadZipFile, RuntimeError) as exc:
        raise ExportError("Export illeggibile. Usa lo ZIP ufficiale o conversations.json valido.") from exc
    conversations = []
    for document in documents:
        if isinstance(document, dict) and isinstance(document.get("data_files"), list):
            # Current exports can start with an index of separately downloaded archives.
            parts = [part for part in document["data_files"]
                     if isinstance(part, dict) and part.get("category") == "conversations"]
            if not parts:
                raise ExportError("Il manifest non elenca archivi di conversazioni.")
            filenames = [part.get("filename") for part in parts]
            if any(not isinstance(name, str) or not name or Path(name).name != name
                   or name in (".", "..") or "\\" in name for name in filenames):
                raise ExportError("Il manifest contiene un nome di archivio non valido.")
            missing = [name for name in filenames if not (path.parent / name).is_file()]
            if missing:
                raise ExportError("Manifest riconosciuto. Servono anche gli archivi di cronologia nella stessa cartella: "
                                  + ", ".join(missing))
            for name in filenames:
                if not zipfile.is_zipfile(path.parent / name):
                    raise ExportError("L'archivio indicato nel manifest non è uno ZIP valido: " + name)
                conversations.extend(read_export(path.parent / name))
            continue
        if isinstance(document, dict):
            document = document.get("conversations")
        if not isinstance(document, list):
            raise ExportError("Formato sconosciuto. Attesa una lista di conversazioni Claude.")
        if any(not isinstance(item, dict) or not isinstance(item.get("chat_messages"), list)
               for item in document):
            raise ExportError("Il file contiene record senza chat_messages. Verifica che sia un export Claude.")
        conversations.extend(document)
    if not conversations:
        raise ExportError("L'export non contiene conversazioni.")
    return conversations


def parse_time(value):
    if not isinstance(value, str):
        return None, False
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None, False
    naive = date.tzinfo is None
    return (date.replace(tzinfo=timezone.utc) if naive else date), naive


def message_text(message):
    content = message.get("content")
    if isinstance(content, dict):
        content = [content]
    if isinstance(content, list):
        blocks = [block["text"] for block in content
                  if isinstance(block, dict) and block.get("type") == "text"
                  and isinstance(block.get("text"), str)]
        if any(blocks):
            return "\n".join(blocks)
    text = message.get("text")
    return PLACEHOLDER.sub("", text) if isinstance(text, str) else ""


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def normalize(conversations, account=None):
    accounts = {str(item["account"]["uuid"]) for item in conversations
                if isinstance(item.get("account"), dict) and item["account"].get("uuid")}
    if len(accounts) > 1 and not account:
        raise ExportError("L'export contiene più account. Seleziona un UUID con --account.")
    if account and account not in accounts:
        raise ExportError("L'account richiesto non è presente nell'export.")
    merged = {}
    duplicates = 0
    for conversation in conversations:
        owner = conversation.get("account") or {}
        if account and (not isinstance(owner, dict) or str(owner.get("uuid")) != account):
            continue
        key = str(conversation.get("uuid") or conversation.get("id") or fingerprint(conversation))
        target = merged.setdefault(key, {"name": str(conversation.get("name") or ""), "messages": {}})
        for message in conversation["chat_messages"]:
            if not isinstance(message, dict):
                raise ExportError("Un messaggio ha un formato inatteso.")
            message_id = str(message.get("uuid") or message.get("id") or fingerprint(message))
            previous = target["messages"].get(message_id)
            if previous is not None:
                duplicates += 1
                # Exports can contain snapshots of the same conversation.
                old_time, _ = parse_time(previous.get("updated_at") or previous.get("created_at"))
                new_time, _ = parse_time(message.get("updated_at") or message.get("created_at"))
                oldest = datetime.min.replace(tzinfo=timezone.utc)
                old_rank = (old_time or oldest, len(message_text(previous)))
                new_rank = (new_time or oldest, len(message_text(message)))
                if new_rank <= old_rank:
                    continue
            target["messages"][message_id] = message
    return merged, duplicates


def topic_hits(word):
    return [label for label in TOPICS
            if word in TOPIC_WORDS[label] or word.startswith(TOPIC_STEMS[label] or ("\0",))]


def classify(text, title=""):
    """Pick the theme with most keyword occurrences. Title words weigh TITLE_WEIGHT times more."""
    scores = Counter()
    for weight, source in ((TITLE_WEIGHT, title), (1, text)):
        for word in WORDS.findall(source):
            # Drop Italian elisions so "l'esame" and "dell'università" match their keywords.
            for label in topic_hits(re.split(r"['’]", word.lower())[-1]):
                scores[label] += weight
    if not scores:
        return OTHER_TOPIC
    return max(scores, key=lambda label: (scores[label], label))


def automated_conversations(conversations):
    """Keys of chats whose only user message repeats verbatim across many chats, as scheduled tasks do."""
    openings = {}
    for key, conversation in conversations.items():
        texts = [message_text(message).strip().lower() for message in conversation["messages"].values()
                 if (message.get("sender") or message.get("role")) in ("human", "user")]
        if len(texts) == 1 and texts[0]:
            openings.setdefault(texts[0], []).append(key)
    return {key for keys in openings.values() if len(keys) >= AUTOMATED_MIN_REPEATS for key in keys}


def longest_streak(dates):
    previous = None
    current = best = 0
    for day in sorted(dates):
        current = current + 1 if previous is not None and day == previous + timedelta(days=1) else 1
        best = max(best, current)
        previous = day
    return best


def model_label(model_id):
    """claude-opus-5-5 -> Opus 5.5; date suffixes are dropped."""
    parts = [part for part in model_id.removeprefix("claude-").split("-") if not re.fullmatch(r"\d{8}", part)]
    words = [part for part in parts if not part.isdigit()]
    digits = [part for part in parts if part.isdigit()]
    return " ".join(word.capitalize() for word in words) + (" " + ".".join(digits) if digits else "")


def response_cost(model, usage):
    """Equivalent API cost in USD of one response, or None for a model missing from PRICES."""
    if model not in PRICES:
        return None
    cached = usage.get("cache_creation") or {}
    write_1h = cached.get("ephemeral_1h_input_tokens") or 0
    write_5m = cached.get("ephemeral_5m_input_tokens")
    written = usage.get("cache_creation_input_tokens") or 0
    if write_5m is None:
        write_5m = max(written - write_1h, 0)
    counts = (usage.get("input_tokens") or 0, usage.get("output_tokens") or 0,
              write_5m, write_1h, usage.get("cache_read_input_tokens") or 0)
    rates = PRICES[model]
    threshold, factor = LONG_PROMPT_PRICES.get(model, (None, 1.0))
    if threshold is not None and counts[0] + counts[2] + counts[3] + counts[4] > threshold:
        rates = tuple(rate * factor for rate in rates)
    return sum(count * rate for count, rate in zip(counts, rates)) / 1_000_000


def is_typed_prompt(record):
    """A prompt the person wrote in Claude Code, not a tool result, a sub-agent or an injected note."""
    message = record.get("message")
    if record.get("type") != "user" or record.get("isSidechain") or record.get("isMeta") \
            or not isinstance(message, dict):
        return False
    content = message.get("content")
    if isinstance(content, str):
        return bool(content.strip()) and not content.lstrip().startswith("<")
    return isinstance(content, list) and any(
        isinstance(block, dict) and block.get("type") == "text" and not block.get("text", "").lstrip().startswith("<")
        for block in content) and not any(
        isinstance(block, dict) and block.get("type") == "tool_result" for block in content)


def read_claude_code(root, year, local_zone, month=None):
    """Models, tokens and equivalent API cost from local Claude Code session logs (CLI, VS Code, desktop).

    With month set, only that month of the year is counted.
    """
    base = Path(root) / "projects"
    files = sorted(base.glob("**/*.jsonl"))
    if not files:
        return None
    seen = set()
    models = {}
    days, sessions, projects = set(), set(), set()
    prompts = unpriced = 0
    for file in files:
        with file.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                if '"assistant"' not in line and '"user"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                date, _ = parse_time(record.get("timestamp"))
                if date is None:
                    continue
                local = date.astimezone(local_zone)
                if local.year != year or (month and local.month != month):
                    continue
                if is_typed_prompt(record):
                    prompts += 1
                    continue
                message = record.get("message")
                if record.get("type") != "assistant" or not isinstance(message, dict) \
                        or not isinstance(message.get("usage"), dict):
                    continue
                # One API response is logged once per content block; count it once.
                key = message.get("id") or record.get("requestId") or record.get("uuid")
                model = message.get("model") or ""
                if key in seen or not model.startswith("claude-"):
                    continue
                seen.add(key)
                usage = message["usage"]
                row = models.setdefault(model, Counter())
                row["responses"] += 1
                row["input"] += usage.get("input_tokens") or 0
                row["output"] += usage.get("output_tokens") or 0
                row["cache_write"] += usage.get("cache_creation_input_tokens") or 0
                row["cache_read"] += usage.get("cache_read_input_tokens") or 0
                cost = response_cost(model, usage)
                if cost is None:
                    unpriced += 1
                else:
                    row["cost_micro"] += round(cost * 1_000_000)
                days.add(local.date())
                sessions.add(record.get("sessionId"))
                projects.add(file.relative_to(base).parts[0])
    if not seen:
        return None
    total = Counter()
    for row in models.values():
        total.update(row)
    ranked = sorted(models.items(), key=lambda item: -item[1]["responses"])
    return {
        "responses": len(seen), "prompts": prompts, "sessions": len(sessions - {None}),
        "projects": len(projects - {None}), "active_days": len(days), "month": month,
        "first_day": min(days).isoformat(), "last_day": max(days).isoformat(),
        "favorite_model": model_label(ranked[0][0]),
        "models": [{"id": model, "name": model_label(model), "responses": row["responses"],
                    "share": round(row["responses"] / len(seen) * 100, 1),
                    "output_tokens": row["output"], "cost_usd": round(row["cost_micro"] / 1_000_000, 2)}
                   for model, row in ranked],
        "tokens": {"total": total["input"] + total["output"] + total["cache_write"] + total["cache_read"],
                   "input": total["input"], "output": total["output"],
                   "cache_write": total["cache_write"], "cache_read": total["cache_read"]},
        "cost_usd": round(total["cost_micro"] / 1_000_000, 2),
        "unpriced_responses": unpriced,
    }


def analyze(conversations, year=None, timezone_name="Europe/Rome", name="", account=None, demo=False,
            keep_automated=False, claude_code_root=None, claude_code_month=None):
    try:
        local_zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise ExportError("Fuso orario sconosciuto o database fusi assente. Prova --timezone UTC.") from exc
    merged, duplicates = normalize(conversations, account)
    automated = set() if keep_automated else automated_conversations(merged)
    records = []
    quality = Counter()
    for key, conversation in merged.items():
        if key in automated:
            continue
        for message in conversation["messages"].values():
            role = message.get("sender") or message.get("role")
            role = "human" if role == "user" else role
            if role not in ("human", "assistant"):
                quality["unknown_role"] += 1
                continue
            date, naive = parse_time(message.get("created_at") or message.get("timestamp"))
            if date is None:
                quality["missing_or_invalid_timestamp"] += 1
                continue
            if naive:
                quality["timestamps_assumed_utc"] += 1
            records.append({"conversation": conversation, "role": role,
                            "date": date.astimezone(local_zone), "text": message_text(message)})
    human_years = {record["date"].year for record in records if record["role"] == "human"}
    if not human_years:
        raise ExportError("Nessun messaggio utente con data valida trovato nell'export.")
    selected_year = year if year is not None else max(human_years)
    selected = [record for record in records if record["date"].year == selected_year]
    humans = [record for record in selected if record["role"] == "human"]
    assistants = [record for record in selected if record["role"] == "assistant"]
    if not humans:
        raise ExportError("Nessun messaggio utente nell'anno selezionato. Anni disponibili: "
                          + ", ".join(str(value) for value in sorted(human_years)))
    days = Counter(record["date"].date() for record in humans)
    hours = Counter(record["date"].hour for record in humans)
    months = Counter(record["date"].month for record in humans)
    weekdays = Counter(record["date"].weekday() for record in humans)
    user_lengths = [len(WORDS.findall(record["text"])) for record in humans]
    conversation_counts = Counter()
    conversation_text = {}
    for record in selected:
        key = id(record["conversation"])
        conversation_counts[key] += 1
        if record["role"] == "human":
            conversation_text.setdefault(key, (record["conversation"]["name"], []))[1].append(record["text"])
    conversation_topic = {key: classify("\n".join(texts), title)
                          for key, (title, texts) in conversation_text.items()}
    topics = Counter(conversation_topic.values())
    # The catch-all bucket is listed last, so the card leads with a real theme.
    topic_rows = [{"name": label, "conversations": count}
                  for label, count in sorted(topics.items(),
                                             key=lambda item: (item[0] == OTHER_TOPIC, -item[1], item[0]))]
    longest_key = max(conversation_counts, key=conversation_counts.get)
    peak_day = min(days, key=lambda day: (-days[day], day))
    peak_hour = min(hours, key=lambda hour: (-hours[hour], hour))
    peak_month = min(months, key=lambda month: (-months[month], month))
    claude_code = (read_claude_code(claude_code_root, selected_year, local_zone, claude_code_month)
                   if claude_code_root else None)
    return {
        "schema_version": 1,
        "year": selected_year,
        "available_years": sorted(human_years),
        "timezone": timezone_name,
        "name": name.strip()[:60],
        "demo": demo,
        "period": {"first": min(days).isoformat(), "last": max(days).isoformat()},
        "totals": {"conversations": len(conversation_counts), "human_messages": len(humans),
                   "assistant_messages": len(assistants), "human_words": sum(user_lengths),
                   "assistant_words": sum(len(WORDS.findall(record["text"])) for record in assistants),
                   "active_days": len(days), "longest_streak": longest_streak(days),
                   "average_prompt_words": round(sum(user_lengths) / len(humans), 1),
                   "longest_prompt_words": max(user_lengths)},
        "activity": {"hourly": [hours[hour] for hour in range(24)],
                     "monthly": [months[month] for month in range(1, 13)],
                     "weekdays": [weekdays[day] for day in range(7)],
                     "daily": {day.isoformat(): count for day, count in sorted(days.items())},
                     "peak_hour": peak_hour, "peak_hour_messages": hours[peak_hour],
                     "peak_month": peak_month, "peak_month_messages": months[peak_month],
                     "peak_day": peak_day.isoformat(), "peak_day_messages": days[peak_day]},
        "topics": topic_rows,
        "longest_conversation": {"messages": conversation_counts[longest_key],
                                 "topic": conversation_topic.get(longest_key, OTHER_TOPIC)},
        "claude_code": claude_code,
        "quality": {"duplicate_messages_removed": duplicates,
                    "automated_conversations_excluded": len(automated),
                    "missing_or_invalid_timestamp": quality["missing_or_invalid_timestamp"],
                    "unknown_role": quality["unknown_role"],
                    "timestamps_assumed_utc": quality["timestamps_assumed_utc"]},
        "methodology": {
            "scope": "Messaggi distinti presenti nell'export, filtrati per anno e fuso orario.",
            "activity": "Giorni, orari e mesi contano i messaggi inviati dall'utente.",
            "topics": "Stima con parole chiave su titoli e messaggi utente dell'anno. Una categoria per chat con messaggi utente.",
            "automated": "Le chat con un unico messaggio identico ripetuto in almeno "
                         + str(AUTOMATED_MIN_REPEATS) + " chat, tipiche dei task pianificati, sono escluse.",
            "words": "Parole nei blocchi testuali, esclusi contenuto degli allegati e blocchi di strumenti.",
            "quality_scope": "I contatori di qualità coprono l'intero export selezionato, prima del filtro annuale.",
            "coverage": "Il riepilogo copre le conversazioni presenti nel file caricato.",
            "claude_code": "Modelli, token e costo vengono dai log locali di Claude Code (terminale, VS Code, app desktop). "
                           "L'export delle chat non indica il modello. Claude Code cancella i log delle sessioni "
                           "inattive da più di 30 giorni (impostazione cleanupPeriodDays), quindi i numeri coprono "
                           "solo il periodo di cui restano i log. Il costo è il valore a listino API, "
                           "non quanto hai pagato con un abbonamento."
        }
    }


def read_story(path):
    if not path:
        return {}
    try:
        story = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ExportError("Il file story deve contenere JSON valido.") from exc
    limits = {"opening": 72}
    if not isinstance(story, dict) or set(story) - set(limits):
        raise ExportError("Campo story ammesso: opening.")
    for field, value in story.items():
        if not isinstance(value, str) or not value.strip() or len(value) > limits[field]:
            raise ExportError("Testo story vuoto o troppo lungo nel campo " + field)
    return story


def render(stats, story=None):
    payload = json.dumps({"stats": stats, "story": story or {}}, ensure_ascii=False, allow_nan=False)
    # Prevent an exported name or AI-written sentence from ending the JSON script element.
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (ROOT / "template.html").read_text(encoding="utf-8").replace("__WRAPPED_PAYLOAD__", payload)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Crea il tuo Claude Wrapped da un export ZIP o JSON.")
    parser.add_argument("export", nargs="*", help="Manifest, ZIP, conversations.json o cartella. Accetta più parti.")
    parser.add_argument("--year", type=int, help="Anno desiderato. Default: ultimo anno con messaggi utente.")
    parser.add_argument("--timezone", default="Europe/Rome", help="Fuso IANA. Default: Europe/Rome.")
    parser.add_argument("--name", default="", help="Nome da mostrare, facoltativo.")
    parser.add_argument("--account", help="UUID account per export con più account.")
    parser.add_argument("--story", help="JSON facoltativo con testi personalizzati.")
    parser.add_argument("--out", type=Path, default=Path("output"), help="Cartella dei risultati.")
    parser.add_argument("--demo", action="store_true", help="Usa esclusivamente dati sintetici di esempio.")
    parser.add_argument("--claude-code", metavar="CARTELLA", default=str(Path.home() / ".claude"),
                        help="Cartella di Claude Code con i log delle sessioni. Default: ~/.claude.")
    parser.add_argument("--no-claude-code", action="store_true", help="Ignora i log di Claude Code.")
    parser.add_argument("--claude-code-month", type=int, choices=range(1, 13), metavar="MESE",
                        help="Limita modello, token e costo a un mese (1-12), se i log non coprono tutto l'anno.")
    parser.add_argument("--keep-automated", action="store_true",
                        help="Conta anche le chat ripetute dei task pianificati.")
    args = parser.parse_args(argv)
    if args.demo and args.export:
        parser.error("Usa --demo oppure un file di export.")
    if not args.demo and not args.export:
        parser.error("Indica un file di export o usa --demo.")
    sources = [ROOT / "examples" / "demo.json"] if args.demo else [Path(path) for path in args.export]
    try:
        conversations = [conversation for source in sources for conversation in read_export(source)]
        stats = analyze(conversations, args.year, args.timezone, args.name, args.account, args.demo,
                        args.keep_automated, None if args.demo or args.no_claude_code else args.claude_code,
                        args.claude_code_month)
        if args.demo:
            stats["claude_code"] = DEMO_CLAUDE_CODE
        story = read_story(args.story)
        html = render(stats, story)
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (args.out / "claude-wrapped.html").write_text(html, encoding="utf-8")
    except (ExportError, OSError, MemoryError) as exc:
        message = "Memoria insufficiente per questo export." if isinstance(exc, MemoryError) else str(exc)
        print("Errore: " + message, file=sys.stderr)
        return 2
    print("Creati " + str(args.out / "claude-wrapped.html") + " e " + str(args.out / "stats.json"))
    print("Anno " + str(stats["year"]) + " · " + str(stats["totals"]["human_messages"]) + " messaggi inviati")
    code = stats.get("claude_code")
    if code and not stats["demo"]:
        # Claude Code deletes old session logs, so say which days these numbers really cover.
        print("Log di Claude Code dal " + code["first_day"] + " al " + code["last_day"]
              + " · " + str(code["active_days"]) + " giorni con attività")
    return 0


if __name__ == "__main__":
    sys.exit(main())
