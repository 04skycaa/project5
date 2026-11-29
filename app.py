import os
import io
import secrets
from datetime import datetime, timezone, timedelta
from flask import Flask, render_template, jsonify, request, Response
from endpoint.model import (
    DETAIL_KATEGORI_NAMES,
    WIB,
    _session_lock,
    get_current_wib_date_str,
    get_supabase,
    model_api,
)
from services.rekomendasi import (
    SesiTidakValid,
    build_stats,
    generate_recommendation,
    get_session_counts,
)
from services.auth import auth
from mqtt_bridge import start_mqtt, data_terbaru
start_mqtt()
from export_riwayat import build_excel_riwayat, OPENPYXL_AVAILABLE as RIWAYAT_EXCEL_OK


try:
    import openpyxl
    from openpyxl.styles import (
        Font, PatternFill, Alignment, Border, Side
    )
    from openpyxl.utils import get_column_letter
    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False

app = Flask(__name__)
# Tanpa SECRET_KEY di .env dipakai kunci acak (harus login ulang setiap server restart)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY') or secrets.token_hex(32)
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=7)
app.config['MODEL_API_URL'] = os.getenv(
    'MODEL_API_URL',
    'http://127.0.0.1:5001/predict'
)
app.register_blueprint(model_api)
app.register_blueprint(auth)


def get_active_session():
    """Mengambil sesi yang sedang aktif (waktu_selesai IS NULL)."""
    client = get_supabase()
    if client is None:
        return None

    try:
        response = client.table("sesi") \
            .select("id, tanggal, nomor_sesi, waktu_mulai, waktu_selesai") \
            .is_("waktu_selesai", "null") \
            .order("waktu_mulai", desc=True) \
            .limit(1) \
            .execute()
        return response.data[0] if response.data else None
    except Exception as e:
        print(f"[ERROR] Gagal mengambil sesi aktif: {e}")
        return None


def start_new_session():
    """Menutup sesi lama lalu membuat sesi baru untuk tanggal WIB saat ini."""
    with _session_lock:
        client = get_supabase()
        if client is None:
            return None

        today_str = get_current_wib_date_str()
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            client.table("sesi") \
                .update({"waktu_selesai": now_iso}) \
                .is_("waktu_selesai", "null") \
                .execute()

            existing_today = client.table("sesi") \
                .select("nomor_sesi") \
                .eq("tanggal", today_str) \
                .order("nomor_sesi", desc=True) \
                .limit(1) \
                .execute()
            next_number = 1
            if existing_today.data:
                next_number = int(existing_today.data[0].get("nomor_sesi", 0)) + 1

            response = client.table("sesi").insert({
                "tanggal": today_str,
                "nomor_sesi": next_number,
                "waktu_mulai": now_iso,
                "waktu_selesai": None,
            }).execute()
            return response.data[0] if response.data else None
        except Exception as e:
            print(f"[ERROR] Gagal membuat sesi baru: {e}")
            return None


def stop_active_session(target_sesi_id: str = None):
    """Menghentikan sesi aktif, hanya sesi tujuan jika ID diberikan."""
    with _session_lock:
        client = get_supabase()
        if client is None:
            return None

        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            query = client.table("sesi").update({"waktu_selesai": now_iso})
            if target_sesi_id:
                query = query.eq("id", target_sesi_id).is_("waktu_selesai", "null")
            else:
                query = query.is_("waktu_selesai", "null")
            response = query.select(
                "id, tanggal, nomor_sesi, waktu_mulai, waktu_selesai"
            ).execute()
            if response.data:
                return response.data[0]
            print("[ERROR] Tidak ada sesi aktif yang berhasil dihentikan.")
            return None
        except Exception as e:
            print(f"[ERROR] Gagal menghentikan sesi: {e}")
            return None


def fetch_latest_inspections(limit: int = 100, dari: str = None, sampai: str = None):
    """Mengambil riwayat inspeksi dari relasi sesi dan detail_kategori."""
    client = get_supabase()
    if client is None:
        return []

    try:
        query = client.table("sesi") \
            .select(
                "id, tanggal, nomor_sesi, waktu_mulai, waktu_selesai, "
                "inspeksi(sesi_id, kategori_id, jumlah, detail_kategori(id, nama_kategori))"
            )
        if dari:
            query = query.gte("tanggal", dari)
        if sampai:
            query = query.lte("tanggal", sampai)
        response = query.order("tanggal", desc=True) \
            .order("nomor_sesi", desc=True) \
            .limit(limit) \
            .execute()

        flattened = []
        for session in response.data or []:
            for item in session.get("inspeksi") or []:
                category = item.get("detail_kategori") or {}
                category_name = category.get("nama_kategori", "Healthy")
                flattened.append({
                    "id": f"{session['id'][:8]}-{item['kategori_id'][:4]}",
                    "full_id": f"{session['id']}:{item['kategori_id']}",
                    "sesi_id": session["id"],
                    "kategori_id": item["kategori_id"],
                    "kategori": category_name,
                    "grade": category_name,
                    "jumlah": item.get("jumlah", 1),
                    "sesi": session,
                })
        return flattened
    except Exception as e:
        print(f"[ERROR] Gagal mengambil data inspeksi: {e}")
        return []


def calculate_database_stats():
    """Menghitung statistik agregat dari tabel inspeksi dan sesi."""
    client = get_supabase()
    if client is None:
        return _empty_stats()

    try:
        inspection_response = client.table("inspeksi") \
            .select("sesi_id, kategori_id, jumlah, detail_kategori(nama_kategori)") \
            .execute()
        rows = inspection_response.data or []
        session_response = client.table("sesi").select("id").execute()
        total_sessions = len(session_response.data or [])
    except Exception as e:
        print(f"[ERROR] Gagal menghitung statistik database: {e}")
        return _empty_stats()

    total = sum(int(row.get("jumlah", 0) or 0) for row in rows)
    if total == 0:
        stats = _empty_stats()
        stats["total_sesi"] = total_sessions
        return stats

    healthy = bb_defect = bb_safe = reject = 0
    kat6 = {name: 0 for name in DETAIL_KATEGORI_NAMES}
    for row in rows:
        category = row.get("detail_kategori") or {}
        category_name = category.get("nama_kategori", "").strip()
        quantity = int(row.get("jumlah", 0) or 0)
        if category_name in kat6:
            kat6[category_name] += quantity
        if category_name == "Healthy":
            healthy += quantity
        elif category_name == "Bacterial Blotch Tidak Cacat":
            bb_safe += quantity
        elif category_name == "Bacterial Blotch Cacat":
            bb_defect += quantity
        elif category_name in ("Dry Bubble", "Cobweb Disease", "Wet Bubble"):
            reject += quantity

    healthy_pct = round(healthy / total * 100, 1)
    bb_defect_pct = round(bb_defect / total * 100, 1)
    bb_safe_pct = round(bb_safe / total * 100, 1)
    reject_pct = round(reject / total * 100, 1)
    return {
        "total_jamur": total,
        "jamur_sehat": healthy,
        "bb_total": bb_defect + bb_safe,
        "bb_cacat": bb_defect,
        "bb_tidak_cacat": bb_safe,
        "tidak_layak": reject,
        "total_sesi": total_sessions,
        "keberhasilan_rate": round((healthy + bb_safe) / total * 100, 1),
        "rata_rata_hari": round(total / max(1, total_sessions), 1),
        "reject_rate": reject_pct,
        "kat6": kat6,
        "kat6_pct": {name: round(val / total * 100, 1) for name, val in kat6.items()},
        "percentages": {
            "sehat": healthy_pct,
            "bb_cacat": bb_defect_pct,
            "bb_tidak_cacat": bb_safe_pct,
            "tidak_layak": reject_pct,
        },
        "is_empty": False,
        "rows": rows,
    }


def _empty_stats():
    return {
        "total_jamur": 0,
        "jamur_sehat": 0,
        "bb_total": 0,
        "bb_cacat": 0,
        "bb_tidak_cacat": 0,
        "tidak_layak": 0,
        "total_sesi": 0,
        "keberhasilan_rate": 0.0,
        "rata_rata_hari": 0.0,
        "reject_rate": 0.0,
        "kat6": {name: 0 for name in DETAIL_KATEGORI_NAMES},
        "kat6_pct": {name: 0.0 for name in DETAIL_KATEGORI_NAMES},
        "percentages": {
            "sehat": 0.0,
            "bb_cacat": 0.0,
            "bb_tidak_cacat": 0.0,
            "tidak_layak": 0.0,
        },
        "is_empty": True,
        "rows": [],
    }


def fetch_laporan_stats(dari_str: str = "", sampai_str: str = "") -> dict:
    """Mengambil statistik laporan Supabase untuk rentang tanggal tertentu."""
    client = get_supabase()
    grade_colors = {
        "sehat": "#4ADE80",
        "bb_tidak_cacat": "#3B82F6",
        "bb_cacat": "#7C3AED",
        "tidak_layak": "#EF4444",
    }
    category_colors = {
        "Healthy": "#4ADE80",
        "Bacterial Blotch Tidak Cacat": "#3B82F6",
        "Bacterial Blotch Cacat": "#7C3AED",
        "Dry Bubble": "#F59E0B",
        "Cobweb Disease": "#EC4899",
        "Wet Bubble": "#EF4444",
    }
    empty = {
        "dari": dari_str or "",
        "sampai": sampai_str or "",
        "total_jamur": 0,
        "total_sesi": 0,
        "sehat": 0,
        "bb_tidak_cacat": 0,
        "bb_cacat": 0,
        "tidak_layak": 0,
        "kat6": {name: 0 for name in DETAIL_KATEGORI_NAMES},
        "keberhasilan_rate": 0.0,
        "reject_rate": 0.0,
        "percentages": {
            "sehat": 0.0,
            "bb_tidak_cacat": 0.0,
            "bb_cacat": 0.0,
            "tidak_layak": 0.0,
        },
        "kat6_pct": {name: 0.0 for name in DETAIL_KATEGORI_NAMES},
        "per_hari": [],
        "grade_colors": grade_colors,
        "kat6_colors": category_colors,
        "is_empty": True,
    }
    if client is None:
        return empty

    try:
        query = client.table("sesi") \
            .select(
                "id, tanggal, nomor_sesi, waktu_mulai, waktu_selesai, "
                "inspeksi(sesi_id, kategori_id, jumlah, detail_kategori(id, nama_kategori))"
            )
        if dari_str and str(dari_str).strip():
            query = query.gte("tanggal", dari_str.strip())
        if sampai_str and str(sampai_str).strip():
            query = query.lte("tanggal", sampai_str.strip())
        response = query.order("tanggal", desc=False) \
            .order("nomor_sesi", desc=False) \
            .execute()
        sessions = response.data or []
    except Exception as e:
        print(f"[ERROR] fetch_laporan_stats: {e}")
        return empty

    if not sessions:
        return {**empty, "dari": dari_str or "", "sampai": sampai_str or ""}

    total_mushrooms = 0
    healthy = bb_safe = bb_defect = reject = 0
    categories = {name: 0 for name in DETAIL_KATEGORI_NAMES}
    days = {}
    for session in sessions:
        date_str = session.get("tanggal") or ""
        if date_str not in days:
            days[date_str] = {
                "tanggal": date_str,
                "tanggal_fmt": "/".join(reversed(date_str.split("-"))) if "-" in date_str else date_str,
                "sehat": 0,
                "bb_tidak_cacat": 0,
                "bb_cacat": 0,
                "tidak_layak": 0,
                "total": 0,
            }

        for item in session.get("inspeksi") or []:
            quantity = int(item.get("jumlah", 0) or 0)
            if quantity <= 0:
                continue
            category = item.get("detail_kategori") or {}
            name = category.get("nama_kategori")
            if name not in DETAIL_KATEGORI_NAMES:
                continue

            if name == "Healthy":
                grade = "sehat"
                healthy += quantity
            elif name == "Bacterial Blotch Tidak Cacat":
                grade = "bb_tidak_cacat"
                bb_safe += quantity
            elif name == "Bacterial Blotch Cacat":
                grade = "bb_cacat"
                bb_defect += quantity
            else:
                grade = "tidak_layak"
                reject += quantity
            total_mushrooms += quantity
            categories[name] += quantity
            days[date_str]["total"] += quantity
            days[date_str][grade] += quantity

    total_sessions = len(sessions)
    if total_mushrooms == 0:
        return {
            **empty,
            "dari": dari_str,
            "sampai": sampai_str,
            "total_sesi": total_sessions,
        }

    def percentage(value):
        return round(value / total_mushrooms * 100, 1)

    return {
        "dari": dari_str,
        "sampai": sampai_str,
        "total_jamur": total_mushrooms,
        "total_sesi": total_sessions,
        "sehat": healthy,
        "bb_tidak_cacat": bb_safe,
        "bb_cacat": bb_defect,
        "tidak_layak": reject,
        "kat6": categories,
        "keberhasilan_rate": round((healthy + bb_safe) / total_mushrooms * 100, 1),
        "reject_rate": percentage(reject),
        "percentages": {
            "sehat": percentage(healthy),
            "bb_tidak_cacat": percentage(bb_safe),
            "bb_cacat": percentage(bb_defect),
            "tidak_layak": percentage(reject),
        },
        "kat6_pct": {name: percentage(value) for name, value in categories.items()},
        "per_hari": list(days.values()),
        "grade_colors": grade_colors,
        "kat6_colors": category_colors,
        "is_empty": False,
    }


def fetch_history_by_days():
    """Mengambil riwayat sesi inspeksi, dikelompokkan berdasarkan hari."""
    client = get_supabase()
    if client is None:
        return []

    try:
        response = client.table("sesi") \
            .select(
                "id, tanggal, nomor_sesi, waktu_mulai, waktu_selesai, "
                "inspeksi(sesi_id, kategori_id, jumlah, detail_kategori(id, nama_kategori))"
            ) \
            .order("tanggal", desc=True) \
            .order("nomor_sesi", desc=True) \
            .execute()
        sessions = response.data or []
    except Exception as e:
        print(f"[ERROR] Gagal mengambil riwayat sesi: {e}")
        return []

    category_colors = {
        "Healthy": "#4ADE80",
        "Bacterial Blotch Tidak Cacat": "#3B82F6",
        "Bacterial Blotch Cacat": "#7C3AED",
        "Dry Bubble": "#F59E0B",
        "Cobweb Disease": "#EC4899",
        "Wet Bubble": "#EF4444",
    }
    category_badges = {
        "Healthy": "healthy",
        "Bacterial Blotch Tidak Cacat": "bb-safe",
        "Bacterial Blotch Cacat": "bb-defect",
        "Dry Bubble": "unfit",
        "Cobweb Disease": "unfit",
        "Wet Bubble": "unfit",
    }
    category_statuses = {
        "Healthy": "Normal",
        "Bacterial Blotch Tidak Cacat": "Toleransi",
        "Bacterial Blotch Cacat": "Cacat",
        "Dry Bubble": "Reject",
        "Cobweb Disease": "Reject",
        "Wet Bubble": "Reject",
    }
    days = {}
    for session in sessions:
        date_str = session.get("tanggal") or "-"
        date_parts = date_str.split("-")
        date_formatted = (
            f"{date_parts[2]}/{date_parts[1]}/{date_parts[0]}"
            if len(date_parts) == 3 else date_str
        )
        if date_formatted not in days:
            days[date_formatted] = {
                "date": date_formatted,
                "raw_date": date_str,
                "total_jamur": 0,
                "total_sesi": 0,
                "sehat": 0,
                "bb_safe": 0,
                "bb_defect": 0,
                "reject": 0,
                "sessions_list": [],
            }

        day = days[date_formatted]
        day["total_sesi"] += 1
        start_raw = session.get("waktu_mulai")
        end_raw = session.get("waktu_selesai")
        start_time = "-"
        end_time = "Sedang Berjalan"
        if start_raw:
            try:
                start_time = datetime.fromisoformat(
                    str(start_raw).replace("Z", "+00:00")
                ).astimezone(WIB).strftime("%H:%M:%S")
            except Exception:
                start_time = str(start_raw)[11:19]
        if end_raw:
            try:
                end_time = datetime.fromisoformat(
                    str(end_raw).replace("Z", "+00:00")
                ).astimezone(WIB).strftime("%H:%M:%S")
            except Exception:
                end_time = str(end_raw)[11:19]
        time_range = f"{start_time} - {end_time} WIB" if start_time != "-" else "-"

        inspection_items = session.get("inspeksi") or []
        session_total = sum(int(item.get("jumlah", 0) or 0) for item in inspection_items)
        category_counts = {name: 0 for name in DETAIL_KATEGORI_NAMES}
        for item in inspection_items:
            category = item.get("detail_kategori") or {}
            name = category.get("nama_kategori")
            if name in category_counts:
                category_counts[name] += int(item.get("jumlah", 0) or 0)

        day["total_jamur"] += session_total
        day["sehat"] += category_counts["Healthy"]
        day["bb_safe"] += category_counts["Bacterial Blotch Tidak Cacat"]
        day["bb_defect"] += category_counts["Bacterial Blotch Cacat"]
        day["reject"] += sum(
            category_counts[name] for name in ("Dry Bubble", "Cobweb Disease", "Wet Bubble")
        )
        category_rows = []
        for name in DETAIL_KATEGORI_NAMES:
            quantity = category_counts[name]
            category_rows.append({
                "nama": name,
                "jumlah": quantity,
                "persen": round(quantity / session_total * 100, 1) if session_total > 0 else 0.0,
                "badge": category_badges[name],
                "status": category_statuses[name],
                "warna": category_colors[name],
            })

        number = session.get("nomor_sesi", 1)
        day["sessions_list"].append({
            "id": session.get("id"),
            "session_label": f"Sesi #{number}",
            "nomor_sesi": number,
            "tanggal": date_formatted,
            "waktu_mulai": start_time,
            "waktu_selesai": end_time,
            "rentang_sesi": time_range,
            "total_jamur": session_total,
            "sehat": category_counts["Healthy"],
            "bb_safe": category_counts["Bacterial Blotch Tidak Cacat"],
            "bb_defect": category_counts["Bacterial Blotch Cacat"],
            "reject": sum(
                category_counts[name] for name in ("Dry Bubble", "Cobweb Disease", "Wet Bubble")
            ),
            "kategori_counts": category_counts,
            "kategori_rows": category_rows,
            "chart_labels": DETAIL_KATEGORI_NAMES,
            "chart_values": [category_counts[name] for name in DETAIL_KATEGORI_NAMES],
            "chart_colors": [category_colors[name] for name in DETAIL_KATEGORI_NAMES],
        })
    return list(days.values())


def format_inspections(raw_rows):
    """Konversi format data dari Supabase (tabel inspeksi & sesi) ke format yang dibutuhkan template."""
    if not raw_rows:
        return []

    WIB = timezone(timedelta(hours=7))
    formatted = []

    for r in raw_rows:
        raw_kat = str(r.get('kategori') or r.get('grade') or '').lower().strip()

        badge = 'healthy'
        status = 'Normal'
        display_category = 'Sehat'
        default_servo = 'Kotak 1: Jamur Sehat'
        default_ai = 'Healthy'

        if 'bb_not_defective' in raw_kat or 'bb - tidak cacat' in raw_kat or 'bb_tidak_cacat' in raw_kat or 'tidak cacat' in raw_kat:
            badge = 'bb-safe'
            status = 'Toleransi'
            display_category = 'BB - Tidak Cacat'
            default_servo = 'Kotak 2: BB Tidak Cacat'
            default_ai = 'Bacterial_Blotch'
        elif 'bb_defective' in raw_kat or 'bb - cacat' in raw_kat or 'bb_cacat' in raw_kat or ('cacat' in raw_kat and 'tidak' not in raw_kat):
            badge = 'bb-defect'
            status = 'Cacat'
            display_category = 'BB - Cacat'
            default_servo = 'Kotak 3: BB Cacat'
            default_ai = 'Bacterial_Blotch'
        elif any(key in raw_kat for key in (
            'not_consumable', 'tidak layak', 'tidak_layak', 'unfit',
            'dry bubble', 'dry_bubble', 'wet bubble', 'wet_bubble', 'cobweb'
        )):
            badge = 'unfit'
            status = 'Reject'
            display_category = 'Tidak Layak Konsumsi'
            default_servo = 'Kotak 4: Jamur Tidak Layak'
            default_ai = 'Penyakit/Cacat Berat'
        elif 'healthy' in raw_kat or 'sehat' in raw_kat:
            badge = 'healthy'
            status = 'Normal'
            display_category = 'Sehat'
            default_servo = 'Kotak 1: Jamur Sehat'
            default_ai = 'Healthy'

        raw_servo = r.get('servo_target')
        if not raw_servo or raw_servo == '-':
            display_servo = default_servo
        else:
            servo_map = {
                'SERVO_SEHAT': 'Kotak 1: Jamur Sehat',
                'SERVO_BB_TIDAK_CACAT': 'Kotak 2: BB Tidak Cacat',
                'SERVO_BB_CACAT': 'Kotak 3: BB Cacat',
                'SERVO_TIDAK_LAYAK': 'Kotak 4: Jamur Tidak Layak'
            }
            display_servo = servo_map.get(raw_servo, raw_servo)

        # Ambil data sesi (relasi dengan public.sesi)
        sesi_data = r.get('sesi')
        if isinstance(sesi_data, list) and len(sesi_data) > 0:
            sesi_data = sesi_data[0]
        elif not isinstance(sesi_data, dict):
            sesi_data = {}

        nomor_sesi = sesi_data.get('nomor_sesi')
        sesi_label = f"Sesi #{nomor_sesi}" if nomor_sesi else "-"

        raw_time = sesi_data.get('waktu_mulai') or r.get('inspected_at') or r.get('created_at')
        time_str = '-'
        date_str = sesi_data.get('tanggal') or '-'
        if raw_time:
            try:
                dt = datetime.fromisoformat(str(raw_time).replace('Z', '+00:00'))
                dt_wib = dt.astimezone(WIB)
                time_str = dt_wib.strftime('%H:%M:%S')
                if date_str == '-':
                    date_str = dt_wib.strftime('%d/%m/%Y')
            except Exception:
                time_str = str(raw_time)[11:19] or str(raw_time)[:10]

        # Waktu mulai dan waktu selesai sesi (jam berapa sampai jam berapa)
        raw_start = sesi_data.get('waktu_mulai')
        raw_end = sesi_data.get('waktu_selesai')
        waktu_mulai_str = '-'
        waktu_selesai_str = 'Sedang Berjalan'
        if raw_start:
            try:
                dt_s = datetime.fromisoformat(str(raw_start).replace('Z', '+00:00')).astimezone(WIB)
                waktu_mulai_str = dt_s.strftime('%H:%M:%S')
            except Exception:
                waktu_mulai_str = str(raw_start)[11:19] or str(raw_start)[:10]
        if raw_end:
            try:
                dt_e = datetime.fromisoformat(str(raw_end).replace('Z', '+00:00')).astimezone(WIB)
                waktu_selesai_str = dt_e.strftime('%H:%M:%S')
            except Exception:
                waktu_selesai_str = str(raw_end)[11:19] or str(raw_end)[:10]

        rentang_sesi = f"{waktu_mulai_str} - {waktu_selesai_str} WIB" if waktu_mulai_str != '-' else "-"

        raw_confidence = r.get('confidence')
        conf_val = None
        if raw_confidence is not None:
            conf_val = float(raw_confidence)
            if 0.0 <= conf_val <= 1.0:
                conf_val = round(conf_val * 100.0, 1)
            else:
                conf_val = round(conf_val, 1)

        ai_class = r.get('ai_class') or default_ai

        formatted.append({
            'id': str(r.get('id', ''))[:8],
            'full_id': str(r.get('id', '')),
            'image': r.get('image_path') or '',
            'category': display_category,
            'nama_kategori': r.get('kategori') or display_category,
            'jumlah': int(r.get('jumlah', 0) or 0),
            'category_badge': badge,
            'ai_class': ai_class,
            'confidence': conf_val,
            'time': time_str,
            'date': date_str,
            'waktu_mulai': waktu_mulai_str,
            'waktu_selesai': waktu_selesai_str,
            'rentang_sesi': rentang_sesi,
            'servo_target': display_servo,
            'status': status,
            'nomor_sesi': nomor_sesi,
            'sesi_label': sesi_label
        })
    return formatted


def get_current_inspections(limit=100):
    """Mengambil data riil dari Supabase tanpa data palsu."""
    supabase_data = fetch_latest_inspections(limit=limit)
    return format_inspections(supabase_data)


def group_inspections_by_day(formatted_list):
    """
    Mengelompokkan data riwayat inspeksi secara hierarkis:
    Hari (Tanggal) -> Sesi (Nomor Sesi) -> Daftar Jamur (Kategori)
    """
    days_dict = {}
    for item in formatted_list or []:
        date_key = item.get('date') or 'Hari Ini'
        if date_key not in days_dict:
            days_dict[date_key] = {
                'date': date_key,
                'total_jamur': 0,
                'sehat': 0,
                'bb_safe': 0,
                'bb_defect': 0,
                'reject': 0,
                'sessions': {}
            }
        day_entry = days_dict[date_key]
        day_entry['total_jamur'] += 1
        badge = item.get('category_badge', '')
        if badge == 'healthy':
            day_entry['sehat'] += 1
        elif badge == 'bb-safe':
            day_entry['bb_safe'] += 1
        elif badge == 'bb-defect':
            day_entry['bb_defect'] += 1
        else:
            day_entry['reject'] += 1

        session_num = item.get('nomor_sesi') or 1
        session_key = f"Sesi #{session_num}"
        if session_key not in day_entry['sessions']:
            day_entry['sessions'][session_key] = {
                'session_label': session_key,
                'nomor_sesi': session_num,
                'total_jamur': 0,
                'sehat': 0,
                'bb_safe': 0,
                'bb_defect': 0,
                'reject': 0,
                'waktu_mulai': item.get('waktu_mulai', '-'),
                'waktu_selesai': item.get('waktu_selesai', '-'),
                'rentang_sesi': item.get('rentang_sesi', '-'),
                'start_time': item.get('time', '-'),
                'mushrooms': []
            }
        sess_entry = day_entry['sessions'][session_key]
        sess_entry['total_jamur'] += 1
        if badge == 'healthy':
            sess_entry['sehat'] += 1
        elif badge == 'bb-safe':
            sess_entry['bb_safe'] += 1
        elif badge == 'bb-defect':
            sess_entry['bb_defect'] += 1
        else:
            sess_entry['reject'] += 1
        sess_entry['mushrooms'].append(item)

    result = []
    for date_key, day_data in days_dict.items():
        sess_list = list(day_data['sessions'].values())
        sess_list.sort(key=lambda s: s['nomor_sesi'], reverse=True)
        day_data['sessions_list'] = sess_list
        day_data['total_sesi'] = len(sess_list)
        result.append(day_data)
    return result


def get_live_stats():
    """Mengambil statistik riil dari database Supabase tanpa data dummy."""
    stats = calculate_database_stats()
    return stats


@app.route('/')
def dashboard():
    inspections = get_current_inspections(10)[:10]
    stats = get_live_stats()
    stats["per_hari"] = fetch_laporan_stats().get("per_hari", [])
    return render_template('dashboard.html', active_page='dashboard', inspections=inspections, stats=stats)


@app.route('/proses')
def proses_grading():
    inspections = get_current_inspections(10)
    stats = get_live_stats()
    return render_template('proses_grading.html', active_page='proses', inspections=inspections, stats=stats)


@app.route('/monitoring')
def monitoring():
    return render_template('monitoring.html', active_page='monitoring')


@app.route('/riwayat')
def riwayat_grading():
    grouped_history = fetch_history_by_days()
    stats = get_live_stats()
    return render_template(
        'riwayat.html',
        active_page='riwayat',
        grouped_history=grouped_history,
        stats=stats
    )


@app.route('/laporan')
def laporan():
    today = datetime.now(WIB).date()

    periode = request.args.get('periode', 'semua')
    dari_str = request.args.get('dari', '')
    sampai_str = request.args.get('sampai', '')

    if periode == 'hari' and not dari_str:
        dari_str = today.isoformat()
        sampai_str = today.isoformat()
    elif periode == 'minggu' and not dari_str:
        d7 = today - timedelta(days=6)
        dari_str = d7.isoformat()
        sampai_str = today.isoformat()
    elif periode == 'bulan' and not dari_str:
        dari_str = today.replace(day=1).isoformat()
        sampai_str = today.isoformat()
    elif periode == 'tahun' and not dari_str:
        dari_str = f"{today.year}-01-01"
        sampai_str = today.isoformat()

    stats = fetch_laporan_stats(dari_str, sampai_str)

    # Prefill tanggal untuk input jika periode semua dan ada data
    display_dari = dari_str
    display_sampai = sampai_str
    if not display_dari and stats.get('per_hari'):
        display_dari = stats['per_hari'][0].get('tanggal', '')
        display_sampai = stats['per_hari'][-1].get('tanggal', '')

    return render_template(
        'laporan.html',
        active_page='laporan',
        stats=stats,
        dari=display_dari,
        sampai=display_sampai,
        periode=periode
    )


@app.route('/api/laporan-stats')
def api_laporan_stats():
    """API JSON untuk update laporan tanpa reload halaman."""
    dari_str = request.args.get('dari', '').strip()
    sampai_str = request.args.get('sampai', '').strip()
    return jsonify(fetch_laporan_stats(dari_str, sampai_str))


# API Endpoints
@app.route('/api/session/start', methods=['POST'])
def api_session_start():
    """Memulai sesi baru untuk alat yang berjalan."""
    session = start_new_session()
    if session:
        return jsonify({
            'success': True,
            'session': session,
            'message': f'Sesi #{session.get("nomor_sesi")} berhasil dimulai.'
        })
    return jsonify({'success': False, 'message': 'Gagal memulai sesi baru.'}), 500


@app.route('/api/session/stop', methods=['POST'])
def api_session_stop():
    """Menghentikan sesi alat yang sedang berjalan."""
    data = request.get_json(silent=True) or {}
    target_sesi_id = data.get('sesi_id') or request.form.get('sesi_id')
    result = stop_active_session(target_sesi_id=target_sesi_id)
    if result:
        return jsonify({
            'success': True,
            'result': result,
            'message': 'Sesi alat berhasil dihentikan.'
        })
    return jsonify({'success': False, 'message': 'Gagal menghentikan sesi.'}), 500


@app.route('/api/session/active', methods=['GET'])
def api_session_active():
    """Mengecek status sesi yang sedang aktif saat ini."""
    active = get_active_session()
    return jsonify({
        'active': active is not None,
        'session': active
    })

@app.route('/api/session/<sesi_id>/stats', methods=['GET'])
def api_session_stats(sesi_id):
    """Jumlah dan persen per kelas untuk satu sesi (sumber panel realtime)."""
    try:
        return jsonify({'success': True, 'stats': build_stats(get_session_counts(sesi_id))})
    except Exception as e:
        app.logger.error(f"Gagal mengambil statistik sesi: {e}")
        return jsonify({'success': False, 'message': 'Gagal mengambil statistik sesi.'}), 500


@app.route('/api/session/<sesi_id>/recommendation', methods=['POST'])
def api_session_recommendation(sesi_id):
    """Rekomendasi LLM untuk sesi yang sudah selesai (dibuat saat diminta, tidak disimpan)."""
    try:
        return jsonify({'success': True, **generate_recommendation(sesi_id)})
    except SesiTidakValid as e:
        return jsonify({'success': False, 'message': str(e)}), 400
    except RuntimeError as e:
        app.logger.error(f"Rekomendasi gagal: {e}")
        return jsonify({'success': False, 'message': str(e)}), 502
    except Exception as e:
        app.logger.error(f"Rekomendasi error tak terduga: {e}")
        return jsonify({'success': False, 'message': 'Gagal membuat rekomendasi.'}), 500
        
@app.route('/api/stats')
def api_stats():
    return jsonify(get_live_stats())


@app.route('/api/device-status')
def api_device_status():
    return jsonify({
        'kamera': {'status': 'online', 'fps': 30, 'resolution': '1920x1080'},
        'esp32': {'status': 'online', 'ip': '192.168.1.45', 'ping_ms': 12},
        'sensor_ir': {'status': 'online', 'state': 'monitoring'},
        'servo': {'status': 'online', 'servos': [1, 2, 3], 'position': 'idle'},
        'resnet_api': {'status': 'online', 'model': 'ResNet-101 (Keras)'},
        'database': {'status': 'online', 'engine': 'Supabase PostgreSQL', 'sync': 'Connected'}
    })


@app.route('/api/inspections')
def api_inspections():
    inspections = get_current_inspections(100)
    return jsonify(inspections)


@app.route('/api/export-csv')
def export_csv():
    """Ekspor laporan rekapitulasi dua sheet dalam format Excel."""
    dari = request.args.get('dari', '').strip()
    sampai = request.args.get('sampai', '').strip()
    stats = fetch_laporan_stats(dari, sampai)
    raw_data = fetch_latest_inspections(
        limit=5000,
        dari=dari if dari else None,
        sampai=sampai if sampai else None
    )
    now_wib = datetime.now(WIB)

    if not OPENPYXL_AVAILABLE:
        return Response(
            "Ekspor Excel tidak tersedia karena pustaka openpyxl belum terpasang.",
            status=503,
            mimetype="text/plain; charset=utf-8"
        )

    wb = openpyxl.Workbook()
    summary = wb.active
    summary.title = "Ringkasan Laporan"
    log = wb.create_sheet("Data Log Inspeksi")

    dark_green = "1B4332"
    white = "FFFFFF"
    border_gray = "BFBFBF"
    total_gray = "E9ECEF"
    thin_border = Border(
        left=Side(style="thin", color=border_gray),
        right=Side(style="thin", color=border_gray),
        top=Side(style="thin", color=border_gray),
        bottom=Side(style="thin", color=border_gray)
    )
    white_fill = PatternFill(fill_type="solid", fgColor=white)
    header_fill = PatternFill(fill_type="solid", fgColor=dark_green)
    total_fill = PatternFill(fill_type="solid", fgColor=total_gray)

    def format_date(value):
        if not value:
            return "-"
        try:
            return datetime.strptime(str(value)[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
        except ValueError:
            return str(value)

    def apply_table_cell(cell, *, is_header=False, is_total=False, italic=False):
        cell.border = thin_border
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        if is_header:
            cell.fill = header_fill
            cell.font = Font(bold=True, color=white)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        elif is_total:
            cell.fill = total_fill
            cell.font = Font(bold=True)
        else:
            cell.fill = white_fill
            cell.font = Font(italic=italic)

    def autofit_columns(sheet):
        for column_cells in sheet.columns:
            max_length = max(
                (
                    len(str(cell.value))
                    for cell in column_cells
                    if cell.value is not None
                    and not any(
                        cell.coordinate in merged_range
                        for merged_range in sheet.merged_cells.ranges
                    )
                ),
                default=0
            )
            column_letter = get_column_letter(column_cells[0].column)
            sheet.column_dimensions[column_letter].width = min(255, max(10, max_length + 2))

    days = stats.get("per_hari") or []
    actual_start = days[0].get("tanggal") if days else ""
    actual_end = days[-1].get("tanggal") if days else ""
    start_date = dari or actual_start
    end_date = sampai or actual_end
    period = f"{format_date(start_date)} – {format_date(end_date)}" if start_date or end_date else "-"
    total_mushrooms = int(stats.get("total_jamur", 0) or 0)

    summary["A1"] = "SISTEM GRADING JAMUR KANCING"
    summary["A1"].font = Font(bold=True, size=14, color=dark_green)
    summary["A2"] = "LAPORAN REKAPITULASI HASIL SORTIR PANEN JAMUR"
    summary["A2"].font = Font(bold=True, size=11)
    summary["A3"] = f"Periode Data : {period}"
    summary["D3"] = f"Total Diperiksa : {total_mushrooms} Butir"
    summary["A4"] = f"Waktu Cetak : {now_wib.strftime('%d/%m/%Y %H:%M')} WIB"
    summary["D4"] = f"Total Sesi : {int(stats.get('total_sesi', 0) or 0)} Sesi"
    for cell in ("A3", "D3", "A4", "D4"):
        summary[cell].alignment = Alignment(vertical="center")

    summary["A6"] = "1. RINGKASAN HASIL PEMILAHAN"
    summary["A6"].font = Font(bold=True)
    summary_headers = [
        "Kategori Kotak",
        "Status Kelayakan",
        "Jumlah (Butir)",
        "Persentase (%)"
    ]
    for column, header in enumerate(summary_headers, start=1):
        apply_table_cell(summary.cell(row=7, column=column, value=header), is_header=True)

    category_rows = [
        ("Kotak 1 : Sehat", "Layak Jual (Utama)", "sehat"),
        ("Kotak 2 : BB Tidak Cacat", "Layak Jual (Toleransi)", "bb_tidak_cacat"),
        ("Kotak 3 : BB Cacat", "Mutu Rendah / Sortir Ulang", "bb_cacat"),
        ("Kotak 4 : Tidak Layak", "Afkir / Dibuang", "tidak_layak")
    ]
    percentages = stats.get("percentages") or {}
    for row_number, (category, status, key) in enumerate(category_rows, start=8):
        values = (
            category,
            status,
            int(stats.get(key, 0) or 0),
            (float(percentages.get(key, 0) or 0) / 100)
        )
        for column, value in enumerate(values, start=1):
            cell = summary.cell(row=row_number, column=column, value=value)
            apply_table_cell(cell)
        summary.cell(row=row_number, column=3).number_format = '#,##0'
        summary.cell(row=row_number, column=4).number_format = '0.0%'

    for column, value in enumerate(
        ("TOTAL KESELURUHAN", "-", "=SUM(C8:C11)", "=SUM(D8:D11)"),
        start=1
    ):
        cell = summary.cell(row=12, column=column, value=value)
        apply_table_cell(cell, is_total=True)
    summary["C12"].number_format = '#,##0'
    summary["D12"].number_format = '0.0%'

    categories = stats.get("kat6") or {}
    category_percentages = stats.get("kat6_pct") or {}
    rejection_factors = [
        ("Bacterial Blotch Cacat", "Bercak Bakteri (Cacat)"),
        ("Dry Bubble", "Gelembung Kering"),
        ("Cobweb Disease", "Penyakit Jaring Laba-laba"),
        ("Wet Bubble", "Gelembung Basah")
    ]
    ranked_factors = sorted(
        (
            (
                int(categories.get(key, 0) or 0),
                float(category_percentages.get(key, 0) or 0),
                translated_name
            )
            for key, translated_name in rejection_factors
        ),
        key=lambda factor: factor[0],
        reverse=True
    )
    quality_rate = float(stats.get("keberhasilan_rate", 0) or 0)
    saleable_count = int(stats.get("sehat", 0) or 0) + int(stats.get("bb_tidak_cacat", 0) or 0)
    if ranked_factors and ranked_factors[0][0] > 0:
        factor_1 = f"{ranked_factors[0][2]} ({ranked_factors[0][1]:.1f}%)"
        factor_2 = f"{ranked_factors[1][2]} ({ranked_factors[1][1]:.1f}%)"
        rejection_note = f"Faktor penolakan tertinggi disebabkan oleh {factor_1} dan {factor_2}."
    else:
        rejection_note = "Faktor penolakan belum tercatat."
    summary["A13"] = (
        f"Catatan Kualitas: Tingkat lolos jual sebesar {quality_rate:.1f}% "
        f"({saleable_count} butir). {rejection_note}"
    )
    summary.merge_cells("A13:D13")
    summary["A13"].font = Font(italic=True)
    summary["A13"].alignment = Alignment(wrap_text=True, vertical="top")

    summary["A15"] = "2. RINCIAN HASIL SORTIR HARIAN"
    summary["A15"].font = Font(bold=True)
    daily_headers = [
        "Tanggal",
        "Sehat (Kotak 1)",
        "BB Tidak Cacat",
        "BB Cacat",
        "Tidak Layak",
        "Total Harian"
    ]
    for column, header in enumerate(daily_headers, start=1):
        apply_table_cell(summary.cell(row=16, column=column, value=header), is_header=True)

    daily_rows = days or [{
        "tanggal_fmt": "Tidak ada data",
        "sehat": 0,
        "bb_tidak_cacat": 0,
        "bb_cacat": 0,
        "tidak_layak": 0
    }]
    first_daily_row = 17
    for row_number, day in enumerate(daily_rows, start=first_daily_row):
        date_value = day.get("tanggal_fmt") or format_date(day.get("tanggal"))
        row_values = (
            date_value,
            int(day.get("sehat", 0) or 0),
            int(day.get("bb_tidak_cacat", 0) or 0),
            int(day.get("bb_cacat", 0) or 0),
            int(day.get("tidak_layak", 0) or 0),
            f"=SUM(B{row_number}:E{row_number})"
        )
        for column, value in enumerate(row_values, start=1):
            cell = summary.cell(row=row_number, column=column, value=value)
            apply_table_cell(cell)
            if column > 1:
                cell.number_format = '#,##0'

    total_row = first_daily_row + len(daily_rows)
    daily_total_values = ["TOTAL"]
    for column in range(2, 7):
        letter = get_column_letter(column)
        daily_total_values.append(f"=SUM({letter}{first_daily_row}:{letter}{total_row - 1})")
    for column, value in enumerate(daily_total_values, start=1):
        cell = summary.cell(row=total_row, column=column, value=value)
        apply_table_cell(cell, is_total=True)
        if column > 1:
            cell.number_format = '#,##0'

    log_headers = [
        "No",
        "ID Inspeksi",
        "Tanggal",
        "Sesi",
        "Kategori Penyakit (AI)",
        "Jumlah (Butir)",
        "Tujuan Sortir"
    ]
    for column, header in enumerate(log_headers, start=1):
        apply_table_cell(log.cell(row=1, column=column, value=header), is_header=True)
    log.freeze_panes = "A2"

    disease_names = {
        "Healthy": "Sehat",
        "Bacterial Blotch Tidak Cacat": "BB Tidak Cacat",
        "Bacterial Blotch Cacat": "BB Cacat",
        "Dry Bubble": "Gelembung Kering",
        "Cobweb Disease": "Penyakit Jaring Laba-laba",
        "Wet Bubble": "Gelembung Basah"
    }
    sorting_targets = {
        "Healthy": "Kotak 1 : Sehat",
        "Bacterial Blotch Tidak Cacat": "Kotak 2 : BB Tidak Cacat",
        "Bacterial Blotch Cacat": "Kotak 3 : BB Cacat",
        "Dry Bubble": "Kotak 4 : Tidak Layak",
        "Cobweb Disease": "Kotak 4 : Tidak Layak",
        "Wet Bubble": "Kotak 4 : Tidak Layak"
    }
    for number, item in enumerate(raw_data or [], start=1):
        session = item.get("sesi") or {}
        category = str(item.get("kategori") or "-")
        row_values = [
            number,
            str(item.get("full_id") or item.get("id") or ""),
            format_date(session.get("tanggal")),
            f"Sesi #{session.get('nomor_sesi')}" if session.get("nomor_sesi") else "-",
            disease_names.get(category, category),
            int(item.get("jumlah", 0) or 0),
            sorting_targets.get(category, "-")
        ]
        for column, value in enumerate(row_values, start=1):
            cell = log.cell(row=number + 1, column=column, value=value)
            apply_table_cell(cell)
            if column in (1, 6):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            if column == 6:
                cell.number_format = '#,##0'
    log.auto_filter.ref = f"A1:G{max(1, len(raw_data or []) + 1)}"

    for sheet in (summary, log):
        autofit_columns(sheet)

    wb.calculation.fullCalcOnLoad = True
    wb.calculation.forceFullCalc = True
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"Laporan_Rekapitulasi_Jamur_{now_wib.strftime('%Y%m%d_%H%M')}.xlsx"
    return Response(
        output.read(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=True)
