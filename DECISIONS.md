# Kararlar

Tasarım sırasında verilen kararlar ve canlı sitenin beklenenden farklı çıktığı noktalar. (Site incelemesi: 19–20 Kasım 2026.)

## Canlı site bulguları

- **robots.txt yok.** `https://osym.gov.tr/robots.txt` ve `https://www.osym.gov.tr/robots.txt` ikisi de `302 → /Home/Index` (HTML ana sayfa) döndürüyor. Tam içerik: *(boş — robots.txt dosyası yayımlanmıyor)*. Karar: 200 + `text/plain` dışındaki her cevap (yönlendirme sonrası HTML, 4xx) "robots.txt yok → her şey serbest" sayılır (RFC 9309). 5xx → geçici hata. Kod yine de her çalıştırmada (günde 1 kez önbellekli) kontrol eder; ileride robots.txt yayımlanırsa otomatik uyulur.
- **Engel yok.** Düz `httpx`/`curl` istekleri, dürüst bir User-Agent ile 200 döndü (ev bağlantısından). `curl_cffi` TLS taklidi **eklenmedi** (gereksiz bağımlılık); engellenirsek önce barındırma ortamını değiştir.
- **ETag / Last-Modified yok.** Sunucu bu başlıkları göndermiyor. Koşullu istek kodu yine de var (başlık gelirse kullanılır, 304 desteklenir), ama pratikte her çalıştırma tam sayfayı (~760 KB) çeker.
- **Yılsız sayfa = güncel yıl.** `/Duyurular/Index` ile `/Duyurular/Index/2026` içerik olarak aynı (yalnızca `data-index-url` niteliği farklı). Karar: her zaman **yıllı URL** kullanılıyor; yıl devrinde belirsizlik olmasın, Ocak'ta önceki yıl da aynı biçimle çekilsin.
- **Sayfalama yok.** Yılın tüm duyuruları tek sayfada (2026: 481 kayıt, 2025: 508). Arama/filtre istemci tarafı JS.
- **HTML yapısı** (ilk tahmin olan "tarih link metninin başında" yanlıştı): her duyuru `#duyuru-kartlar` içinde `a.duyuru-list-item`; tarih ayrı `span.duyuru-list-day` (`18`) + `span.duyuru-list-my` (`Kasım 2026`); başlık `span.duyuru-list-title`. Yedek tarih kaynağı: `data-search-text` içindeki `18.11.2026`.
- **Tüm href'ler göreli slug** (`/2026-ales3-...`). Eski `TR,xxxxx/...html` biçimi listede görülmedi; ikincil anahtar yine de uygulanıyor.
- **Aynı duyuru iki URL ile listede**: ör. `/2026-guy2-ile-...-mudurlukleri` ve `/...-mudurlukleri-20261117143822082` (aynı başlık, aynı tarih). İkincil anahtar (başlık+tarih) bunları teke indiriyor: 481 kayıt → 474 benzersiz.
- **Liste tarihi ≠ detay tarihi olabiliyor** (ALES/3: listede 18 Kasım, detayda 19 Kasım). Liste tarihi esas alındı.
- **Detay sayfası** gövdesinin başı `<meta name="description">` içinde (`DUYURU (19 Kasım 2026) <başlık> <gövde>`), site bunu ~200 karakterde kesiyor. `ENRICH=true` bu metni kullanır; 300 karakter hedefi pratikte ~150–200.
- **Takvim sayfası** gerçek adresi `/Sayfa/SinavTakvimi` (eski `TR,8797/takvim.html` değil). Takvim modülü sonradan eklendi (aşağıda).
- **GitHub Actions'tan deneme yapılmadı.** Örnek workflow `examples/` altında; ilk elle tetiklemede (`workflow_dispatch`) 403/boş gövde gelirse ev bilgisayarı/VPS + Docker ya da cron kullan.
- **Barındırma kararı:** önerilen kurulum Docker (panel + zamanlayıcı). cron/systemd ve Actions alternatif; Actions'ta IP engeli riski README'de belirtildi.

## Sınıflandırma (canlı 2026 başlıklarıyla doğrulandı)

- **`apply_open` deseni düzeltildi:** gerçek başlıklar "Başvuru**ların** Alınması" diyor, ilk tasarımdaki "Başvuru**larının** Alınması" neredeyse hiç eşleşmiyordu. Desen: `BAŞVURULARIN(IN)? ALINMASI`. (4 → 63 eşleşme.)
- **Olay sırası:** `late_apply` ve `apply_extend`, `apply_open`'dan önce ("Geç Başvurular Alınacak" yanlışlıkla apply_open olmasın).
- **`ranking` (sayısal bilgiler) `placement`'tan önce:** "…Yerleştirme Sonuçlarına İlişkin Sayısal Bilgiler" istatistik duyurusu (medium); asıl "Yerleştirme Sonuçları Açıklandı" duyurusu ayrıca gelip `results` olarak yakalanıyor.
- **`placement` deseni** `(?<!SEÇME VE )YERLEŞTİRME`: "Ölçme, Seçme ve Yerleştirme Merkezi" ifadesi yerleştirme sayılmasın.
- **`results` genişletildi:** `KURA SONUÇLARI`, `YENİDEN DEĞERLENDİRME SONUÇLARI`, başlık sonundaki `(SINAV|MÜLAKAT|SÖZLÜ SINAV|YAZILI SINAV) SONUÇLARI`.
- **`answer_key`:** `CEVAP K[ÂA]ĞITLARI` (şapkalı/şapkasız), `CEVAP ANAHTAR`, `SORU KİTAPÇI` (çoğul/iyelik ekleri için kök).
- **Yeni sınav aileleri eklendi** (2026 listesinde vardı, ilk listede yoktu; hepsi `niche`): `adalet` (Adli/İdari Yargı, İcra), `isg`, `kaymakam`, `mtp` (Mühendislik Tamamlama), `ykds` (YÖK-YKDS), `hazirlik` (Zorunlu Hazırlık başarısız öğrenci yerleştirme). `kurum`'a Sayıştay/ÖSYM sözleşmeli personel/CBRY eklendi. `bitki`'ye `BKUBTS` kodu eklendi.
- **`yks_ek` (open)**: "Yükseköğretim Programları Ek Yerleştirme Kılavuzu" başlığında "YKS" geçmiyor; ayrı satır.
- **`ydts`** özel durumlar bölümüne taşındı (genel dil sınavlarından önce; zararsız, açıklık için).
- **DUS+STS ortak başlığı → `dus`** (exams.yaml sırası; testte sabitlendi).
- Sonuç: fixture'daki 481 başlığın **tamamı** bir sınava eşleniyor; 16'sı olay `other` (gerçekten genel duyurular). Bu bir regresyon testi.
- Düz metin desenleri normalize edilip `re.escape` ile, regex karakteri içeren desenler olduğu gibi derlenir (normalize `\w`'yi `\W` yapardı). README/YAML'da "regex'i BÜYÜK harfle yaz" notu var.

## Davranış

- **Tekli mi özet mi:** yeni duyuru sayısı `DIGEST_THRESHOLD` (varsayılan 3) veya altındaysa her biri ayrı mesaj, üstündeyse `MAX_ITEMS_PER_MESSAGE`'lık özet mesajlar. İlk tasarım "8'den fazlaysa grupla" diyordu ama 4–8 ayrı mesaj gürültülü; eşik ayarlanabilir.
- **Gönderim chat bazında:** her chat için o chat'e henüz gitmemiş duyurular gönderilir; `sent_to` tutulur. Tüm chat'lere ulaşmayan duyuru `pending: true` kalır, sonraki çalıştırma yalnızca eksik chat'lere gönderir. Telegram tamamen başarısızsa da duyuru `pending` (= "gönderilmedi") olarak kalır — "görüldü" sayılmaz.
- **Bekleyen duyurular state'ten yeniden kurulur** (URL/başlık/tarih saklanıyor), sayfadan kaybolsa bile tekrar denenir.
- **Sağlamlık kontrolü yıl bazında:** Ocak'ta yeni yıl sayfası doğal olarak az/boş; bu yüzden %50 kuralı her yılın kendi önceki sayısıyla karşılaştırılır, önceki sayısı olmayan yıl kontrol edilmez. Toplam 0 → anomali. `#duyuru-kartlar` bulunamazsa → anomali.
- **Uyarı sıklığı:** "günde en fazla 1" İstanbul takvim gününe göre. Sorun sürerse her gün bir uyarı. Toparlanınca bir kez "✅ … yeniden çalışıyor".
- **Çıkış kodları:** 0 başarı / geçici ağ hatası; 1 engellendi (403/429/boş gövde) ya da robots yasağı; 2 ayrıştırma anomalisi; 3 Telegram gönderim hatası.
- **Ayrıştırma anomalisinde** yalnızca sağlık alanları (sayaç, son uyarı, robots önbelleği) kaydedilir; `seen`/sayılar değişmez.
- **Bootstrap özeti** (`BOOTSTRAP_DIGEST_DAYS>0`): son N gün içinde yayımlanmış ve normal kurallara göre gönderilecek olanlar tek özet mesajda.
- **400 gün temizliği** `first_seen_utc`'ye göre; bekleyen kayıtlar silinmez.
- **Retry sayısı:** 1 ilk deneme + 3 yeniden deneme (2, 4, 8 sn).
- **User-Agent** ASCII'ye çevrilir (HTTP başlığında Türkçe karakter hata verir). Varsayılan: `osym-telegram-bot/1.0 (kisisel kullanim)`. İletişim e-postası eklemek kullanıcıya bırakıldı.
- **Token güvenliği:** `httpx`/`httpcore` logları WARNING'e çekildi (INFO'da URL'yi, dolayısıyla token'ı yazarlar) + tüm log çıktısında (traceback dahil) token'ı `***` yapan biçimleyici + Telegram hata mesajlarında maskeleme.
- **Proje kökü** (`config/`, `.env`, `data/`): `OSYMBOT_HOME` > çalışma dizini (içinde `config/exams.yaml` varsa) > kaynak ağacı. Paket yolundan türetmek `pip install .` (Actions) ile kırılıyordu.
- **selectolax lexbor** arka ucu kullanıldı (selectolax 1.0'da eski `modest` arka ucu kaldırıldı).
- **osym-mcp'den kod alınmadı** (bkz. THIRD_PARTY.md); ayrıştırıcı doğrudan canlı HTML'e göre yazıldı.
- **Sıcak gün modu ve .ics uygulanmadı** (opsiyoneldi). `ENRICH` uygulandı (varsayılan kapalı).

## Docker ve web paneli (2 Aralık 2026)

- **Tek konteyner**: web paneli + zamanlayıcı, standart kütüphane (`http.server`); yeni bağımlılık yok (yalnızca `tzdata` her platformda).
- **Yalnızca 127.0.0.1:3201**, parola yok. Host izin listesi, Origin eşitliği ve POST'ta özel başlık ile diğer sitelerden gelen istekler reddedilir. Ağa açılacaksa önce kimlik doğrulama eklenmeli.
- **Ayarlar** `data/settings.json` (0600). Öncelik: panel > ortam değişkeni > `.env`. Token ortam değişkenine konmadı, Portainer'da görünmesin diye.
- **Sınav seçimi** ayrı saklanır, `exams.yaml` değişmez (yorumlar korunur); config salt okunur bağlanır.
- **Kaçan saat** açılışta bir kez telafi edilir. Ağ/Telegram hatasında 10/30/60 dk sonra tekrar; tekrarlar ayrı başarısızlık sayılmaz. Engel ve yapı değişikliğinde tekrar yok.
- **İlk kontrol** panelden başlatılır; başlatılmazsa sıradaki planlı saatte yapılır.
- **Kilit** (`flock`): aynı `data/` üzerinde iki kontrol aynı anda çalışmaz.
- **State her gönderimden sonra yazılır.** Önceden yalnızca sonda yazılıyordu; gönderim ortasında kapanınca mesajlar tekrar gidebilirdi.
- **Toparlanma mesajı** gönderilemezse sonraki çalıştırmada tekrar denenir.
- **Açılış/uyanma beklemesi:** konteyner yeni başladığında ya da bilgisayar uykudan uyandığında (tick'ler arası > 5 dk) zamanlayıcı 2 dk bekler. 3 ve 4 Aralık'ta kaçan kontrol uyanır uyanmaz başlayıp DNS/bağlantı hatası almıştı (10 dk sonraki tekrar kurtarıyordu).
- **Gelecek yılın sayfası (14 Aralık 2026):** 19–23 Kasım 2026 tarihli 5 duyuru (ör. KPSS Ortaöğretim sonuçları) yalnızca `/Duyurular/Index/2027` sayfasındaydı, 2026'da yoktu. Ekim–Aralık'ta o sayfa da okunur; okunamazsa asıl kontrol etkilenmez ve sayısı sağlamlık kontrolüne girmez.
- **%50 kuralı** yalnızca önceki sayı en az 20 ise uygulanır; Ocak başında birkaç duyurunun oynaması yanlış alarm verip gönderimi durdurmasın.

## Başvuru takvimi ve hatırlatmalar (14 Aralık 2026)

- **Kaynak** `/Sayfa/SinavTakvimi` (~1,8 MB, tüm yıllar tek sayfada): `#stTakvimListBody .st-takvim-list-row`, hücreler `data-label` ile bulunur. 2027'nin 58 satırının hepsinde başvuru ve sınav tarihi vardı; çoğunda saat yoktu.
- **Üç mesaj:** başvurudan bir gün önce, son günden bir gün önce, tarih değişince. Ön başvurusu olan sınavlarda ön başvuru için de aynısı. Geç başvuru ayrı hatırlatılmaz, mesajın içinde yazılır (ÖSYM o gün ayrıca duyuru yayımlıyor, o da gelir).
- **Kaçan gün:** hatırlatma o güne değil döneme bağlıdır; dönem sürdükçe ilk kontrolde gider ("sürüyor" / "bugün son gün"). Anahtar `satır|dönem|tür|tarih` olduğundan bir kez gider, tarih değişirse yeni tarih için yeniden gider.
- **Değişiklik** yalnızca gün bazında ve geleceği olan açık sınavlar için bildirilir; ÖSYM'nin sonradan saat eklemesi mesaj üretmez. Adı değişen satır (aynı sınav, aynı başlangıç) "çıkarıldı" sayılmaz. Yeni eklenen satır bildirilmez, hatırlatması zamanında gelir.
- **Duyuru kontrolünden bağımsız:** takvim hatası duyuruları etkilemez. Site o an ulaşılamıyorsa takvim istenmez ama hatırlatmalar son okunan takvimle gider.
- **Sağlamlık:** başvuru tarihi hiç bulunamazsa ya da gelecekteki başvurular yarıdan fazla azalırsa eski takvim korunur. 3 gün üst üste okunamazsa bir kez uyarı gider.
- **`DGUY`** (Devlet Gelir Uzman Yardımcılığı) `guy` kuralına, "Yabancı Dil Hazırlık" `hazirlik` kuralına eklendi; takvimde bu adlarla geçiyorlar.
