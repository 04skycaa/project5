import os, json, time, threading
import paho.mqtt.client as mqtt
from dotenv import load_dotenv

load_dotenv()

data_terbaru = {}   # tempat menyimpan data sensor terakhir

# Status koneksi MQTT (thread-safe via lock)
_mqtt_lock = threading.Lock()
_mqtt_status = {
    "connected": False,
    "last_error": None,
    "reconnect_count": 0,
}
_mqtt_client = None   # referensi global agar bisa dicek dari luar


def get_mqtt_status():
    """Kembalikan salinan status koneksi MQTT (aman dipanggil dari mana saja)."""
    with _mqtt_lock:
        return dict(_mqtt_status)


def on_connect(client, userdata, flags, reason_code, properties=None):
    with _mqtt_lock:
        if reason_code == 0:
            _mqtt_status["connected"] = True
            _mqtt_status["last_error"] = None
            print("[MQTT] Terhubung ke broker.")
        else:
            _mqtt_status["connected"] = False
            _mqtt_status["last_error"] = f"reason_code={reason_code}"
            print(f"[MQTT] Gagal terhubung: reason_code={reason_code}")

    if reason_code == 0:
        topic = os.getenv("MQTT_TOPIC", "")
        if topic:
            client.subscribe(topic)
            print(f"[MQTT] Subscribe ke topic: {topic}")
        else:
            print("[MQTT] WARNING: MQTT_TOPIC tidak di-set di .env")


def on_disconnect(client, userdata, disconnect_flags, reason_code, properties=None):
    with _mqtt_lock:
        _mqtt_status["connected"] = False
        _mqtt_status["reconnect_count"] += 1
        _mqtt_status["last_error"] = f"disconnect reason_code={reason_code}"
    print(f"[MQTT] Terputus (reason={reason_code}). Akan reconnect otomatis...")


def on_message(client, userdata, msg):
    try:
        data_terbaru[msg.topic] = json.loads(msg.payload.decode())
    except Exception:
        data_terbaru[msg.topic] = msg.payload.decode()


def _connect_with_retry(client, host, port, max_retries=5, delay=3):
    """Coba connect ke broker; jika gagal, ulangi sampai max_retries kali."""
    for attempt in range(1, max_retries + 1):
        try:
            print(f"[MQTT] Mencoba connect ke {host}:{port} (percobaan {attempt}/{max_retries})...")
            client.connect(host, port, keepalive=60)
            return True
        except (ConnectionRefusedError, OSError) as e:
            with _mqtt_lock:
                _mqtt_status["last_error"] = str(e)
            print(f"[MQTT] Gagal connect: {e}")
            if attempt < max_retries:
                print(f"[MQTT] Tunggu {delay}s sebelum retry...")
                time.sleep(delay)
    return False


def start_mqtt():
    """
    Mulai koneksi MQTT di background thread.
    Flask TIDAK akan crash meskipun broker belum jalan —
    paho akan auto-reconnect via reconnect_delay_set.
    """
    global _mqtt_client

    host = os.getenv("MQTT_HOST", "localhost")
    port_str = os.getenv("MQTT_PORT", "1883")
    user = os.getenv("MQTT_USER", "")
    password = os.getenv("MQTT_PASS", "")

    try:
        port = int(port_str)
    except ValueError:
        print(f"[MQTT] MQTT_PORT tidak valid ({port_str!r}), pakai default 1883.")
        port = 1883

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if user:
        client.username_pw_set(user, password)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message

    # Auto-reconnect bawaan paho: tunggu 1s pertama, max 30s berikutnya
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    _mqtt_client = client

    def _runner():
        connected = _connect_with_retry(client, host, port, max_retries=5, delay=3)
        if connected:
            # loop_forever akan handle reconnect otomatis
            client.loop_forever()
        else:
            print("[MQTT] Semua percobaan gagal. MQTT tidak aktif. "
                  "Flask tetap berjalan tanpa MQTT.")
            # Tetap coba reconnect setiap 30 detik di background
            while True:
                time.sleep(30)
                print("[MQTT] Mencoba reconnect ke broker...")
                try:
                    client.reconnect()
                    client.loop_forever()
                    break  # jika loop_forever return (disconnect), ulangi while
                except Exception as e:
                    print(f"[MQTT] Reconnect gagal: {e}")

    t = threading.Thread(target=_runner, daemon=True, name="mqtt-bridge")
    t.start()
    print(f"[MQTT] Background thread dimulai (target: {host}:{port})")
    return client
