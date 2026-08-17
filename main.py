import os
import requests
import json
from flask import Flask, request, jsonify
from datetime import datetime
import re

app = Flask(__name__)

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY")
MAX_BOT_TOKEN = os.environ.get("MAX_BOT_TOKEN")
DAILY_CALORIE_GOAL = 1679
user_data = {}

@app.route('/webhook', methods=['POST'])
def webhook():
    try:
        data = request.json
        print(f"Получен запрос: {data}")
        
        if data.get('type') == 'message':
            message = data.get('message', {})
            user_id = str(message.get('from', {}).get('id'))
            user_name = message.get('from', {}).get('first_name', 'Пользователь')
            
            attachments = message.get('attachments', [])
            photo_url = None
            for attachment in attachments:
                if attachment.get('type') == 'photo':
                    photo_data = attachment.get('photo', {})
                    if 'url' in photo_data:
                        photo_url = photo_data['url']
                    break
            
            if photo_url:
                result = analyze_food_photo(photo_url)
                if result and result.get('success'):
                    save_user_entry(user_id, result['data'])
                    response_text = format_response(user_id, user_name, result['data'])
                    return jsonify({"text": response_text})
                else:
                    return jsonify({"text": f"😕 Не могу определить блюдо на фото, {user_name}.\n\nНапишите текстом, что вы съели, например:\n«суп куриный 300 г»\n«гречка с котлетой 250 г»"})
            
            text = message.get('text', '').strip()
            if text:
                result = parse_text_food(text)
                if result:
                    ai_result = ask_openrouter_text(text)
                    if ai_result and ai_result.get('success'):
                        save_user_entry(user_id, ai_result['data'])
                        response_text = format_response(user_id, user_name, ai_result['data'])
                        return jsonify({"text": response_text})
                    else:
                        save_user_entry(user_id, result)
                        response_text = format_response(user_id, user_name, result)
                        return jsonify({"text": response_text})
        
        return jsonify({"status": "ok"})
    except Exception as e:
        print(f"Ошибка: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500

def analyze_food_photo(photo_url):
    try:
        if not photo_url:
            return {"success": False, "error": "Нет URL фото"}
        response = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"},
            json={"model": "google/gemini-3.1-flash-lite", "messages": [{"role": "user", "content": [{"type": "text", "text": "Определи блюдо на фото. Верни ответ строго в формате JSON: {\"name\": \"название\", \"weight_g\": 300, \"calories\": 250, \"protein\": 20, \"fat\": 15, \"carbs\": 10}. Если не видишь еду, верни {\"error\": \"no_food\"}"}, {"type": "image_url", "image_url": photo_url}]}], "temperature": 0.3},
            timeout=30
        )
        if response.status_code == 200:
            result = response.json()
            content = result['choices'][0]['message']['content']
            try:
                data = json.loads(content)
                if 'error' in data and data['error'] == 'no_food':
                    return {"success": False, "error": "На фото нет еды"}
                return {"success": True, "data": data}
            except json.JSONDecodeError:
                json_match = re.search(r'\{[^}]+\}', content)
                if json_match:
                    data = json.loads(json_match.group())
                    return {"success": True, "data": data}
                return {"success": False, "error": "Не удалось распарсить ответ"}
        else:
            return {"success": False, "error": f"Ошибка: {response.status_code}"}
    except Exception as e:
        return {"success": False, "error": str(e)}

def ask_openrouter_text(text):
    try:
        response = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"},
            json={"model": "google/gemini-3.1-flash-lite", "messages": [{"role": "user", "content": f"Определи КБЖУ для блюда: {text}. Верни JSON: {{\"name\": \"название\", \"weight_g\": 200, \"calories\": 0, \"protein\": 0, \"fat\": 0, \"carbs\": 0}}"}]},
            timeout=30
        )
        if response.status_code == 200:
            result = response.json()
            content = result['choices'][0]['message']['content']
            json_match = re.search(r'\{[^}]+\}', content)
            if json_match:
                data = json.loads(json_match.group())
                return {"success": True, "data": data}
        return None
    except Exception as e:
        return None

def parse_text_food(text):
    weight_match = re.search(r'(\d+)\s*[гg]', text)
    weight = int(weight_match.group(1)) if weight_match else 200
    name = text
    if weight_match:
        name = text.replace(weight_match.group(0), '').strip()
        name = re.sub(r'\s+', ' ', name)
    return {"name": name if name else "Блюдо", "weight_g": weight, "calories": 0, "protein": 0, "fat": 0, "carbs": 0}

def save_user_entry(user_id, data):
    if not user_id:
        return
    today = datetime.now().strftime("%Y-%m-%d")
    if user_id not in user_data:
        user_data[user_id] = {}
    if today not in user_data[user_id]:
        user_data[user_id][today] = []
    user_data[user_id][today].append({"time": datetime.now().strftime("%H:%M"), "name": data.get('name', 'Блюдо'), "weight": data.get('weight_g', 0), "calories": data.get('calories', 0), "protein": data.get('protein', 0), "fat": data.get('fat', 0), "carbs": data.get('carbs', 0)})

def get_daily_totals(user_id):
    today = datetime.now().strftime("%Y-%m-%d")
    totals = {"calories": 0, "protein": 0, "fat": 0, "carbs": 0}
    if user_id in user_data and today in user_data[user_id]:
        for entry in user_data[user_id][today]:
            totals["calories"] += entry["calories"]
            totals["protein"] += entry["protein"]
            totals["fat"] += entry["fat"]
            totals["carbs"] += entry["carbs"]
    return totals

def format_response(user_id, user_name, data):
    now = datetime.now().strftime("%d.%m.%Y в %H:%M")
    totals = get_daily_totals(user_id)
    remaining = DAILY_CALORIE_GOAL - totals["calories"]
    response = f"{now}\n\n"
    response += f"{data.get('name', 'Блюдо')} ({data.get('weight_g', 0)} г)\n"
    response += "━━━━━━━━━━━━━\n"
    response += f"🔥 Калории: {data.get('calories', 0)} ккал\n"
    response += f"💪 Белки: {data.get('protein', 0)} г\n"
    response += f"🥑 Жиры: {data.get('fat', 0)} г\n"
    response += f"🍞 Углеводы: {data.get('carbs', 0)} г\n\n"
    response += f"Итого за сегодня: {totals['calories']} ккал\n"
    response += f"Остаток: {remaining} ккал"
    return response

@app.route('/health')
def health():
    return "OK", 200

@app.route('/')
def index():
    return "Food tracking bot is running! 🍔", 200

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 8080)))
