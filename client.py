from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import re
import socket
import subprocess
import threading
import time
import requests


DEFAULT_PHONE_SAVE_DIR = "/sdcard/Download"


def get_save_dir() -> str:
    if os.path.isdir(DEFAULT_PHONE_SAVE_DIR) and os.access(DEFAULT_PHONE_SAVE_DIR, os.W_OK):
        return DEFAULT_PHONE_SAVE_DIR
    fallback = os.path.expanduser("~/downloads")
    os.makedirs(fallback, exist_ok=True)
    return fallback


def _is_private_or_lan_ip(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        a, b, c, d = [int(p) for p in parts]
    except ValueError:
        return False
    if not all(0 <= x <= 255 for x in (a, b, c, d)):
        return False
    if a in (0, 127) or a >= 224:
        return False
    return True


def detect_local_subnets() -> list[str]:
    """Detect all active local IPv4 /24 subnet prefixes (e.g. ['192.168.1', '192.168.43'])."""
    prefixes: list[str] = []

    def add_ip(ip_str: str):
        ip_str = ip_str.strip()
        if _is_private_or_lan_ip(ip_str):
            parts = ip_str.split(".")
            pref = f"{parts[0]}.{parts[1]}.{parts[2]}"
            if pref not in prefixes:
                prefixes.append(pref)

    # 1. Try /proc/net/fib_trie
    try:
        if os.path.exists("/proc/net/fib_trie"):
            with open("/proc/net/fib_trie", "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            for match in re.findall(r"\|--\s+(\d+\.\d+\.\d+\.\d+)", content):
                add_ip(match)
    except Exception:
        pass

    # 2. Try `ip route` or `ip addr`
    for cmd in (["ip", "route"], ["ip", "-4", "addr", "show", "scope", "global"]):
        try:
            out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=3)
            for match in re.findall(r"\b(\d+\.\d+\.\d+\.\d+)\b", out):
                add_ip(match)
        except Exception:
            pass

    # 3. Fallback UDP socket check
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(2.0)
        s.connect(("8.8.8.8", 80))
        add_ip(s.getsockname()[0])
        s.close()
    except Exception:
        pass

    return prefixes


def probe_host(ip: str, port: int, stop_event: threading.Event, timeout: float = 5.0) -> dict | None:
    if stop_event.is_set():
        return None
    url = f"http://{ip}:{port}/ping"
    try:
        r = requests.get(url, timeout=timeout)
        if r.status_code == 200:
            data = r.json()
            if data.get("service") == "LaptopRemote" or data.get("status") == "ok":
                return {
                    "ip": ip,
                    "port": port,
                    "hostname": data.get("hostname", "Unknown-PC"),
                    "user": data.get("user", ""),
                    "url": f"http://{ip}:{port}",
                }
    except Exception:
        pass
    return None


def _listen_for_scan_keys(stop_event: threading.Event, action_holder: dict):
    """Listen for 'q' (stop scan) or 'm' (switch to manual IP entry) while scanning."""
    while not stop_event.is_set():
        try:
            key = input().strip().lower()
        except (EOFError, KeyboardInterrupt):
            action_holder["action"] = "q"
            stop_event.set()
            break

        if key == "q":
            action_holder["action"] = "q"
            stop_event.set()
            break
        elif key == "m":
            action_holder["action"] = "m"
            stop_event.set()
            break


def scan_until_found(port: int = 5000, subnet: str | None = None) -> tuple[list[dict], str]:
    """
    Continuously scan detected/target subnets without short timeouts until at least one
    server is found, or user presses 'q' to stop or 'm' to enter IP manually.
    Returns (found_servers, stop_reason) where stop_reason is 'found', 'q', or 'm'.
    """
    stop_event = threading.Event()
    action_holder: dict[str, str] = {"action": ""}

    listener = threading.Thread(
        target=_listen_for_scan_keys,
        args=(stop_event, action_holder),
        daemon=True,
    )
    listener.start()

    round_num = 0
    found: list[dict] = []

    try:
        while not stop_event.is_set():
            round_num += 1
            prefixes = [subnet.strip()] if subnet else detect_local_subnets()
            if not prefixes:
                prefixes = ["192.168.1", "192.168.0", "192.168.43", "10.0.0"]

            print(f"\n[Round {round_num}] Scanning {prefixes} on port {port} ...")
            print("  -> စက်တွေ့တာနဲ့ ရပ်ပါမယ် | ရပ်ချင်ရင် 'q' | Manual ထည့်ချင်ရင် 'm' ရိုက်ပြီး Enter နှိပ်ပါ")

            seen_ips: set[str] = set()
            all_ips: list[str] = []
            for pref in prefixes:
                for i in range(1, 255):
                    ip = f"{pref}.{i}"
                    if ip not in seen_ips:
                        seen_ips.add(ip)
                        all_ips.append(ip)

            with ThreadPoolExecutor(max_workers=64) as pool:
                futures = [pool.submit(probe_host, ip, port, stop_event, 5.0) for ip in all_ips]
                for fut in as_completed(futures):
                    if stop_event.is_set():
                        break
                    res = fut.result()
                    if res:
                        found.append(res)
                        stop_event.set()
                        action_holder["action"] = "found"
                        break

                # If a server was found, do one quick pass on remaining futures that already finished
                if found:
                    for fut in futures:
                        if fut.done() and not fut.cancelled():
                            try:
                                extra = fut.result()
                                if extra and all(x["ip"] != extra["ip"] for x in found):
                                    found.append(extra)
                            except Exception:
                                pass

            if found:
                found.sort(key=lambda x: tuple(int(p) for p in x["ip"].split(".")))
                return found, "found"

            if stop_event.is_set():
                return [], action_holder.get("action") or "q"

            time.sleep(0.5)
    finally:
        stop_event.set()

    return found, action_holder.get("action") or "q"


def select_target_interactive(port: int = 5000, subnet: str | None = None) -> tuple[str, str]:
    while True:
        servers, reason = scan_until_found(port=port, subnet=subnet)

        if reason == "m":
            return prompt_manual_connection()

        if servers:
            print(f"\nFound {len(servers)} active LaptopRemote server(s) (Scan stopped):")
            for idx, srv in enumerate(servers, start=1):
                user_part = f" ({srv['user']})" if srv.get("user") else ""
                print(f"  [{idx}] {srv['hostname']}{user_part} -> {srv['ip']}:{srv['port']}")
            print("  [R] Scan again")
            print("  [M] Enter IP & Port manually")

            choice = input("\nSelect server number (or R/M): ").strip()
            if choice.lower() == "r":
                subnet = None
                continue
            if choice.lower() == "m":
                return prompt_manual_connection()
            if choice.isdigit():
                num = int(choice)
                if 1 <= num <= len(servers):
                    chosen = servers[num - 1]
                    label = f"{chosen['hostname']} ({chosen['ip']}:{chosen['port']})"
                    return chosen["url"], label
            print("Invalid choice. Try again.")
        else:
            print("\nScan stopped (no server selected).")
            print("  [R] Scan again")
            print("  [S] Specify subnet prefix (e.g. 192.168.1)")
            print("  [M] Enter IP & Port manually")
            choice = input("\nChoose option [M]: ").strip().lower()
            if choice == "r":
                subnet = None
                continue
            if choice == "s":
                custom_sub = input("Subnet prefix (e.g. 192.168.1): ").strip()
                if custom_sub:
                    subnet = custom_sub
                continue
            return prompt_manual_connection()


def prompt_manual_connection() -> tuple[str, str]:
    print("\n=== Manual Connection ===")
    while True:
        ip = input("Laptop IP (e.g. 192.168.1.23): ").strip()
        if ip:
            break
        print("IP ထည့်ပေးပါ။")

    port_raw = input("Port [default 5000]: ").strip()
    port = port_raw if port_raw else "5000"
    url = f"http://{ip}:{port}"
    return url, f"{ip}:{port}"


def _unique_output_path(save_dir: str, filename: str) -> str:
    out_path = os.path.join(save_dir, filename)
    base, ext = os.path.splitext(out_path)
    counter = 1
    while os.path.exists(out_path):
        out_path = f"{base}_{counter}{ext}"
        counter += 1
    return out_path


def run_ls(base_url: str, path: str = ""):
    params = {"path": path} if path else {}
    r = requests.get(f"{base_url}/ls", params=params, timeout=15)
    r.raise_for_status()
    data = r.json()
    print(f"\n[Directory: {data.get('path')}]")
    for item in data.get("files", []):
        kind = "DIR " if item.get("is_dir") else "FILE"
        size = item.get("size")
        size_str = f"{size} B" if size is not None else "-"
        print(f"  {kind} | {size_str:>10} | {item.get('name')}")
    print()


def run_download(base_url: str, remote_path: str):
    save_dir = get_save_dir()
    os.makedirs(save_dir, exist_ok=True)

    r = requests.get(f"{base_url}/download", params={"path": remote_path}, stream=True, timeout=120)
    r.raise_for_status()

    filename = None
    cd = r.headers.get("Content-Disposition", "")
    if "filename=" in cd:
        filename = cd.split("filename=", 1)[1].strip().strip('"').strip("'")

    if not filename:
        filename = os.path.basename(remote_path.replace("\\", "/")) or "downloaded_file"

    out_path = _unique_output_path(save_dir, filename)

    total_bytes = 0
    with open(out_path, "wb") as f:
        for chunk in r.iter_content(chunk_size=16384):
            if chunk:
                f.write(chunk)
                total_bytes += len(chunk)

    print(f"[Saved to Phone] {out_path} ({total_bytes} bytes)\n")


def run_screenshot(base_url: str):
    save_dir = get_save_dir()
    os.makedirs(save_dir, exist_ok=True)

    r = requests.get(f"{base_url}/screenshot", stream=True, timeout=30)
    r.raise_for_status()

    out_path = _unique_output_path(save_dir, "laptop_screenshot.png")
    total_bytes = 0
    with open(out_path, "wb") as f:
        for chunk in r.iter_content(chunk_size=16384):
            if chunk:
                f.write(chunk)
                total_bytes += len(chunk)

    print(f"[Screenshot Saved] {out_path} ({total_bytes} bytes)\n")


def run_ps(base_url: str, ps_command: str):
    r = requests.post(f"{base_url}/exec", json={"cmd": ps_command, "shell": "powershell"}, timeout=65)
    r.raise_for_status()
    data = r.json()
    if data.get("cwd"):
        print(f"[CWD: {data['cwd']}]")
    if data.get("stdout"):
        print(data["stdout"], end="" if data["stdout"].endswith("\n") else "\n")
    if data.get("stderr"):
        print(f"[STDERR]\n{data['stderr']}", end="" if data["stderr"].endswith("\n") else "\n")
    print(f"[Exit Code: {data.get('returncode')}]\n")


def print_help(target_label: str, save_dir: str):
    print(f"\nConnected target : {target_label}")
    print(f"Phone save folder: {save_dir}")
    print("Commands:")
    print("  scan                  -> LAN ထဲက server.py run နေတဲ့ စက်တွေ ပြန်ရှာပြီး ရွေးချယ်ရန်")
    print("  ls [path]             -> Laptop folder ထဲက ဖိုင်/folder ကြည့်ရန်")
    print("  dl <laptop_file_path> -> Laptop မှ ဖိုင်ကို ဖုန်းထဲ ဆွဲယူရန်")
    print("  ss                    -> Laptop screen ကို screenshot ရိုက်ပြီး ဖုန်းထဲ သိမ်းရန်")
    print("  ps <powershell_cmd>   -> Laptop PowerShell command ခိုင်းရန်")
    print("  exit                  -> ထွက်ရန်")
    print("(မှတ်ချက်: 'scan', 'ls', 'dl', 'ss', 'exit' မဟုတ်တဲ့ စာတွေကို PowerShell command အနေနဲ့ ပို့ပေးပါမယ်)\n")


def main():
    save_dir = get_save_dir()
    base_url, target_label = select_target_interactive(port=5000)
    print_help(target_label, save_dir)

    while True:
        try:
            line = input("PS-Remote> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting...")
            break

        if not line:
            continue
        if line.lower() in ("exit", "quit"):
            break

        if line.lower() == "scan":
            base_url, target_label = select_target_interactive(port=5000)
            print_help(target_label, save_dir)

        elif line == "ls" or line.startswith("ls "):
            parts = line.split(maxsplit=1)
            target_path = parts[1].strip() if len(parts) > 1 else ""
            try:
                run_ls(base_url, target_path)
            except Exception as e:
                print(f"[Error] {e}\n")

        elif line.startswith("dl "):
            remote_file = line[3:].strip().strip('"').strip("'")
            if not remote_file:
                print("[Error] File path ထည့်ပေးပါ (ဥပမာ: dl C:\\Users\\test\\report.pdf)\n")
                continue
            try:
                run_download(base_url, remote_file)
            except Exception as e:
                print(f"[Error] {e}\n")

        elif line.lower() in ("ss", "screenshot"):
            try:
                run_screenshot(base_url)
            except Exception as e:
                print(f"[Error] {e}\n")

        else:
            cmd = line[3:].strip() if line.lower().startswith("ps ") else line
            try:
                run_ps(base_url, cmd)
            except Exception as e:
                print(f"[Error] {e}\n")


if __name__ == "__main__":
    main()