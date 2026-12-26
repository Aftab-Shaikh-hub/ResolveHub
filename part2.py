"""Projects, clients, team, Kanban tasks, calendar, departments and alerts."""
import calendar
from datetime import date

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ai import DEPARTMENTS

COLUMNS = ["To Do", "In Progress", "Done"]
PROJECT_STATUS = ["On Track", "At Risk", "Completed"]


def setup(app, db, User, Complaint, Event):
    class Client(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        name = db.Column(db.String(80), nullable=False)
        email = db.Column(db.String(120))

    class Project(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        name = db.Column(db.String(120), nullable=False)
        client_id = db.Column(db.Integer, db.ForeignKey("client.id"))
        client = db.relationship(Client)
        progress = db.Column(db.Integer, default=0)
        status = db.Column(db.String(20), default="On Track")
        due = db.Column(db.Date)

    class Task(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        title = db.Column(db.String(120), nullable=False)
        user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
        user = db.relationship(User)
        status = db.Column(db.String(20), default="To Do")
        due = db.Column(db.Date)

    class Department(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        name = db.Column(db.String(40), unique=True, nullable=False)

    def is_boss():
        return current_user.role in ("admin", "manager")

    def require_boss():
        if not is_boss():
            abort(403)

    def parse_date(value):
        try:
            return date.fromisoformat(value)
        except (TypeError, ValueError):
            return None

    def assignable():
        if current_user.role == "admin":
            return User.query.all()
        if current_user.role == "manager" and current_user.department:
            return User.query.filter_by(department=current_user.department).all()
        return [current_user]

    def my_tasks():
        ids = [u.id for u in assignable()] + [current_user.id]
        return Task.query.filter(Task.user_id.in_(ids)).order_by(Task.due).all()

    def my_complaints():
        query = Complaint.query
        if current_user.role != "admin":
            query = query.filter(db.or_(Complaint.user_id == current_user.id,
                                        Complaint.category == current_user.department))
        return query.all()

    @app.route("/clients", methods=["GET", "POST"])
    @login_required
    def clients():
        require_boss()
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            if name:
                db.session.add(Client(name=name, email=request.form.get("email", "").strip()))
                db.session.commit()
            return redirect(url_for("clients"))
        return render_template("clients.html", items=Client.query.all())

    @app.route("/projects", methods=["GET", "POST"])
    @login_required
    def projects():
        if request.method == "POST":
            require_boss()
            pid = request.form.get("id", type=int)
            project = db.get_or_404(Project, pid) if pid else Project(
                name=request.form.get("name", "").strip(),
                client_id=request.form.get("client_id", type=int),
                due=parse_date(request.form.get("due")))
            project.progress = max(0, min(100, request.form.get("progress", 0, type=int)))
            status = request.form.get("status")
            project.status = status if status in PROJECT_STATUS else "On Track"
            if project.name:
                db.session.add(project)
                db.session.commit()
            return redirect(url_for("projects"))
        return render_template("projects.html", items=Project.query.all(), boss=is_boss(),
                               clients=Client.query.all(), statuses=PROJECT_STATUS)

    @app.route("/tasks", methods=["GET", "POST"])
    @login_required
    def tasks():
        if request.method == "POST":
            tid = request.form.get("id", type=int)
            status = request.form.get("status")
            if tid:
                task = db.get_or_404(Task, tid)
                if task not in my_tasks() or status not in COLUMNS:
                    abort(403)
                task.status = status
            else:
                require_boss()
                user = db.session.get(User, request.form.get("user_id", type=int))
                title = request.form.get("title", "").strip()
                if user not in assignable() or not title:
                    abort(403)
                db.session.add(Task(title=title, user_id=user.id,
                                    due=parse_date(request.form.get("due"))))
            db.session.commit()
            return redirect(url_for("tasks"))
        return render_template("tasks.html", items=my_tasks(), columns=COLUMNS,
                               people=assignable(), boss=is_boss())

    @app.route("/team")
    @login_required
    def team():
        require_boss()
        rows = [(u, Task.query.filter(Task.user_id == u.id, Task.status != "Done").count(),
                 Task.query.filter_by(user_id=u.id, status="Done").count())
                for u in assignable()]
        return render_template("team.html", rows=rows)

    @app.route("/calendar")
    @login_required
    def month_view():
        today = date.today()
        year = request.args.get("y", today.year, type=int)
        month = request.args.get("m", today.month, type=int)
        if not (1 <= month <= 12 and 2000 <= year <= 2100):
            year, month = today.year, today.month
        events = [(t.due, "Task: " + t.title) for t in my_tasks()]
        events += [(p.due, "Project: " + p.name) for p in Project.query.all()]
        events += [(c.deadline, "Complaint: " + c.title) for c in my_complaints()]
        weeks = [[(d, [text for when, text in events
                       if when == date(year, month, d)] if d else [])
                  for d in week] for week in calendar.monthcalendar(year, month)]
        previous = (year, month - 1) if month > 1 else (year - 1, 12)
        following = (year, month + 1) if month < 12 else (year + 1, 1)
        return render_template("calendar.html", weeks=weeks, previous=previous,
                               following=following,
                               title=f"{calendar.month_name[month]} {year}")

    @app.route("/alerts")
    @login_required
    def alerts():
        ids = [c.id for c in my_complaints()]
        items = Event.query.filter(Event.complaint_id.in_(ids)).order_by(Event.id.desc()).limit(30)
        return render_template("alerts.html", items=items.all())

    @app.route("/departments", methods=["POST"])
    @login_required
    def add_department():
        if current_user.role != "admin":
            abort(403)
        name = request.form.get("name", "").strip()[:40]
        if name and name not in DEPARTMENTS:
            db.session.add(Department(name=name))
            db.session.commit()
            DEPARTMENTS.append(name)
            flash("Department added.")
        return redirect(url_for("users"))

    with app.app_context():
        db.create_all()
        DEPARTMENTS.extend(d.name for d in Department.query.all() if d.name not in DEPARTMENTS)
