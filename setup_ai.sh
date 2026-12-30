#!/usr/bin/env bash
# ติดตั้ง Ollama + โหลดโมเดลโลคอลสำหรับแชทฟักทอง (ครั้งเดียว)
MODEL="${1:-qwen2.5:3b}"      # Pi 4 / แรมน้อย: ./setup_ai.sh qwen2.5:1.5b
command -v ollama >/dev/null || curl -fsSL https://ollama.com/install.sh | sh
ollama pull "$MODEL"
echo "เสร็จแล้ว: ถ้าใช้โมเดลอื่นให้แก้ model ใน config.toml ให้ตรงกับ $MODEL แล้วรัน ./run.sh"
