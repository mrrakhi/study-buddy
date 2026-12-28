import json
import uuid
import random
import sqlite3
import streamlit as st
from google import genai
from google.genai import types

MODEL = "gemini-3.5-flash-lite"
RULES = ("You are Study Buddy, a helpful assistant for college students. "
         "Give clear, accurate, short answers. If you are not sure, say so.")

st.set_page_config(page_title="Study Buddy", page_icon="🎓")

def database():
    db = sqlite3.connect("chats.db", timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS chats "
               "(id TEXT PRIMARY KEY, user TEXT, messages TEXT)")
    return db

def load_chats(user):
    db = database()
    rows = db.execute("SELECT id, messages FROM chats WHERE user = ? ORDER BY rowid",
                      (user,)).fetchall()
    db.close()
    return {chat_id: json.loads(messages) for chat_id, messages in rows}

def save_chat(user, chat_id, messages):
    db = database()
    with db:
        db.execute("INSERT INTO chats VALUES (?, ?, ?) "
                   "ON CONFLICT(id) DO UPDATE SET messages = excluded.messages",
                   (chat_id, user, json.dumps(messages)))
    db.close()

if "user" not in st.session_state:
    st.session_state.user = uuid.uuid4().hex  # each visitor sees only their own chats
THEMES = {  # page, sidebar, box, text, accent, font
    "Warm": ("#faf9f5", "#f0eee6", "#ffffff", "#2b2a27", "#b85c3c", "Georgia, serif"),
    "Dark chat": ("#212121", "#171717", "#2f2f2f", "#ececec", "#10a37f", "system-ui, sans-serif"),
}
page, side, box, ink, accent, font = THEMES[st.sidebar.radio("Theme", list(THEMES))]

st.markdown(f"""
<style>
.stApp, header[data-testid="stHeader"], [data-testid="stBottom"] > div {{background: {page};}}
section[data-testid="stSidebar"] {{background: {side};}}
.stApp p, .stApp label, .stApp li, .stApp h1, .stApp h2, .stApp h3 {{color: {ink};}}
h1 {{font-family: {font}; text-align: center; font-weight: 500;}}
.stButton button, [data-testid="stChatMessage"], [data-testid="stChatInput"] > div,
input, [data-baseweb="input"], [data-baseweb="base-input"], textarea {{
    background: {box} !important; color: {ink} !important; border-radius: 16px;}}
.stButton button {{border: 1px solid {accent}; width: 100%;}}
[data-testid="stChatInput"] > div {{border: 1px solid {accent};}}
[data-testid="stChatMessage"] {{padding: 14px;}}
.block-container {{max-width: 780px; padding-top: 3rem;}}
[data-testid="stChatMessage"] {{background: transparent !important;}}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {{
    background: {box} !important; width: fit-content; max-width: 80%;
    margin-left: auto; border-radius: 22px; padding: 8px 18px;}}
[data-testid="stChatMessageAvatarUser"] {{display: none;}}
[data-testid="stChatInput"] > div {{border-radius: 28px !important; padding: 6px;
    box-shadow: 0 4px 18px rgba(0,0,0,.15);}}
section[data-testid="stSidebar"] .stButton button {{text-align: left; border: none;}}
</style>
""", unsafe_allow_html=True)
if not st.session_state.get("messages"):
    st.title("How can I help you study?")

try:
    key = st.secrets["GEMINI_API_KEY"]
except Exception:
    key = st.sidebar.text_input("Gemini API key", type="password")
if not key:
    st.info("Add your Gemini API key to start.")
    st.stop()

state = st.session_state
if "client" not in state:
    state.client = genai.Client(api_key=key)

def new_chat():
    state.chat = state.client.chats.create(model=MODEL)
    state.messages = []
    state.chat_id = uuid.uuid4().hex

def open_chat(chat_id):
    saved = load_chats(state.user)[chat_id]
    history = [types.Content(role="user" if role == "user" else "model",
                             parts=[types.Part(text=text)]) for role, text in saved]
    state.chat = state.client.chats.create(model=MODEL, history=history)
    state.messages = [tuple(item) for item in saved]
    state.chat_id = chat_id

if "chat" not in state:
    new_chat()

st.sidebar.button("✏️ New chat", on_click=new_chat)
use_search = st.sidebar.toggle("Search the web (more accurate)")
speak = st.sidebar.toggle("Read answers aloud")

language = st.sidebar.selectbox("Explain in", ["Telugu", "Hindi", "Tamil", "Kannada", "English"])
notes = st.sidebar.file_uploader("Upload syllabus or notes (PDF)", type="pdf")

st.sidebar.caption("Previous chats")
for chat_id, saved in reversed(list(load_chats(state.user).items())[-10:]):
    st.sidebar.button(saved[0][1][:30], key=chat_id, on_click=open_chat, args=(chat_id,))

def reply(content, label):
    tools = [types.Tool(google_search=types.GoogleSearch())] if use_search else None
    rules = RULES + (f" Explain in simple {language}, keeping technical terms in English. "
                     "Give an everyday example, then a short exam-ready answer in English.")
    if notes:
        rules += " Use the uploaded notes first. Say clearly if something is not in them."
        content = content if isinstance(content, list) else [content]
        content = [types.Part.from_bytes(data=notes.getvalue(),
                                         mime_type="application/pdf")] + content
    config = types.GenerateContentConfig(system_instruction=rules, tools=tools)
    links = {}

    def words():
        for chunk in state.chat.send_message_stream(content, config=config):
            info = chunk.candidates[0].grounding_metadata if chunk.candidates else None
            for source in (info.grounding_chunks or []) if info else []:
                if source.web:
                    links[source.web.uri] = source.web.title
            yield chunk.text or ""

    st.chat_message("user").write(label)
    try:
        with st.chat_message("assistant"):
            answer = st.write_stream(words())
            if links:
                answer += "\n\nSources: " + ", ".join(f"[{t}]({u})" for u, t in links.items())
                st.markdown(answer.split("\n\n")[-1])
        state.messages += [("user", label), ("assistant", answer)]
        save_chat(state.user, state.chat_id, state.messages)
        if speak:
            text = json.dumps(answer.split("\n\nSources:")[0].replace("*", "").replace("#", ""))
            text = text.replace("<", "\\u003c")
            st.html(f"<script>speechSynthesis.cancel();"
                    f"speechSynthesis.speak(new SpeechSynthesisUtterance({text}));</script>",
                    unsafe_allow_javascript=True)
    except Exception as error:
        st.error(f"Could not get a reply: {error}")

view = st.sidebar.radio("Menu", ["💬 Chat", "🎮 Mini games", "💻 Code helper"])

if view == "💬 Chat":
    history = st.container()
    message = st.chat_input("Ask me anything", accept_audio=True)
    question = message.text if message else None
    audio = message.audio if message else None
    with history:
        if not state.messages and not message:
            ideas = ["📚 Make me an exam study plan", "💼 Ask me an interview question",
                     "💡 Suggest a mini project"]
            for column, idea in zip(st.columns(3), ideas):
                if column.button(idea):
                    question = idea
        for role, text in state.messages:
            st.chat_message(role).markdown(text)
        if question:
            reply(question, question)
        elif audio:
            voice = types.Part.from_bytes(data=audio.getvalue(), mime_type="audio/wav")
            reply([voice, "Answer the question in this recording."], "🎤 Voice question")

if view == "🎮 Mini games":
    game = st.radio("Choose a game", ["Guess the number", "Rock paper scissors", "AI quiz"],
                    horizontal=True)

    if game == "Guess the number":
        if "secret" not in state:
            state.secret, state.tries = random.randint(1, 100), 0
        guess = st.number_input("Guess from 1 to 100", 1, 100, 50)
        if st.button("Check"):
            state.tries += 1
            if guess == state.secret:
                st.success(f"Correct in {state.tries} tries! A new number is ready.")
                st.balloons()
                del state.secret
            else:
                st.warning("Too low" if guess < state.secret else "Too high")

    elif game == "Rock paper scissors":
        choice = st.radio("Your move", ["Rock", "Paper", "Scissors"], horizontal=True)
        if st.button("Play"):
            bot = random.choice(["Rock", "Paper", "Scissors"])
            beats = {"Rock": "Scissors", "Paper": "Rock", "Scissors": "Paper"}
            result = "Draw" if choice == bot else "You win!" if beats[choice] == bot else "I win!"
            st.subheader(f"I chose {bot}. {result}")

    else:
        topic = st.text_input("Quiz topic", "Python")
        if st.button("New question"):
            try:
                response = state.client.models.generate_content(
                    model=MODEL,
                    contents=f"Make one multiple choice question about {topic}. Return JSON with "
                             "question, options (4 strings) and answer (index 0 to 3).",
                    config=types.GenerateContentConfig(response_mime_type="application/json"))
                state.quiz = json.loads(response.text)
                state.quiz_id = state.get("quiz_id", 0) + 1
            except Exception as error:
                st.error(f"Could not make a question: {error}")
        if "quiz" in state:
            quiz = state.quiz
            picked = st.radio(quiz["question"], quiz["options"], index=None,
                              key=f"quiz{state.quiz_id}")
            if picked:
                correct = quiz["options"][quiz["answer"]]
                if picked == correct:
                    st.success("Correct!")
                else:
                    st.error(f"Wrong. The answer is: {correct}")

if view == "💻 Code helper":
    task = st.radio("What do you need?", ["Fix my code", "Build a website"], horizontal=True)
    fixing = task == "Fix my code"
    text = st.text_area("Paste your code and any error" if fixing else "Describe your website",
                        height=200)
    if st.button("Fix it" if fixing else "Build it") and text.strip():
        rules = ("Find the mistakes, explain them simply, then give the corrected code."
                 if fixing else
                 "Return only one complete HTML file with CSS and JavaScript inside it. "
                 "No explanation and no code fences.")
        try:
            with st.spinner("Working..."):
                response = state.client.models.generate_content(
                    model=MODEL, contents=text,
                    config=types.GenerateContentConfig(system_instruction=rules))
            state[task] = response.text or ""
        except Exception as error:
            st.error(f"Could not finish: {error}")
    if task in state:
        if fixing:
            st.markdown(state[task])
        else:
            page_code = state[task].strip().removeprefix("```html").removesuffix("```")
            st.download_button("Download website", page_code, "index.html", "text/html")
            st.code(page_code, language="html")
