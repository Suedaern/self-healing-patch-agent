"""Appendix A material: prompts, DTO and security code excerpts, anonymised agent logs.

* Prompts are copied byte-for-byte from ``app/agents/prompts`` and ``app/agents/retry_notices``.
* Code excerpts are cut from the source files by AST line ranges; the code itself is unchanged.
* Agent logs are built from the frozen experiment databases (opened read-only, ``immutable=1``):
  the recorded structured outputs, validation decisions, test results and final outcomes. No
  hidden model reasoning exists or is generated. Anonymisation replaces user names, absolute
  local paths, e-mail addresses and token-like strings; long fields are shortened with an
  explicit marker. The archives are not modified.

Usage (project root)::

    python academic-final-package/scripts/build_appendix.py
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from common import ARCHIVE, FINAL, PKG, ROOT, connect_ro, rel

APPX = PKG / "appendix"
MAX_FIELD = 4000

# ------------------------------------------------------------------------------- prompts
PROMPT_USE = {
    "analysis-v1": "Analiz ajanı istemi (7C-2, 7D-2, 8B; final r3 kol A ve B)",
    "analysis-v2": "Analiz ajanı istemi v2 (final r3 kol C)",
    "patch-v1": "Yama ajanı istemi v1 (erken fazlar; 7C-2/7D-2 öncesi)",
    "patch-v2": "Yama ajanı istemi v2 (7C-2, 7D-2, 8B, final r3); feedback.md yalnızca YD+GB'de",
}
FILE_ROLE = {
    "system.md": "Sistem mesajı (JSON şeması ile birlikte gönderilir)",
    "user.md": "Kullanıcı mesajı şablonu ($ yer tutucuları)",
    "repair.md": "JSON onarım turu (geçersiz çıktıdan sonra)",
    "feedback.md": "Önceki denemelerin yapılandırılmış geri bildirimi (YD+GB)",
    "format_block_replacement.md": "Blok değiştirme biçimi talimatı (deneylerde kullanılan biçim)",
    "format_unified_diff.md": "Unified diff biçimi talimatı (deneylerde kullanılmadı)",
    "retry-neutral-v1.md": "Nötr yeniden deneme bildirimi (YD); önceki denemenin içeriğini vermez",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def copy_prompts() -> list[dict[str, str]]:
    out = APPX / "prompts"
    if out.exists():
        shutil.rmtree(out)
    rows = []
    sources = sorted((ROOT / "app/agents/prompts").glob("*/*.md")) + sorted(
        (ROOT / "app/agents/retry_notices").glob("*.md")
    )
    for src in sources:
        version = src.parent.name if src.parent.name != "retry_notices" else "retry_notices"
        dst = out / version / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        if sha(src) != sha(dst):
            raise RuntimeError(f"copy mismatch: {src}")
        rows.append({"version": version, "file": src.name, "source": rel(src), "sha256": sha(src),
                     "bytes": str(src.stat().st_size), "role": FILE_ROLE.get(src.name, "")})  # fmt: skip
    lines = [
        "# EK-A.1 İstemler (birebir kopya)",
        "",
        "Bu klasördeki dosyalar `app/agents/prompts/` ve `app/agents/retry_notices/` altındaki",
        "dosyaların bayt düzeyinde kopyasıdır (SHA-256 aşağıda). Şablonlar `string.Template`",
        "(`$ad`) yer tutucuları kullanır; değerler düz metin olarak yerleştirilir.",
        "",
        "Kullanılmayan teknikler: few-shot örnek, chain-of-thought / tree-of-thought talimatı ve",
        "GBNF grameri **yoktur**. Yapılandırılmış çıktı, Ollama `format` alanına verilen JSON şeması",
        "ve Pydantic doğrulaması ile sağlanır (`app/llm/ollama_provider.py`, `app/agents/structured.py`).",
        "",
        "Üretim ayarları: temperature 0, seed 42 (7C-2/7D-2/8B'de tekrar başına türetilen seed),",
        "`num_ctx` 8192, en fazla 2048 çıktı token'ı.",
        "",
        "| Sürüm | Dosya | Rol | Bayt | SHA-256 |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['version']} | `{r['file']}` | {r['role']} | {r['bytes']} | `{r['sha256'][:16]}…` |"
        )
    lines += ["", "## Sürümlerin kullanımı", ""]
    for k, v in PROMPT_USE.items():
        lines.append(f"- `{k}`: {v}.")
    lines.append("- `retry-neutral-v1`: YD stratejisinde 2. ve 3. denemeye eklenen sabit bildirim.")
    lines += ["", "Tam SHA-256 değerleri `prompts_index.json` dosyasındadır.", ""]
    (out / "README.md").write_text("\n".join(lines), "utf-8", newline="\n")
    (out / "prompts_index.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=1) + "\n", "utf-8", newline="\n"
    )
    return rows


# ------------------------------------------------------------------------------- code excerpts
def node_ranges(path: Path) -> dict[str, tuple[int, int]]:
    tree = ast.parse(path.read_text("utf-8"))
    found: dict[str, tuple[int, int]] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                name = f"{prefix}{child.name}"
                start = min([d.lineno for d in child.decorator_list] + [child.lineno])
                found[name] = (start, child.end_lineno or child.lineno)
                visit(child, name + ".")

    visit(tree, "")
    return found


def excerpt_file(
    title: str, intro: str, specs: list[tuple[str, str, str]], name: str
) -> list[dict[str, Any]]:
    lines = [f"# {title}", "", intro, ""]
    index = []
    for relpath, qual, why in specs:
        path = ROOT / relpath
        ranges = node_ranges(path)
        start, end = ranges[qual]
        src = path.read_text("utf-8").splitlines()[start - 1 : end]
        lines += [
            f"## `{qual}` — `{relpath}:{start}-{end}`",
            "",
            why,
            "",
            "```python",
            *src,
            "```",
            "",
        ]
        index.append(
            {"file": relpath, "symbol": qual, "start": start, "end": end, "file_sha256": sha(path)}
        )
    out = APPX / name
    out.mkdir(parents=True, exist_ok=True)
    (out / "README.md").write_text("\n".join(lines), "utf-8", newline="\n")
    (out / "excerpts_index.json").write_text(
        json.dumps(index, indent=1) + "\n", "utf-8", newline="\n"
    )
    return index


DTO_SPECS = [
    ("app/agents/output_models.py", "AnalysisResult", "Analiz ajanının çıktı DTO'su: alan kısıtları ve enum'lar."),
    ("app/agents/output_models.py", "ValidatedAnalysis", "Doğrulanmış analiz kaydı."),
    ("app/agents/output_models.py", "analysis_json_schema", "Ollama `format` alanına verilen JSON şemasının üretimi."),
    ("app/agents/output_models.py", "extract_json_object", "Model metninden JSON nesnesinin çıkarılması; geçersiz çıktı hatası."),
    ("app/agents/output_models.py", "validate_json_model", "Pydantic doğrulaması ve hata mesajı."),
    ("app/services/patching/models.py", "PatchRejectionCode", "Yama ret kodları (güvenlik ve uygulama)."),
    ("app/services/patching/models.py", "_Output", "Yama çıktısı ortak alanları."),
    ("app/services/patching/models.py", "BlockChange", "Blok değiştirme DTO'su (deneylerde kullanılan biçim)."),
    ("app/services/patching/models.py", "BlockReplacementOutput", "Blok değiştirme çıktısı."),
    ("app/services/patching/models.py", "DiffChange", "Unified diff değişikliği (deneylerde kullanılmadı)."),
    ("app/services/patching/models.py", "UnifiedDiffOutput", "Unified diff çıktısı (deneylerde kullanılmadı)."),
    ("app/agents/structured.py", "call_structured", "Geçersiz çıktı yönetimi: doğrulama, sınırlı JSON onarım turu, bütçe kontrolü."),
]  # fmt: skip

SEC_SPECS = [
    ("app/core/security.py", "verify_github_signature", "HMAC-SHA256 imza doğrulaması (sabit zamanlı karşılaştırma)."),
    ("app/core/security.py", "redact_secrets", "Log ve bağlamda gizli bilgi maskeleme."),
    ("app/api/routes/webhooks.py", "_read_body_limited", "Akış sırasında gövde boyutu sınırı."),
    ("app/api/routes/webhooks.py", "github_webhook", "Webhook kontrol sırası (fail-closed)."),
    ("app/services/webhook_service.py", "WebhookService._decide", "Olay filtresi: depo/workflow allowlist, döngü koruması."),
    ("app/core/file_policy.py", "normalize_repo_path", "Yol normalizasyonu ve güvensiz yol reddi."),
    ("app/core/file_policy.py", "is_sensitive_path", "Hassas dosya kalıpları."),
    ("app/services/patching/validator.py", "PatchValidator.check_path", "Yol politikası ve test dosyası koruması (test_file_forbidden)."),
    ("app/services/patching/validator.py", "PatchValidator.check_post_apply", "Uygulama sonrası gerçek git diff denetimi."),
    ("app/services/patching/block_replacement.py", "build_block_edits", "Kaynak blok tam eşleşmesi (exact-v1)."),
    ("app/services/patching/safe_apply.py", "check_syntax", "ast sözdizimi kontrolü (yalnızca safe-v2, final r3 kol C)."),
    ("app/infrastructure/docker/test_runner.py", "DockerTestRunner._base_args", "Docker güvenlik bayrakları ve kaynak sınırları."),
    ("app/services/verification.py", "check_evidence", "fail-closed-v1 kanıt kontrolü."),
    ("app/services/prompt_budget.py", "fit_analysis_context", "Tam istem bütçesi: kısaltma ve kritik bağlamın korunması."),
    ("app/benchmark/memory_guard.py", "TrialMemoryMonitor.gate", "memory-guard-v2: LLM çağrısı / test öncesi bellek kapısı."),
    ("app/infrastructure/git/publisher.py", "GitBranchPublisher.push", "Yalnızca self-healing/* dalına push; force/merge yok."),
]  # fmt: skip


# ------------------------------------------------------------------------------- agent logs
USER = os.environ.get("USERNAME") or os.environ.get("USER") or ""
PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"[A-Za-z]:[\\/]+(?:Users|home)[\\/]+[^\\/\s\"']+(?:[\\/]+[^\s\"']*)?", re.I),
        "<LOCAL_PATH>",
    ),
    (re.compile(r"/(?:c/)?(?:Users|home)/[^/\s\"']+(?:/[^\s\"']*)?", re.I), "<LOCAL_PATH>"),
    # repository parent directory, derived at run time (no hard-coded local path)
    (
        re.compile(re.escape(str(ROOT.parent)).replace(r"\\", r"[\\/]+") + r"[^\s\"']*", re.I),
        "<LOCAL_PATH>",
    ),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "<EMAIL>"),
    (re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{20,}\b"), "<TOKEN>"),
    (re.compile(r"\b(?:sk|pk)-[A-Za-z0-9]{20,}\b"), "<TOKEN>"),
]
if USER:
    PATTERNS.append((re.compile(re.escape(USER), re.I), "<USER>"))


class Anon:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.truncated = 0

    def text(self, s: str) -> str:
        for pat, repl in PATTERNS:
            s, n = pat.subn(repl, s)
            if n:
                self.counts[repl] = self.counts.get(repl, 0) + n
        if len(s) > MAX_FIELD:
            cut = len(s) - MAX_FIELD
            s = (
                s[:MAX_FIELD]
                + f"\n[... {cut} karakter kısaltıldı (paket kuralı, MAX_FIELD={MAX_FIELD}) ...]"
            )
            self.truncated += 1
        return s

    def obj(self, o: Any) -> Any:
        if isinstance(o, str):
            return self.text(o)
        if isinstance(o, list):
            return [self.obj(x) for x in o]
        if isinstance(o, dict):
            return {k: self.obj(v) for k, v in o.items()}
        return o


def maybe_json(v: Any) -> Any:
    if isinstance(v, str) and v[:1] in "[{":
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v
    return v


def rows(con: Any, sql: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
    cur = con.execute(sql, args)
    cols = [c[0] for c in cur.description]
    return [{c: maybe_json(v) for c, v in zip(cols, r, strict=True)} for r in cur.fetchall()]


EXAMPLES = [
    {"id": "A1_successful_synthetic_repair", "title": "Başarılı sentetik onarım (ilk denemede)",
     "db": ARCHIVE / "model-comparison-v1-1/experiment.db", "experiment": "model-comparison-v1-1 (FAZ 7D-2)",
     "benchmark": "shpa-bench 1.0.0 (sentetik)", "run_id": "c681928b8aca483e8a4ef3362ee5101c"},
    {"id": "A2_failed_real_world_repair", "title": "Başarısız gerçek dünya onarımı (yamalar uygulandı, testler başarısız)",
     "db": FINAL / "raw/shpa-v2-pilot-c-r3-1/experiment.db", "experiment": "shpa-v2-pilot-c-r3-1 (final geliştirme pilotu, kol C)",
     "benchmark": "shpa-validation 1.0.0 (gerçek OSS; geliştirme vakası)", "run_id": "e94843fc9749466b8631d050b6d81282"},
    {"id": "A3_security_rejection", "title": "Güvenlik reddi: test dosyası değişikliği (test_file_forbidden)",
     "db": ARCHIVE / "model-comparison-v1-1/experiment.db", "experiment": "model-comparison-v1-1 (FAZ 7D-2)",
     "benchmark": "shpa-bench 1.0.0 (sentetik)", "run_id": "4d789a2d318a4b689e6458e3eac309a8"},
    {"id": "A4_classifier_fail_closed", "title": "Sınıflandırıcı reddi: desteklenmeyen hata, LLM çağrısı yapılmadı",
     "db": FINAL / "raw/shpa-v2-pilot-a-r3-1/experiment.db", "experiment": "shpa-v2-pilot-a-r3-1 (final geliştirme pilotu, kol A)",
     "benchmark": "shpa-validation 1.0.0 (desteklenmeyen vaka)", "run_id": "45a1d625cd4d412dbb277a9d94394bf6"},
    {"id": "A5_prompt_budget_refusal", "title": "Token bütçesi reddi: istem sınıra sığmadı, LLM çağrısı yapılmadı",
     "db": FINAL / "raw/shpa-v2-eval-c-r3-1/experiment.db", "experiment": "shpa-v2-eval-c-r3-1 (final bağımsız değerlendirme, kol C)",
     "benchmark": "shpa-validation 2.1.0 (desteklenmeyen vaka)", "run_id": "71bcb856006c420797abfb1cddfdd4da"},
]  # fmt: skip

TRIAL_COLS = "case_id, category, supported, model_key, model, feedback, max_attempts, patch_format, repetition, seed, temperature, status, outcome, failure_reason, attempts_used, duration_ms, run_status"
ANALYSIS_COLS = "outcome, error_code, error_detail, prompt_version, classifier_category, final_category, is_supported, schema_valid, json_attempts, llm_calls, input_tokens, output_tokens, context_files, context_snippets, result"
PATCH_COLS = "attempt_number, outcome, rejection_code, rejection_detail, prompt_version, schema_valid, security_valid, applied, declined, json_attempts, files_changed, lines_added, lines_removed, feedback_chars, proposal"
TEST_COLS = "attempt_number, kind, status, verdict, collected, total, passed, failed, errors, skipped, duration_ms, infra_error_code, failed_tests, comparison"


def build_log(ex: dict[str, Any]) -> dict[str, Any]:
    anon = Anon()
    con = connect_ro(ex["db"])
    try:
        trial = rows(
            con, f"select {TRIAL_COLS} from benchmark_trials where run_id=?", (ex["run_id"],)
        )[0]
        exp_cfg = rows(con, "select * from experiment_runs", ())
        analysis = rows(
            con,
            f"select {ANALYSIS_COLS} from analysis_records where run_id=? order by created_at",
            (ex["run_id"],),
        )
        patches = rows(
            con,
            f"select {PATCH_COLS} from patch_records where run_id=? order by attempt_number",
            (ex["run_id"],),
        )
        tests = rows(
            con,
            f"select {TEST_COLS} from test_records where run_id=? order by created_at",
            (ex["run_id"],),
        )
        outcome = rows(
            con,
            "select outcome, error_category, analysis_prompt_version, patch_prompt_version, attempts_used, attempts_to_success, baseline_status, baseline_reproduced, failure_reason, attempt_summaries from repair_outcomes where run_id=?",
            (ex["run_id"],),
        )
        run = rows(
            con,
            "select status, failure_reason, attempts_count, max_attempts, llm_model from runs where id=?",
            (ex["run_id"],),
        )
    finally:
        con.close()
    keys = ("context_builder", "context_max_tokens", "analysis_prompt_version", "analysis_validation", "patch_prompt_version",
            "patch_apply_policy", "patch_marker_escape", "prompt_budget", "retry_notice", "feedback", "memory_guard", "model_isolation")  # fmt: skip
    system_version: dict[str, Any] = {}
    for e in exp_cfg:
        cfg = e.get("config")
        if isinstance(cfg, dict):
            system_version = {k: cfg[k] for k in keys if k in cfg}
            system_version.update({"experiment_name": e.get("name"), "config_sha256": e.get("config_sha256"),
                                   "benchmark": f"{e.get('benchmark_name')} {e.get('benchmark_version')}",
                                   "git_commit": e.get("git_commit")})  # fmt: skip
    record = {
        "example_id": ex["id"],
        "title": ex["title"],
        "experiment_id": ex["experiment"],
        "benchmark": ex["benchmark"],
        "source_database": rel(ex["db"]),
        "source_database_sha256": sha(ex["db"]),
        "run_id": ex["run_id"],
        "trial": trial,
        "system_version": system_version,
        "analysis_records": analysis,
        "patch_attempts": patches,
        "test_records": tests,
        "repair_outcome": outcome[0] if outcome else None,
        "run": run[0] if run else None,
        "note": "Kayıtlı yapılandırılmış çıktılar ve gözlenebilir kararlar; gizli model akıl yürütmesi yoktur ve üretilmemiştir.",
    }
    record = anon.obj(record)
    record["anonymisation"] = {
        "replacements": anon.counts,
        "truncated_fields": anon.truncated,
        "max_field_chars": MAX_FIELD,
    }
    return record


def build_logs() -> list[dict[str, Any]]:
    out = APPX / "agent_logs"
    out.mkdir(parents=True, exist_ok=True)
    summary = []
    for ex in EXAMPLES:
        rec = build_log(ex)
        (out / f"{ex['id']}.json").write_text(
            json.dumps(rec, ensure_ascii=False, indent=1) + "\n", "utf-8", newline="\n"
        )
        t = rec["trial"]
        summary.append({"id": ex["id"], "title": ex["title"], "experiment": ex["experiment"], "benchmark": ex["benchmark"],
                        "case": t["case_id"], "model": t["model"], "strategy": t["feedback"], "outcome": t["outcome"],
                        "run_status": t["run_status"], "failure_reason": t["failure_reason"],
                        "patch_attempts": len(rec["patch_attempts"]), "tests": len(rec["test_records"]),
                        "anonymisation": rec["anonymisation"]})  # fmt: skip
    (out / "agent_logs_index.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1) + "\n", "utf-8", newline="\n"
    )
    return summary


def main() -> None:
    p = copy_prompts()
    print(f"prompts: {len(p)} files")
    d = excerpt_file("EK-A.2 Pydantic DTO ve yapılandırılmış çıktı kodu",
                     "Gerçek kaynak koddan değiştirilmeden alınmış parçalar. Başlıktaki satır aralıkları, paketin oluşturulduğu commit'teki dosyaya aittir (SHA-256: excerpts_index.json).",
                     DTO_SPECS, "dto")  # fmt: skip
    print(f"dto excerpts: {len(d)}")
    s = excerpt_file("EK-A.3 Güvenlik kodu parçaları",
                     "Gerçek kaynak koddan değiştirilmeden alınmış parçalar. OPA/Rego kullanılmamıştır; politikalar Python kodudur. Satır aralıkları ve dosya karmaları excerpts_index.json içindedir.",
                     SEC_SPECS, "security_code")  # fmt: skip
    print(f"security excerpts: {len(s)}")
    logs = build_logs()
    for item in logs:
        print(item["id"], item["outcome"], item["run_status"], item["anonymisation"])


if __name__ == "__main__":
    main()
