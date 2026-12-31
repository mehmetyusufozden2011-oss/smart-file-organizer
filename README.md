\# Smart File Organizer



Dağınık klasörlerdeki (örneğin İndirilenler / Downloads) dosyaları uzantılarına göre (`Images`, `Documents`, `Archives`, `Code`, `Audio\_Video`, `Others`) otomatik olarak alt klasörlere ayıran hafif bir Python komut satırı aracı.



\## Özellikler

\- Harici kütüphane gerektirmez (yalnızca standart Python kütüphaneleriyle çalışır).

\- \*\*`--dry-run` modu:\*\* Dosyaları gerçekten taşımadan önce hangi dosyanın nereye gideceğini güvenle listeler.

\- \*\*Çakışma koruması:\*\* Hedef klasörde aynı isimde dosya varsa üzerine yazmaz, sonuna numara ekler.



\## Kullanım



Önce simülasyon (dry-run) modunda test edin:

```bash

python organizer.py "C:/Users/Kullanici/Downloads" --dry-run

