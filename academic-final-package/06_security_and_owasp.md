# 06. Güvenlik katmanı ve OWASP LLM Top 10 eşlemesi

Bu belgedeki bütün kontroller kodda bulunur. Satır aralıklı kaynak alıntıları `appendix/security_code/README.md` dosyasındadır (16 alıntı). Görsel özet Şekil 4'tür (fig05). OWASP eşlemesi Tablo 8'dir.

**Kapsam uyarıları:**

- Bütün politikalar **deterministik Python kodudur**. OPA/Rego kodda ve bağımlılıklarda yoktur (NOT_IMPLEMENTED). Raporda OPA kullanılmış gibi yazılmamalıdır.
- Bağımsız güvenlik denetimi, sızma testi ya da bağımlılık taraması (SCA) yapılmadı.
- GitHub entegrasyonu canlı ortamda çalıştırılmadı. Testler FakeGitHub ve yerel bare depo ile yapıldı.

## 6.1 Katmanlar

| # | Katman | Kontrol | Kod | Ne zaman etkin |
|---|---|---|---|---|
| 1 | Giriş (webhook) | HMAC-SHA256 imza doğrulaması (sabit zamanlı karşılaştırma) | `verify_github_signature` (`app/core/security.py`) | Webhook yolu |
| 1 | Giriş | Gövde boyutu sınırı (413) | `_read_body_limited` (`app/api/routes/webhooks.py`) | Webhook yolu |
| 1 | Giriş | `X-GitHub-Delivery` biçim kontrolü ve yinelenen teslimat reddi | `github_webhook`, `WebhookService` | Webhook yolu |
| 1 | Giriş | Depo ve workflow allowlist'i; döngü koruması | `WebhookService._decide` (`app/services/webhook_service.py`) | Webhook yolu |
| 2 | Veri | Sır maskeleme (log ve bağlam) | `redact_secrets` (`app/core/security.py`) | Her çalıştırma |
| 2 | Veri | Yol normalizasyonu ve hassas dosya reddi | `normalize_repo_path`, `is_sensitive_path` (`app/core/file_policy.py`) | Her çalıştırma |
| 3 | LLM girdisi | Deterministik sınıflandırıcı: desteklenmeyen hata LLM'e gitmez | sınıflandırıcı (fig02 çıkış 2) | Her çalıştırma |
| 3 | LLM girdisi | Tam istem bütçesi (ör. 6144 token); aşılırsa çağrı yapılmaz | `fit_analysis_context` (`app/services/prompt_budget.py`) | Final r3 kol B ve C |
| 4 | LLM çıktısı | JSON şeması + Pydantic doğrulaması; geçersiz çıktı reddedilir | `call_structured`, `validate_json_model` (`appendix/dto/`) | Her çalıştırma |
| 5 | Yama | Yol politikası: test dosyası, hassas dosya, depo dışı yol reddi | `PatchValidator.check_path` | Her çalıştırma |
| 5 | Yama | Uygulama sonrası gerçek git diff denetimi: izlenmeyen dosya, beklenmeyen dosya kümesi, değişiklik türü, mod değişikliği, ikili dosya, satır sayısı ve içerik SHA256 eşleşmesi | `PatchValidator.check_post_apply` | Her çalıştırma |
| 5 | Yama | Eski blok temel dosyada tam olarak bir kez geçmeli; bulunamayan, belirsiz, çakışan ve etkisiz değişiklik reddi; bağlamda verilmeyen dosya reddi | `build_block_edits` | Her çalıştırma |
| 5 | Yama | AST sözdizimi kontrolü | `check_syntax` (`app/services/patching/safe_apply.py`) | **Yalnızca safe-v2 (final r3 kol C)** |
| 6 | Yürütme | Docker: `--network none` (test), `--cap-drop ALL`, `no-new-privileges`, salt okunur kök, tmpfs, bellek/CPU/PID/dosya sınırları | `DockerTestRunner._base_args` | Her test koşusu (bağımlılık kurulumu ayrı ağ ayarıyla) |
| 6 | Yürütme | Bellek koruması: LLM çağrısı ve test öncesi bellek denetimi | `TrialMemoryMonitor.gate` (`app/benchmark/memory_guard.py`) | Yalnızca benchmark yürütücüsü |
| 7 | Karar | fail-closed-v1: test kanıtı eksik ya da tutarsızsa VERIFIED verilmez | `check_evidence` (`app/services/verification.py`) | Her çalıştırma |
| 8 | Yayın | Yalnızca `self-healing/*` dalına push; force push ve merge yok; HEAD ve temiz çalışma alanı kontrolü | `GitBranchPublisher.push` (`app/infrastructure/git/publisher.py`) | Webhook yolu (deneylerde PR aşaması kapalı) |

Docker varsayılan sınırları (`DockerRunnerConfig`): bellek 1 GB (swap eşit), 1 CPU, 256 PID, tmpfs 256 MB.

## 6.2 Deneylerde gözlenen güvenlik kararları

Bunlar sentetik saldırı değil, modelin normal çıktılarına uygulanan politika kararlarıdır.

| Olay | Kanıt |
|---|---|
| Test dosyası değiştirme girişimi reddedildi (`test_file_forbidden`, 3 denemede) | `appendix/agent_logs/A3_security_rejection.json` |
| Sınıflandırıcı desteklenmeyen hatayı LLM'den önce reddetti | `A4_classifier_fail_closed.json` |
| İstem bütçesi aşıldı (6291 > 6144), çağrı yapılmadı | `A5_prompt_budget_refusal.json` |
| Yama adımı düzeyinde güvenlik reddi: final r3 kol A pilot 6/13, değerlendirme 5/12; kol B 6/24, 6/12; kol C 0/21, 0/9 | `04` §4.4; fig11 |
| Geçersiz/reddedilen yama en sık başarısızlık kodu (7D-2 3B 42, 7B 47) | `04` §4.5; fig12 |

Kol C'de güvenlik reddi sıfırdır. Bu pakette bu farkın nedeni ayrıştırılmadı ve kollar arası fark için hipotez testi yapılmadı. Bu nedenle sıfır ret, kol C'nin daha güvenli olduğu biçiminde yorumlanmamalıdır.

## 6.3 İstem enjeksiyonu

- CI logu ve depo içeriği istemde **veri** olarak verilir. İstem sürümleri `appendix/prompts/` içindedir.
- Enjeksiyonun etkisi yapısal olarak sınırlanır: model yalnızca şemaya uyan JSON döndürebilir; yama yol politikasından geçer; test dosyaları değiştirilemez; doğrulama testlere dayanır; merge yoktur.
- Test kanıtı yalnızca **sahte (mock) LLM** iledir:
  - `tests/unit/test_analysis_agent.py::test_prompt_injection_in_log_and_source_is_contained`
  - `tests/unit/test_pr_content.py`
- Gerçek modele karşı enjeksiyon kampanyası yapılmadı. Durum: PARTIALLY_SUPPORTED.

## 6.4 OWASP LLM Top 10 (2025) özeti

Tam tablo: Tablo 8. Eşleme kavramsaldır.

| Durum | Maddeler |
|---|---|
| VERIFIED (birim/entegrasyon testi düzeyinde) | LLM02 hassas bilgi, LLM05 uygunsuz çıktı işleme, LLM10 sınırsız tüketim |
| PARTIALLY_SUPPORTED | LLM01 istem enjeksiyonu, LLM03 tedarik zinciri, LLM06 aşırı yetki, LLM09 yanlış bilgi |
| NOT_APPLICABLE | LLM04 (eğitim yok), LLM07 (istemlerde sır yok), LLM08 (RAG/vektör deposu yok) |

## 6.5 Bilinen zayıflıklar

- **Tekrar saldırısı koruması:** yalnızca teslimat kimliği tekrarına bakar. Zaman penceresi yoktur.
- **Sır maskeleme:** desen tabanlıdır. Bilinmeyen sır biçimlerini kaçırabilir.
- **Docker:** çekirdeği ana makineyle paylaşır. Güçlü bir güvenlik sınırı değildir (gVisor veya sanal makine kullanılmadı).
- **Hız sınırı:** sunucu düzeyinde istek hız sınırı yoktur.
- **fail-closed ve zayıf testler:** testler hatayı yeterince yakalamıyorsa yanlış bir yama VERIFIED olabilir. Strict ölçüt bu riski azaltmaz; yalnızca altyapı ve kapsam dışı sonuçları paydadan çıkarır. Bu risk için ayrı bir ölçüm (ör. gizli test kümesi veya elle inceleme) yapılmadı.
