# SHPA IEEE final raporu: akademik kanıt paketi

Self-Healing Patch Agent (SHPA) projesinin final raporu için hazırlanmış, doğrulanmış kanıt paketidir (FAZ 9, 2026-12-14). Önce `00_package_summary.md` okunmalıdır.

## Klasör yapısı

| Yol | İçerik |
|---|---|
| `00_…14_*.md` | Özet, denetim, yöntem, sonuçlar, istatistik, güvenlik, test, SPACE, etik, sınırlılıklar, şekil kataloğu, entegrasyon kılavuzu, eksikler, son doğrulama |
| `figures/selected/` | Rapor için seçilmiş 10 şekil: her biri SVG, PDF (vektör) ve PNG (300 DPI) |
| `figures/source/` | Şekillerin düzenlenebilir SVG kaynakları |
| `data/verified_metrics.csv` | 87 doğrulanmış metrik (tek kaynak) |
| `data/figure_data/` | Her şeklin çizildiği veri alt kümesi |
| `data/data_dictionary.md` | Sütun ve değer tanımları |
| `tables/csv/`, `tables/latex/` | 11 tablo; CSV ve IEEEtran uyumlu LaTeX |
| `appendix/prompts/` | İstem şablonları (kaynakla bayt düzeyinde aynı) |
| `appendix/dto/` | Pydantic DTO alıntıları (satır aralıklı) |
| `appendix/security_code/` | Güvenlik kontrolü alıntıları (satır aralıklı) |
| `appendix/agent_logs/` | EK-A için 5 gerçek ajan günlüğü (anonimleştirme denetimli) |
| `scripts/` | Paketi yeniden üreten betikler |
| `manifests/` | SHA256 manifesti ve kaynak (provenance) manifesti |

## Yeniden üretim

Depo kökünden, projenin sanal ortamıyla çalıştırılır. Betikler yalnızca okur; arşivlere yazmaz ve LLM çağrısı yapmaz.

```
python academic-final-package/scripts/verify_integrity.py   # arşiv bütünlüğü
python academic-final-package/scripts/build_data.py         # metrikler ve şekil verileri
python academic-final-package/scripts/make_charts.py        # veri şekilleri (SVG)
python academic-final-package/scripts/make_diagrams.py      # şemalar (SVG)
python academic-final-package/scripts/render_figures.py     # PDF ve PNG (Microsoft Edge, başsız)
python academic-final-package/scripts/check_figures.py      # şekil–veri karşılaştırması
python academic-final-package/scripts/build_tables.py       # tablolar
python academic-final-package/scripts/build_appendix.py     # ekler
python academic-final-package/scripts/build_manifests.py    # manifestler (en son)
```

**Gereksinimler:**

- Python 3.13 ve projenin bağımlılıkları;
- PDF/PNG üretimi için Microsoft Edge;
- `verify_integrity.py` ve `build_data.py` için depodaki `experiments/` arşivleri (pakette yoktur).

Betik çıktıları deterministiktir. Aynı girdilerle iki kez çalıştırıldığında metin çıktıları bayt düzeyinde aynıdır (`14_final_validation.md`).

## Kullanım kuralları

- Rapordaki her sayı `data/verified_metrics.csv` dosyasından alınmalıdır.
- `05_statistical_interpretation.md` §5.2'deki izin verilen ifadeler kullanılmalıdır.
- `13_missing_evidence.md` §13.4'teki teknolojiler kullanılmış gibi yazılmamalıdır.

## Kapsam dışı

Ham deney arşivleri, model ağırlıkları, Docker imajları, sanal ortamlar, önbellekler ve yapılandırma sırları pakete dahil edilmedi.
