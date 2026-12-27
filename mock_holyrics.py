"""Mock Holyrics web server for local testing without Holyrics installed.

Serves ``/view/text`` matching the real Holyrics DOM contract
(``#visible`` containing ``.music_slide`` or ``.bible_slide``) plus a small
control panel on ``/`` to switch slides, simulate hidden/broken HTML, and
trigger a temporary DOM outage to test worker reconnect/health.
"""

from __future__ import annotations

import os
from typing import Any

import uvicorn
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse

SLIDES: dict[str, dict[str, Any]] = {
    "chorus": {
        "label": "Припев + повтор + hidden span",
        "desc": "Припев, строка с Х2 и скрытый служебный span (display: none)",
        "kind": "music",
        "html": (
            '<div>Припев:<br>'
            'ДА, ЛЮБИТ ОН! ДА, ЛЮБИТ ОН!<br>'
            'Я ЗНАЮ, ЛЮБИТ ОН!<br>'
            'ОН ЛЮБИТ МАЛЕНЬКИХ ДЕТЕЙ:<br>'
            'ОН ЛЮБИТ И МЕНЯ. Х2'
            '<span style="display: none">Скрытый текст Holyrics</span></div>'
        ),
    },
    "header_repeat": {
        "label": "Заголовок с повтором",
        "desc": "Припев (2 раза) + одиночный (х2) после заголовка",
        "kind": "music",
        "html": (
            "<div>Припев (2 раза)<br>"
            "(х2)<br>"
            "Аллилуйя, слава Богу нашему<br>"
            "Милость Его вовеки</div>"
        ),
    },
    "verse8": {
        "label": "8 коротких строк",
        "desc": "Проверка балансировки smart_2 / smart_4",
        "kind": "music",
        "html": (
            "<div>Ты со мной<br>В каждый миг<br>В темноте<br>И в тиши<br>"
            "Ты ведёшь<br>За Собой<br>Навсегда<br>Бог благой</div>"
        ),
    },
    "long_verse": {
        "label": "Очень длинный куплет (auto-fit)",
        "desc": "Реальный пример из зала — проверяем компактную автоподгонку и balance",
        "kind": "music",
        "html": (
            "<div>"
            "ОН НАС УЧИЛ ВСЕ ПОКРЫВАТЬ ЛЮБОВЬЮ. ЛЮБВИ ЗАКОН И СВОЙ МИР ОН НАМ ДАЛ. "
            "НАШ ДОЛГ СПАСАТЬ НЕСЧАСТНЫХ И БЕЗДОЛЬНЫХ. ЗА ВСЕХ ЛЮДЕЙ НАШ ГОСПОДЬ ПОСТРАДАЛ.<br>"
            "ПУСТЬ ПЕСНИ СЛАВЫ ЛЬЮТСЯ СЛОВНО РЕКИ, ПУСТЬ КАЖДЫЙ К БОГУ С РАДОСТЬЮ СПЕШИТ. "
            "ХРИСТОС - ГОСПОДЬ, ХВАЛА ЕМУ НАВЕКИ, ЕМУ ВСЯ ВЛАСТЬ И ЧЕСТЬ ПРИНАДЛЕЖИТ. "
            "ЕМУ ВСЯ ВЛАСТЬ И ЧЕСТЬ ПРИНАДЛЕЖИТ."
            "</div>"
        ),
    },
    "isaiah_rst95": {
        "label": "Библия: Ис 9:6 (RST95)",
        "desc": "Реальный пример: ссылка в конце текста и версия (RST95) на отдельной строке",
        "kind": "bible",
        "html": (
            "<div>Ибо младенец родился нам — Сын дан нам; владычество на раменах Его, "
            "и нарекут имя Ему: Чудный, Советник, Бог крепкий, Отец вечности, Князь мира. "
            "Ис 9:6<br>(RST95)</div>"
        ),
    },
    "dots_repeat": {
        "label": "Многоточия и (х2)",
        "desc": "Куплет 2, . . ., ..., одиночный (х2), (конец песни)",
        "kind": "music",
        "html": (
            "<div>Куплет 2<br>"
            "В тишине склоняюсь пред Тобой...<br>"
            "Ты . . . моя защита и скала...<br>"
            "(х2)<br>"
            "(конец песни)</div>"
        ),
    },
    "tricky_lyrics": {
        "label": "Слова-ловушки",
        "desc": "«Припев звучит в сердце», «стих2», «Он сказал:», «Аллилуйя x2!»",
        "kind": "music",
        "html": (
            "<div>Припев звучит в сердце<br>"
            "Я помню стих2 и box2<br>"
            "Он сказал: мир вам!<br>"
            "Аллилуйя x2!</div>"
        ),
    },
    "dirty_html": {
        "label": "Грязный HTML (стресс-тест)",
        "desc": "<style>, <script>, битый hidden-тег, &nbsp; — всё лишнее должно исчезнуть",
        "kind": "music",
        "html": (
            "<div><style>.x{color:red}</style><script>window.x=1</script>"
            "<span hidden><b>НЕ ДОЛЖНО БЫТЬ ВИДНО</span>"
            "Слава&nbsp;Тебе,&nbsp;Господь!<br>"
            "Аллилуйя!</div>"
        ),
    },
    "bible_header": {
        "label": "Библия (.bible-header)",
        "desc": "Вложенный <span> в заголовке и <br> в теле стиха",
        "kind": "bible",
        "html": (
            '<span class="bible-header"><span>Ин</span> 3:16</span>'
            "Ибо так возлюбил Бог мир,<br>"
            "что отдал Сына Своего Единородного,<br>"
            "дабы всякий верующий в Него не погиб, но имел жизнь вечную."
        ),
    },
    "bible_bold_ref": {
        "label": "Библия (<div><b>ссылка</b>)",
        "desc": "Fallback-определение заголовка внутри обёртки <div>",
        "kind": "bible",
        "html": (
            "<div><b>Пс 22:1</b><br>"
            "Господь — Пастырь мой; я ни в чём не буду нуждаться.</div>"
        ),
    },
    "bible_bold_word": {
        "label": "Библия (<b>слово</b> — не заголовок)",
        "desc": "Выделенное слово в начале стиха должно остаться в тексте",
        "kind": "bible",
        "html": "<b>Ибо</b> благодатью вы спасены через веру.",
    },
    "empty": {
        "label": "Пустой слайд",
        "desc": "Очищает #visible (в эфире плашка должна плавно исчезнуть)",
        "kind": "empty",
        "html": "",
    },
}

CONTROL_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark">
<title>Mock Holyrics — локальный стенд</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@500;600&display=swap" rel="stylesheet">
<style>
  :root {
    --bg: #08090c;
    --surface: #101218;
    --surface-raised: #161922;
    --surface-sunken: #0b0d12;
    --border: rgba(255, 255, 255, 0.08);
    --border-strong: rgba(255, 255, 255, 0.14);
    --text: #f4f6fa;
    --text-secondary: #b4bcc9;
    --text-muted: #8490a3;
    --accent: #5b8def;
    --accent-soft: rgba(91, 141, 239, 0.15);
    --accent-border: rgba(91, 141, 239, 0.45);
    --live: #22c55e;
    --live-soft: rgba(34, 197, 94, 0.14);
    --live-border: rgba(34, 197, 94, 0.4);
    --live-text: #7ef0a8;
    --danger: #ef4444;
    --danger-soft: rgba(239, 68, 68, 0.13);
    --danger-border: rgba(239, 68, 68, 0.4);
    --danger-text: #ffa0a0;
    --font-sans: "Inter", system-ui, -apple-system, "Segoe UI", sans-serif;
    --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
    --ease: cubic-bezier(0.22, 1, 0.36, 1);
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 20px;
    background:
      radial-gradient(ellipse 800px 360px at 20% -10%, rgba(91, 141, 239, 0.08), transparent 60%),
      var(--bg);
    color: var(--text);
    font-family: var(--font-sans);
    font-size: 14px;
    line-height: 1.45;
    -webkit-font-smoothing: antialiased;
  }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .icon {
    width: 15px; height: 15px; flex: 0 0 15px;
    fill: none; stroke: currentColor; stroke-width: 1.75;
    stroke-linecap: round; stroke-linejoin: round;
  }
  .wrap { max-width: 1040px; margin: 0 auto; }
  header {
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
    flex-wrap: wrap; margin-bottom: 16px;
    background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
    padding: 12px 16px;
  }
  .brand { display: flex; align-items: center; gap: 11px; }
  .brand-mark {
    width: 36px; height: 36px; border-radius: 10px; display: grid; place-items: center;
    background: linear-gradient(145deg, #1b2234, #0d1018); border: 1px solid var(--border-strong);
    color: #9bbcff;
  }
  h1 { margin: 0; font-size: 0.98rem; font-weight: 700; }
  p.sub { margin: 2px 0 0; color: var(--text-muted); font-size: 0.76rem; }
  code {
    font-family: var(--font-mono); font-size: 0.85em;
    background: rgba(255,255,255,0.06); border: 1px solid var(--border);
    padding: 1px 5px; border-radius: 5px; color: var(--text-secondary);
  }
  .links { display: flex; gap: 8px; flex-wrap: wrap; }
  a.btn, button.btn {
    display: inline-flex; align-items: center; gap: 7px;
    border: 1px solid var(--border-strong); background: var(--surface-raised); color: var(--text);
    border-radius: 8px; padding: 8px 13px; font-size: 0.8rem; font-weight: 600;
    cursor: pointer; text-decoration: none;
    transition: background 150ms var(--ease), border-color 150ms var(--ease);
  }
  button.btn:hover, a.btn:hover { background: #1d212d; border-color: rgba(255,255,255,0.22); }
  button.active { border-color: var(--accent-border); background: var(--accent-soft); color: #c7d9ff; }
  button.danger { border-color: var(--danger-border); background: var(--danger-soft); color: var(--danger-text); }
  button.ok { border-color: var(--live-border); background: var(--live-soft); color: var(--live-text); }
  .panel {
    background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
    padding: 15px 16px; margin-bottom: 14px;
    box-shadow: 0 18px 40px rgba(0,0,0,0.36);
  }
  .panel h2 {
    margin: 0 0 12px; font-size: 0.72rem; font-weight: 700;
    color: var(--text-secondary); text-transform: uppercase; letter-spacing: 0.09em;
  }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 9px; }
  .slide-btn {
    text-align: left; border: 1px solid var(--border); background: var(--surface-sunken);
    color: var(--text); border-radius: 11px; padding: 11px 12px; cursor: pointer;
    transition: background 150ms var(--ease), border-color 150ms var(--ease);
  }
  .slide-btn:hover { border-color: var(--border-strong); background: var(--surface-raised); }
  .slide-btn.active {
    border-color: var(--accent-border);
    background: var(--accent-soft);
    box-shadow: 0 0 0 1px rgba(91,141,239,0.2) inset;
  }
  .slide-btn .title {
    font-size: 0.83rem; font-weight: 600; display: flex; justify-content: space-between;
    align-items: center; gap: 8px;
  }
  .slide-btn .tag {
    font-family: var(--font-mono); font-size: 0.62rem; color: var(--text-muted);
    border: 1px solid var(--border); border-radius: 999px; padding: 1px 6px;
    text-transform: uppercase; flex-shrink: 0;
  }
  .slide-btn .tag.bible { color: #fcd077; border-color: rgba(245,158,11,0.35); }
  .slide-btn .tag.music { color: #9dc0ff; border-color: rgba(91,141,239,0.35); }
  .slide-btn .desc { font-size: 0.74rem; color: var(--text-muted); margin-top: 5px; line-height: 1.38; }
  .row { display: flex; gap: 9px; align-items: center; flex-wrap: wrap; }
  textarea, select {
    width: 100%; background: var(--surface-sunken); border: 1px solid var(--border-strong);
    color: var(--text); border-radius: 8px; padding: 9px 10px; font: inherit; font-size: 0.82rem;
  }
  textarea { min-height: 108px; font-family: var(--font-mono); line-height: 1.5; resize: vertical; }
  .status { font-size: 0.8rem; color: var(--text-muted); }
  .status strong { color: var(--text); font-weight: 600; }
  .status.bad strong { color: var(--danger-text); }
  @media (prefers-reduced-motion: reduce) {
    * { transition-duration: 0.01ms !important; }
  }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand">
      <div class="brand-mark" aria-hidden="true">
        <svg class="icon" viewBox="0 0 24 24" style="width:18px;height:18px;"><rect x="2" y="3" width="20" height="14" rx="2"></rect><path d="M8 21h8M12 17v4"></path></svg>
      </div>
      <div>
        <h1>Mock Holyrics</h1>
        <p class="sub">Имитация <code>/view/text</code> для локального теста воркера, парсера и OBS</p>
      </div>
    </div>
    <div class="links">
      <a class="btn" href="/view/text" target="_blank" rel="noreferrer">
        <span>/view/text</span>
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path></svg>
      </a>
    </div>
  </header>

  <section class="panel">
    <div class="row" style="justify-content: space-between;">
      <div class="status" id="status" role="status" aria-live="polite">Загрузка...</div>
      <div class="row">
        <button class="btn" id="btn-auto" type="button" aria-pressed="false">
          <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><polygon points="6 4 20 12 6 20 6 4"></polygon></svg>
          <span id="auto-label">Авто-переключение (4 с)</span>
        </button>
        <button class="btn danger" id="btn-outage" type="button">
          <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"></path></svg>
          <span id="outage-label">Сломать DOM (#visible)</span>
        </button>
      </div>
    </div>
  </section>

  <section class="panel">
    <h2>Готовые слайды</h2>
    <div class="grid" id="slides"></div>
  </section>

  <section class="panel">
    <h2>Произвольный HTML-слайд</h2>
    <div class="row" style="margin-bottom: 10px;">
      <select id="custom-kind" style="max-width: 210px;" aria-label="Тип слайда">
        <option value="music">music (.music_slide)</option>
        <option value="bible">bible (.bible_slide)</option>
      </select>
      <button class="btn ok" id="btn-custom" type="button">
        <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14m-7-7 7 7-7 7"></path></svg>
        <span>Отправить в Mock Holyrics</span>
      </button>
    </div>
    <textarea id="custom-html" aria-label="HTML содержимое слайда"><div>Куплет 1<br>Тестовая строка из Mock Holyrics<br>Слава Тебе! Х2</div></textarea>
  </section>
</div>
<script>
let catalog = {};
let current = {};
let autoTimer = null;

function renderCatalog() {
  const box = document.getElementById("slides");
  box.replaceChildren();
  for (const [id, item] of Object.entries(catalog)) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "slide-btn" + (current.id === id && !current.outage ? " active" : "");
    btn.setAttribute("aria-pressed", String(current.id === id && !current.outage));
    const title = document.createElement("div");
    title.className = "title";
    const name = document.createElement("span");
    name.textContent = item.label;
    const tag = document.createElement("span");
    tag.className = `tag ${item.kind}`;
    tag.textContent = item.kind;
    title.append(name, tag);
    const desc = document.createElement("div");
    desc.className = "desc";
    desc.textContent = item.desc;
    btn.append(title, desc);
    btn.addEventListener("click", () => setPreset(id));
    box.appendChild(btn);
  }
}

function updateStatus() {
  const el = document.getElementById("status");
  const outageBtn = document.getElementById("btn-outage");
  const outageLabel = document.getElementById("outage-label");
  el.replaceChildren();
  if (current.outage) {
    el.className = "status bad";
    el.appendChild(document.createTextNode("Состояние DOM: "));
    const strong = document.createElement("strong");
    strong.textContent = "#visible удалён (имитация сбоя)";
    el.appendChild(strong);
    outageLabel.textContent = "Восстановить #visible";
    outageBtn.className = "btn ok";
  } else {
    el.className = "status";
    const label = (catalog[current.id] && catalog[current.id].label) || current.id || "custom";
    el.appendChild(document.createTextNode("Активный слайд: "));
    const strong = document.createElement("strong");
    strong.textContent = label;
    el.appendChild(strong);
    el.appendChild(document.createTextNode(` (тип: ${current.kind}, rev #${current.rev})`));
    outageLabel.textContent = "Сломать DOM (#visible)";
    outageBtn.className = "btn danger";
  }
  renderCatalog();
}

async function refresh() {
  const res = await fetch("/api/current");
  const data = await res.json();
  catalog = data.slides;
  current = data.current;
  updateStatus();
}

async function setPreset(id) {
  const res = await fetch("/api/slide", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id }),
  });
  current = await res.json();
  updateStatus();
}

async function toggleOutage() {
  const res = await fetch("/api/slide", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ outage: !current.outage }),
  });
  current = await res.json();
  updateStatus();
}

function toggleAuto() {
  const btn = document.getElementById("btn-auto");
  const label = document.getElementById("auto-label");
  if (autoTimer) {
    clearInterval(autoTimer);
    autoTimer = null;
    label.textContent = "Авто-переключение (4 с)";
    btn.classList.remove("active");
    btn.setAttribute("aria-pressed", "false");
    return;
  }
  const ids = Object.keys(catalog).filter((k) => k !== "dirty_html");
  let idx = Math.max(0, ids.indexOf(current.id));
  label.textContent = "Остановить авто";
  btn.classList.add("active");
  btn.setAttribute("aria-pressed", "true");
  autoTimer = setInterval(() => {
    idx = (idx + 1) % ids.length;
    setPreset(ids[idx]);
  }, 4000);
}

document.getElementById("btn-outage").addEventListener("click", toggleOutage);
document.getElementById("btn-auto").addEventListener("click", toggleAuto);
document.getElementById("btn-custom").addEventListener("click", async () => {
  const res = await fetch("/api/slide", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      kind: document.getElementById("custom-kind").value,
      html: document.getElementById("custom-html").value,
    }),
  });
  current = await res.json();
  updateStatus();
});

refresh();
</script>
</body>
</html>
"""

VIEW_TEXT_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<title>Holyrics View Text (Mock)</title>
<style>
  body { margin: 0; background: #000; color: #fff; font-family: system-ui, sans-serif; padding: 24px; }
  .music_slide, .bible_slide { font-size: 32px; line-height: 1.4; }
  .bible-header { color: #ffd700; font-weight: 700; margin-right: 12px; }
</style>
</head>
<body>
<div id="mount"></div>
<script>
let lastRev = -1;
async function poll() {
  try {
    const res = await fetch("/api/current", { cache: "no-store" });
    const data = await res.json();
    const cur = data.current;
    if (cur.rev === lastRev) return;
    lastRev = cur.rev;
    const mount = document.getElementById("mount");
    if (cur.outage) {
      mount.innerHTML = "<div id='error'>Holyrics DOM unavailable (mock outage)</div>";
      return;
    }
    let visible = document.getElementById("visible");
    if (!visible) {
      mount.innerHTML = '<div id="visible"></div>';
      visible = document.getElementById("visible");
    }
    if (cur.kind === "music") {
      visible.innerHTML = '<div class="music_slide">' + cur.html + "</div>";
    } else if (cur.kind === "bible") {
      visible.innerHTML = '<div class="bible_slide">' + cur.html + "</div>";
    } else {
      visible.innerHTML = "";
    }
  } catch (e) {
    /* ignore transient poll error */
  }
}
poll();
setInterval(poll, 250);
</script>
</body>
</html>
"""


def create_mock_app() -> FastAPI:
    state: dict[str, Any] = {
        "id": "chorus",
        "kind": SLIDES["chorus"]["kind"],
        "html": SLIDES["chorus"]["html"],
        "outage": False,
        "rev": 1,
    }

    app = FastAPI(title="Mock Holyrics")

    @app.get("/")
    async def control_page():
        return HTMLResponse(CONTROL_HTML)

    @app.get("/view/text")
    async def view_text_page():
        return HTMLResponse(VIEW_TEXT_HTML)

    @app.get("/api/current")
    async def get_current():
        return JSONResponse({"current": state, "slides": SLIDES})

    @app.post("/api/slide")
    async def set_slide(data: dict = Body(...)):
        if "outage" in data:
            state["outage"] = bool(data["outage"])
            state["rev"] += 1
            return JSONResponse(state)

        if "id" in data:
            slide_id = str(data["id"])
            if slide_id not in SLIDES:
                raise HTTPException(status_code=404, detail=f"Unknown slide: {slide_id}")
            slide = SLIDES[slide_id]
            state["id"] = slide_id
            state["kind"] = slide["kind"]
            state["html"] = slide["html"]
            state["outage"] = False
            state["rev"] += 1
            return JSONResponse(state)

        kind = str(data.get("kind", "music"))
        if kind not in {"music", "bible", "empty"}:
            raise HTTPException(status_code=422, detail="kind must be music, bible, or empty")
        state["id"] = "custom"
        state["kind"] = kind
        state["html"] = str(data.get("html", ""))
        state["outage"] = False
        state["rev"] += 1
        return JSONResponse(state)

    return app


app = create_mock_app()


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.environ.get("MOCK_HOLYRICS_HOST", "127.0.0.1"),
        port=int(os.environ.get("MOCK_HOLYRICS_PORT", "8090")),
        log_level="warning",
    )
