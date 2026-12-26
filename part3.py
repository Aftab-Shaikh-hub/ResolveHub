"""Photos, profile, help, attendance, leave, announcements and QR code."""
from datetime import date, datetime

import qrcode
import qrcode.image.svg
from flask import Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix

HELP = {
    ("wifi", "internet", "network"): "Restart the router, then forget and reconnect the Wi-Fi network.",
    ("password", "login", "email"): "Check Caps Lock. If it still fails, submit a password reset complaint.",
    ("printer", "print"): "Check power, paper and the selected printer, then restart it.",
    ("salary", "payslip", "reimbursement"): "Check the pay date, then submit a Finance complaint with the month.",
    ("ac", "fan", "light"): "Check the switch. Do not open electrical parts. Submit a Maintenance complaint.",
    ("leave", "attendance"): "Open the Leave page to check in or request leave.",
}


def image_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


def setup(app, db, User, Complaint):
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

    class Photo(db.Model):
        key = db.Column(db.String(40), primary_key=True)
        mime = db.Column(db.String(20))
        data = db.Column(db.LargeBinary)

    class Leave(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
        user = db.relationship(User)
        start = db.Column(db.Date)
        end = db.Column(db.Date)
        reason = db.Column(db.String(200))
        status = db.Column(db.String(20), default="Pending")

    class Attendance(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
        day = db.Column(db.Date)
        time = db.Column(db.String(5))

    class Announcement(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        text = db.Column(db.String(300))
        created = db.Column(db.DateTime, default=datetime.now)

    def can_approve(leave):
        if leave.user_id == current_user.id:
            return False
        return current_user.role == "admin" or bool(
            current_user.role == "manager" and current_user.department
            and leave.user.department == current_user.department)

    def check_photo_access(kind, item_id):
        if kind == "user" and item_id == current_user.id:
            return
        if kind == "complaint":
            c = db.get_or_404(Complaint, item_id)
            if (current_user.role == "admin" or c.user_id == current_user.id
                    or current_user.department == c.category):
                return
        abort(403)

    @app.route("/photo/<kind>/<int:item_id>", methods=["GET", "POST"])
    @login_required
    def photo(kind, item_id):
        check_photo_access(kind, item_id)
        key = f"{kind}:{item_id}"
        saved = db.session.get(Photo, key)
        if request.method == "POST":
            file = request.files.get("photo")
            data = file.read() if file else b""
            if image_type(data):
                db.session.merge(Photo(key=key, mime=image_type(data), data=data))
                db.session.commit()
                flash("Photo uploaded.")
            else:
                flash("Choose a PNG or JPG image under 2 MB.")
            if kind == "complaint":
                return redirect(url_for("detail", cid=item_id))
            return redirect(url_for("profile"))
        if not saved:
            abort(404)
        return Response(saved.data, mimetype=saved.mime, headers={"X-Content-Type-Options": "nosniff"})

    @app.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        if request.method == "POST":
            old = request.form.get("old", "")
            new = request.form.get("new", "")
            if check_password_hash(current_user.password, old) and len(new) >= 8:
                current_user.password = generate_password_hash(new)
                db.session.commit()
                flash("Password changed.")
            else:
                flash("Check the current password. The new one needs 8 characters.")
            return redirect(url_for("profile"))
        return render_template("profile.html")

    @app.route("/leave", methods=["GET", "POST"])
    @login_required
    def leave():
        today = date.today()
        mine = Attendance.query.filter_by(user_id=current_user.id)
        if request.method == "POST":
            action = request.form.get("action")
            if action == "checkin" and not mine.filter_by(day=today).first():
                db.session.add(Attendance(user_id=current_user.id, day=today,
                                          time=datetime.now().strftime("%H:%M")))
            elif action == "apply":
                try:
                    start = date.fromisoformat(request.form["start"])
                    end = date.fromisoformat(request.form["end"])
                except ValueError:
                    abort(400)
                if end < start:
                    flash("End date cannot be before start date.")
                else:
                    db.session.add(Leave(user_id=current_user.id, start=start, end=end,
                                         reason=request.form.get("reason", "")[:200]))
            elif action in ("Approved", "Rejected"):
                item = db.get_or_404(Leave, request.form.get("id", type=int))
                if not can_approve(item):
                    abort(403)
                item.status = action
            db.session.commit()
            return redirect(url_for("leave"))
        items = [(x, can_approve(x)) for x in Leave.query.order_by(Leave.id.desc())
                 if x.user_id == current_user.id or can_approve(x)]
        return render_template("leave.html", items=items,
                               days=mine.order_by(Attendance.day.desc()).limit(10).all())

    @app.route("/announcements", methods=["GET", "POST"])
    @login_required
    def announcements():
        if request.method == "POST":
            if current_user.role != "admin":
                abort(403)
            text = request.form.get("text", "").strip()[:300]
            if text:
                db.session.add(Announcement(text=text))
                db.session.commit()
            return redirect(url_for("announcements"))
        return render_template("announcements.html",
                               items=Announcement.query.order_by(Announcement.id.desc()).all())

    @app.route("/help")
    @login_required
    def help_page():
        question = request.args.get("q", "").strip()
        words = set(question.lower().replace("?", " ").split())
        answers = [answer for keys, answer in HELP.items() if words & set(keys)]
        return render_template("help.html", q=question, answers=answers)

    @app.route("/qr")
    @login_required
    def qr():
        link = url_for("new", _external=True)
        svg = qrcode.make(link, image_factory=qrcode.image.svg.SvgPathImage).to_string().decode()
        return render_template("qr.html", svg=svg, link=link)
