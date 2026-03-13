import os
import json
import base64
from datetime import datetime
from flask import Flask, request, jsonify
from flask_cors import CORS
from dotenv import load_dotenv
import firebase_admin
from firebase_admin import credentials, firestore
from alert import haversine, send_alert_email

# ── Load environment variables ───────────────────────────────────────────────
load_dotenv()

# ── Flask app ───────────────────────────────────────────────────────────────
app = Flask(__name__)
CORS(app)

# ── Firebase Initialization ─────────────────────────────────────────────────
def init_firebase():
    if firebase_admin._apps:
        return firebase_admin.get_app()

    b64_key = os.getenv("FIREBASE_SERVICE_ACCOUNT_BASE64")

    if b64_key:
        decoded = base64.b64decode(b64_key).decode("utf-8")
        service_account_info = json.loads(decoded)
        cred = credentials.Certificate(service_account_info)
    else:
        key_path = os.path.join(os.path.dirname(__file__), "serviceAccountKey.json")
        cred = credentials.Certificate(key_path)

    return firebase_admin.initialize_app(cred)


init_firebase()
db = firestore.client()

# ════════════════════════════════════════════════════════════════════════════
# HELPERS
# ════════════════════════════════════════════════════════════════════════════

def validate_report(data: dict):
    if not data:
        return "Request body is missing or not JSON."

    lat = data.get("lat")
    lon = data.get("lon")
    issue_type = data.get("type", "").strip()

    if lat is None or lon is None:
        return "lat and lon are required."

    try:
        lat = float(lat)
        lon = float(lon)
    except (ValueError, TypeError):
        return "lat and lon must be numbers."

    if not (-90 <= lat <= 90):
        return "lat must be between -90 and 90."

    if not (-180 <= lon <= 180):
        return "lon must be between -180 and 180."

    if not issue_type:
        return "type must not be empty."

    return None


def find_and_alert_nearby_users(issue_lat, issue_lon, issue_type):
    try:
        users_ref = (
            db.collection("users")
            .where("notifications_enabled", "==", True)
            .stream()
        )

        for user_doc in users_ref:
            user = user_doc.to_dict()

            u_lat = user.get("lat")
            u_lon = user.get("lon")
            u_email = user.get("email")

            if u_lat is None or u_lon is None or not u_email:
                continue

            distance_km = haversine(
                issue_lat, issue_lon,
                float(u_lat), float(u_lon)
            )

            if distance_km <= 5.0:
                map_link = f"https://www.google.com/maps?q={issue_lat},{issue_lon}"
                send_alert_email(u_email, issue_type, distance_km, map_link)

                print(f"[ALERT] Sent to {u_email} ({distance_km:.2f} km)")

    except Exception as e:
        print(f"[ALERT ERROR] {e}")


# ════════════════════════════════════════════════════════════════════════════
# ROUTES
# ════════════════════════════════════════════════════════════════════════════

# ── Root Route ──────────────────────────────────────────────────────────────
@app.route("/", methods=["GET"])
def home():
    return jsonify({
        "message": "SmartCity API running",
        "endpoints": [
            "/api/health",
            "/api/report",
            "/api/issues",
            "/api/alert"
        ]
    })


# ── Health Check ────────────────────────────────────────────────────────────
@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "message": "SmartCity API running",
        "timestamp": datetime.utcnow().isoformat()
    })


# ── Report Issue ────────────────────────────────────────────────────────────
@app.route("/api/report", methods=["POST"])
def report_issue():

    data = request.get_json(silent=True)
    error = validate_report(data)

    if error:
        return jsonify({"success": False, "error": error}), 400

    lat = float(data["lat"])
    lon = float(data["lon"])
    issue_type = data["type"].strip()
    confidence = float(data.get("confidence", 0))
    image_url = data.get("imageUrl", "")

    severity = (
        "HIGH" if confidence >= 80
        else "MEDIUM" if confidence >= 60
        else "LOW"
    )

    try:
        doc_ref, _ = db.collection("issues").add({
            "type": issue_type,
            "confidence": confidence,
            "severity": severity,
            "lat": lat,
            "lon": lon,
            "imageUrl": image_url,
            "status": "open",
            "timestamp": firestore.SERVER_TIMESTAMP
        })

        issue_id = doc_ref.id
        print(f"[FIRESTORE] Saved issue {issue_id}")

    except Exception as e:
        print(f"[FIRESTORE ERROR] {e}")
        return jsonify({"success": False, "error": "Database write failed"}), 500

    find_and_alert_nearby_users(lat, lon, issue_type)

    return jsonify({
        "success": True,
        "id": issue_id,
        "severity": severity
    }), 201


# ── Get Issues ──────────────────────────────────────────────────────────────
@app.route("/api/issues", methods=["GET"])
def get_issues():

    status_filter = request.args.get("status")

    try:
        ref = db.collection("issues")

        if status_filter in ("open", "resolved"):
            ref = ref.where("status", "==", status_filter)

        docs = ref.order_by(
            "timestamp",
            direction=firestore.Query.DESCENDING
        ).stream()

        issues = []

        for doc in docs:
            data = doc.to_dict()
            ts = data.get("timestamp")

            data["timestamp"] = (
                ts.isoformat() if hasattr(ts, "isoformat") else str(ts)
            )

            data["id"] = doc.id
            issues.append(data)

        return jsonify({
            "success": True,
            "count": len(issues),
            "issues": issues
        })

    except Exception as e:
        print(f"[GET ISSUES ERROR] {e}")
        return jsonify({
            "success": False,
            "error": "Failed to fetch issues"
        }), 500


# ── Manual Alert ────────────────────────────────────────────────────────────
@app.route("/api/alert", methods=["POST"])
def manual_alert():

    data = request.get_json(silent=True)

    if not data:
        return jsonify({"success": False, "error": "No JSON body"}), 400

    to_email = data.get("to_email", "").strip()
    issue_type = data.get("issue_type", "issue")
    distance = float(data.get("distance_km", 0))

    lat = data.get("lat", 9.9252)
    lon = data.get("lon", 78.1198)

    if not to_email:
        return jsonify({"success": False, "error": "to_email required"}), 400

    map_link = f"https://www.google.com/maps?q={lat},{lon}"

    try:
        send_alert_email(to_email, issue_type, distance, map_link)

        return jsonify({
            "success": True,
            "message": f"Alert sent to {to_email}"
        })

    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ── Resolve Issue ───────────────────────────────────────────────────────────
@app.route("/api/issues/<issue_id>/resolve", methods=["PATCH"])
def resolve_issue(issue_id):

    data = request.get_json(silent=True) or {}
    note = data.get("resolvedNote", "").strip()

    try:
        db.collection("issues").document(issue_id).update({
            "status": "resolved",
            "resolvedNote": note,
            "resolvedAt": firestore.SERVER_TIMESTAMP
        })

        return jsonify({
            "success": True,
            "id": issue_id
        })

    except Exception as e:
        print(f"[RESOLVE ERROR] {e}")

        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


# ── Run App ─────────────────────────────────────────────────────────────────
if __name__ == "__main__":

    port = int(os.getenv("PORT", 5000))

    app.run(
        host="0.0.0.0",
        port=port,
        debug=os.getenv("FLASK_ENV") == "development"
    )