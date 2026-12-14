# 13. Eksik kanıtlar

Brief gereği bu fazda yeni deney, yeni test kampanyası veya mutasyon testi başlatılmadı. Aşağıdaki eksikler ayrı ayrı bildirilir. Kapatılmaları için **kullanıcı onayı** gerekir.

## 13.1 Kapatılabilir eksikler (LLM çağrısı gerektirmez)

| # | Eksik | Mevcut durum | Kapatmak için gereken | Etkilenen kriter |
|---|---|---|---|---|
| E1 | Son tam test koşusunun arşivli raporu | 2026-11-21 oturum çıktısı: 1930 geçti, 5 atlandı, 12 seçilmedi. Depoda rapor yok | Varsayılan seçimle `pytest` + JUnit XML arşivi | Test (%20) |
| E2 | Güncel coverage | `coverage.xml` 2026-11-15 (%98,17 satır, %93,18 dal); sonraki faz değişikliklerini kapsamaz | `pytest --cov` yeniden çalıştırma | Test (%20) |
| E3 | Docker ve benchmark işaretli testler | 11 + 2 test son tam koşuda seçilmedi | `-m docker`, `-m benchmark` ile ayrı koşu (Docker gerekir) | Test (%20) |
| E4 | Mutasyon testi | Araç yok, hiç çalıştırılmadı (NOT_EXECUTED) | mutmut vb. kurulumu ve seçili modüllerde koşu (ör. `app/services/patching/validator.py`, `app/core/file_policy.py`) | Test (%20) |
| E5 | LaTeX derleme kontrolü | Ortamda LaTeX yok; tablolar ve şekil kodları derlenmedi | TeX dağıtımı kurulumu ya da Overleaf'te deneme | Rapor kalitesi |
| E6 | SRS belgesi | Yok (NOT_IMPLEMENTED) | Mevcut belgelerden geriye dönük SRS yazımı (yeni özellik gerektirmez) | Mimari/SDLC (%25) |
| E7 | Belge–kod tutarsızlıkları | `is_fixable` / `is_supported`; RQ numaralandırması (`01` §1.6) | Belge düzeltmesi (ayrı commit) | Mimari/SDLC (%25) |

## 13.2 Kullanıcı teyidi gerektiren eksikler

| # | Eksik | Gereken |
|---|---|---|
| U1 | Etik beyandaki insan denetimi maddeleri | `09` §9.3'teki 6 maddenin kullanıcı tarafından teyidi |
| U2 | Canlı savunma / demo planı | Kullanıcının planı; pakette demo kanıtı yok |
| U3 | İlgili çalışmalar ve kaynaklar | Kullanıcı tarafından yazılacak |

## 13.3 Kapatılması yeni deney gerektiren eksikler

Bunlar bu çalışmanın kapsamı dışındadır. Raporda **sınırlılık** ya da **gelecek çalışma** olarak yazılmalıdır.

| # | Eksik | Durum |
|---|---|---|
| X1 | Canlı GitHub uçtan uca akışı (webhook → PR) | NOT_EXECUTED |
| X2 | Gerçek modele karşı istem enjeksiyonu kampanyası | NOT_EXECUTED |
| X3 | SPACE S ve C boyutları için kullanıcı çalışması | NOT_EXECUTED |
| X4 | Yama formatı karşılaştırması (BLOCK_REPLACEMENT / UNIFIED_DIFF) | NOT_EXECUTED |
| X5 | Hata kategorisi analizi (research-questions RQ5) | Bu pakette doğrulanmış sonuç yok |
| X6 | Final r3 ablation planları (102 ve 936 deneme) | Bütçe nedeniyle çalıştırılmadı (önceden kayıtlı karar) |
| X7 | Zayıf test riskinin ölçümü (gizli test kümesi veya elle yama incelemesi) | NOT_EXECUTED |
| X8 | Bağımsız güvenlik denetimi / SCA | NOT_EXECUTED |

## 13.4 Uygulanmamış teknolojiler

Bunlar eksik kanıt değil, **kullanılmamış** teknolojilerdir. Raporda kullanılmış gibi yazılmamalıdır.

| Teknoloji | Durum | Yerine kullanılan |
|---|---|---|
| OPA / Rego | NOT_IMPLEMENTED | Deterministik Python politikaları |
| GBNF dilbilgisi kısıtlı çözümleme | NOT_IMPLEMENTED | Ollama JSON şeması `format` alanı + Pydantic doğrulaması |
| Few-shot örnekler | NOT_IMPLEMENTED | Sıfır örnekli, şemalı istemler |
| Chain-of-thought talimatı | NOT_IMPLEMENTED | Yapılandırılmış alanlar (kök neden, hedef dosyalar) |
| LLM-as-a-Judge | NOT_IMPLEMENTED | Deterministik test tabanlı doğrulama |
| RAG / vektör deposu | NOT_IMPLEMENTED | Deterministik bağlam oluşturucu (v2/v4) |

## 13.5 Öneri

Rapor kalitesine en çok katkı sağlayacak ve LLM çağrısı gerektirmeyen adımlar E1, E2 ve E3'tür. Bunlar yalnızca mevcut testleri çalıştırır; kodu ve deney sonuçlarını değiştirmez. Onay verilirse ayrı bir adımda yapılabilir.
