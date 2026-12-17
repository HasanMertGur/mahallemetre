from datetime import datetime
import html
import io
from pathlib import Path
import re
import threading
from typing import Dict, List, Optional, Tuple

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

WINDOWS_FONTS_DIR = Path(r"C:\Windows\Fonts")
LINUX_FONTS_DIR = Path("/usr/share/fonts")

CATEGORY_COLORS: Dict[str, str] = {
    "transit": "#2563EB",
    "health": "#DC2626",
    "daily": "#D97706",
    "green": "#15803D",
    "sports": "#0D9488",
    "education": "#7C3AED",
    "social": "#DB2777",
}

TR_FILENAME_MAP = str.maketrans({
    "İ": "i",
    "I": "i",
    "ı": "i",
    "Ş": "s",
    "ş": "s",
    "Ğ": "g",
    "ğ": "g",
    "Ü": "u",
    "ü": "u",
    "Ö": "o",
    "ö": "o",
    "Ç": "c",
    "ç": "c",
    "Â": "a",
    "â": "a",
})

INK_DARK = colors.HexColor("#16181C")
INK_MUTED = colors.HexColor("#565D67")
INK_FAINT = colors.HexColor("#848B94")
TERRACOTTA = colors.HexColor("#C84B31")
STONE_BG = colors.HexColor("#F7F6F1")
STONE_SOFT = colors.HexColor("#FAF9F5")
BORDER_LIGHT = colors.HexColor("#E5E2D9")
BORDER_STRONG = colors.HexColor("#CFCBB9")
HEADER_TEXT = colors.HexColor("#F5F3EE")
HEADER_SUB = colors.HexColor("#9AA0A8")
HEADER_DATE = colors.HexColor("#B7BDC6")
AGE_TEXT = colors.HexColor("#424A52")

_FONT_LOCK = threading.Lock()
_FONT_NAMES: Optional[Dict[str, str]] = None

def _find_font_file(candidates: List[str]) -> Optional[Path]:
    """Windows ve Linux sistem yazı tipi klasörlerinde ilk uygun TrueType fontu bulur."""
    for root in (WINDOWS_FONTS_DIR, LINUX_FONTS_DIR):
        if not root.exists():
            continue
        for fname in candidates:
            direct = root / fname
            if direct.exists():
                return direct
            if root == LINUX_FONTS_DIR:
                matches = list(root.rglob(fname))
                if matches:
                    return matches[0]
    return None

def _register_fonts() -> Dict[str, str]:
    """ReportLab motoruna Türkçe destekli Sans, Serif ve Monospace yazı tipi ailelerini bir kez kaydeder."""
    global _FONT_NAMES
    if _FONT_NAMES is not None:
        return _FONT_NAMES

    with _FONT_LOCK:
        if _FONT_NAMES is not None:
            return _FONT_NAMES

        sans_reg = _find_font_file(["segoeui.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "arial.ttf"])
        sans_bold = _find_font_file(["segoeuib.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "arialbd.ttf"])
        sans_ital = _find_font_file(["segoeuii.ttf", "DejaVuSans-Oblique.ttf", "LiberationSans-Italic.ttf", "ariali.ttf"])

        serif_reg = _find_font_file(["georgia.ttf", "DejaVuSerif.ttf", "LiberationSerif-Regular.ttf", "times.ttf"])
        serif_bold = _find_font_file(["georgiab.ttf", "DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf", "timesbd.ttf"])
        serif_ital = _find_font_file(["georgiai.ttf", "DejaVuSerif-Italic.ttf", "LiberationSerif-Italic.ttf", "timesi.ttf"])

        mono_reg = _find_font_file(["consola.ttf", "DejaVuSansMono.ttf", "LiberationMono-Regular.ttf", "cour.ttf"])
        mono_bold = _find_font_file(["consolab.ttf", "DejaVuSansMono-Bold.ttf", "LiberationMono-Bold.ttf", "courbd.ttf"])

        if sans_reg:
            pdfmetrics.registerFont(TTFont("MM-Sans", str(sans_reg)))
            pdfmetrics.registerFont(TTFont("MM-Sans-Bold", str(sans_bold or sans_reg)))
            pdfmetrics.registerFont(TTFont("MM-Sans-Italic", str(sans_ital or sans_reg)))
            pdfmetrics.registerFontFamily(
                "MM-Sans",
                normal="MM-Sans",
                bold="MM-Sans-Bold",
                italic="MM-Sans-Italic",
                boldItalic="MM-Sans-Bold",
            )
            sans_name, sans_b_name = "MM-Sans", "MM-Sans-Bold"
        else:
            sans_name, sans_b_name = "Helvetica", "Helvetica-Bold"

        if serif_reg:
            pdfmetrics.registerFont(TTFont("MM-Serif", str(serif_reg)))
            pdfmetrics.registerFont(TTFont("MM-Serif-Bold", str(serif_bold or serif_reg)))
            pdfmetrics.registerFont(TTFont("MM-Serif-Italic", str(serif_ital or serif_reg)))
            pdfmetrics.registerFontFamily(
                "MM-Serif",
                normal="MM-Serif",
                bold="MM-Serif-Bold",
                italic="MM-Serif-Italic",
                boldItalic="MM-Serif-Bold",
            )
            serif_name, serif_b_name, serif_i_name = "MM-Serif", "MM-Serif-Bold", "MM-Serif-Italic"
        else:
            serif_name, serif_b_name, serif_i_name = sans_name, sans_b_name, sans_name

        if mono_reg:
            pdfmetrics.registerFont(TTFont("MM-Mono", str(mono_reg)))
            pdfmetrics.registerFont(TTFont("MM-Mono-Bold", str(mono_bold or mono_reg)))
            pdfmetrics.registerFontFamily(
                "MM-Mono",
                normal="MM-Mono",
                bold="MM-Mono-Bold",
                italic="MM-Mono",
                boldItalic="MM-Mono-Bold",
            )
            mono_name, mono_b_name = "MM-Mono", "MM-Mono-Bold"
        else:
            mono_name, mono_b_name = "Courier", "Courier-Bold"

        _FONT_NAMES = {
            "sans": sans_name,
            "sans_bold": sans_b_name,
            "serif": serif_name,
            "serif_bold": serif_b_name,
            "serif_italic": serif_i_name,
            "mono": mono_name,
            "mono_bold": mono_b_name,
        }
        return _FONT_NAMES

def _tr_upper(text: Optional[str]) -> str:
    """Türkçe küçük 'i'/'ı' harflerini bozmadan büyük harfe çevirir ('Beşiktaş' -> 'BEŞİKTAŞ')."""
    return str(text or "").replace("i", "İ").replace("ı", "I").upper()

def safe_filename_slug(label: str) -> str:
    """İndirilen PDF dosya adında Türkçe karakter veya boşluk kaynaklı tarayıcı hatası olmaması için temizler."""
    slug = (label or "konum").translate(TR_FILENAME_MAP).lower().strip()
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")
    if not slug:
        slug = "konum"
    return f"mahallemetre-{slug[:48]}.pdf"

def format_int_tr(val: int) -> str:
    """Tam sayıyı Türkçe binlik ayraçla (ör. 29.306) biçimlendirir."""
    return f"{int(val):,}".replace(",", ".")

def format_dec_tr(val: float, digits: int = 1) -> str:
    """Ondalıklı sayıyı Türkçe binlik noktalı ve virgüllü biçime (ör. 18.342,9) çevirir."""
    return f"{float(val):,.{digits}f}".replace(",", "_").replace(".", ",").replace("_", ".")

def get_tier_badge(score: int) -> Tuple[str, str, str]:
    """Sitenin anlamsal puan rozeti renkleriyle eşleşen başlık, yazı rengi ve arka plan döndürür."""
    if score >= 80:
        return "Çok İyi", "#19613B", "#EBF6F0"
    if score >= 60:
        return "İyi", "#286B51", "#EAF5F0"
    if score >= 40:
        return "Orta", "#9A5B00", "#FEF6E4"
    return "Zayıf", "#B42318", "#FEECEB"

def _section_header_table(title_txt: str, right_tag: str, page_w: float, fonts: Dict[str, str]) -> Table:
    """Bölüm başlığı + sağ etiketi altında ince çizgiyle oluşturan iki hücreli tablo."""
    st_left = ParagraphStyle(
        "sec_l",
        fontName=fonts["sans_bold"],
        fontSize=8.0,
        leading=10.0,
        textColor=INK_DARK,
        alignment=TA_LEFT,
    )
    st_right = ParagraphStyle(
        "sec_r",
        fontName=fonts["mono"],
        fontSize=7.0,
        leading=9.0,
        textColor=INK_MUTED,
        alignment=TA_RIGHT,
    )
    tbl = Table(
        [[Paragraph(title_txt, st_left), Paragraph(right_tag, st_right)]],
        colWidths=[page_w * 0.65, page_w * 0.35],
    )
    tbl.setStyle(
        TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ("LINEBELOW", (0, 0), (-1, 0), 0.9, BORDER_STRONG),
        ])
    )
    return tbl

def build_report_pdf(
    score_report: Dict,
    demographics: Optional[Dict],
    commute: Optional[Dict],
    label: str,
) -> bytes:
    """
    Konum skoru, kriter dağılımı, Ulaşım & Rota ve TÜİK demografi verilerini MahalleMetre'nin
    koyu grafit + terakota + sıcak taş paletiyle tek sayfalık A4 PDF (bytes) olarak üretir.
    """
    fonts = _register_fonts()

    loc = score_report.get("coordinates") or score_report.get("location") or {}
    lat = float(loc.get("lat", 0.0))
    lon = float(loc.get("lon", 0.0))
    radius = int(score_report.get("radius_meters", 600))
    walk_min = round((radius * 1.35) / 75.0)
    overall_score = int(score_report.get("overall_score", 0))
    tier_label, tier_color, tier_bg = get_tier_badge(overall_score)
    total_pois = int(score_report.get("total_pois_found", 0))
    scale_label = score_report.get("scale_label") or "Türkiye Geneli Ölçeği"
    summary_text = score_report.get("summary", "")
    categories = score_report.get("categories", {})

    weights = [float(c.get("weight", 5.0)) for c in categories.values() if not c.get("excluded")]
    all_weights = [float(c.get("weight", 5.0)) for c in categories.values()]
    total_weight = sum(weights)
    all_equal = bool(all_weights) and all(w == all_weights[0] for w in all_weights)
    weight_mode_text = (
        f"Eşit ağırlık ({int(all_weights[0])}/10)" if all_equal and all_weights else "Kişisel öncelik profili"
    )
    generated_at = datetime.now().strftime("%d.%m.%Y · %H:%M")

    page_w_pt, _ = A4
    margin_lr = 26
    content_w = page_w_pt - (margin_lr * 2)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=margin_lr,
        rightMargin=margin_lr,
        topMargin=20,
        bottomMargin=18,
        title=f"MahalleMetre — {label}",
        author="MahalleMetre",
    )

    st_brand = ParagraphStyle(
        "brand",
        fontName=fonts["serif_bold"],
        fontSize=15,
        leading=17,
        textColor=HEADER_TEXT,
    )
    st_brand_sub = ParagraphStyle(
        "brand_sub",
        fontName=fonts["sans"],
        fontSize=6.6,
        leading=8.5,
        textColor=HEADER_SUB,
    )
    st_date = ParagraphStyle(
        "date",
        fontName=fonts["mono"],
        fontSize=7.2,
        leading=9.8,
        textColor=HEADER_DATE,
        alignment=TA_RIGHT,
    )
    st_h1 = ParagraphStyle(
        "h1",
        fontName=fonts["serif_bold"],
        fontSize=15,
        leading=17.5,
        textColor=INK_DARK,
        spaceAfter=2,
    )
    st_meta = ParagraphStyle(
        "meta",
        fontName=fonts["sans"],
        fontSize=7.6,
        leading=10.2,
        textColor=INK_MUTED,
    )
    st_hero_score = ParagraphStyle(
        "hero_score",
        fontName=fonts["serif_bold"],
        fontSize=19,
        leading=22,
        textColor=INK_DARK,
    )
    st_hero_summary = ParagraphStyle(
        "hero_sum",
        fontName=fonts["sans"],
        fontSize=7.9,
        leading=10.6,
        textColor=INK_DARK,
        alignment=TA_RIGHT,
    )
    st_th = ParagraphStyle(
        "th",
        fontName=fonts["sans_bold"],
        fontSize=7.2,
        leading=9.2,
        textColor=INK_MUTED,
        alignment=TA_LEFT,
    )
    st_th_num = ParagraphStyle(
        "th_num",
        parent=st_th,
        alignment=TA_CENTER,
    )
    st_th_right = ParagraphStyle(
        "th_r",
        parent=st_th,
        alignment=TA_RIGHT,
    )
    st_cat_title = ParagraphStyle(
        "cat_t",
        fontName=fonts["sans"],
        fontSize=8.2,
        leading=10.2,
        textColor=INK_DARK,
    )
    st_sub = ParagraphStyle(
        "sub",
        fontName=fonts["sans"],
        fontSize=7.0,
        leading=9.2,
        textColor=INK_MUTED,
    )
    st_num = ParagraphStyle(
        "num",
        fontName=fonts["mono"],
        fontSize=7.8,
        leading=10.0,
        textColor=INK_DARK,
        alignment=TA_CENTER,
    )
    st_pill = ParagraphStyle(
        "pill",
        fontName=fonts["mono_bold"],
        fontSize=7.1,
        leading=9.0,
        alignment=TA_CENTER,
    )
    st_kv_lbl = ParagraphStyle(
        "kv_l",
        fontName=fonts["sans"],
        fontSize=7.1,
        leading=9.2,
        textColor=INK_MUTED,
    )
    st_kv_val = ParagraphStyle(
        "kv_v",
        fontName=fonts["sans"],
        fontSize=8.0,
        leading=10.4,
        textColor=INK_DARK,
    )
    st_age = ParagraphStyle(
        "age",
        fontName=fonts["sans"],
        fontSize=7.1,
        leading=9.4,
        textColor=AGE_TEXT,
    )
    st_footer = ParagraphStyle(
        "footer",
        fontName=fonts["sans"],
        fontSize=6.9,
        leading=9.2,
        textColor=INK_MUTED,
    )

    story: List = []

    masthead_left = [
        Paragraph('Mahalle<font color="#E87055"><i>Metre</i></font>', st_brand),
        Paragraph("TÜRKİYE KONUM VE YAŞANABİLİRLİK ATLASI · 81 İL / 973 İLÇE", st_brand_sub),
    ]
    masthead_right = Paragraph(f"Rapor Tarihi:<br/>{generated_at}", st_date)
    masthead_tbl = Table(
        [[masthead_left, masthead_right]],
        colWidths=[content_w - 115, 115],
    )
    masthead_tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), INK_DARK),
            ("LINEBELOW", (0, 0), (-1, 0), 2.5, TERRACOTTA),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 11),
            ("RIGHTPADDING", (0, 0), (-1, -1), 11),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ])
    )
    story.append(masthead_tbl)
    story.append(Spacer(1, 7))

    loc_meta_html = (
        f'Koordinat: <font face="{fonts["mono"]}">{lat:.5f}, {lon:.5f}</font> · '
        f'Etki Alanı: <font face="{fonts["mono"]}">{radius} m</font> (~{walk_min} dk) · '
        f'{html.escape(scale_label)} · {html.escape(weight_mode_text)}'
    )
    loc_tbl = Table(
        [[[Paragraph(html.escape(label), st_h1), Paragraph(loc_meta_html, st_meta)]]],
        colWidths=[content_w],
    )
    loc_tbl.setStyle(
        TableStyle([
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LINEBELOW", (0, 0), (-1, 0), 0.75, BORDER_LIGHT),
        ])
    )
    story.append(loc_tbl)
    story.append(Spacer(1, 6))

    hero_left = Paragraph(
        f'{overall_score} <font face="{fonts["mono"]}" size="9" color="#848B94">/ 100</font> &nbsp;'
        f'<font face="{fonts["sans_bold"]}" size="8" color="{tier_color}">[{_tr_upper(tier_label)}]</font>',
        st_hero_score,
    )
    hero_right = [
        Paragraph(
            f'<font face="{fonts["mono_bold"]}">{total_pois}</font> <b>mekan incelendi</b>',
            st_hero_summary,
        ),
        Paragraph(f'<font color="#565D67">{html.escape(summary_text)}</font>', st_hero_summary),
    ]
    hero_tbl = Table(
        [[hero_left, hero_right]],
        colWidths=[content_w * 0.42, content_w * 0.58],
    )
    hero_tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), STONE_BG),
            ("LINEABOVE", (0, 0), (-1, 0), 0.75, BORDER_LIGHT),
            ("LINEBELOW", (0, 0), (-1, 0), 0.75, BORDER_LIGHT),
            ("LINERIGHT", (1, 0), (1, 0), 0.75, BORDER_LIGHT),
            ("LINEBEFORE", (0, 0), (0, 0), 3.0, TERRACOTTA),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ])
    )
    story.append(hero_tbl)
    story.append(Spacer(1, 7))

    story.append(_section_header_table("KRİTER DAĞILIMI", "7 Kriter", content_w, fonts))
    story.append(Spacer(1, 3))

    col_num = 38
    col_score = 92
    col_cat = content_w - (col_num * 3) - col_score

    cat_rows = [
        [
            Paragraph("Kriter ve En Yakın Noktalar", st_th),
            Paragraph("Adet", st_th_num),
            Paragraph("Ağırlık", st_th_num),
            Paragraph("Etki", st_th_num),
            Paragraph("Skor", st_th_right),
        ]
    ]
    cat_style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), STONE_BG),
        ("BOX", (0, 0), (-1, -1), 0.75, BORDER_LIGHT),
        ("LINEBELOW", (0, 0), (-1, 0), 0.9, BORDER_STRONG),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("VALIGN", (0, 0), (-1, 0), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]

    for idx, (cat_key, cat) in enumerate(categories.items(), start=1):
        c_score = int(cat.get("score", 0))
        c_tier_lbl, c_tier_col, c_tier_bg = get_tier_badge(c_score)
        c_count = int(cat.get("count", 0))
        c_weight = float(cat.get("weight", 5.0))
        weight_val = int(round(c_weight))
        is_excluded = bool(cat.get("excluded"))
        impact_pct = round((c_weight / total_weight) * 100) if total_weight > 0 else 0
        cat_color = CATEGORY_COLORS.get(cat_key, "#565D67")

        closest_items = cat.get("closest") or []
        if closest_items:
            closest_lines = ", ".join(
                f"{html.escape(item['name'])} ({item['distance_m']} m"
                + (f", {format_int_tr(item['area_m2'])} m²)" if item.get("area_m2") else ")")
                for item in closest_items
            )
        else:
            closest_lines = "Bu etki alanında kayıtlı nokta yok"

        if is_excluded:
            sub_txt = html.escape(cat.get("exclusion_note") or cat.get("reason") or closest_lines)
            weight_cell = "—"
            impact_cell = "Muaf"
            pill_bg = colors.HexColor("#EAE7DF")
            pill_style = ParagraphStyle(f"p_{idx}", parent=st_pill, textColor=INK_MUTED)
            score_para = Paragraph("Skora dahil değil", pill_style)
        else:
            sub_txt = closest_lines
            weight_cell = f"{weight_val}/10"
            impact_cell = f"%{impact_pct}"
            pill_bg = colors.HexColor(c_tier_bg)
            pill_style = ParagraphStyle(f"p_{idx}", parent=st_pill, textColor=colors.HexColor(c_tier_col))
            score_para = Paragraph(f"{c_score}/100 · {html.escape(c_tier_lbl)}", pill_style)

        pill_box = Table([[score_para]], colWidths=[col_score - 10])
        pill_box.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (0, 0), pill_bg),
                ("LEFTPADDING", (0, 0), (0, 0), 4),
                ("RIGHTPADDING", (0, 0), (0, 0), 4),
                ("TOPPADDING", (0, 0), (0, 0), 2),
                ("BOTTOMPADDING", (0, 0), (0, 0), 2),
            ])
        )

        cat_cell = [
            Paragraph(
                f'<font color="{cat_color}" size="8">■</font> <b>{html.escape(cat.get("label", ""))}</b>',
                st_cat_title,
            ),
            Paragraph(sub_txt, st_sub),
        ]
        cat_rows.append([
            cat_cell,
            Paragraph(str(c_count), st_num),
            Paragraph(weight_cell, st_num),
            Paragraph(impact_cell, st_num),
            pill_box,
        ])
        cat_style_cmds.append(("LINEBELOW", (0, idx), (-1, idx), 0.5, BORDER_LIGHT))
        cat_style_cmds.append(("ALIGN", (4, idx), (4, idx), "RIGHT"))

    cat_tbl = Table(cat_rows, colWidths=[col_cat, col_num, col_num, col_num, col_score])
    cat_tbl.setStyle(TableStyle(cat_style_cmds))
    story.append(cat_tbl)
    story.append(Spacer(1, 6))

    if commute and commute.get("destination"):
        dest = commute["destination"]
        is_custom = bool(commute.get("is_custom_destination"))
        dist_km = commute.get("distance_crow_km")
        dist_txt = f" · ~{format_dec_tr(dist_km)} km kuş uçuşu" if dist_km is not None else ""
        city_part = f" ({html.escape(dest['city'])})" if dest.get("city") else ""
        gmaps_url = commute.get("google_maps_url") or ""
        reason_note = commute.get("reason_note") or (
            "Açık kaynak harita verilerinde anlık trafik yoğunluğu, saatlik yoğunluk "
            "değişimleri, belediye canlı sefer saatleri ve toplu taşıma aktarma süreleri "
            "bulunmadığı için tahmini süre üretilmez. Araç, toplu taşıma ve yürüyüş "
            "seçeneklerini güncel verilerle görmek için rotayı Google Haritalar'da açabilirsin."
        )

        story.append(_section_header_table("ULAŞIM &amp; ROTA", "Skora dahil değil", content_w, fonts))
        story.append(Spacer(1, 3))

        commute_items = [
            Paragraph(f"Hedef ({'Özel Hedef' if is_custom else 'Şehir Merkezi'})", st_kv_lbl),
            Paragraph(
                f'<font face="{fonts["serif_bold"]}">{html.escape(dest.get("name", ""))}</font>{city_part}{dist_txt}',
                st_kv_val,
            ),
        ]
        if gmaps_url:
            commute_items.append(
                Paragraph(
                    f'<a href="{html.escape(gmaps_url)}" color="#C84B31"><b>Google Haritalar\'da Canlı Rota ve Süreleri Gör »</b></a>',
                    st_sub,
                )
            )
        commute_items.append(Paragraph(html.escape(reason_note), st_sub))

        commute_box = Table([[commute_items]], colWidths=[content_w])
        commute_box.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), STONE_BG),
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_LIGHT),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
            ])
        )
        story.append(commute_box)
        story.append(Spacer(1, 6))

    if demographics and demographics.get("available"):
        dist = demographics.get("district")
        mah = demographics.get("neighborhood")
        age = demographics.get("age_groups") or {}
        prov = demographics.get("province_summary")

        if dist:
            story.append(
                _section_header_table(
                    f"DEMOGRAFİ &amp; NÜFUS ({html.escape(_tr_upper(dist['name']))}, {html.escape(_tr_upper(dist['province']))})",
                    "Skora dahil değil",
                    content_w,
                    fonts,
                )
            )
            story.append(Spacer(1, 3))

            if mah:
                mah_kind_suffix = "Köyü" if mah.get("kind") == "Köy" else "Mahallesi"
                mah_share = (
                    f" (İlçe payı: %{format_dec_tr(mah['share_of_district_pct'])})"
                    if mah.get("share_of_district_pct") is not None
                    else ""
                )
                mah_gender_txt = (
                    f"Kadın %{format_dec_tr(mah['female_pct'])} ({format_int_tr(mah['female'])}) · "
                    f"Erkek %{format_dec_tr(mah['male_pct'])} ({format_int_tr(mah['male'])})"
                    if mah.get("male") is not None and mah.get("female") is not None
                    and mah.get("female_pct") is not None and mah.get("male_pct") is not None
                    else "Cinsiyet kırılımı TÜİK'te ilçe/il düzeyinde yayımlanır."
                )
                left_col = [
                    Paragraph(f"{html.escape(mah['name'])} {mah_kind_suffix} (TÜİK {mah['year']})", st_kv_lbl),
                    Paragraph(f"<b>{format_int_tr(mah['total'])} kişi</b>{mah_share}", st_kv_val),
                    Paragraph(mah_gender_txt, st_sub),
                ]
            else:
                left_col = [
                    Paragraph("Mahalle / Köy Bilgisi", st_kv_lbl),
                    Paragraph("Bu nokta için mahalle adı eşleştirilemedi.", st_sub),
                ]

            dist_gender_line = (
                f"Kadın %{format_dec_tr(dist['female_pct'])} · Erkek %{format_dec_tr(dist['male_pct'])} "
                if dist.get("male_pct") is not None and dist.get("female_pct") is not None
                else ""
            )
            area_src = dist.get("area_source") or "HGM"
            dist_density_txt = (
                f" · {format_dec_tr(dist['density_per_km2'])} kişi/km²"
                if dist.get("density_per_km2") is not None
                else ""
            )
            dist_area_txt = (
                f"(Yüzölçümü: {format_int_tr(round(dist['area_km2']))} km² · {html.escape(area_src)})"
                if dist.get("area_km2") is not None
                else ""
            )
            right_col = [
                Paragraph(f"İlçe Toplamı &amp; Yoğunluk (TÜİK {dist['year']})", st_kv_lbl),
                Paragraph(f"<b>{format_int_tr(dist['total'])} kişi</b>{dist_density_txt}", st_kv_val),
                Paragraph(f"{dist_gender_line}{dist_area_txt}", st_sub),
            ]
            if prov:
                prov_parts = [f"{html.escape(prov['province'])} ili: {format_int_tr(prov['total'])} kişi"]
                if prov.get("median_age") is not None:
                    prov_parts.append(f"İl ortanca yaş: {format_dec_tr(prov['median_age'])}")
                if prov.get("avg_household_size") is not None:
                    prov_parts.append(f"Ort. hanehalkı: {format_dec_tr(prov['avg_household_size'], 2)} kişi")
                right_col.append(Paragraph(" · ".join(prov_parts), st_sub))

            spacer_w = 8
            col_w = (content_w - spacer_w) / 2.0
            two_col_tbl = Table([[left_col, "", right_col]], colWidths=[col_w, spacer_w, col_w])
            two_col_tbl.setStyle(
                TableStyle([
                    ("BACKGROUND", (0, 0), (0, 0), STONE_BG),
                    ("BACKGROUND", (2, 0), (2, 0), STONE_BG),
                    ("BOX", (0, 0), (0, 0), 0.75, BORDER_LIGHT),
                    ("BOX", (2, 0), (2, 0), 0.75, BORDER_LIGHT),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (0, 0), 7),
                    ("RIGHTPADDING", (0, 0), (0, 0), 7),
                    ("LEFTPADDING", (2, 0), (2, 0), 7),
                    ("RIGHTPADDING", (2, 0), (2, 0), 7),
                    ("LEFTPADDING", (1, 0), (1, 0), 0),
                    ("RIGHTPADDING", (1, 0), (1, 0), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ])
            )
            story.append(two_col_tbl)

            age_groups_list = age.get("groups") or []
            age_summary = " · ".join(
                f"{html.escape(g['label'])}: %{format_dec_tr(g['pct'])}"
                for g in age_groups_list
                if g.get("pct") is not None
            )
            if age_summary:
                age_title = f"{html.escape(age.get('scope_label') or dist['name'])} Yaş Dağılımı (TÜİK {age.get('year', '')})"
                story.append(Spacer(1, 4))
                age_tbl = Table(
                    [[Paragraph(f"<b>{age_title}:</b> {age_summary}", st_age)]],
                    colWidths=[content_w],
                )
                age_tbl.setStyle(
                    TableStyle([
                        ("BACKGROUND", (0, 0), (-1, -1), STONE_SOFT),
                        ("BOX", (0, 0), (-1, -1), 0.75, BORDER_LIGHT),
                        ("LEFTPADDING", (0, 0), (-1, -1), 7),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                    ])
                )
                story.append(age_tbl)
            story.append(Spacer(1, 6))

        elif prov:
            story.append(
                _section_header_table(
                    f"DEMOGRAFİ &amp; NÜFUS ({html.escape(_tr_upper(prov['province']))} İLİ)",
                    "Skora dahil değil",
                    content_w,
                    fonts,
                )
            )
            story.append(Spacer(1, 3))
            prov_share_txt = (
                f" (Türkiye payı: %{format_dec_tr(prov['share_of_turkey_pct'], 2)})"
                if prov.get("share_of_turkey_pct") is not None
                else ""
            )
            left_col = [
                Paragraph(f"İl Toplam Nüfusu (TÜİK {prov['year']})", st_kv_lbl),
                Paragraph(f"<b>{format_int_tr(prov['total'])} kişi</b>{prov_share_txt}", st_kv_val),
            ]
            if (
                prov.get("male") is not None
                and prov.get("female") is not None
                and prov.get("female_pct") is not None
                and prov.get("male_pct") is not None
            ):
                right_col = [
                    Paragraph(f"İl Cinsiyet Dağılımı (TÜİK {prov['year']})", st_kv_lbl),
                    Paragraph(
                        f"Kadın %{format_dec_tr(prov['female_pct'])} ({format_int_tr(prov['female'])}) · "
                        f"Erkek %{format_dec_tr(prov['male_pct'])} ({format_int_tr(prov['male'])})",
                        st_kv_val,
                    ),
                ]
            else:
                right_col = [Paragraph("", st_sub)]

            spacer_w = 8
            col_w = (content_w - spacer_w) / 2.0
            two_col_tbl = Table([[left_col, "", right_col]], colWidths=[col_w, spacer_w, col_w])
            two_col_tbl.setStyle(
                TableStyle([
                    ("BACKGROUND", (0, 0), (0, 0), STONE_BG),
                    ("BACKGROUND", (2, 0), (2, 0), STONE_BG),
                    ("BOX", (0, 0), (0, 0), 0.75, BORDER_LIGHT),
                    ("BOX", (2, 0), (2, 0), 0.75, BORDER_LIGHT),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (0, 0), 7),
                    ("RIGHTPADDING", (0, 0), (0, 0), 7),
                    ("LEFTPADDING", (2, 0), (2, 0), 7),
                    ("RIGHTPADDING", (2, 0), (2, 0), 7),
                    ("LEFTPADDING", (1, 0), (1, 0), 0),
                    ("RIGHTPADDING", (1, 0), (1, 0), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                ])
            )
            story.append(two_col_tbl)
            story.append(Spacer(1, 6))

    footer_tbl = Table(
        [[
            Paragraph(
                "<b>MahalleMetre</b> · Kaynaklar: OpenStreetMap (Türkiye) · TÜİK ADNKS · Harita Genel Müdürlüğü · Google Haritalar (canlı rota). "
                "Bu rapor açık harita ve kamu verilerinden bilgilendirme amacıyla üretilmiştir; kesin yer seçimi veya yatırım tavsiyesi niteliği taşımaz.",
                st_footer,
            )
        ]],
        colWidths=[content_w],
    )
    footer_tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), STONE_BG),
            ("LINEABOVE", (0, 0), (-1, 0), 1.0, BORDER_STRONG),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 4.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ])
    )
    story.append(footer_tbl)

    doc.build(story)
    return buf.getvalue()
