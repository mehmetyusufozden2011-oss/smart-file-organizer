# Smart File Organizer

Dağınık klasörlerdeki (örneğin `Downloads` / İndirilenler) dosyaları uzantılarına göre otomatik olarak alt klasörlere ayıran, geri alma (`--undo`) destekli, yüksek hızlı ve şık terminal arayüzlü, sıfır bağımlılıklı bir Python komut satırı aracıdır.

## Özellikler

- **Harici bağımlılık gerektirmez:** Yalnızca Python standart kütüphanelerini kullanır (Python 3.10+).
- **Yüksek performans:** `os.scandir`, O(1) uzantı indeksleme, önbellekli hedef klasör taraması ve aynı dosya sisteminde doğrudan `os.rename` kullanımıyla yüzlerce dosyayı milisaniyeler içinde düzenler.
- **Şık terminal çıktısı:** Kategori rozetleri, renkli ANSI tema (`NO_COLOR` ve TTY uyumlu), kategori dağılım grafiği ve çalışma süresi özeti.
- **Varsayılan kategoriler:** `Images`, `Documents`, `Archives`, `Audio_Video`, `Code`, `Executables` ve eşleşmeyen dosyalar için `Others`.
- **`--dry-run` modu:** Dosyaları taşımadan veya geri almadan önce yapılacak işlemleri önizler.
- **Geri alma (`--undo`):** Her düzenleme işlemini `.organizer_history.json` dosyasına kaydeder; son işlemi güvenle geri alabilir ve boşalan kategori klasörlerini temizler.
- **Çakışma koruması:** Hedef konumda aynı isimde dosya varsa üzerine yazmaz; dosya adının sonuna `_1`, `_2` gibi numaralar ekler (hem düzenleme hem geri alma sırasında).
- **Açık dosyalara dayanıklı:** Başka bir programda açık olduğu için taşınamayan dosyaları atlar ve nedeniyle birlikte listeler; diğer dosyalar taşınır ve geri alınabilir. Atlanan dosya varsa çıkış kodu `1` olur.
- **Özel kategori yapılandırması (`--config`):** JSON dosyasıyla kendi klasör ve uzantı eşleştirmelerinizi tanımlayabilirsiniz.
- **Güvenli varsayılanlar:** Gizli dosyalar (`--include-hidden` verilmedikçe), sembolik bağlantılar, alt klasörler ve `.organizer_history.json` geçmiş dosyası taşınmaz.

## Kurulum

Depoyu klonladıktan sonra paketi kurarak `smart-organize` komutunu doğrudan kullanabilirsiniz:

```bash
pip install -e .
```

Geliştirme ve test araçlarıyla birlikte kurmak için:

```bash
pip install -e ".[dev]"
```

## Kullanım

Önce simülasyon (`--dry-run`) modunda önizleme yapın:

```bash
smart-organize "/path/to/Downloads" --dry-run
```

Klasörü düzenleyin:

```bash
smart-organize "/path/to/Downloads"
```

Büyük klasörlerde dosya satırlarını gizleyip yalnızca özet tablosunu göstermek için (`--quiet`):

```bash
smart-organize "/path/to/Downloads" --quiet
```

Son düzenleme işlemini geri alın (veya önce `--dry-run` ile önizleyin):

```bash
smart-organize "/path/to/Downloads" --undo --dry-run
smart-organize "/path/to/Downloads" --undo
```

Gizli dosyaları da dahil edin (`.organizer_history.json` her zaman hariç tutulur):

```bash
smart-organize "/path/to/Downloads" --include-hidden
```

Renkli çıktıyı zorlamak veya kapatmak için (`NO_COLOR` ortam değişkeni de desteklenir):

```bash
smart-organize "/path/to/Downloads" --color
smart-organize "/path/to/Downloads" --no-color
```

Paket kurulumu olmadan doğrudan betik olarak da çalıştırabilirsiniz:

```bash
python3 organizer.py "/path/to/Downloads" --dry-run
```

### Özel Kategori Yapılandırması (`--config`)

Aşağıdaki gibi bir `categories.json` dosyası oluşturun (uzantıların başındaki `.` isteğe bağlıdır):

```json
{
  "Design": [".psd", ".ai", "figma"],
  "Data": [".csv", ".parquet", ".sql"]
}
```

Ardından `--config` parametresiyle çalıştırın:

```bash
smart-organize "/path/to/Downloads" --config categories.json
```

## Testler

```bash
pytest
```

## Lisans

Bu proje [MIT Lisansı](LICENSE) ile lisanslanmıştır.
