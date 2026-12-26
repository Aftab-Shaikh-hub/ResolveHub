import csv
import io
import os
import secrets
from datetime import date, datetime, timedelta

from flask import Flask, Response, abort, flash, redirect, render_template, request, session, url_for
from flask_login import LoginManager, UserMixin, current_user, login_required, login_user, logout_user
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

from ai import DEPARTMENTS, classify, find_duplicate

STATUSES = ["Open", "In Progress", "Resolved"]
ROLES = ["employee", "manager", "admin"]

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///resolvehub.db"
db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default="employee")
    department = db.Column(db.String(40), default="")


class Complaint(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(40))
    priority = db.Column(db.String(10))
    status = db.Column(db.String(20), default="Open")
    deadline = db.Column(db.Date)
    rating = db.Column(db.Integer)
    created = db.Column(db.DateTime, default=datetime.now)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    user = db.relationship("User")
    events = db.relationship("Event", order_by="Event.id")


class Event(db.Model):
    """One comment or one history entry."""
    id = db.Column(db.Integer, primary_key=True)
    complaint_id = db.Column(db.Integer, db.ForeignKey("complaint.id"))
    author = db.Column(db.String(80))
    text = db.Column(db.String(500))
    created = db.Column(db.DateTime, default=datetime.now)


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def csrf_token():
    session.setdefault("csrf", secrets.token_hex(16))
    return session["csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def check_csrf():
    if request.method == "POST":
        if not session.get("csrf") or request.form.get("csrf") != session["csrf"]:
            abort(400)


def visible():
    query = Complaint.query
    if current_user.role != "admin":
        query = query.filter(db.or_(Complaint.user_id == current_user.id,
                                    Complaint.category == current_user.department))
    return query.order_by(Complaint.id.desc())


def is_staff(c):
    return current_user.role == "admin" or current_user.department == c.category


def add_user(name, email, password, role="employee", department=""):
    db.session.add(User(name=name, email=email, role=role, department=department,
                        password=generate_password_hash(password)))


def log(c, text):
    c.events.append(Event(author=current_user.name, text=text[:500]))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if not name or not email or len(password) < 8:
            flash("Fill in all fields. Password must be at least 8 characters.")
        elif User.query.filter_by(email=email).first():
            flash("This email is already registered.")
        else:
            add_user(name, email, password)
            db.session.commit()
            flash("Account created. Please log in.")
            return redirect(url_for("login"))
    return render_template("auth.html", register=True)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = User.query.filter_by(email=request.form["email"].strip().lower()).first()
        if user and check_password_hash(user.password, request.form["password"]):
            login_user(user)
            target = "new" if request.args.get("next") == url_for("new") else "dashboard"
            return redirect(url_for(target))
        flash("Incorrect email or password.")
    return render_template("auth.html", register=False)


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def dashboard():
    items = visible().all()
    stats = {"Total": len(items),
             "Open": sum(c.status != "Resolved" for c in items),
             "Resolved": sum(c.status == "Resolved" for c in items),
             "Overdue": sum(c.status != "Resolved" and c.deadline < date.today() for c in items)}
    days = [date.today() - timedelta(days=n) for n in range(6, -1, -1)]
    counts = [sum(c.created.date() == d for c in items) for d in days]
    top = max(counts) or 1
    points = [(20 + i * 60, 130 - n * 110 / top, n, d.strftime("%d %b"))
              for i, (d, n) in enumerate(zip(days, counts))]
    return render_template("dashboard.html", stats=stats, points=points, items=items[:5])


@app.route("/complaints")
@login_required
def complaints():
    q = request.args.get("q", "").strip()
    query = visible()
    if q:
        query = query.filter(db.or_(Complaint.title.contains(q), Complaint.description.contains(q)))
    return render_template("complaints.html", items=query.all(), q=q)


@app.route("/new", methods=["GET", "POST"])
@login_required
def new():
    if request.method == "POST":
        title = request.form["title"].strip()[:120]
        description = request.form["description"].strip()
        if title and description:
            text = f"{title} {description}"
            category, priority = classify(text)
            others = [(c.id, f"{c.title} {c.description}")
                      for c in Complaint.query.filter(Complaint.status != "Resolved")]
            duplicate = find_duplicate(text, others)
            days = {"High": 1, "Medium": 3, "Low": 7}[priority]
            c = Complaint(title=title, description=description, category=category,
                          priority=priority, user_id=current_user.id,
                          deadline=date.today() + timedelta(days=days))
            db.session.add(c)
            log(c, "Created the complaint")
            if duplicate:
                log(c, f"Possible duplicate of complaint #{duplicate}")
                flash(f"A similar open complaint already exists (#{duplicate}).")
            db.session.commit()
            flash(f"Complaint submitted: {category}, {priority} priority.")
            return redirect(url_for("complaints"))
        flash("Enter both a title and a description.")
    return render_template("new.html")


@app.route("/complaint/<int:cid>", methods=["GET", "POST"])
@login_required
def detail(cid):
    c = db.get_or_404(Complaint, cid)
    owner = c.user_id == current_user.id
    if not (owner or is_staff(c)):
        abort(403)
    if request.method == "POST":
        comment = request.form.get("comment", "").strip()
        status = request.form.get("status")
        rating = request.form.get("rating", type=int)
        if comment:
            log(c, comment)
        if status in STATUSES and status != c.status and is_staff(c):
            c.status = status
            log(c, f"Changed status to {status}")
        if rating in range(1, 6) and owner and c.status == "Resolved":
            c.rating = rating
            log(c, f"Rated {rating}/5")
        db.session.commit()
        return redirect(url_for("detail", cid=cid))
    return render_template("detail.html", c=c, owner=owner, staff=is_staff(c), statuses=STATUSES)


@app.route("/export")
@login_required
def export():
    def safe(value):
        value = str(value)
        return "'" + value if value.startswith(("=", "+", "-", "@")) else value

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["ID", "Title", "Department", "Priority", "Status", "Deadline", "Rating"])
    for c in visible():
        writer.writerow([safe(v) for v in (c.id, c.title, c.category, c.priority,
                                           c.status, c.deadline, c.rating or "")])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=complaints.csv"})


@app.route("/users", methods=["GET", "POST"])
@login_required
def users():
    if current_user.role != "admin":
        abort(403)
    if request.method == "POST":
        user = db.get_or_404(User, request.form.get("user_id", type=int))
        role = request.form.get("role")
        department = request.form.get("department", "")
        if user.id != current_user.id and role in ROLES and department in DEPARTMENTS + [""]:
            user.role, user.department = role, department
            db.session.commit()
            flash(f"{user.name} updated.")
        return redirect(url_for("users"))
    return render_template("users.html", users=User.query.all(), roles=ROLES, departments=DEPARTMENTS)


import part2
part2.setup(app, db, User, Complaint, Event)

import part3
part3.setup(app, db, User, Complaint)

with app.app_context():
    db.create_all()
    if not User.query.first():
        secret = os.environ.get("ADMIN_PASSWORD")
        add_user("Admin", "admin@resolvehub.local", secret or "admin123", "admin")
        if not secret:
            add_user("IT Manager", "manager@resolvehub.local", "manager123", "manager", "IT")
            add_user("Employee", "employee@resolvehub.local", "employee123")
        db.session.commit()

if __name__ == "__main__":
    app.run()
