import os
from datetime import date, datetime, timedelta

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv
from flask import Flask, flash, redirect, render_template, request, session, url_for

load_dotenv()
app = Flask(__name__)

app.secret_key = os.environ["SECRET_KEY"]
DATABASE_URL = os.environ["DATABASE_URL"]

def get_db():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)

def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS task_logs (
            id SERIAL PRIMARY KEY,
            date TEXT NOT NULL,
            condition INTEGER NOT NULL,
            task_name TEXT NOT NULL,
            done INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            memo TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS task_templates (
            id SERIAL PRIMARY KEY,
            condition INTEGER NOT NULL,
            name TEXT NOT NULL
        )
    """)
    count = conn.execute("SELECT COUNT(*) AS n FROM task_templates").fetchone()["n"]
    if count == 0:
        initial_data = {
            0: ["過去問10問", "参考書1セクション", "復習10分", "単語メモ10分"],
            1: ["過去問20問", "参考書2セクション", "復習20分", "単語メモ15分"],
            2: ["過去問30問", "参考書3セクション", "復習30分", "単語メモ20分"],
        }
        for condition, names in initial_data.items():
            for name in names:
                conn.execute("INSERT INTO task_templates (condition, name) VALUES (%s, %s)", (condition, name))
    conn.commit()
    conn.close()

init_db()

def save_logs(selected_tasks, condition, memo):
    today = date.today().isoformat()
    now = datetime.now().isoformat()
    conn = get_db()
    for task in selected_tasks:
        conn.execute(
            "INSERT INTO task_logs (date, condition, task_name, done, created_at, memo) VALUES (%s, %s, %s, %s, %s, %s)",
            (today, condition, task["name"], int(task["done"]), now, memo)
        )
    conn.commit()
    conn.close()

def completion_rate(tasks):
    if not tasks:
        return 0
    done_count = sum(1 for task in tasks if task["done"])
    return done_count / len(tasks) * 100

CONDITION_LABELS = {0: "よくない", 1: "普通", 2: "良い"}
CONDITION_COLORS = {0: "#0067C0", 1: "#F58220", 2: "#00B16B"}

def parse_condition(value):
    if value in ("0", "1", "2"):
        return int(value)
    return None

def make_tasks(condition):
    conn = get_db()
    rows = conn.execute("SELECT name FROM task_templates WHERE condition = %s ORDER BY id", (condition,)).fetchall()
    conn.close()

    tasks = []
    for row in rows:
        tasks.append({"name": row["name"], "done": False})
    return tasks

@app.route('/')
def index():
    return render_template("index.html")

@app.route('/tasks', methods=["POST"])
def tasks():
    condition = parse_condition(request.form.get("condition"))
    if condition is None:
        return redirect(url_for("index"))
    task_list = make_tasks(condition)
    return render_template("index.html", tasks=task_list, condition=condition)

@app.route('/start', methods=["POST"])
def start():
    condition = parse_condition(request.form.get("condition"))
    if condition is None:
        return redirect(url_for("index"))
    selected_names = request.form.getlist("selected_tasks")
    if not selected_names:
        task_list = make_tasks(condition)
        return render_template("index.html", tasks=task_list, condition=condition, message="タスクを1つ以上選択してください")
    selected_tasks = []
    for name in selected_names:
        selected_tasks.append({"name": name, "done": False})
    session["selected_tasks"] = selected_tasks
    session["condition"] = condition
    return render_template("start.html", tasks=selected_tasks, rate=completion_rate(selected_tasks))

@app.route('/complete', methods=["POST"])
def complete():
    selected_tasks = session.get("selected_tasks", [])
    if not selected_tasks:
        flash("作業中のデータが見つかりませんでした。最初からやり直してください。")
        return redirect(url_for("index"))
    index = request.form.get("task_index")
    if index is not None and index.isdigit() and int(index) < len(selected_tasks):
        selected_tasks[int(index)]["done"] = True
    session["selected_tasks"] = selected_tasks
    rate = completion_rate(selected_tasks)
    all_done = all(task["done"] for task in selected_tasks)
    if all_done:
        return render_template("complete.html", tasks=selected_tasks, rate=rate)

    return render_template("start.html", tasks=selected_tasks, rate=rate)

@app.route('/cancel', methods=["POST"])
def cancel():
    selected_tasks = session.get("selected_tasks", [])
    if not selected_tasks:
        flash("作業中のデータが見つかりませんでした。最初からやり直してください。")
        return redirect(url_for("index"))
    rate = completion_rate(selected_tasks)
    return render_template("cancel.html", tasks=selected_tasks, rate=rate)

@app.route('/save', methods=["POST"])
def save():
    memo = request.form.get("memo", "")
    selected_tasks = session.get("selected_tasks", [])
    condition = session.get("condition")
    if selected_tasks:
        save_logs(selected_tasks, condition, memo)
    session.pop("selected_tasks", None)
    session.pop("condition", None)
    return redirect(url_for("logs"))

@app.route('/logs')
def logs():
    conn = get_db()
    rows = conn.execute("SELECT * FROM task_logs ORDER BY created_at DESC, id ASC").fetchall()
    conn.close()
    sessions = []
    for row in rows:
        key = (row["condition"], row["created_at"])
        if sessions and sessions[-1]["key"] == key:
            sessions[-1]["tasks"].append(row)
        else:
            sessions.append({"key": key, "condition": CONDITION_LABELS[row["condition"]], "color": CONDITION_COLORS[row["condition"]], "created_at": row["created_at"], "memo": row["memo"], "tasks": [row]})
    for s in sessions:
        done = sum(1 for t in s["tasks"] if t["done"])
        s["rate"] = done / len(s["tasks"]) * 100
    return render_template("logs.html", sessions=sessions)

@app.route('/logs/delete', methods=["POST"])
def delete_log():
    created_at = request.form.get("created_at")
    if not created_at:
        return redirect(url_for("logs"))
    conn = get_db()
    conn.execute("DELETE FROM task_logs WHERE created_at = %s", (created_at,))
    conn.commit()
    conn.close()
    return redirect(url_for("logs"))

@app.route('/templates')
def templates():
    conn = get_db()
    rows = conn.execute("SELECT id, condition, name FROM task_templates ORDER BY id").fetchall()
    conn.close()
    groups=[]
    for condition in [2, 1, 0]:
        tasks = [row for row in rows if row["condition"] == condition]
        groups.append({"condition": CONDITION_LABELS[condition], "tasks": tasks})
    return render_template("task_templates.html", groups=groups)

@app.route('/templates/delete', methods=["POST"])
def delete_template():
    template_id = request.form.get("id")
    if not template_id or not template_id.isdigit():
        return redirect(url_for("templates"))
    conn = get_db()
    conn.execute("DELETE FROM task_templates WHERE id = %s", (int(template_id),))
    conn.commit()
    conn.close()
    return redirect(url_for("templates"))

@app.route('/templates/add', methods=["POST"])
def add_template():
    condition = parse_condition(request.form.get("condition"))
    task_name = request.form.get("name", "").strip()
    if condition is None or not task_name:
        flash("タスク名を入力してください。")
        return redirect(url_for("templates"))
    conn = get_db()
    conn.execute("INSERT INTO task_templates (condition, name) VALUES (%s, %s)", (condition, task_name))
    conn.commit()
    conn.close()
    return redirect(url_for("templates"))

@app.route('/templates/edit', methods=["POST"])
def edit_template():
    id = request.form.get("id")
    name = request.form.get("name", "").strip()
    if not id or not id.isdigit():
        return redirect(url_for("templates"))
    if not name:
        flash("タスク名を入力してください。")
        return redirect(url_for("templates"))
    conn = get_db()
    conn.execute("UPDATE task_templates SET name = %s WHERE id = %s", (name, int(id)))
    conn.commit()
    conn.close()
    return redirect(url_for("templates"))

@app.route('/stats')
def stats():
    standard_day = date.today() - timedelta(days=30)
    iso_day = standard_day.isoformat()
    rate_list = []
    composition_list = []

    conn = get_db()
    all_row = conn.execute("SELECT AVG(done)::float * 100 AS rate FROM task_logs").fetchone()
    rate_row = conn.execute("SELECT condition, AVG(done)::float * 100 AS rate FROM task_logs GROUP BY condition").fetchall()
    count_rows = conn.execute("SELECT condition, COUNT(DISTINCT created_at) AS cnt FROM task_logs WHERE date >= %s GROUP BY condition", (iso_day,)).fetchall()
    conn.close()

    all_ach = all_row["rate"]
    has_any = all_ach is not None
    if all_ach is None:
        all_ach = 0
    rate_by_condition = {}
    count_by_condition = {}
    for r in rate_row:
        rate_by_condition[r["condition"]] = r["rate"]
    for row in count_rows:
        count_by_condition[row["condition"]] = row["cnt"]
    total = sum(count_by_condition.values())
    has_recent = total != 0
    for c in [2,1,0]:
        achieve_rate = rate_by_condition.get(c)
        condition_ratio = (count_by_condition.get(c,0) / total) * 100 if has_recent else 0
        rate_list.append({"label": CONDITION_LABELS[c],"rate": achieve_rate,})
        composition_list.append({"label": CONDITION_LABELS[c], "color": CONDITION_COLORS[c] , "ratio": condition_ratio})
    if has_recent:
        cumulative = 0
        parts = []
        for item in composition_list:
            start = cumulative
            cumulative += item["ratio"]
            end = cumulative
            parts.append(f"{item['color']} {start}% {end}%")
        pie = "conic-gradient(" + ", ".join(parts) + ")"
    else:
        pie = "conic-gradient(#e0e0e0 0% 100%)"
    return render_template("stats.html", rate=all_ach, condition_by_rates=rate_list, composition_ratio=composition_list, pie=pie, has_recent=has_recent, has_any=has_any)

if __name__ == "__main__":
    app.run(debug=True)