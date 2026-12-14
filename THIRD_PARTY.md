# Üçüncü taraf notları

## osym-mcp

<https://github.com/mohammad-abbasi-sh/osym-mcp> (PolyForm Noncommercial 1.0.0) benzer bir proje.
**Bu projeye osym-mcp'den kod kopyalanmadı veya uyarlanmadı.** Ayrıştırıcı, 19.11.2026'da indirilen canlı
ÖSYM HTML'ine (`tests/fixtures/duyurular_20261119.html`) bakılarak sıfırdan yazıldı. Bu nedenle osym-mcp'nin
lisans koşulları bu projeye uygulanmaz. İleride oradan kod alınırsa: `LICENSE` ve telif satırlarını koruyun,
türev işin ticari olmaması gerektiğini bu dosyaya yazın.

## Bağımlılıklar

| Paket | Lisans | Kullanım |
|---|---|---|
| httpx | BSD-3-Clause | HTTP istemcisi (ÖSYM + Telegram) |
| selectolax | MIT | HTML ayrıştırma (lexbor arka ucu) |
| PyYAML | MIT | `config/*.yaml` |
| pytest (geliştirme) | MIT | testler |

## Test fixture'ı

`tests/fixtures/duyurular_20261119.html`, ÖSYM'nin herkese açık duyuru sayfasının (osym.gov.tr/Duyurular/Index)
19.11.2026 tarihli kopyasıdır. `tests/fixtures/takvim_20261214.html`, herkese açık sınav takviminin (osym.gov.tr/Sayfa/SinavTakvimi)
14.12.2026 tarihli kopyasından yalnızca 2027 satırlarını içerir. İkisi de yalnızca çevrimdışı test amacıyla saklanır. İçerik ÖSYM'ye aittir.
