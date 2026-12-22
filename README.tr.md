# osm-business-finder

[English](README.md) · **Türkçe**

**OpenStreetMap**'ten istediğin bölgedeki işletmeleri bul, filtrele (ör. *web sitesi olmayanlar*, *telefonu olanlar*) ve listeyi Excel, CSV, JSON, GeoJSON, KML, vCard, SQLite, HTML ya da Markdown olarak indir.

Ücretsiz ve açık kaynak. API anahtarı ya da ücretli servis gerekmez.

Üç şekilde kullanılır. Üçü de aynı kuralları ve aynı [`shared/config.json`](shared/config.json) dosyasını kullanır:

| | Nedir | Gereken |
|---|---|---|
| **Tarayıcı** | Haritalı tek sayfa, tamamen tarayıcıda çalışır | Herhangi bir statik barındırma (GitHub Pages) |
| **Terminal / Python paketi** | `osm-business-finder` komutu ve import edilebilen API | Python 3.10+ |
| **Yerel web sunucusu** | Aynı sayfa, işi Python çekirdeği yapar | Python 3.10+, `[web]` eki |

## Özellikler

- **Bölge**: haritaya tıklayıp daireyi sürükle, şehir/ilçe/adres ara, koordinat gir ya da bir ilçenin/ilin sınırının tamamını seç.
- **10 grupta 67 hazır kategori** (kafe, kuaför, eczane, oto tamir, avukat…). Bir grubu ya da hepsini tek tıkla seç, ya da `shop=bakery`, `craft=*` gibi ham OSM tag'i yaz.
- **Filtreler**: isimde geçen (Türkçe harflere duyarlı: `I/ı`, `İ/i`, şapkalı harfler), sadece telefonu olanlar, web sitesi / e-posta / telefon / sosyal medyası *olmayanlar*.
- **Çift kayıt birleştirme**: hem nokta hem bina olarak girilmiş bir dükkân, iki kaydın bilgileriyle tek satır olur.
- **Sütun seçimi**: ad, kategori, adres, koordinat, Google Maps linki, telefon, e-posta, web, sosyal medya, çalışma saatleri, OSM ID ve linki.
- **9 çıktı formatı**, aşağıda.
- Türkçe ve İngilizce arayüz, koyu tema, telefonda da çalışır.

## Hızlı başlangıç

```bash
git clone https://github.com/knnkeys/osm-business-finder.git
cd osm-business-finder
python -m venv .venv && . .venv/bin/activate
pip install -e ".[web]"
```

### Terminal

Parametresiz çalıştırırsan adım adım sorar:

```bash
osm-business-finder
```

Ya da her şeyi tek satırda ver:

```bash
# Isparta merkezine 2 km içinde, web sitesi olmayan kafe ve restoranlar → Excel
osm-business-finder --place "Isparta" -r 2 -c cafe,restaurant --missing website -o isparta.xlsx

# Kategori adları da olur, Türkçe ya da İngilizce
osm-business-finder --coords 37.7648,30.5566 -r 1 -c "kuaför,eczane" --only-phone -o liste.csv --delimiter ";"

# Bir ilçenin tamamı; isim birden çok yere uyarsa --pick ile seçilir
osm-business-finder --boundary "Eğirdir" -c all --pick 1 -o egirdir.geojson

# Başka araçlar için JSON'u ekrana bas
osm-business-finder --coords 41.0082,28.9784 -r 0.5 -c pharmacy -f json | jq '.items[].name'

# Overpass sorgusunu göndermeden gör
osm-business-finder --coords 37.7648,30.5566 -r 1 -c cafe --show-query

# Bu bölgede OSM verisi ne kadar dolu? (telefon, web sitesi, adres… yüzdeleri)
osm-business-finder --coords 37.7648,30.5566 -r 1 -c all --stats

osm-business-finder --list-categories
osm-business-finder --help
```

`-o` ya da `-f` vermezsen sonuçlar terminalde tablo olarak görünür.

### Python

```python
from osm_business_finder import Around, Filters, search
from osm_business_finder.exporters import resolve_columns, write

sonuc = search(Around(37.7648, 30.5566, radius_km=2),
               categories=["cafe", "hairdresser"],
               filters=Filters(missing={"website"}, only_with_phone=True))

for b in sonuc.businesses:
    print(b.name, b.phone, b.gmaps_url)

write("cikti.xlsx", sonuc.businesses, resolve_columns(["phone", "address"]), lang="tr")
```

### Yerel web sunucusu

```bash
osm-business-finder-web --open        # http://127.0.0.1:8000
```

API belgeleri `/docs` adresinde. Uç noktalar: `GET /api/geocode`, `POST /api/search`, `POST /api/export`.
`--host 0.0.0.0` seçeneğini sadece aynı ağdaki başka cihazların da erişmesini istiyorsan kullan.

### Sadece tarayıcı

`web/` klasörü statik bir sitedir. **Repo kök klasörünü** herhangi bir statik sunucuyla aç ve `/web/` adresine git:

```bash
python -m http.server 8765    # sonra http://127.0.0.1:8765/web/
```

Bu modda sayfa Overpass ve Nominatim'e doğrudan tarayıcından bağlanır.

## Çıktı formatları

| Format | Not |
|---|---|
| Excel (`.xlsx`) | Kalın başlık, ayarlı sütun genişlikleri, tıklanabilir linkler, sabit başlık satırı, filtre düğmeleri |
| CSV | Excel Türkçe karakterleri doğru göstersin diye **BOM'lu** UTF-8; `,` ya da `;` ayraç; formül gibi görünen hücreler etkisizleştirilir |
| JSON | `{attribution, generated, count, items: [...]}` |
| GeoJSON | Nokta katmanı; QGIS, uMap, geojson.io… |
| KML | Google Earth / Google Haritalarım |
| vCard (`.vcf`) | İşletmeleri telefona kişi olarak aktar |
| SQLite | `businesses` tablosu ve atıf bilgisini içeren `meta` tablosu |
| HTML | Okunabilir tablo raporu |
| Markdown | README ve notlar için |

## Verinin sınırlarını bil

- **OpenStreetMap eksiktir**, özellikle Türkiye'deki küçük işletmelerde. Birçok yer haritada yoktur, olanların da çoğunda iletişim bilgisi bulunmaz.
- **"Web sitesi olmayan", sadece "OSM'de web sitesi girilmemiş" demek olabilir.** Güvenmeden önce kontrol et. Doluluk özeti (`--stats`, web sayfasında tablonun üstünde) o bölgede bu bilginin ne sıklıkta girildiğini gösterir.
- Sonuçlar ücretsiz genel Overpass sunucularına bağlıdır (aşağıda). Araç yarıçapı (varsayılan en fazla 25 km) ve sonuç sayısını (2000) sınırlar. Lütfen makul aramalar yap.
- Veriyi kendin de düzeltebilirsin: [openstreetmap.org](https://www.openstreetmap.org).

## Overpass sunucuları

Varsayılan olarak, kullanım politikası uygulamalardan kullanıma izin veren ve [OSM wiki](https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances)'de listelenen genel sunucular kullanılır: `overpass.private.coffee` (sadece IPv6) ve `maps.vk.com`. Biri yanıt vermezse sıradaki denenir; sadece meşgul olan sunucu (HTTP 429/502/503/504) kısa aralıklarla birkaç kez yeniden denenir.

Ana sunucu `overpass-api.de` **kullanılmaz**: kullanım politikası web siteleri ve uygulamalardan kullanılmasını önermiyor.

Kendi sunucunu ya da ücretli bir sunucuyu kullanmak için:

```bash
osm-business-finder --overpass-url https://ornek.org/api/interpreter ...
export OBF_OVERPASS_URL=https://ornek.org/api/interpreter   # CLI, Python API ve yerel sunucu
```

Tarayıcı sürümü için `shared/config.json` içindeki `servers.overpass` listesini düzenle.

Aynı arama tekrarlandığında (ör. başka bir filtre ya da format denerken) sunuculara yeniden gidilmesin diye sonuçlar önbelleğe alınır: CLI ve sunucuda diskte 24 saat (`~/.cache/osm-business-finder/`, `--no-cache` ile atlanır), tarayıcıda bellekte 60 dakika.

## Sorumlu kullanım

Burada bulunan iletişim bilgileri gerçek işletmelere aittir. İzin almadan toplu ya da istenmeyen mesaj göndermek KVKK ve 6563 sayılı Elektronik Ticaret Kanunu gibi düzenlemelere aykırı olabilir. Verinin kullanımından kullanıcı sorumludur.

## Yapılandırma

Kategoriler, tag eşlemeleri, sütunlar, sınırlar, sunucu listeleri ve kullanıcıya gösterilen mesajlar [`shared/config.json`](shared/config.json) dosyasındadır. Python ve JavaScript kodu bu dosyayı okur; orada yapılan değişiklik her yerde geçerli olur.

## Geliştirme

```bash
pip install -e ".[dev]"
pytest
```

Testler kayıtlı Overpass yanıtlarıyla internetsiz çalışır. Proje yapısı:

```
shared/config.json         kategoriler, tag'ler, sütunlar, sınırlar, mesajlar
src/osm_business_finder/   Python çekirdeği, CLI, dışa aktarıcılar, FastAPI sunucusu
web/                       tarayıcı sürümü (Leaflet, ExcelJS, sql.js CDN'den)
tests/                     pytest testleri
```

## Destek

Araç ücretsizdir. İşine yaradıysa, geliştirilmesine [Patreon](https://www.patreon.com/knnkeys) üzerinden destek olabilirsin.

## Lisans

Kod: [MIT](LICENSE).
Veri: © [OpenStreetMap katkıcıları](https://www.openstreetmap.org/copyright), [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/) ile. Her çıktıda bu atıf yer alır.
