import os
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
import httpx

app = FastAPI()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
META_VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN", "test_token")
META_PAGE_ACCESS_TOKEN = os.getenv("META_PAGE_ACCESS_TOKEN", "")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")

@app.get("/health")
def health():
    return {"ok": True}

@app.get("/webhook")
async def verify_webhook(request: Request):
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and p.get("hub.verify_token") == META_VERIFY_TOKEN:
        return PlainTextResponse(p.get("hub.challenge", ""))
    return PlainTextResponse("forbidden", status_code=403)

async def get_products_text():
    if not SUPABASE_URL or not SUPABASE_KEY:
        return ""
    headers = {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(f"{SUPABASE_URL}/rest/v1/products?select=post_id,name,price,stock,notes", headers=headers)
        if r.status_code != 200:
            return ""
        rows = r.json()
    return "\n".join([f"- {x.get('name')} | {x.get('price')} AZN | stok:{x.get('stock')} | post:{x.get('post_id')} | {x.get('notes','')}" for x in rows])

async def ask_gemini(user_text: str, products_text: str):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
    prompt = (
        "Sən Instagram mağazasının satış menecerisən. Yalnız aşağıdakı məhsul bazasından istifadə et, "
        "bilmədiyini uydurma, Azərbaycan dilində qısa və nəzakətli cavab yaz.\n\n"
        f"MƏHSULLAR:\n{products_text}\n\nMüştəri: {user_text}"
    )
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(url, json={"contents": [{"parts": [{"text": prompt}]}]})
        data = r.json()
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        return "Hazırda məlumat yoxlanılır, bir azdan cavab verəcəyik."

async def send_ig_message(recipient_id: str, text: str):
    if not META_PAGE_ACCESS_TOKEN:
        return
    url = f"https://graph.facebook.com/v21.0/me/messages?access_token={META_PAGE_ACCESS_TOKEN}"
    async with httpx.AsyncClient(timeout=15) as client:
        await client.post(url, json={"recipient": {"id": recipient_id}, "message": {"text": text[:900]}})

@app.post("/webhook")
async def receive_webhook(request: Request):
    body = await request.json()
    for entry in body.get("entry", []):
        for event in entry.get("messaging", []):
            if event.get("message", {}).get("is_echo"):
                continue
            sender_id = event.get("sender", {}).get("id")
            msg = event.get("message", {})
            text = msg.get("text") or "Müştəri məhsul barədə soruşur."
            if sender_id and GEMINI_API_KEY:
                products = await get_products_text()
                reply = await ask_gemini(text, products)
                await send_ig_message(sender_id, reply)
    return {"status": "ok"}
