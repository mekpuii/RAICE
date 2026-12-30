# RAICE Dashboard

Local dashboard for listening to the bran pipe of a rice mill and warning about screen leaks. Team project, 3rd place at Innowork AdvanTech 2026.

- **Data in:** MQTT, USB serial or Modbus/TCP (ADAM-6017)
- **Processing:** rule-based state machine and health index, a rule-and-statistics advisor, and an optional hook for a trained classifier (no trained model is included)
- **Assistant:** chat with a local LLM through Ollama
- **Stack:** Python, FastAPI, WebSocket, SQLite

The default config runs in simulation mode, so the data shown is not real. Start with `run.bat` (Windows) or `./run.sh`.

---

# RAICE Dashboard (โลคอล, Python)

แดชบอร์ดโลคอลสำหรับระบบฟังเสียงท่อ bran ของเครื่องสีข้าว: รับข้อมูลจาก ESP32 / ADAM-6017-D
จำแนกสถานะ S0–S7 ระดับเตือน L0–L3/LF คำนวณชั่วโมงเดินเครื่อง/ดัชนีสุขภาพ เก็บลง SQLite
และแสดงผลสดพร้อม "แผนผังการทำงาน" ทั้งหมดรันบนเครื่องคุณ ไม่ต้องใช้อินเทอร์เน็ต

## เริ่มใช้งาน
- Windows: ดับเบิลคลิก `run.bat` (ครั้งแรกจะสร้าง .venv และติดตั้งแพ็กเกจเอง) — ต้องมี Python 3.10+
- Linux/Mac: `./run.sh`
- เปิดเบราว์เซอร์ที่ http://127.0.0.1:8765 (จะเปิดให้อัตโนมัติ)

ค่าเริ่มต้นเปิด **โหมดจำลอง** (ป้าย "โหมดจำลอง" มุมบน) เพื่อดูหน้าจอได้ทันที ข้อมูลนั้นไม่ใช่ของจริง
ลองปุ่มจำลองเหตุการณ์ได้ในแท็บ "รายละเอียดเครื่อง"

## ต่อฮาร์ดแวร์จริง
แก้ `config.toml` (ทุกค่ามีคอมเมนต์) แล้วรีสตาร์ต:
1. ปิดตัวจำลอง: `[simulator] enabled = false`
2. เลือกช่องทางอย่างน้อยหนึ่งอย่าง
   - **MQTT** (หลัก): `[mqtt] enabled = true` ชี้ไป Mosquitto; ESP32/Raspberry Pi ส่ง JSON ไปที่
     `raice/<site>/<machine>/feat` เช่น `{"rms_ratio":1.2,"impact_rate":3,"persist":0.2,"current_a":6.5,"temp_c":41.5}` (อุณหภูมิใช้ชื่อ `temp_c` หรือ `temperature`/`temp`; ถ้าอ่านจาก ADAM ให้ตั้ง `field = "temp_c"` ใน `[[modbus.channels]]`)
   - **USB Serial**: `[serial] enabled = true`, `port = "auto"` (หรือ COMx); firmware พิมพ์ JSON หนึ่งบรรทัดต่อ 1 ตัวอย่าง (หรือ CSV)
   - **Modbus/TCP → ADAM-6017-D**: `[modbus] enabled = true` ใส่ IP และ `channels` ให้ตรงคู่มือ
3. เปิดแท็บ "ฮาร์ดแวร์ / การเชื่อมต่อ" กด "ทดสอบการเชื่อมต่อ" และดู MQTT sniffer ว่าข้อความที่เข้ามาหน้าตาอย่างไร
   ถ้าชื่อฟิลด์/หัวข้อของ firmware ต่างจากที่คาด แก้ `[field_map]` และ `topic_regex` ได้โดยไม่ต้องแก้โค้ด

คำสั่งทดสอบจาก terminal: `python -m app.tools.hwcheck all`

## สิ่งที่ต้องตรวจก่อนใช้จริง
- รูปแบบ payload/หัวข้อจริงของ firmware (ผมยังไม่เห็น firmware จึงทำให้ปรับได้ด้วย config)
- รีจิสเตอร์ของ ADAM-6017-D (function, address, ช่วงค่า) — ไม่มีการเดาในโค้ด
- เกณฑ์ทั้งหมด (2.5 / 4.0 / เวลา L2-L3 ฯลฯ) เป็นค่าเริ่มต้น ต้องจูนด้วยข้อมูลหน้างาน
- `cal_seconds` ใน config ตั้ง 20 เพื่อสาธิต ให้เปลี่ยนเป็น 120 เมื่อใช้จริง
- v1 เป็น advisory: แดชบอร์ดแนะนำให้หยุด ไม่ได้สั่งตัดเครื่องเอง ไฟ/แตรทำงานจาก ESP32
- แดชบอร์ดไม่มีระบบล็อกอิน ผูกกับ 127.0.0.1 เท่านั้น

## โครงสร้าง
- `app/hw/` ตัวเชื่อมฮาร์ดแวร์ (mqtt_source, serial_source, modbus_source, simulator, parsing)
- `app/analytics/` state machine, health index, hook สำหรับโมเดล ML (`ml.py`)
- `app/engine.py` ศูนย์กลาง · `app/storage.py` SQLite · `app/server.py` FastAPI + WebSocket
- `static/` หน้าเว็บ (ไม่พึ่ง CDN) · `tests/` ทดสอบ: `pip install -r requirements-dev.txt && pytest`
- ส่งออกข้อมูลเทรนโมเดล: แท็บ "เหตุการณ์" → samples.csv / labels.csv

## ที่ปรึกษา (แท็บ "ที่ปรึกษา")
แนะนำว่าตอนนี้ควร **เดินต่อ / ตรวจตะแกรง / หยุด / เปิดเครื่องสำรอง** ของเครื่อง A–B พร้อมเหตุผลทุกข้อ
**เป็นคำแนะนำเท่านั้น ไม่ได้สั่งเปิด/ปิดเครื่อง**
- **การวัดสด** ตัดสินหัวข้อหลัก (เช่น เครื่องที่ L3 = แนะนำหยุดและตรวจตะแกรง)
- **เรียนรู้จากประวัติ (กฎ + สถิติ)**: คำนวณอัตราการรั่วแยกตามชั่วโมงของวัน, สภาพอากาศ (ความชื้น/ฝน/อุณหภูมิ)
  และอุณหภูมิเครื่องเทียบค่ากลาง 24 ชม. ของเครื่องนั้นเอง กลุ่มจะถูกนำมาเพิ่มความเสี่ยงก็ต่อเมื่อมีตัวอย่าง ≥ `min_samples`
  และสูงกว่าค่าเฉลี่ยของเครื่อง ≥ `lift_min` เท่า ถ้าข้อมูลน้อยจะบอกตรง ๆ ว่า "ข้อมูลยังไม่พอ"
- **เวลาและสภาพอากาศสด**: ดึงจาก Open-Meteo (ฟรี ไม่ต้องมี API key, เงื่อนไขการใช้งานแบบไม่เชิงพาณิชย์) ทุก 10 นาที
  และบันทึกลงฐานข้อมูลเพื่อใช้เรียนรู้ **ต้องตั้งพิกัดโรงสีที่ `[weather] latitude/longitude` ใน config.toml**
  (ค่าเริ่มต้นเป็นกรุงเทพฯ) เครื่องที่รันต้องต่ออินเทอร์เน็ต ถ้าต่อไม่ได้จะแจ้งและใช้ค่าล่าสุด
- ค่าทั้งหมดในหัวข้อ `[advisor]` เป็นค่าเริ่มต้นสำหรับปรับจูน และสหสัมพันธ์ที่เรียนรู้ได้ไม่ได้พิสูจน์สาเหตุ
- เก็บประวัติ 30 วัน (`storage.retention_days`) ยิ่งสะสมนาน สถิติยิ่งน่าเชื่อถือ ข้อมูลจำลองไม่ควรใช้สรุปอะไรเกี่ยวกับโรงสีจริง

## คุยกับฟักทอง (แชทโมเดลโลคอล)
ปุ่มมุมขวาล่างของ dashboard เปิดแชทกับฟักทอง คุยได้เฉพาะเรื่องข้าวสาร โรงสี และสถานะเครื่อง
(ฟักทองเห็นสถานะสดจาก advisor)

1. ดับเบิลคลิก `setup_ai.bat` (Windows) หรือรัน `./setup_ai.sh` (Mac/Linux/Pi) ครั้งเดียว: ติดตั้ง Ollama + โหลดโมเดล Qwen2.5 3B (~1.9 GB ฟรี) ใช้แรมราว 3 GB; เครื่องแรมน้อย/Pi 4 ใช้ `qwen2.5:1.5b` (แก้ `model` ใน config.toml)
2. ปรับ `[chat]` ใน `config.toml` ถ้าใช้โมเดลอื่น หรือ `api = "openai"` สำหรับเซิร์ฟเวอร์ที่เข้ากันได้กับ OpenAI
3. หัวแชทจะบอกว่าต่อโมเดลได้หรือไม่ ถ้าไม่ได้จะตอบด้วยคำตอบสำเร็จรูป (ไทย/EN/中文)

ข้อควรรู้: ข้อมูลไม่ออกนอกเครื่อง · โมเดลเล็กอาจตอบผิด ให้ตรวจเครื่องจริงเสมอ · ฟักทองเตือนเท่านั้น ไม่สั่งหยุดเครื่อง
