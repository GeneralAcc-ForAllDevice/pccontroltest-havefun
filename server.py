import io
import os
import socket
import subprocess
import tempfile
from pathlib import Path
from flask import Flask, request, jsonify, send_file

app = Flask(__name__)

# စတင်အသုံးပြုမယ့် default directory
cwd = str(Path.cwd().resolve())


@app.route("/ping", methods=["GET"])
def ping_server():
    return jsonify({
        "status": "ok",
        "service": "LaptopRemote",
        "hostname": socket.gethostname(),
        "user": os.environ.get("USERNAME") or os.environ.get("USER") or "unknown"
    })


@app.route("/ls", methods=["GET"])
def list_files():
    global cwd
    raw_path = request.args.get("path", cwd)

    try:
        target = Path(raw_path).resolve()

        if not target.is_dir():
            return jsonify({"error": "Not a directory"}), 400

        files = []
        for item in target.iterdir():
            try:
                is_dir = item.is_dir()
                size = item.stat().st_size if is_dir or item.exists() else None
            except OSError:
                is_dir = False
                size = None

            files.append({
                "name": item.name,
                "is_dir": is_dir,
                "size": size
            })

        return jsonify({"files": files, "path": str(target)})

    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/download", methods=["GET"])
def download_file():
    raw_path = request.args.get("path", "")
    if not raw_path:
        return jsonify({"error": "Missing 'path' parameter"}), 400

    try:
        target = Path(raw_path).resolve(strict=True)

        if not target.is_file():
            return jsonify({"error": "Not a file"}), 400

        return send_file(
            str(target),
            as_attachment=True,
            download_name=target.name
        )

    except FileNotFoundError:
        return jsonify({"error": "File not found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/screenshot", methods=["GET"])
def take_screenshot():
    tmp_path = Path(tempfile.gettempdir()) / "_laptop_remote_screen.png"
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms, System.Drawing; "
        "$s = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        "$b = New-Object System.Drawing.Bitmap $s.Width, $s.Height; "
        "$g = [System.Drawing.Graphics]::FromImage($b); "
        "$g.CopyFromScreen($s.Location, [System.Drawing.Point]::Empty, $s.Size); "
        f"$b.Save('{str(tmp_path).replace(chr(39), chr(39)*2)}', [System.Drawing.Imaging.ImageFormat]::Png); "
        "$g.Dispose(); $b.Dispose()"
    )

    try:
        completed = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                ps_script
            ],
            capture_output=True,
            text=True,
            timeout=20
        )
        if completed.returncode != 0 or not tmp_path.is_file():
            return jsonify({
                "error": "Failed to capture screenshot",
                "stderr": completed.stderr
            }), 500

        data = tmp_path.read_bytes()
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass

        return send_file(
            io.BytesIO(data),
            mimetype="image/png",
            as_attachment=True,
            download_name="laptop_screenshot.png"
        )
    except subprocess.TimeoutExpired:
        return jsonify({"error": "Screenshot timed out"}), 408
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/exec", methods=["POST"])
def exec_command():
    global cwd
    data = request.get_json(silent=True) or {}
    cmd = data.get("cmd") or data.get("command") or request.form.get("cmd") or request.form.get("command")

    if not cmd:
        return jsonify({"error": "Missing 'cmd' or 'command'"}), 400

    stripped = cmd.strip()

    if stripped.lower().startswith("cd ") or stripped.lower().startswith("set-location "):
        new_dir = stripped.split(maxsplit=1)[1].strip().strip('"').strip("'")
        target_dir = (Path(cwd) / new_dir).resolve() if not Path(new_dir).is_absolute() else Path(new_dir).resolve()
        if target_dir.is_dir():
            cwd = str(target_dir)
            return jsonify({
                "cwd": cwd,
                "stdout": "",
                "stderr": "",
                "returncode": 0
            })
        return jsonify({
            "cwd": cwd,
            "stdout": "",
            "stderr": f"Directory not found: {new_dir}",
            "returncode": 1
        })

    try:
        completed = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                cmd
            ],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=60
        )
        return jsonify({
            "cwd": cwd,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
            "returncode": completed.returncode
        })
    except subprocess.TimeoutExpired:
        return jsonify({"error": "Command timed out"}), 408
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)