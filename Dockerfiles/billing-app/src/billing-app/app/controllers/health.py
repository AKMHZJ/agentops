from flask import Blueprint, jsonify

health_bp = Blueprint("health_bp", __name__, url_prefix="/health")

@health_bp.route("/", methods=["GET"])
def health_check():
    return jsonify({"status": "UP"}), 200
