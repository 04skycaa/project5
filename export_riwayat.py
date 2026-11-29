"""
export_riwayat.py
=================
Modul khusus untuk ekspor data Riwayat Grading ke file Excel (.xlsx).
Menghasilkan laporan 2-sheet yang rapi, berwarna, dan ramah petani jamur kancing.

Struktur File Excel:
  Sheet 1 — "Ringkasan Hasil Panen"
    • Header utama laporan (judul, waktu ekspor, info total)
    • Tabel Ringkasan per 4 kategori/kotak + Total
    • Tabel Rincian 6 Kondisi AI
  Sheet 2 — "Detail Riwayat Sesi"
    • Tabel lengkap per-sesi dengan warna baris sesuai kategori
    • Freeze panes pada baris header

Skema Warna (sesuai UI Web):
  - Header Utama  : Dark Forest Green #1B4332 (teks putih)
  - Header Tabel  : Sage Green #52796F (teks putih)
  - Area Info/BG  : Warm Cream #FAF7F0 (teks gelap #1E293B)
  - Kotak 1 Sehat : Soft Mint  #DCFCE7 / #166534
  - Kotak 2 BB Aman: Soft Blue #E0F2FE / #075985
  - Kotak 3 BB Cacat: Lavender #F3E8FF / #6B21A8
  - Kotak 4 Reject : Soft Coral #FEE2E2 / #991B1B
"""

import io
from datetime import datetime, timezone, timedelta

try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False

# ─────────────────────────────────────────────────────────────────────────────
# KONSTANTA
# ─────────────────────────────────────────────────────────────────────────────

WIB = timezone(timedelta(hours=7))

DETAIL_KATEGORI_NAMES = [
    "Healthy",
    "Bacterial Blotch Tidak Cacat",
    "Bacterial Blotch Cacat",
    "Dry Bubble",
    "Cobweb Disease",
    "Wet Bubble",
]

SERVO_BY_CATEGORY = {
    "Healthy":                      "Kotak 1 — Jamur Sehat",
    "Bacterial Blotch Tidak Cacat": "Kotak 2 — BB Tidak Cacat",
    "Bacterial Blotch Cacat":       "Kotak 3 — BB Cacat",
    "Dry Bubble":                   "Kotak 4 — Tidak Layak",
    "Cobweb Disease":               "Kotak 4 — Tidak Layak",
    "Wet Bubble":                   "Kotak 4 — Tidak Layak",
}

# Terjemahan ramah petani (nama kategori → teks tampil)
KATEGORI_ID = {
    "Healthy":                      "Healthy — Sehat ✅",
    "Bacterial Blotch Tidak Cacat": "Bacterial Blotch Tidak Cacat — Bercak Bakteri Aman 🔵",
    "Bacterial Blotch Cacat":       "Bacterial Blotch Cacat — Bercak Bakteri Rusak 🟣",
    "Dry Bubble":                   "Dry Bubble — Busuk Kering 🔴",
    "Cobweb Disease":               "Cobweb Disease — Jamur Sarang Laba-laba 🔴",
    "Wet Bubble":                   "Wet Bubble — Busuk Basah 🔴",
}

# Palet warna tema
CLR = {
    "title_bg":    "1B4332",   # Dark Forest Green
    "title_fg":    "FFFFFF",
    "header_bg":   "52796F",   # Sage Green
    "header_fg":   "FFFFFF",
    "cream_bg":    "FAF7F0",   # Warm Cream
    "cream_fg":    "1E293B",
    "subtext":     "475569",
    "border":      "CBD5E1",
    # Kategori pastel
    "sehat_bg":    "DCFCE7",   "sehat_fg":    "166534",
    "bbsafe_bg":   "E0F2FE",   "bbsafe_fg":   "075985",
    "bbcacat_bg":  "F3E8FF",   "bbcacat_fg":  "6B21A8",
    "reject_bg":   "FEE2E2",   "reject_fg":   "991B1B",
    "total_bg":    "F1F5F9",   "total_fg":    "0F172A",
    "row_odd":     "FFFDF9",
    "row_even":    "FFFFFF",
}

# Peta kategori → (bg, fg)
KAT_COLOR = {
    "Healthy":                      (CLR["sehat_bg"],   CLR["sehat_fg"]),
    "Bacterial Blotch Tidak Cacat": (CLR["bbsafe_bg"],  CLR["bbsafe_fg"]),
    "Bacterial Blotch Cacat":       (CLR["bbcacat_bg"], CLR["bbcacat_fg"]),
    "Dry Bubble":                   (CLR["reject_bg"],  CLR["reject_fg"]),
    "Cobweb Disease":               (CLR["reject_bg"],  CLR["reject_fg"]),
    "Wet Bubble":                   (CLR["reject_bg"],  CLR["reject_fg"]),
}

# ─────────────────────────────────────────────────────────────────────────────
# HELPER STYLE
# ─────────────────────────────────────────────────────────────────────────────

def _fill(hex_color: str) -> PatternFill:
    return PatternFill("solid", fgColor=hex_color)


def _font(bold=False, color="1E293B", size=11, name="Calibri") -> Font:
    return Font(bold=bold, color=color, size=size, name=name)


def _align(h="left", v="center", wrap=False) -> Alignment:
    return Alignment(horizontal=h, vertical=v, wrap_text=wrap)


def _border(clr=None, style="thin") -> Border:
    clr = clr or CLR["border"]
    s = Side(style=style, color=clr)
    return Border(left=s, right=s, top=s, bottom=s)


def _border_thick() -> Border:
    t = Side(style="thin",   color=CLR["border"])
    m = Side(style="medium", color="334155")
    return Border(left=t, right=t, top=m, bottom=m)


def _write_cell(ws, row, col, value, bold=False, fg_color="1E293B",
                bg_color=None, h_align="left", size=11,
                border=None, wrap=False, number_format=None):
    """Helper: tulis 1 sel dengan styling lengkap."""
    c = ws.cell(row=row, column=col, value=value)
    c.font      = _font(bold=bold, color=fg_color, size=size)
    c.alignment = _align(h=h_align, wrap=wrap)
    c.border    = border or _border()
    if bg_color:
        c.fill = _fill(bg_color)
    if number_format:
        c.number_format = number_format
    return c


def _merge_write(ws, row, c1, c2, value, bold=False, fg_color="1E293B",
                 bg_color=None, h_align="center", size=11, border=None):
    """Helper: merge kolom c1:c2 lalu tulis nilai."""
    ws.merge_cells(start_row=row, start_column=c1, end_row=row, end_column=c2)
    c = ws.cell(row=row, column=c1, value=value)
    c.font      = _font(bold=bold, color=fg_color, size=size)
    c.alignment = _align(h=h_align)
    c.border    = border or _border()
    if bg_color:
        c.fill = _fill(bg_color)
    return c


def _auto_width(ws, min_w=None, max_w=50):
    """Auto-fit lebar kolom berdasarkan panjang konten."""
    min_w = min_w or {}
    for col in ws.columns:
        col_idx = col[0].column
        letter  = get_column_letter(col_idx)
        mx = min_w.get(col_idx, 10)
        for cell in col:
            if cell.value is None:
                continue
            val_len = len(str(cell.value))
            if val_len > mx:
                mx = val_len
        ws.column_dimensions[letter].width = min(mx + 3, max_w)

# ─────────────────────────────────────────────────────────────────────────────
# SHEET 1 — RINGKASAN HASIL PANEN
# ─────────────────────────────────────────────────────────────────────────────

def _build_sheet_ringkasan(ws, raw_data: list, now_wib: datetime):
    """Membangun Sheet 1: Ringkasan Hasil Panen."""

    # ── Hitung agregat ───────────────────────────────────────────────────────
    total_sesi   = len(raw_data)
    total_jamur  = sum(int(r.get("jumlah", 0) or 0) for r in raw_data)

    def jumlah_kat(*names):
        return sum(int(r.get("jumlah", 0) or 0) for r in raw_data if r.get("kategori") in names)

    sehat    = jumlah_kat("Healthy")
    bb_aman  = jumlah_kat("Bacterial Blotch Tidak Cacat")
    bb_cacat = jumlah_kat("Bacterial Blotch Cacat")
    reject   = jumlah_kat("Dry Bubble", "Cobweb Disease", "Wet Bubble")

    dry      = jumlah_kat("Dry Bubble")
    cobweb   = jumlah_kat("Cobweb Disease")
    wet      = jumlah_kat("Wet Bubble")

    def pct(n):
        return round(n / total_jamur * 100, 1) if total_jamur > 0 else 0.0

    # Lebar kolom sheet 1  [A, B, C, D, E, F]
    for idx, w in enumerate([6, 40, 14, 14, 14, 30], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
    NUM_COLS = 6

    # ════════════════════════════════════════════════════════════════════════
    # BAGIAN 1 — HEADER LAPORAN
    # ════════════════════════════════════════════════════════════════════════
    r = 1

    # Baris 1: Judul besar
    _merge_write(ws, r, 1, NUM_COLS,
                 "🍄  LAPORAN HASIL GRADING JAMUR KANCING",
                 bold=True, fg_color=CLR["title_fg"], bg_color=CLR["title_bg"],
                 size=16)
    ws.row_dimensions[r].height = 38
    r += 1

    # Baris 2: Sub-judul
    _merge_write(ws, r, 1, NUM_COLS,
                 "Sistem Grading Otomatis Berbasis AI  ·  Mushroom Grading System",
                 bold=False, fg_color=CLR["header_fg"], bg_color=CLR["header_bg"],
                 size=11)
    ws.row_dimensions[r].height = 22
    r += 1

    # Baris 3: Info waktu ekspor
    _merge_write(ws, r, 1, NUM_COLS,
                 f"Diekspor pada: {now_wib.strftime('%d %B %Y, %H:%M WIB')}     |"
                 f"     Total Jamur Diperiksa: {total_jamur:,}     |"
                 f"     Total Rekaman Sesi: {total_sesi}",
                 bold=False, fg_color=CLR["cream_fg"], bg_color=CLR["cream_bg"],
                 size=10)
    ws.row_dimensions[r].height = 18
    r += 1

    # Baris 4: spacer
    ws.row_dimensions[r].height = 10
    r += 1

    # ════════════════════════════════════════════════════════════════════════
    # BAGIAN 2 — RINGKASAN HASIL PANEN (4 Kotak)
    # ════════════════════════════════════════════════════════════════════════

    # Judul section
    _merge_write(ws, r, 1, NUM_COLS,
                 "📊  RINGKASAN HASIL PANEN — 4 KOTAK GRADING",
                 bold=True, fg_color=CLR["title_fg"], bg_color=CLR["title_bg"],
                 size=12)
    ws.row_dimensions[r].height = 26
    r += 1

    # Header tabel ringkasan
    summ_headers = ["No", "Kategori Kondisi Jamur", "Tujuan Kotak", "Jumlah (Butir)", "Persentase (%)", "Keterangan untuk Petani"]
    for ci, h in enumerate(summ_headers, start=1):
        _write_cell(ws, r, ci, h,
                    bold=True, fg_color=CLR["header_fg"], bg_color=CLR["header_bg"],
                    h_align="center", size=10, border=_border_thick())
    ws.row_dimensions[r].height = 24
    r += 1

    # Data ringkasan
    summ_rows = [
        (1, "✅  Healthy — Jamur Sehat",             "Kotak 1", sehat,    pct(sehat),    CLR["sehat_bg"],   CLR["sehat_fg"],   "Layak konsumsi premium, kualitas terbaik"),
        (2, "🔵  BB Tidak Cacat — Bercak Bakteri Aman","Kotak 2", bb_aman,  pct(bb_aman),  CLR["bbsafe_bg"],  CLR["bbsafe_fg"],  "Masih aman dikonsumsi, perlu disortir ringan"),
        (3, "🟣  BB Cacat — Bercak Bakteri Rusak",   "Kotak 3", bb_cacat, pct(bb_cacat), CLR["bbcacat_bg"], CLR["bbcacat_fg"], "Butuh penanganan khusus sebelum dijual"),
        (4, "🔴  Tidak Layak — Busuk / Berpenyakit", "Kotak 4", reject,   pct(reject),   CLR["reject_bg"],  CLR["reject_fg"],  "Tidak layak konsumsi, dibuang / diafkir"),
    ]
    for no, kat, kotak, jml, persen, bg, fg, ket in summ_rows:
        vals = [no, kat, kotak, jml, persen / 100, ket]
        aligns = ["center", "left", "center", "center", "center", "left"]
        nfmts  = [None, None, None, "#,##0", "0.0%", None]
        for ci, (val, aln, nfmt) in enumerate(zip(vals, aligns, nfmts), start=1):
            _write_cell(ws, r, ci, val,
                        bold=(ci == 2), fg_color=fg, bg_color=bg,
                        h_align=aln, size=10, number_format=nfmt)
        ws.row_dimensions[r].height = 22
        r += 1

    # Baris total
    tot_vals = ["", "TOTAL KESELURUHAN", "", total_jamur, 1.0, ""]
    tot_aligns = ["center", "left", "center", "center", "center", "left"]
    tot_nfmts  = [None, None, None, "#,##0", "0.0%", None]
    for ci, (val, aln, nfmt) in enumerate(zip(tot_vals, tot_aligns, tot_nfmts), start=1):
        _write_cell(ws, r, ci, val,
                    bold=True, fg_color=CLR["total_fg"], bg_color=CLR["total_bg"],
                    h_align=aln, size=10, border=_border_thick(),
                    number_format=nfmt)
    ws.row_dimensions[r].height = 22
    r += 1

    # Spacer
    ws.row_dimensions[r].height = 10
    r += 1

    # ════════════════════════════════════════════════════════════════════════
    # BAGIAN 3 — RINCIAN 6 KONDISI AI
    # ════════════════════════════════════════════════════════════════════════

    # Judul section
    _merge_write(ws, r, 1, NUM_COLS,
                 "🔬  RINCIAN 6 KATEGORI KONDISI JAMUR (Deteksi AI)",
                 bold=True, fg_color=CLR["title_fg"], bg_color=CLR["title_bg"],
                 size=12)
    ws.row_dimensions[r].height = 26
    r += 1

    # Header tabel 6 kategori
    kat6_headers = ["No", "Kategori Kondisi Jamur (AI)", "Terjemahan Bahasa Indonesia", "Target Kotak", "Jumlah (Butir)", "Persentase (%)"]
    for ci, h in enumerate(kat6_headers, start=1):
        _write_cell(ws, r, ci, h,
                    bold=True, fg_color=CLR["header_fg"], bg_color=CLR["header_bg"],
                    h_align="center", size=10, border=_border_thick(), wrap=True)
    ws.row_dimensions[r].height = 30
    r += 1

    # Data 6 kategori
    kat6_data = [
        ("Healthy",                      "Sehat (normal)",               "Kotak 1"),
        ("Bacterial Blotch Tidak Cacat", "Bercak Bakteri — Aman",        "Kotak 2"),
        ("Bacterial Blotch Cacat",       "Bercak Bakteri — Rusak",       "Kotak 3"),
        ("Dry Bubble",                   "Busuk Kering",                 "Kotak 4"),
        ("Cobweb Disease",               "Penyakit Sarang Laba-laba",    "Kotak 4"),
        ("Wet Bubble",                   "Busuk Basah",                  "Kotak 4"),
    ]
    kat6_total = 0
    for idx, (nama_en, nama_id, kotak) in enumerate(kat6_data, start=1):
        # hitung dari raw_data berdasarkan kategori
        jumlah_k = sum(int(rw.get("jumlah", 0) or 0)
                       for rw in raw_data if rw.get("kategori") == nama_en)
        kat6_total += jumlah_k
        pct_k = round(jumlah_k / total_jamur * 100, 1) if total_jamur > 0 else 0.0
        bg_k, fg_k = KAT_COLOR.get(nama_en, (CLR["row_odd"], CLR["cream_fg"]))

        row_bg = bg_k if idx % 2 == 1 else (bg_k + "CC")  # pakai warna kategori
        vals_k   = [idx, nama_en, nama_id, kotak, jumlah_k, pct_k / 100]
        aligns_k = ["center", "left", "left", "center", "center", "center"]
        nfmts_k  = [None, None, None, None, "#,##0", "0.0%"]
        for ci, (val, aln, nfmt) in enumerate(zip(vals_k, aligns_k, nfmts_k), start=1):
            _write_cell(ws, r, ci, val,
                        bold=False, fg_color=fg_k, bg_color=bg_k,
                        h_align=aln, size=10, number_format=nfmt)
        ws.row_dimensions[r].height = 20
        r += 1

    # Total 6 kategori
    kat6_pct_tot = round(kat6_total / total_jamur * 100, 1) if total_jamur > 0 else 0.0
    tot6_vals   = ["", "TOTAL", "", "", kat6_total, kat6_pct_tot / 100]
    tot6_aligns = ["center", "left", "left", "center", "center", "center"]
    tot6_nfmts  = [None, None, None, None, "#,##0", "0.0%"]
    for ci, (val, aln, nfmt) in enumerate(zip(tot6_vals, tot6_aligns, tot6_nfmts), start=1):
        _write_cell(ws, r, ci, val,
                    bold=True, fg_color=CLR["total_fg"], bg_color=CLR["total_bg"],
                    h_align=aln, size=10, border=_border_thick(),
                    number_format=nfmt)
    ws.row_dimensions[r].height = 22
    r += 1

    # Catatan kaki
    ws.row_dimensions[r].height = 8
    r += 1
    _merge_write(ws, r, 1, NUM_COLS,
                 "ℹ️  Kategori kondisi jamur dideteksi secara otomatis oleh model AI grading. "
                 "BB = Bacterial Blotch (Bercak Bakteri). "
                 "Jamur Kotak 1 & 2 = layak jual. Kotak 3 = sortir khusus. Kotak 4 = afkir.",
                 bold=False, fg_color=CLR["subtext"], bg_color=CLR["cream_bg"],
                 h_align="left", size=9)
    ws.row_dimensions[r].height = 18

    _auto_width(ws, min_w={1: 4, 2: 42, 3: 32, 4: 12, 5: 16, 6: 15}, max_w=50)


# ─────────────────────────────────────────────────────────────────────────────
# SHEET 2 — DETAIL RIWAYAT SESI
# ─────────────────────────────────────────────────────────────────────────────

def _build_sheet_detail(ws, raw_data: list, now_wib: datetime):
    """Membangun Sheet 2: Detail Riwayat per Sesi."""

    NUM_COLS = 7

    # Lebar kolom: No | Waktu Sesi | Tanggal | Sesi | Kategori Jamur | Jumlah | Tujuan Sortir
    for idx, w in enumerate([5, 14, 14, 10, 50, 14, 28], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w

    # ── Header ───────────────────────────────────────────────────────────────
    r = 1

    _merge_write(ws, r, 1, NUM_COLS,
                 "📋  DETAIL RIWAYAT GRADING PER SESI",
                 bold=True, fg_color=CLR["title_fg"], bg_color=CLR["title_bg"],
                 size=14)
    ws.row_dimensions[r].height = 32
    r += 1

    _merge_write(ws, r, 1, NUM_COLS,
                 f"Diekspor pada: {now_wib.strftime('%d %B %Y, %H:%M WIB')}     |"
                 f"     Total Rekaman: {len(raw_data)}",
                 bold=False, fg_color=CLR["cream_fg"], bg_color=CLR["cream_bg"],
                 size=10)
    ws.row_dimensions[r].height = 18
    r += 1

    ws.row_dimensions[r].height = 8
    r += 1

    # ── Header kolom ─────────────────────────────────────────────────────────
    headers = [
        "No", "Waktu Sesi", "Tanggal", "Sesi",
        "Kategori Jamur (Terjemahan AI)", "Jumlah Jamur", "Tujuan Sortir"
    ]
    aligns_h = ["center", "center", "center", "center", "left", "center", "left"]
    for ci, (h, aln) in enumerate(zip(headers, aligns_h), start=1):
        _write_cell(ws, r, ci, h,
                    bold=True, fg_color=CLR["header_fg"], bg_color=CLR["header_bg"],
                    h_align=aln, size=11, border=_border_thick(), wrap=True)
    ws.row_dimensions[r].height = 28
    ws.freeze_panes = f"A{r + 1}"
    r += 1

    # ── Baris data ───────────────────────────────────────────────────────────
    if not raw_data:
        _merge_write(ws, r, 1, NUM_COLS,
                     "Belum ada data grading yang tersimpan.",
                     bold=False, fg_color=CLR["subtext"], bg_color=CLR["cream_bg"],
                     h_align="center", size=11)
        ws.row_dimensions[r].height = 24
        return

    aligns_d = ["center", "center", "center", "center", "left", "center", "left"]

    for i, item in enumerate(raw_data, start=1):
        sesi_info = item.get("sesi") or {}
        nomor     = sesi_info.get("nomor_sesi")
        kategori  = str(item.get("kategori") or "—")
        jumlah    = int(item.get("jumlah", 0) or 0)

        # Waktu sesi dari waktu_mulai
        raw_start = sesi_info.get("waktu_mulai")
        waktu_str = "—"
        if raw_start:
            try:
                dt_s = datetime.fromisoformat(str(raw_start).replace("Z", "+00:00"))
                waktu_str = dt_s.astimezone(WIB).strftime("%H:%M WIB")
            except Exception:
                waktu_str = str(raw_start)[11:16] + " WIB"

        # Kategori dalam bahasa Indonesia
        kat_display = KATEGORI_ID.get(kategori, kategori)
        # Tujuan sortir
        servo = SERVO_BY_CATEGORY.get(kategori, "—")
        # Tanggal
        tanggal = sesi_info.get("tanggal") or "—"

        row_data = [
            i,
            waktu_str,
            tanggal,
            f"Sesi #{nomor}" if nomor else "—",
            kat_display,
            jumlah,
            servo,
        ]

        # Warna baris berdasarkan kategori
        bg, fg = KAT_COLOR.get(kategori,
                                (CLR["row_odd"] if i % 2 == 1 else CLR["row_even"],
                                 CLR["cream_fg"]))

        nfmts_d = [None, None, None, None, None, "#,##0", None]
        for ci, (val, aln, nfmt) in enumerate(zip(row_data, aligns_d, nfmts_d), start=1):
            _write_cell(ws, r, ci, val,
                        bold=False, fg_color=fg, bg_color=bg,
                        h_align=aln, size=10, number_format=nfmt)
        ws.row_dimensions[r].height = 20
        r += 1

    # Baris total
    total_j = sum(int(rw.get("jumlah", 0) or 0) for rw in raw_data)
    tot_row = ["", "TOTAL", "", "", f"{len(raw_data)} rekaman sesi", total_j, ""]
    tot_a   = ["center", "center", "center", "center", "left", "center", "left"]
    for ci, (val, aln) in enumerate(zip(tot_row, tot_a), start=1):
        nfmt = "#,##0" if ci == 6 else None
        _write_cell(ws, r, ci, val,
                    bold=True, fg_color=CLR["total_fg"], bg_color=CLR["total_bg"],
                    h_align=aln, size=10, border=_border_thick(),
                    number_format=nfmt)
    ws.row_dimensions[r].height = 22


# ─────────────────────────────────────────────────────────────────────────────
# FUNGSI UTAMA — Dipanggil dari app.py
# ─────────────────────────────────────────────────────────────────────────────

def build_excel_riwayat(raw_data: list) -> bytes:
    """
    Membangun file Excel (.xlsx) riwayat grading.

    Parameters
    ----------
    raw_data : list
        Data mentah dari fetch_latest_inspections() di app.py.

    Returns
    -------
    bytes
        Konten file .xlsx siap dikirim sebagai HTTP response.

    Raises
    ------
    RuntimeError
        Jika openpyxl tidak tersedia.
    """
    if not OPENPYXL_AVAILABLE:
        raise RuntimeError("openpyxl tidak terinstal. Jalankan: pip install openpyxl")

    now_wib = datetime.now(WIB)
    wb = openpyxl.Workbook()

    # ── Sheet 1: Ringkasan Hasil Panen ───────────────────────────────────────
    ws1 = wb.active
    ws1.title = "Ringkasan Hasil Panen"
    _build_sheet_ringkasan(ws1, raw_data or [], now_wib)

    # ── Sheet 2: Detail Riwayat Sesi ─────────────────────────────────────────
    ws2 = wb.create_sheet(title="Detail Riwayat Sesi")
    _build_sheet_detail(ws2, raw_data or [], now_wib)

    # ── Simpan ke buffer ─────────────────────────────────────────────────────
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()
