# 09. Akademik dürüstlük ve yapay zekâ kullanım beyanı (taslak)

Bu belge yalnızca depodaki kayıtlardan **doğrulanabilen** YZ kullanımını listeler. İnsan denetimine ilişkin maddeler kayıtlardan kesin olarak çıkarılamaz. Bu maddeler "kullanıcı teyidi gerekir" olarak işaretlendi ve gerçekleşmiş gibi yazılmadı.

Durum: REQUIRES_USER_CONFIRMATION.

## 9.1 Doğrulanabilen kayıtlar

| Kayıt | Değer | Kaynak |
|---|---|---|
| Commit sayısı | 50 (2026-11-14 – 2026-11-21) | `git log` |
| `Co-Authored-By: Claude` satırı olan commit | 50/50 | `git log --format=%B` |
| Commit türleri | feat 22, docs 22, fix 4, chore 2 | Conventional Commits başlıkları |
| Faz bazlı ön kayıt (pre-registration) commit'leri | Deneyden önce plan dondurma commit'leri (ör. "freeze strategy-ablation-v1 plan before the main experiment") | `git log` |

Commit'lerin tamamı bir YZ kodlama asistanıyla (Claude, Anthropic) ortak yazılmıştır. Bu bilgi commit meta verisinde açıkça kayıtlıdır.

## 9.2 YZ kullanım alanları

| Alan | Kayıtlardan kanıt | Durum |
|---|---|---|
| Araştırma planlama | `docs/research-questions.md`, protokol belgeleri; ortak yazarlı commit'ler | VERIFIED (YZ katkısı vardır) |
| Mimari tasarım | `docs/architecture.md` (ilk commit: "docs: add architecture, data flow and risk analysis") | VERIFIED |
| Kod geliştirme | 22 feat ve 4 fix commit'i | VERIFIED |
| Test geliştirme | `tests/` aynı commit'lerde | VERIFIED |
| Hata ayıklama | Kök neden analizi belgeleri (`docs/faz8c0-root-cause-analysis.md`, `docs/faz8c2c-pilot-root-cause-analysis.md`) | VERIFIED |
| Deneysel analiz | Arşivlerdeki analiz betikleri ve raporlar | VERIFIED |
| Dokümantasyon | 22 docs commit'i; bu paket | VERIFIED |
| Bu kanıt paketi (FAZ 9) | Şekiller, tablolar, belgeler YZ asistanıyla üretildi; değerler arşivlerden betikle hesaplandı | VERIFIED |

**Sistemin kendisindeki LLM kullanımı** ayrı bir konudur: deneylerdeki onarım ajanları yerel Qwen2.5 3B/7B modelleridir (Ollama). Bu, geliştirme sürecindeki YZ kullanımı değil, araştırmanın nesnesidir.

## 9.3 Kullanıcı tarafından teyit edilmesi gereken maddeler

Aşağıdaki maddeler kayıtlardan kesin olarak doğrulanamaz. Rapora yazılmadan önce kullanıcı tarafından teyit edilmelidir:

1. Faz planlarını ve ön kayıtları insanın okuyup onayladığı.
2. Deney başlatma kararlarını (LLM çağrısı yapılan her koşu) insanın verdiği.
3. YZ tarafından üretilen kodun insan tarafından incelendiği ve hangi ölçüde incelendiği.
4. Deney sonuçlarının yorumunun insan tarafından denetlendiği.
5. Rapor metninin hangi bölümlerinin insan tarafından yazıldığı, hangilerinin YZ ile üretilip düzenlendiği.
6. Kaynakların (II. bölüm) insan tarafından okunup doğrulandığı.

Errata kayıtlarından biri (`validation-v1-1` E1: "Docker shut down by user") deney sırasında bir insan eyleminin varlığını gösterir. Bu, sistematik bir denetim süreci olduğunu tek başına kanıtlamaz.

## 9.4 Beyan taslağı

> "Bu projenin geliştirilmesinde yapay zekâ destekli bir kodlama asistanı (Claude, Anthropic) araştırma planlama, mimari tasarım, kod ve test geliştirme, hata ayıklama, deneysel analiz ve dokümantasyon aşamalarında kullanılmıştır. Depodaki 50 commit'in tamamı bu asistanla ortak yazılmış olarak işaretlenmiştir. [Kullanıcı teyidi: faz planları, deney başlatma kararları ve sonuçların yorumu yazar tarafından incelenmiş ve onaylanmıştır.] Deneysel değerlendirmede kullanılan Qwen2.5 modelleri araştırmanın nesnesidir. Bütün sayısal sonuçlar arşivlenmiş deney kayıtlarından betiklerle hesaplanmış ve SHA256 ile doğrulanmıştır. LLM-as-a-Judge, mutasyon testi ve OPA kullanılmamıştır."

Köşeli parantez içindeki cümle kullanıcı teyidi olmadan rapora konmamalıdır.

## 9.5 Gizlilik

- Paket içinde yazar adı, e-posta veya kullanıcı adı yoktur.
- Ajan kayıtları anonimleştirme denetiminden geçirildi (`appendix/agent_logs/README.md`).
- Hassas bilgi taraması sonucu: `14_final_validation.md`.
