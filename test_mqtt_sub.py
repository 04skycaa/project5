"""
Script untuk memverifikasi pesan MQTT dari Flask (tanpa Arduino/ESP32).
Jalankan di terminal terpisah:
    .\.venv312\Scripts\python.exe test_mqtt_sub.py

Lalu trigger prediksi dari browser → pesan harus muncul di sini.
"""
import os, json
import paho.mqtt.client as mqtt
from dotenv import load_dotenv

load_dotenv()

HOST  = os.getenv("MQTT_HOST", "localhost")
PORT  = int(os.getenv("MQTT_PORT", "1883"))
USER  = os.getenv("MQTT_USER", "")
PASS  = os.getenv("MQTT_PASS", "")
TOPIC = os.getenv("MQTT_SERVO_TOPIC") or os.getenv("MQTT_TOPIC", "jamur/servo")


def on_connect(client, userdata, flags, reason_code, properties=None):
    if reason_code == 0:
        client.subscribe(TOPIC)
        print(f"✅ Terhubung ke broker {HOST}:{PORT}")
        print(f"📡 Mendengarkan topic: {TOPIC}")
        print(f"   (Trigger prediksi dari browser sekarang...)\n")
    else:
        print(f"❌ Gagal connect: reason_code={reason_code}")


def on_message(client, userdata, msg):
    raw = msg.payload.decode()
    print(f"📨 Pesan diterima di topic [{msg.topic}]")
    try:
        payload = json.loads(raw)
        print(f"   servo  : {payload.get('servo')}")
        print(f"   target : {payload.get('target')}")
        print(f"   label  : {payload.get('label')}")
    except Exception:
        print(f"   raw    : {raw}")
    print()


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
if USER:
    client.username_pw_set(USER, PASS)
client.on_connect = on_connect
client.on_message = on_message

print(f"🔌 Mencoba connect ke {HOST}:{PORT}...")
try:
    client.connect(HOST, PORT, keepalive=60)
    client.loop_forever()
except KeyboardInterrupt:
    print("\nDihentikan.")
except Exception as e:
    print(f"❌ Error: {e}")
