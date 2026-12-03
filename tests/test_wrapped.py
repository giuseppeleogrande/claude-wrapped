import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import wrapped


def message(identifier="m1", text="Scrivi una email", date="2026-03-10T12:00:00Z", sender="human"):
    return {"uuid": identifier, "sender": sender, "text": text, "created_at": date}


def conversation(messages=None, identifier="c1", account="a1"):
    return {"uuid": identifier, "name": "Una conversazione", "created_at": "2020-01-01T00:00:00Z",
            "account": {"uuid": account}, "chat_messages": messages if messages is not None else [message()]}


class WrappedTests(unittest.TestCase):
    def test_prefers_structured_text_without_double_counting(self):
        value = message(text="legacy duplicate")
        value["content"] = [{"type": "text", "text": "uno due tre"},
                            {"type": "tool_result", "text": "do not count"}]
        stats = wrapped.analyze([conversation([value])])
        self.assertEqual(stats["totals"]["human_words"], 3)

    def test_legacy_and_dict_content(self):
        self.assertEqual(wrapped.message_text(message(text="legacy")), "legacy")
        value = message(text="duplicate")
        value["content"] = {"type": "text", "text": "structured"}
        self.assertEqual(wrapped.message_text(value), "structured")

    def test_timezone_before_year_filter(self):
        value = conversation([message(date="2025-12-31T23:30:00Z")])
        rome = wrapped.analyze([value], timezone_name="Europe/Rome")
        utc = wrapped.analyze([value], timezone_name="UTC")
        self.assertEqual(rome["year"], 2026)
        self.assertEqual(rome["activity"]["peak_hour"], 0)
        self.assertEqual(utc["year"], 2025)

    def test_message_dates_define_conversation_activity(self):
        stats = wrapped.analyze([conversation()], year=2026)
        self.assertEqual(stats["totals"]["conversations"], 1)

    def test_duplicate_snapshots_and_newer_text(self):
        original = message(text="one")
        new = message(text="one two three")
        new["updated_at"] = "2026-03-11T12:00:00Z"
        rows = [conversation([original]), conversation([new, message("m2", sender="assistant")])]
        stats = wrapped.analyze(rows)
        self.assertEqual(stats["totals"]["human_messages"], 1)
        self.assertEqual(stats["totals"]["assistant_messages"], 1)
        self.assertEqual(stats["totals"]["human_words"], 3)
        self.assertEqual(stats["quality"]["duplicate_messages_removed"], 1)

    def test_scheduled_task_chats_are_excluded(self):
        rows = [conversation([message(f"t{day}", text="Controlla la mia agenda",
                                      date=f"2026-03-{day:02d}T08:00:00Z")], identifier=f"task{day}")
                for day in range(1, 6)]
        rows.append(conversation([message("own", date="2026-03-20T12:00:00Z")], identifier="own"))
        stats = wrapped.analyze(rows)
        self.assertEqual(stats["totals"]["conversations"], 1)
        self.assertEqual(stats["totals"]["longest_streak"], 1)
        self.assertEqual(stats["quality"]["automated_conversations_excluded"], 5)
        kept = wrapped.analyze(rows, keep_automated=True)
        self.assertEqual(kept["totals"]["conversations"], 6)

    def test_topics_use_stems_and_list_catch_all_last(self):
        self.assertEqual(wrapped.classify("aiutami con questi esercizi", "Preparazione"), "Studio e ricerca")
        rows = [conversation([message(f"m{i}", text="ciao come stai")], identifier=f"o{i}") for i in range(3)]
        rows.append(conversation([message("e", text="ripasso per l'esame")], identifier="s"))
        topics = wrapped.analyze(rows)["topics"]
        self.assertEqual(topics[0]["name"], "Studio e ricerca")
        self.assertEqual(topics[-1], {"name": "Altri temi", "conversations": 3})

    def test_claude_code_logs_models_tokens_and_cost(self):
        def assistant(message_id, model, usage, when="2026-05-01T10:00:00Z"):
            return {"type": "assistant", "timestamp": when, "sessionId": "s1",
                    "message": {"id": message_id, "model": model, "usage": usage}}
        opus = {"input_tokens": 1000, "output_tokens": 500, "cache_creation_input_tokens": 2000,
                "cache_creation": {"ephemeral_1h_input_tokens": 2000, "ephemeral_5m_input_tokens": 0},
                "cache_read_input_tokens": 10000}
        rows = [assistant("a", "claude-opus-5-5", opus), assistant("a", "claude-opus-5-5", opus),
                assistant("b", "claude-haiku-5-5", {"input_tokens": 200000, "output_tokens": 1000}),
                assistant("c", "claude-unknown-9", {"output_tokens": 7}),
                assistant("d", "claude-opus-5-5", opus, when="2025-05-01T10:00:00Z"),
                {"type": "user", "timestamp": "2026-05-01T09:59:00Z", "message": {"role": "user", "content": "Ciao"}},
                {"type": "user", "timestamp": "2026-05-01T10:00:01Z",
                 "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}}]
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder, "projects", "demo-project", "s1.jsonl")
            log.parent.mkdir(parents=True)
            log.write_text("\n".join(json.dumps(row) for row in rows) + "\nnot json\n", encoding="utf-8")
            stats = wrapped.analyze([conversation([message(date="2026-05-01T10:00:00Z")])], claude_code_root=folder)
        code = stats["claude_code"]
        self.assertEqual(code["responses"], 3)
        self.assertEqual(code["prompts"], 1)
        self.assertEqual(code["projects"], 1)
        self.assertEqual(code["favorite_model"], "Opus 5.5")
        self.assertEqual(code["unpriced_responses"], 1)
        self.assertEqual((code["first_day"], code["last_day"]), ("2026-05-01", "2026-05-01"))
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder, "projects", "demo-project", "s1.jsonl")
            log.parent.mkdir(parents=True)
            log.write_text("\n".join(json.dumps(row) for row in rows + [
                assistant("e", "claude-opus-5-5", opus, when="2026-06-03T10:00:00Z")]), encoding="utf-8")
            june = wrapped.read_claude_code(folder, 2026, wrapped.ZoneInfo("UTC"), month=6)
        self.assertEqual((june["responses"], june["month"], june["first_day"]), (1, 6, "2026-06-03"))
        # Opus: 1000*4 + 500*20 + 2000*8 (1h write) + 10000*0.2 = 32000 per million.
        # Haiku above 100K prompt tokens: (200000*0.5 + 1000*2.5) = 102500 per million.
        self.assertAlmostEqual(code["cost_usd"], 0.13, places=2)
        self.assertEqual(code["tokens"]["total"], 1000 + 500 + 2000 + 10000 + 200000 + 1000 + 7)

    def test_model_labels(self):
        self.assertEqual(wrapped.model_label("claude-opus-5-5"), "Opus 5.5")
        self.assertEqual(wrapped.model_label("claude-sonnet-4-5-20250929"), "Sonnet 4.5")
        self.assertEqual(wrapped.model_label("claude-fable-5"), "Fable 5")

    def test_streak_and_hourly_totals(self):
        rows = [message(str(day), date=f"2026-03-{day:02d}T12:00:00Z") for day in [1, 2, 3, 5]]
        stats = wrapped.analyze([conversation(rows)])
        self.assertEqual(stats["totals"]["longest_streak"], 3)
        self.assertEqual(sum(stats["activity"]["hourly"]), 4)
        self.assertEqual(sum(stats["activity"]["monthly"]), 4)

    def test_quality_and_naive_time(self):
        rows = [message(), message("bad", date="unknown"), message("tool", sender="tool"),
                message("naive", date="2026-03-11T12:00:00")]
        quality = wrapped.analyze([conversation(rows)])["quality"]
        self.assertEqual(quality["missing_or_invalid_timestamp"], 1)
        self.assertEqual(quality["unknown_role"], 1)
        self.assertEqual(quality["timestamps_assumed_utc"], 1)

    def test_account_selection(self):
        rows = [conversation(account="a1"), conversation(identifier="c2", account="a2")]
        with self.assertRaises(wrapped.ExportError):
            wrapped.analyze(rows)
        self.assertEqual(wrapped.analyze(rows, account="a2")["totals"]["human_messages"], 1)

    def test_empty_year_and_empty_export(self):
        with self.assertRaises(wrapped.ExportError):
            wrapped.analyze([conversation()], year=2023)
        with self.assertRaises(wrapped.ExportError):
            wrapped.analyze([])

    def test_json_and_multipart_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            parts = []
            for index in range(2):
                filename = f"conversations-{index:03d}.zip"
                with zipfile.ZipFile(folder / filename, "w") as archive:
                    archive.writestr("nested/conversations.json", json.dumps([conversation(identifier=str(index))]))
                    archive.writestr("../../unwanted.txt", "never extracted")
                parts.append({"category": "conversations", "filename": filename, "part": index,
                              "export_url": "https://claude.ai/example"})
            manifest = folder / "manifest.json"
            manifest.write_text(json.dumps({"version": "1.0", "data_files": parts}))
            self.assertEqual(len(wrapped.read_export(manifest)), 2)
            self.assertEqual(len(wrapped.read_export(folder)), 2)
            self.assertEqual(wrapped.main([str(manifest), "--no-claude-code", "--out", str(folder / "output")]), 0)
            generated = json.loads((folder / "output" / "stats.json").read_text())
            self.assertEqual(generated["totals"]["conversations"], 2)
            self.assertFalse((folder / "unwanted.txt").exists())
            json_path = folder / "input.json"
            json_path.write_text(json.dumps({"conversations": [conversation()]}))
            self.assertEqual(len(wrapped.read_export(json_path)), 1)

    def test_missing_manifest_part_and_invalid_names(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps({"data_files": [{"category": "conversations", "filename": "conversations-000.zip"}]}))
            with self.assertRaisesRegex(wrapped.ExportError, "conversations-000.zip"):
                wrapped.read_export(path)
            path.write_text(json.dumps({"data_files": [{"category": "conversations", "filename": "../other.zip"}]}))
            with self.assertRaises(wrapped.ExportError):
                wrapped.read_export(path)

    def test_wrong_schema_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wrong.json"
            path.write_text('[{"mapping": {}}]')
            with self.assertRaises(wrapped.ExportError):
                wrapped.read_export(path)

    def test_html_script_escape(self):
        stats = wrapped.analyze([conversation()], name="</script><script>window.injected=true</script>")
        html = wrapped.render(stats)
        self.assertNotIn("<script>window.injected", html)
        self.assertIn("\\u003c/script\\u003e", html)
        self.assertNotIn("__WRAPPED_PAYLOAD__", html)

    def test_outputs_from_normal_entry_point(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source = folder / "input.json"
            source.write_text(json.dumps([conversation()]))
            out = folder / "out"
            self.assertEqual(wrapped.main([str(source), "--no-claude-code", "--out", str(out)]), 0)
            stats = json.loads((out / "stats.json").read_text())
            self.assertEqual(stats["totals"]["human_messages"], 1)
            self.assertFalse(stats["demo"])
            self.assertTrue((out / "claude-wrapped.html").is_file())


if __name__ == "__main__":
    unittest.main()
