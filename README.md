<div align="center">

# 📬 ÖSYM Duyuru Botu

**ÖSYM'nin yeni duyurularını her gün kontrol eder, ilgilendiğin sınavlarla ilgili olanları Telegram'dan sana gönderir.**

[![tests](https://github.com/Mustafa-Yildiz-8686/osym-notifier/actions/workflows/tests.yml/badge.svg)](https://github.com/Mustafa-Yildiz-8686/osym-notifier/actions/workflows/tests.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![Docker](https://img.shields.io/badge/docker-ready-2496ED?logo=docker&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

<sub>🇬🇧 A self-hosted bot that checks the public announcements page of ÖSYM (Turkey's national exam
agency) once a day, classifies new announcements by exam and event, and sends the relevant ones to your own
Telegram bot. It also reads the official exam calendar and reminds you the day before applications open and close. Runs in Docker with a small local web panel. Docs are in Turkish.</sub>

</div>

---

```text
🟢 KPSS — Başvurular başladı
2027-KPSS Lisans: Başvuruların Alınması
📅 03.12.2026
🔗 https://osym.gov.tr/...
```

```text
⏰ YKS (TYT/AYT/YDT) — başvurular yarın başlıyor
• 2027-YKS 1. Oturum (TYT) (sınav: 19.06.2027)
📝 Başvuru: 04.02.2027 – 02.03.2027
🕓 Geç başvuru: 16.03.2027 10:00 – 18.03.2027 23:59
```

## ✨ Özellikler

- **Kendi botun, kendi bilgisayarın.** Hiçbir sunucuya üyelik yok; Telegram'da kendi botunu oluşturur, kendi bilgisayarında çalıştırırsın.
- **Başvuru hatırlatmaları.** ÖSYM sınav takvimini her gün okur; başvurudan bir gün önce ⏰, son günden bir gün önce ⚠️, takvimdeki bir tarih değişirse 🔄 mesaj gönderir.
- **Akıllı filtre.** YKS, KPSS, ALES, DGS, YDS, YÖKDİL, e-TEP, MSÜ gibi herkese açık sınavlar varsayılan olarak gelir. TUS, DUS, HMGS, AGS gibi mesleğe özel sınavları panelden tek tıkla açarsın.
- **Olay türüne göre etiket.** 🟢 başvuru, 🪪 giriş belgesi, 🔑 cevap anahtarı, 📢 sonuç…; önemsiz duyurular (ör. açık tutulacak nüfus müdürlükleri) varsayılan olarak gelmez.
- **Yeni sınavı kaçırmazsın.** Hiçbir kurala uymayan duyuru yine de `❓ Sınıflandırılamadı` etiketiyle gelir.
- **Web paneli.** Telegram kurulumu, sınav seçimi, başvuru takvimi, kontrol saati, son kontroller ve tüm duyurular tek sayfada: <http://localhost:3201>.
- **Kapalı kalan bilgisayara dayanıklı.** Kontrol saatinde bilgisayar kapalıysa açılınca telafi eder; siteye ya da Telegram'a ulaşılamazsa 10, 30 ve 60 dakika sonra tekrar dener.
- **Kendini izler.** Site üst üste ulaşılamazsa ya da sayfa yapısı değişirse sana `⚠️` uyarısı gönderir (günde en fazla bir kez).
- **Siteye saygılı.** Günde birkaç sayfa isteği; yalnızca herkese açık duyuru ve takvim sayfaları. Kimlik bilgisi istemez, AİS'e ya da sonuç sistemlerine asla bağlanmaz.

> [!IMPORTANT]
> **Resmî bir ÖSYM ürünü değildir.** Bildirimler gecikebilir ya da eksik olabilir; kesin bilgi için her zaman [osym.gov.tr](https://osym.gov.tr).

## 🚀 Kurulum (Docker, ~5 dakika)

Gereken: [Docker](https://docs.docker.com/get-docker/) ve bir Telegram hesabı.

```bash
git clone https://github.com/Mustafa-Yildiz-8686/osym-notifier.git
cd osym-notifier
docker compose up -d --build
```

Sonra tarayıcıda <http://localhost:3201> adresini aç ve **Telegram** bölümündeki adımları izle:

1. **Botu bağla:** Telegram'da [@BotFather](https://t.me/BotFather)'a `/newbot` yaz, verdiği token'ı panele yapıştır.
2. **Sohbeti seç:** Yeni botuna Telegram'dan `/start` yaz, panelde *Sohbetleri bul*'a bas.
3. **Dene:** *Test mesajı gönder*. Telegram'a `✅ Bot çalışıyor` gelmeli.
4. **İlk kontrolü başlat:** Mevcut yüzlerce duyuru sessizce "görüldü" sayılır; bundan sonra yayımlananlar gelir.

Bu kadar. Bot her gün seçtiğin saatte (varsayılan 12:00) kontrol eder.

> [!WARNING]
> Panelde **parola yoktur**; yalnızca kendi bilgisayarından açılabilsin diye `127.0.0.1` adresine bağlıdır.
> `compose.yaml` içindeki `127.0.0.1:` kısmını kaldırma. Token `data/settings.json` dosyasında durur; `data/` klasörünü paylaşma.

<details>
<summary><b>Faydalı komutlar</b></summary>

```bash
docker compose logs -f                 # canlı log
docker compose up -d --build           # kod güncellemesinden sonra yeniden derle
docker compose stop                    # durdur
docker exec osym-notifier python -m osymbot classify "2027-KPSS Lisans: Başvuruların Alınması"
```

- `config/*.yaml` değişiklikleri yeniden derleme gerektirmez; sonraki kontrolde geçerli olur.
- Başka bir yerde (ör. n8n) kullanılan bir botun token'ını kullanma; bu proje için yeni bir bot oluştur.
- Docker kurulumunun yanında ayrıca cron ya da GitHub Actions çalıştırma; ayrı state tutarlar, aynı mesaj iki kez gelir.

</details>

## 🎛️ Hangi duyurular gelsin?

Çoğu ayar panelden yapılır (**Sınavlar** ve **Ayarlar** bölümleri). Kurallar iki dosyada:

| Dosya | İçerik |
|---|---|
| [`config/exams.yaml`](config/exams.yaml) | Sınavlar: başlıkta aranan desenler, `audience` (`open` herkese açık / `niche` mesleğe özel), `notify` (`true` / `false` / `default`) |
| [`config/events.yaml`](config/events.yaml) | Olay türleri (başvuru, sonuç, giriş belgesi…), emojileri ve öncelikleri (`high` / `medium` / `low`) |

- **İlk eşleşen kural kazanır**; özel kuralları genel olanların üstüne koy.
- Desenler başlığın Türkçe BÜYÜK harfli hâliyle eşleşir. Kısaltmalar için `(?<![\w])KOD(?![\w])` kullan (böylece `EKPSS` içinde `KPSS` eşleşmez).
- Panelden yapılan sınav seçimleri `exams.yaml`'ı değiştirmez; `data/settings.json`'a yazılır.

`❓ Sınıflandırılamadı` mesajı gelirse yeni sınavı `exams.yaml`'a ekleyip dene:

```bash
docker exec osym-notifier python -m osymbot classify "2027-XYZ Sınavı: Başvuruların Alınması"
```

## ⚙️ Nasıl çalışır?

```text
osym.gov.tr/Duyurular/Index/<yıl>  →  ayrıştır  →  yeni mi?  →  sınav + olay sınıflandır  →  gönderilsin mi?  →  Telegram
                                                    (data/state.json)        (config/*.yaml)          (panel ayarları)
```

- Yılın tüm duyuruları tek sayfada olduğu için günde **bir sayfa** yeterli. Ocak'ta önceki yılın, Ekim–Aralık'ta gelecek yılın sayfası da okunur; ÖSYM yıl sonuna doğru bazı duyuruları yalnızca oraya koyuyor.
- **Takvim:** Her kontrolün sonunda [sınav takvimi](https://osym.gov.tr/Sayfa/SinavTakvimi) okunur. Hatırlatma günü bilgisayar kapalıysa mesaj, başvuru bitmediyse ilk kontrolde gelir. Siteye ulaşılamazsa son okunan takvim kullanılır; 3 gün okunamazsa uyarı gelir. Hatırlatmalar **Sınavlar** bölümünde açık olan sınavlar içindir; hepsini **Ayarlar**'dan kapatabilirsin.
- Her duyuru URL'si ve başlık+tarih özeti saklanır; aynı duyuru iki farklı adresle görünse de bir kez gönderilir.
- Telegram'a ulaşamayan duyuru "gönderildi" sayılmaz, sonraki denemede tekrar gönderilir.
- Sayfada duyuru bulunamazsa ya da sayı yarıdan fazla düşerse kayıtlara dokunulmaz ve uyarı gönderilir.
- `ais.`, `sonuc.`, `odeme.` gibi alt alan adlarına kod düzeyinde istek atılamaz. Token hiçbir log'a yazılmaz.

Tasarım kararları ve sitenin yapısıyla ilgili notlar: [DECISIONS.md](DECISIONS.md).

## 🐍 Docker'sız kurulum

<details>
<summary>Python 3.11+ ile panel ya da cron kullanarak çalıştırma</summary>

```bash
git clone https://github.com/Mustafa-Yildiz-8686/osym-notifier.git
cd osym-notifier
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
```

**Panel ile:** `python -m osymbot serve` çalıştır, <http://localhost:3201> adresini aç ve yukarıdaki adımları izle.

**Panelsiz (`.env` + cron):**

```bash
cp .env.example .env               # TELEGRAM_BOT_TOKEN= satırını doldur
python -m osymbot get-chat-id      # bota /start yazdıktan sonra; çıkan sayıyı TELEGRAM_CHAT_IDS='ye yaz
python -m osymbot test-message     # "✅ Bot çalışıyor" gelmeli
python -m osymbot run --dry-run    # ne yapacağını gösterir, mesaj göndermez
python -m osymbot run              # ilk çalıştırma: sessiz kurulum
```

Sonra günlük çalıştırma için cron (`crontab -e`):

```cron
0 12 * * *  cd /tam/yol/osym-notifier && .venv/bin/python -m osymbot run >> data/run.log 2>&1
```

Makine o saatte kapalı olabiliyorsa systemd timer (`Persistent=true`) daha iyidir:

```ini
# ~/.config/systemd/user/osymbot.service
[Service]
Type=oneshot
WorkingDirectory=/tam/yol/osym-notifier
ExecStart=/tam/yol/osym-notifier/.venv/bin/python -m osymbot run

# ~/.config/systemd/user/osymbot.timer
[Timer]
OnCalendar=*-*-* 12:00:00 Europe/Istanbul
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
systemctl --user daemon-reload && systemctl --user enable --now osymbot.timer
loginctl enable-linger "$USER"     # oturum kapalıyken de çalışsın
```

**GitHub Actions (sunucusuz):** [`examples/github-actions-check.yml`](examples/github-actions-check.yml) dosyasının başındaki adımları izle. Repoyu mutlaka **özel (private)** yap; state dosyası repoya commit edilir. GitHub'ın IP adresleri ÖSYM tarafından engellenebilir; ilk elle çalıştırmada kontrol et.

</details>

<details>
<summary><code>.env</code> ayarları</summary>

Panelden kaydedilen ayarlar `.env`'i ve ortam değişkenlerini ezer.

| Ayar | Varsayılan | Açıklama |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | — | BotFather token'ı |
| `TELEGRAM_CHAT_IDS` | — | Virgülle ayrılmış chat id'ler |
| `UNKNOWN_POLICY` | `send` | Tanınmayan sınavlar: `send` / `skip` |
| `NICHE_POLICY` | `skip` | Mesleğe özel sınavlar (`notify: default` olanlar) |
| `MIN_PRIORITY` | `medium` | `high` / `medium` / `low` |
| `BOOTSTRAP_DIGEST_DAYS` | `0` | İlk çalıştırmada son N günün özeti |
| `DIGEST_THRESHOLD` | `3` | Bundan fazla yeni duyuru varsa tek tek değil özet olarak gönder |
| `MAX_ITEMS_PER_MESSAGE` | `8` | Özet mesaj başına en fazla duyuru |
| `ENRICH` | `false` | Yüksek öncelikli duyurulara detay sayfasından kısa metin ekle |
| `REMINDERS` | `true` | Başvuru hatırlatmaları ve takvim değişikliği bildirimleri |
| `HTTP_USER_AGENT` | `osym-telegram-bot/1.0 (kisisel kullanim)` | İstersen iletişim bilgini ekle |
| `STATE_PATH` | `data/state.json` | State dosyası |
| `RUN_TIME` | `12:00` | Günlük kontrol saati (yalnızca `serve`) |
| `LOG_LEVEL` | `INFO` | |

</details>

<details>
<summary>Komutlar ve çıkış kodları</summary>

| Komut | Ne yapar |
|---|---|
| `python -m osymbot serve` | Web paneli + günlük zamanlayıcı (Docker'da bu çalışır) |
| `python -m osymbot run` | Kontrol et, yenileri gönder |
| `python -m osymbot run --dry-run` | Göndermeden ve kaydetmeden ne olacağını göster |
| `python -m osymbot run --dry-run --html dosya.html` | Siteye gitmeden kayıtlı bir HTML ile dene |
| `python -m osymbot get-chat-id` | Bota yazdıktan sonra chat id'ni göster |
| `python -m osymbot test-message` | Deneme mesajı gönder |
| `python -m osymbot classify "<başlık>"` | Bir başlığın nasıl sınıflandırılacağını göster |

Komutları proje klasöründen çalıştır ya da `OSYMBOT_HOME=/tam/yol/osym-notifier` ver.

Çıkış kodları: `0` başarı (geçici ağ hatası dahil), `1` site isteği engelledi, `2` sayfa yapısı değişmiş, `3` Telegram'a gönderilemedi, `4` başka bir kontrol zaten çalışıyor.

</details>

## 🧪 Geliştirme

```bash
pip install -e '.[dev]'
pytest
```

Testler internete çıkmaz: kayıtlı gerçek ÖSYM sayfaları ([`tests/fixtures/`](tests/fixtures)) ve sahte bir Telegram kullanılır.

## 📄 Lisans

[MIT](LICENSE). Bağımlılıklar ve test verisi hakkında notlar: [THIRD_PARTY.md](THIRD_PARTY.md).
Test için saklanan duyuru ve takvim sayfalarının içeriği ÖSYM'ye aittir.
