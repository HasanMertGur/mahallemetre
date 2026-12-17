# MahalleMetre

**MahalleMetre**, Türkiye'nin 81 ili, 973 ilçesi ve ~50.400 mahalle/köyü için açık veri tabanlı konum analizi ve yaşanabilirlik puanı üreten bir web uygulamasıdır.

Canlı uygulama: [mahallemetre.com](https://mahallemetre.com)

## Özellikler

- **7 Kriterli Konum Puanlaması:** Seçilen koordinatın `400 m`, `600 m` veya `1000 m` yarıçapındaki OpenStreetMap noktalarını (Ulaşım, Sağlık, Market & Alışveriş, Parklar & Yeşil Alan, Spor & Oyun Alanları, Eğitim, Sosyal Yaşam) doygunluk eğrisiyle puanlar.
- **3 Kademeli Kıyaslama Ölçeği:** Konumu **Türkiye Geneli**, **İl İçi** veya **Yerel İlçe** yoğunluğuna göre değerlendirir; resmi durak verisi seyrek olan küçük ilçelerde dolmuş/minibüs muafiyeti uygular.
- **Çevrimdışı Sınır Çözümleme & TÜİK Demografisi:** 973 ilçe TopoJSON poligonu üzerinde Ray-Casting algoritmasıyla koordinattan il/ilçe tespiti yapar; TÜİK ADNKS ve Harita Genel Müdürlüğü (HGM) verileriyle mahalle, ilçe ve il nüfus özetini gösterir.
- **Çoklu Karşılaştırma & A4 PDF Rapor:** En fazla 4 konumu yan yana karşılaştırır ve ReportLab kullanarak tek sayfalık A4 PDF raporu üretir.
- **Canlı Rota Yönlendirmesi:** Şehir merkezi veya özel hedef için Google Haritalar canlı rota bağlantısı oluşturur.
- **Aylık Veri Güncellemesi:** Arka plan zamanlayıcısı her ayın 4'ünde OpenStreetMap verilerini ve ölçek kalibrasyonlarını günceller.

## Teknoloji Yığını

- **Backend:** Python, FastAPI, Uvicorn, Pydantic, ReportLab, SQLite (R-Tree konumsal indeks)
- **Frontend:** HTML5, CSS3, Vanilla JavaScript, Leaflet (Canvas renderer)
- **Veri İşleme:** Osmium, Requests (Geofabrik OSM PBF + TÜİK / HGM)
- **Dağıtım:** Ubuntu Linux, systemd, Caddy (otomatik HTTPS), Cloudflare CDN

## Proje Yapısı

```text
mahallemetre/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI uygulama girişi ve API uçları
│   │   ├── schemas/             # Pydantic istek/doğrulama şemaları
│   │   └── services/            # Puanlama, R-Tree sorgu, sınır çözümleme, demografi, PDF, zamanlayıcı
│   ├── scripts/                 # OSM indirme, SQLite R-Tree derleme ve aylık güncelleme betikleri
│   ├── data/                    # Ölçek kalibrasyonları ve ham sınır/merkez dosyaları
│   ├── requirements.txt
│   └── .env.example
└── frontend/
    ├── index.html
    ├── hakkinda.html
    ├── gizlilik.html
    ├── kullanim-kosullari.html
    ├── css/
    └── js/
```

## Yerel Kurulum

```bash
cd backend
python -m venv venv
# Windows: venv\Scripts\activate  |  Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
```

Veritabanlarını (`turkey_pois.db` ve `turkey_demographics.db`) oluşturmak için:

```bash
python scripts/run_monthly_update.py
```

Sunucuyu başlatmak için:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

İsteğe bağlı olarak geri bildirim e-postaları için `backend/.env.example` dosyasını `backend/.env` olarak kopyalayıp SMTP bilgilerinizi ekleyebilirsiniz.

## Veri Kaynakları

- Mekan ve harita verileri: © OpenStreetMap katkıcıları (ODbL)
- Nüfus ve demografi: TÜİK ADNKS
- İdari yüzölçümleri: Harita Genel Müdürlüğü (HGM)
