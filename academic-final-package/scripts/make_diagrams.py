"""Architecture / workflow diagrams (fig01, fig02, fig04, fig05) as print-size SVG.

Every box names a component that exists in the repository (module path in the figure catalog,
``11_figure_catalog.md``). Paths implemented but never exercised against the real GitHub API
(webhook intake from GitHub, push + draft PR) are drawn dashed; they were tested only with
``FakeGitHub`` and local bare repositories.

Usage (project root)::

    python academic-final-package/scripts/make_diagrams.py
"""

from __future__ import annotations

from pathlib import Path

from svgkit import BLUE, DOUBLE_COL, FILL, INK, INK2, ORANGE, SINGLE_COL, SVG, wrap

OUT = Path(__file__).resolve().parents[1] / "figures" / "source"
LLM_FILL = "#dbe8f8"  # light tint of BLUE: LLM steps
EXIT_FILL = "#fbe3d9"  # light tint of ORANGE: terminal failure exits
DASH = "3,2"


def arrow(s: SVG, pts: list[tuple[float, float]], dash: str | None = None, sw: float = 0.7) -> None:
    d = "M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in pts)
    s.path(d, sw=sw, arrow=True, dash=dash)


def llm_box(s: SVG, x: float, y: float, w: float, h: float, label: str, size: float = 7) -> None:
    s.box(x, y, w, h, label, size, fill=LLM_FILL, stroke=BLUE, sw=1.1, weight="bold")


def exit_box(s: SVG, x: float, y: float, w: float, h: float, label: str, size: float = 6.3) -> None:
    s.box(x, y, w, h, label, size, fill=EXIT_FILL, stroke=ORANGE, sw=0.8, rx=6)


def legend_row(s: SVG, x: float, y: float, items: list[tuple[str, str, str, str | None]]) -> None:
    """items: (label, fill, stroke, dash)."""
    for label, fill, stroke, dash in items:
        s.rect(x, y - 6, 14, 8, fill=fill, stroke=stroke, sw=0.9, rx=1.5, dash=dash)
        s.text(x + 18, y, label, 6.5, INK2)
        x += 18 + len(label) * 6.5 * 0.5 + 14


# --------------------------------------------------------------------------- fig01
def fig01() -> SVG:
    w, h = DOUBLE_COL, 256.0
    s = SVG(w, h, "Şekil 1. SHPA sistem mimarisi")
    bw, bh = 88.0, 40.0
    xs = [132.0, 228.0, 324.0, 420.0]
    yb, yc, yd = 30.0, 102.0, 176.0
    # orchestration container
    s.rect(124, 14, 388, 208, fill="none", stroke=INK2, sw=0.6, rx=4, dash="1.5,1.5")
    s.text(130, 23, "Onarım denetleyicisi: durum makinesi + süreç içi iş kuyruğu (tüm aşamaları yönetir)",
           6.6, INK2, italic=True)  # fmt: skip
    # inputs, provider, storage (left column)
    s.text(8, 23, "Girdiler", 7, INK, weight="bold")
    s.box(
        8,
        30,
        104,
        46,
        "GitHub Actions: başarısız\nworkflow_run → FastAPI\nwebhook: HMAC-SHA256,\nfiltre, idempotency",
        6.2,
        dash=DASH,
    )
    s.box(8, 84, 104, 36, "Benchmark yürütücü\nyerel depo görüntüsü\n+ kayıtlı CI logu", 6.4)
    llm_box(
        s,
        8,
        130,
        104,
        50,
        "LLM sağlayıcı\nOllama (yerel)\nqwen2.5 3B / 7B q4_K_M\n(analiz + yama ajanları)",
        6.2,
    )
    s.box(8, 190, 104, 32, "SQLite (WAL) + artefaktlar\nher aşamanın kaydı", 6.2)
    # analysis row: five components
    n5, w5 = 5, 68.0
    g5 = (508 - 132 - n5 * w5) / (n5 - 1)
    x5 = [132 + i * (w5 + g5) for i in range(n5)]
    arrow(s, [(112, 50), (x5[0], 50)])
    arrow(s, [(112, 102), (121, 102), (121, 62), (x5[0], 62)])
    labels = ["Log + depo\nerişimi (GitHub\nAPI / yerel)", "Hata\nsınıflandırıcı\n+ maskeleme",
              "Bağlam\noluşturucu v2/v4\n(ast, bütçe)", "Tam istem\nbütçesi\nprompt-budget-v1"]  # fmt: skip
    for x, lab in zip(x5, labels, strict=False):
        s.box(x, yb, w5, bh, lab, 6.2, fill=FILL)
    llm_box(s, x5[4], yb, w5, bh, "Analiz ajanı\nJSON → Pydantic\nDTO doğrulama", 6.2)
    for a, b in zip(x5, x5[1:], strict=False):
        arrow(s, [(a + w5, yb + bh / 2), (b, yb + bh / 2)])
    # analysis -> patch agent via channel
    arrow(
        s,
        [
            (x5[4] + w5 / 2, yb + bh),
            (x5[4] + w5 / 2, 86),
            (xs[0] + bw / 2, 86),
            (xs[0] + bw / 2, yc),
        ],
    )
    s.text(
        xs[1] - 8, 83, "analiz sonucu + bağlam; baseline testi hatayı yeniden üretmeli", 6.2, INK2
    )
    # repair row
    llm_box(s, xs[0], yc, bw, bh, "Yama ajanı\nedits → Pydantic\nDTO doğrulama", 6.4)
    s.box(xs[1], yc, bw, bh, "Yama doğrulayıcı\n3 aşama + kanonik\nunified diff", 6.6, fill=FILL)
    s.box(xs[2], yc, bw, bh, "İzole git çalışma\nalanı: güvenli\nuygulama + commit", 6.6, fill=FILL)
    s.box(xs[3], yc, bw, bh, "Docker test\nçalıştırıcı\n--network none", 6.6, fill=FILL)
    for a, b in zip(xs, xs[1:], strict=False):
        arrow(s, [(a + bw, yc + bh / 2), (b, yc + bh / 2)])
    # provider link (both agents call it)
    s.path(
        f"M112,150 L{xs[0] - 4},150 L{xs[0] - 4},{yc + bh / 2} L{xs[0]},{yc + bh / 2}",
        stroke=BLUE,
        sw=0.9,
        dash="1.5,1.5",
    )
    # feedback loop
    fx = xs[3] + 22
    arrow(s, [(fx, yc + bh), (fx, 158), (xs[0] + bw / 2, 158), (xs[0] + bw / 2, yc + bh)])
    s.text((xs[0] + bw / 2 + fx) / 2, 167, "başarısız: yeni deneme (en fazla 3); YD+GB'de yapılandırılmış geri bildirim",
           6.2, INK2, "middle")  # fmt: skip
    # outputs
    gx = xs[3] + 66
    arrow(s, [(gx, yc + bh), (gx, yd)])
    s.text(gx - 3, yc + bh + 11, "geçti", 6.2, INK2, "end")
    s.box(xs[3], yd, bw, 36, "Fail-closed\ndoğrulama\n(kanıt kontrolü)", 6.6, fill=FILL)
    s.box(
        xs[2] - 16,
        yd,
        bw + 16,
        36,
        "VERIFIED → self-healing/*\ndalı + taslak PR\n(merge çağrısı yok)",
        6.3,
        dash=DASH,
    )
    arrow(s, [(xs[3], yd + 18), (xs[2] + bw, yd + 18)], dash=DASH)
    s.box(
        xs[1] - 30,
        yd,
        bw + 8,
        36,
        "İnsan incelemesi\nmerge kararı\ninsana aittir",
        6.4,
        dash="0.8,1.6",
        sw=0.9,
    )
    arrow(s, [(xs[2] - 16, yd + 18), (xs[1] - 30 + bw + 8, yd + 18)], dash=DASH)
    # legend
    legend_row(s, 8, 248, [
        ("LLM adımı", LLM_FILL, BLUE, None),
        ("deterministik bileşen", FILL, INK, None),
        ("uygulandı; canlı GitHub ile çalıştırılmadı (FakeGitHub / yerel bare depo)", "white", INK, DASH),
        ("sistem dışı (insan)", "white", INK, "0.8,1.6"),
    ])  # fmt: skip
    return s


# --------------------------------------------------------------------------- fig02
def fig02() -> SVG:
    w, h = DOUBLE_COL, 270.0
    s = SVG(w, h, "Şekil 2. Onarım iş akışı")
    # top spine
    bw, bh, x0 = 92.0, 38.0, 8.0
    ty = 52.0
    top = [
        ("1. CI hata logu\n(webhook veya\nbenchmark)", None),
        ("2. Log analizi\ndeterministik\nsınıflandırma", FILL),
        ("3. Bağlam seçimi\n+ tam istem\nbütçesi", FILL),
        ("4. Analiz ajanı\nkök neden, hedef\ndosyalar, is_supported", "llm"),
        ("5. Baseline testi\n(yamasız commit,\nDocker)", FILL),
    ]
    tx = [x0 + i * (516 - 16 - bw) / 4 for i in range(5)]
    for x, (lab, kind) in zip(tx, top, strict=True):
        if kind == "llm":
            llm_box(s, x, ty, bw, bh, lab, 6.5)
        else:
            s.box(x, ty, bw, bh, lab, 6.5, fill=kind or "white")
    for a, b in zip(tx, tx[1:], strict=False):
        arrow(s, [(a + bw, ty + bh / 2), (b, ty + bh / 2)])
    # top exits
    ey, eh = 6.0, 30.0
    exits = [
        (0, "webhook reddi 4xx/503\nveya yok sayıldı (run yok)"),
        (1, "UNSUPPORTED\nsınıflandırıcı: desteklenmiyor"),
        (2, "FAILED, LLM çağrısı yok\nprompt_budget_exceeded"),
        (3, "UNSUPPORTED: model\nreddetti (is_supported\n= false)"),
        (4, "UNSUPPORTED:\nfailure_not_reproduced\nFAILED: baseline_*"),
    ]
    for i, lab in exits:
        ew = 100 if i == 4 else bw
        ex = tx[i] + bw - ew if i == 4 else tx[i]
        exit_box(s, ex, ey, ew, eh, lab)
        arrow(s, [(tx[i] + bw / 2, ty), (tx[i] + bw / 2, ey + eh)], sw=0.6)
    # connector to bottom spine
    by, bh2 = 122.0, 40.0
    n = 7
    bw2 = 64.0
    gap2 = (w - 16 - n * bw2) / (n - 1)
    bx = [8 + i * (bw2 + gap2) for i in range(n)]
    arrow(
        s,
        [
            (tx[4] + bw / 2, ty + bh),
            (tx[4] + bw / 2, 104),
            (bx[0] + bw2 / 2, 104),
            (bx[0] + bw2 / 2, by),
        ],
    )
    s.text(
        tx[2],
        100,
        "hata yeniden üretildi → deneme döngüsü (her deneme temiz çalışma alanında başlar)",
        6.4,
        INK2,
    )
    bottom = [
        ("6. Yama ajanı\nedits (eski/yeni\nblok)", "llm"),
        ("7. Yama\ndoğrulayıcı\n(3 aşama)", FILL),
        ("8. Güvenli\nuygulama +\ncommit", FILL),
        ("9. Docker testi\nbaseline ile\nkarşılaştırma", FILL),
        ("10. Kanıt\nkontrolü\nfail-closed-v1", FILL),
        ("11. VERIFIED", "white"),
        ("12. Dal push +\ntaslak PR →\ninsan incelemesi", "dash"),
    ]
    for x, (lab, kind) in zip(bx, bottom, strict=True):
        if kind == "llm":
            llm_box(s, x, by, bw2, bh2, lab, 6.3)
        elif kind == "dash":
            s.box(x, by, bw2, bh2, lab, 6.3, dash=DASH)
        else:
            s.box(
                x,
                by,
                bw2,
                bh2,
                lab,
                6.3,
                fill=kind,
                weight="bold" if "VERIFIED" in lab else "normal",
            )
    for i, (a, b) in enumerate(zip(bx, bx[1:], strict=False)):
        arrow(s, [(a + bw2, by + bh2 / 2), (b, by + bh2 / 2)], dash=DASH if i == 5 else None)
    # feedback channel from 7, 8, 9
    cy = by + bh2 + 20
    for i in (1, 2, 3):
        s.line(bx[i] + bw2 / 2, by + bh2, bx[i] + bw2 / 2, cy, sw=0.7)
    arrow(s, [(bx[3] + bw2 / 2, cy), (bx[0] + bw2 / 2, cy), (bx[0] + bw2 / 2, by + bh2)])
    for i, lab in ((1, "reddedildi"), (2, "uygulanamadı"), (3, "testler başarısız")):
        s.text(bx[i] + bw2 / 2 + 3, by + bh2 + 10, lab, 6.0, INK2)
    s.text(bx[0] + bw2 / 2 + 6, cy + 9, "deneme < 3 → yeni deneme. YD+GB: önceki denemeler yapılandırılmış\ngeri bildirim olarak verilir; YD: yalnızca nötr bildirim (retry-neutral-v1)",
           6.2, INK2, lh=1.2)  # fmt: skip
    # bottom exits
    ey2 = cy + 26
    exit_box(s, 8, ey2, 150, 26, "FAILED (repair_failed)\n3 deneme bütçesi tükendi")
    arrow(s, [(bx[0] + 12, cy), (bx[0] + 12, ey2)], sw=0.6)
    s.line(bx[0] + 12, cy, bx[0] + bw2 / 2, cy, sw=0.7)
    vx = bx[4] + bw2 - 10
    exit_box(s, vx - 62, ey2, 124, 26, "FAILED (kanıt eksik / tutarsız)\nyayın yok")
    arrow(s, [(vx, by + bh2), (vx, ey2)], sw=0.6)
    s.text(vx + 3, by + bh2 + 10, "kanıt eksik", 6.0, INK2)
    # legend + note
    legend_row(s, 8, 248, [
        ("LLM adımı", LLM_FILL, BLUE, None),
        ("deterministik adım", FILL, INK, None),
        ("terminal başarısızlık", EXIT_FILL, ORANGE, None),
        ("canlı çalıştırılmadı (FakeGitHub / yerel bare depo)", "white", INK, DASH),
    ])  # fmt: skip
    s.text(8, 258, "Tek stratejisinde döngü yoktur (en fazla 1 deneme). Kesik çizgili adımlar deneylerde hiç çalışmadı: benchmark yürütücüsü PR aşamasına geçmez; merge çağrısı yoktur.\n"
           "Yalnızca benchmark yürütücüsünde: memory-guard-v2 her LLM çağrısı / test öncesi belleği denetler; baskıda deneme durdurulur (ABORTED_MEMORY).",
           6.0, INK2, italic=True, lh=1.3)  # fmt: skip
    return s


# --------------------------------------------------------------------------- fig04
def fig04() -> SVG:
    w, h = SINGLE_COL, 372.0
    s = SVG(w, h, "Şekil 4. Bağlam oluşturucu v4")
    x, bw = 8.0, w - 16
    # inputs
    s.box(x, 6, 114, 34, "CI log sınıflandırması\n(bulgular: dosya:satır,\nbaşarısız testler)", 6.3)
    s.box(
        x + 122,
        6,
        bw - 122,
        34,
        "Depo dosyaları (SourceProvider)\nyalnızca ast; kod içe aktarılmaz\nveya çalıştırılmaz",
        6.3,
    )
    arrow(s, [(x + 57, 40), (x + 57, 52)])
    arrow(s, [(x + 122 + (bw - 122) / 2, 40), (x + 122 + (bw - 122) / 2, 52)])
    # rule groups
    s.text(x, 62, "Aday seçimi: kural etiketleri ve öncelik grupları", 7, INK, weight="bold")
    rules = [
        ("P0", "V3-TB", "traceback konumundaki üretim fonksiyonu / metodu"),
        (
            "P1",
            "V3-TEST, V3-MANIFEST",
            "başarısız test fonksiyonu + import bloğu; bağımlılık/import hatasında manifestler",
        ),
        (
            "P2",
            "V3-CALL",
            "testin çağırdığı tanımlar (import, takma ad, operatörler); belirsiz alıcı tahmin edilmez",
        ),
        (
            "P3–P5",
            "V3-DEP(1–3)",
            "seçili tanımların bağımlılıkları, derinlik ≤ 3 (genişlik öncelikli)",
        ),
        ("P5", "V3-FALLBACK", "hiçbir şey çözümlenemezse: import edilen tanımlar / modül başları"),
    ]
    y = 68.0
    for i, (p, tag, desc) in enumerate(rules):
        rh = 30.0
        shade = ["#c6dcf3", "#d6e5f6", "#e4eef9", "#eff5fb", "#f7fafd"][i]
        s.rect(x, y, 34, rh, fill=shade, stroke=INK, sw=0.6, rx=2)
        s.text(x + 17, y + rh / 2 + 2.6, p, 7, INK, "middle", "bold")
        s.rect(x + 36, y, bw - 36, rh, fill="white", stroke=INK, sw=0.6, rx=2)
        s.text(x + 40, y + 10, tag, 6.6, INK, weight="bold")

        lines = wrap(desc, bw - 46, 6.1)
        s.text(x + 40, y + 19, "\n".join(lines[:2]), 6.1, INK2, lh=1.15)
        y += rh + 3
    arrow(s, [(w / 2, y), (w / 2, y + 10)])
    y += 10
    s.box(x, y, bw, 40, "İki geçişli paketleme (bağlam bütçesi 3500 token, ceil(karakter/4)):\n"
          "geçiş 1: grup payı ve tanım başına sınır; geçiş 2: ertelenenler\n"
          "öncelik sırasıyla; büyük tanım → başlık + odak penceresi / özet görünüm", 6.1, fill=FILL)  # fmt: skip
    y += 40
    arrow(s, [(w / 2, y), (w / 2, y + 10)])
    y += 10
    s.box(x, y, bw, 34, "RepositoryContext: parçalar (gerekçe etiketli)\n+ dropped (çıkarılan her satır aralığı, nedeniyle)\n+ unresolved (çözümlenemeyen alıcılar)",
          6.1)  # fmt: skip
    y += 34
    arrow(s, [(w / 2, y), (w / 2, y + 10)])
    y += 10
    s.box(x, y, bw, 40, "Tam istem bütçesi prompt-budget-v1: kesin token sayımı ≤ 8192 − 2048\n"
          "sığmazsa en düşük öncelikli parça çıkarılır; hata konumu içeren\n"
          "kritik bağlam asla çıkarılmaz → sığmıyorsa LLM çağrısı yapılmaz", 6.1, fill=FILL)  # fmt: skip
    y += 40
    s.text(
        x,
        y + 11,
        "Gizli bilgi maskeleme ve hassas yol politikası tüm parçalara uygulanır.",
        6.0,
        INK2,
        italic=True,
    )
    s.text(
        x,
        y + 20,
        "v4 = v3 kuralları + özet görünüm (condensed-v1). 7C-2/7D-2 ve kol A: v2.",
        6.0,
        INK2,
        italic=True,
    )
    s.h = y + 26
    return s


# --------------------------------------------------------------------------- fig05
def fig05() -> SVG:
    w = DOUBLE_COL
    bands = [
        (
            "1  Giriş kimlik doğrulama",
            "Webhook: gizli anahtar yoksa 503 (fail-closed), içerik türü, boyut sınırı, HMAC-SHA256 (sabit zamanlı karşılaştırma); yineleme reddi (X-GitHub-Delivery kimliği; zaman penceresi yok); depo ve workflow allowlist; self-healing/* döngü koruması. Yönetim API: X-API-Key.",
            "app/api/routes/webhooks.py\napp/services/webhook_service.py\napp/core/security.py",
            "LLM dışı\n(web/API)",
            True,
        ),
        (
            "2  Veri hijyeni (LLM girdisi)",
            "Loglar ve bağlam parçaları maskelenir (anahtar, token, özel anahtar kalıpları); hassas yollar (.env*, *.pem, kimlik bilgileri, .git) bağlama okunmaz.",
            "app/core/security.py\napp/core/file_policy.py",
            "LLM02",
            False,
        ),
        (
            "3  LLM çıktı sınırı",
            "Ollama format alanına JSON şeması; Pydantic doğrulama ve sınırlı onarım turu; tam istem bütçesi fail-closed (sığmazsa çağrı yok).",
            "app/agents/structured.py\napp/agents/output_models.py\napp/services/prompt_budget.py",
            "LLM05, LLM10",
            False,
        ),
        (
            "4  Yama politikası",
            "3 aşama: beyan edilen dosyalar + yol politikası; içerik ve sınırlar (en fazla 3 dosya); uygulama sonrası gerçek git diff. Kaynak blok tam eşleşmesi (bulunamadı / belirsiz → ret). Test dosyası (test_file_forbidden), workflow, .git, binary, silme/yeniden adlandırma reddi. Yalnızca safe-v2 (kol C): gösterilen bağlam dışı ret + ast sözdizimi kontrolü.",
            "app/services/patching/:\n  validator.py, safe_apply.py,\n  block_replacement.py\napp/core/file_policy.py",
            "LLM05, LLM06\n(LLM01 kısmi)",
            False,
        ),
        (
            "5  Yürütme izolasyonu",
            "Docker: --network none, --cap-drop ALL, no-new-privileges, root olmayan kullanıcı, salt okunur kök FS, bellek/CPU/PID/dosya sınırları, zaman aşımı + temizlik; bellek koruması memory-guard-v2.",
            "app/infrastructure/docker/test_runner.py\napp/benchmark/memory_guard.py",
            "LLM05, LLM10",
            False,
        ),
        (
            "6  Doğrulama ve yayın",
            "fail-closed-v1: baseline + yamalı test + yama kimliği kanıtı yoksa FAILED. Push yalnızca self-healing/<run> dalına; force, silme, varsayılan dal yok. Yalnızca taslak PR; kodda merge çağrısı yok, merge kararı insan gözetimindedir.",
            "app/services/verification.py\napp/infrastructure/git/publisher.py",
            "LLM06, LLM09\n(kısmi)",
            True,
        ),
    ]

    c1, c2, c3, c4 = 8.0, 112.0, 332.0, 450.0
    desc_w = c3 - c2 - 10
    rows = []
    for name, desc, files, owasp, partial in bands:
        lines = wrap(desc, desc_w, 6.2)
        nfile = files.count("\n") + 1
        rh = max(len(lines) * 6.2 * 1.18, nfile * 6.0 * 1.18) + 10
        rows.append((name, lines, files, owasp, partial, rh))
    top = 30.0
    h = top + sum(r[5] + 4 for r in rows) + 40
    s = SVG(w, h, "Şekil 5. Güvenlik katmanları")
    s.text(c1, 12, "Güvenilmeyen girdi (CI logu, depo içeriği, LLM çıktısı) → katmanlar sırayla uygulanır; her katman ret durumunda fail-closed",
           6.8, INK, weight="bold")  # fmt: skip
    for x, lab in (
        (c1, "Katman"),
        (c2, "Denetim (kodda doğrulandı)"),
        (c3, "Kaynak dosya"),
        (c4, "OWASP LLM*"),
    ):
        s.text(x + 2, 25, lab, 6.6, INK2, weight="bold")
    y = top
    for i, (name, lines, files, owasp, partial, rh) in enumerate(rows):
        tint = ["#eaf1fa", "#e2ecf8", "#d9e6f6", "#d0e0f3", "#c7daf1", "#bed4ef"][i]
        s.rect(c1, y, w - 16, rh, fill="white", stroke=INK2, sw=0.5, rx=2)
        s.rect(c1, y, c2 - c1 - 4, rh, fill=tint, stroke=BLUE, sw=0.8, rx=2)
        s.text(c1 + 5, y + rh / 2 + 2.4, name, 6.9, INK, weight="bold")
        s.text(c2, y + 9.5, "\n".join(lines), 6.2, INK, lh=1.18)
        s.text(c3, y + 9.5, files, 5.9, INK2, lh=1.18)
        s.text(c4, y + 9.5, owasp, 6.2, INK, lh=1.18)
        if partial:
            s.text(
                w - 12,
                y + rh - 4,
                "GitHub tarafı canlı çalıştırılmadı",
                5.6,
                ORANGE,
                "end",
                italic=True,
            )
        if i < len(rows) - 1:
            arrow(s, [(c1 + 50, y + rh), (c1 + 50, y + rh + 4)], sw=0.6)
        y += rh + 4
    s.text(c1, y + 8, "* OWASP Top 10 for LLM Applications 2025; eşleme belge düzeyindedir; OWASP maddelerine karşı ayrı bir saldırı testi kampanyası yürütülmedi.\nOPA/Rego kullanılmadı (politikalar Python kodudur).",
           6.0, INK2, italic=True)  # fmt: skip
    s.text(c1, y + 25, "Docker güçlü bir izolasyon sınırı değildir (paylaşılan çekirdek). Katman 1 ve 6'nın GitHub tarafı (webhook alımı, push/PR) yalnızca FakeGitHub / yerel bare depo ile test edildi.",
           6.0, INK2, italic=True)  # fmt: skip
    return s


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (
        ("fig01_system_architecture", fig01),
        ("fig02_repair_workflow", fig02),
        ("fig04_context_builder", fig04),
        ("fig05_security_guardrails", fig05),
    ):
        (OUT / f"{name}.svg").write_text(fn().render(), "utf-8", newline="\n")
        print("wrote", name)


if __name__ == "__main__":
    main()
