"""Netcat/comms tool implementations extracted from grid_tools.py."""

from __future__ import annotations

import os
import shlex
import sys
import time
from pathlib import Path

from grid_core.errors import note_swallowed

M = "#00FF00"
M_DIM = "green"


def _grid_tools():
    import grid_tools

    return grid_tools


def _tools():
    return _grid_tools().Tools


@staticmethod
def _nc_listen(params: str) -> str:
    import socket as _sk
    import ssl as _ssl
    parts = shlex.split(params)
    if not parts:
        return ("Usage: <port> [--udp] [--ssl] [--count N] [--timeout N] [--hex] [--response <msg>]\n"
                "  --udp        UDP mode (default: TCP)\n"
                "  --ssl        TLS/SSL mode\n"
                "  --count N    Accept N connections then stop (0 = infinite, default 1)\n"
                "  --timeout N  Per-connection timeout seconds (default 30)\n"
                "  --hex        Hex dump received data\n"
                "  --response S Send response string after receiving")
    port = parts[0]
    is_udp = "--udp" in parts
    use_ssl = "--ssl" in parts
    count = 1
    timeout = 30
    hex_dump = "--hex" in parts
    response_msg = None
    i = 1
    while i < len(parts):
        p = parts[i]
        if p == "--count" and i + 1 < len(parts):
            count = int(parts[i + 1]); i += 2; continue
        if p == "--timeout" and i + 1 < len(parts):
            timeout = int(parts[i + 1]); i += 2; continue
        if p == "--response" and i + 1 < len(parts):
            response_msg = parts[i + 1]; i += 2; continue
        if p.startswith("--"):
            i += 1; continue
        i += 1
    try:
        sock_type = _sk.SOCK_DGRAM if is_udp else _sk.SOCK_STREAM
        s = _sk.socket(_sk.AF_INET, sock_type)
        s.setsockopt(_sk.SOL_SOCKET, _sk.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", int(port)))
        if is_udp:
            s.settimeout(timeout)
            data, addr = s.recvfrom(8192)
            result = f"UDP datagram from {addr[0]}:{addr[1]}\n"
            if hex_dump:
                result += f"Hex: {data.hex()}\n"
            result += f"Data ({len(data)} bytes): {data.decode('utf-8', errors='replace')}"
            if response_msg:
                s.sendto(response_msg.encode(), addr)
            s.close()
            return result
        s.listen(5)
        results = []
        accepted = 0
        while count == 0 or accepted < count:
            s.settimeout(timeout)
            try:
                conn, addr = s.accept()
            except _sk.timeout:
                if accepted == 0:
                    s.close()
                    return f"Listener on port {port} timed out ({timeout}s)."
                break
            accepted += 1
            conn.settimeout(timeout)
            if use_ssl:
                try:
                    ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_SERVER)
                    ctx.load_cert_chain(certfile="cert.pem", keyfile="key.pem")
                    conn = ctx.wrap_socket(conn, server_side=True)
                except Exception as e:
                    conn.close()
                    results.append(f"  SSL error for {addr[0]}:{addr[1]}: {e}")
                    continue
            raw = b""
            try:
                while True:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
            except _sk.timeout:
                pass
            line = f"Connection #{accepted} from {addr[0]}:{addr[1]}"
            if hex_dump:
                line += f"\n  Hex: {raw.hex()}"
            line += f"\n  Received ({len(raw)} bytes): {raw.decode('utf-8', errors='replace')[:2000]}"
            if response_msg:
                conn.send(response_msg.encode())
                line += f"\n  Sent response: {response_msg[:200]}"
            conn.close()
            results.append(line)
        s.close()
        if not results:
            return f"Listener on port {port} stopped."
        return f"Listener on {port}:\n" + "\n\n".join(results)
    except _sk.timeout:
        return f"Listener on port {port} timed out ({timeout}s)."
    except ValueError:
        return "Invalid port number."
    except Exception as e:
        return f"Error: {e}"

@staticmethod
def _nc_connect(params: str) -> str:
    import socket as _sk
    import ssl as _ssl
    parts = shlex.split(params)
    if len(parts) < 2:
        return ("Usage: <host> <port> [--send <msg>] [--ssl] [--udp] [--timeout N] [--hex] [--wait]\n"
                "  --send <m>   Send message on connect\n"
                "  --ssl        TLS/SSL mode\n"
                "  --udp        UDP mode\n"
                "  --timeout N  Timeout seconds (default 15)\n"
                "  --hex        Hex dump response\n"
                "  --wait       Keep reading until timeout instead of single recv")
    host = parts[0]
    port = int(parts[1])
    send_msg = None
    use_ssl = "--ssl" in parts
    is_udp = "--udp" in parts
    timeout = 15
    hex_dump = "--hex" in parts
    wait_mode = "--wait" in parts
    i = 2
    while i < len(parts):
        p = parts[i]
        if p == "--send" and i + 1 < len(parts):
            send_msg = parts[i + 1]; i += 2; continue
        if p == "--timeout" and i + 1 < len(parts):
            timeout = int(parts[i + 1]); i += 2; continue
        i += 1
    try:
        sock_type = _sk.SOCK_DGRAM if is_udp else _sk.SOCK_STREAM
        s = _sk.socket(_sk.AF_INET, sock_type)
        s.settimeout(timeout)
        if is_udp:
            if send_msg:
                s.sendto(send_msg.encode(), (host, port))
            try:
                data, addr = s.recvfrom(8192)
            except _sk.timeout:
                s.close()
                return f"UDP {host}:{port} sent, no response ({timeout}s)."
            result = f"UDP response from {addr[0]}:{addr[1]} ({len(data)} bytes)\n"
            result += f"  Data: {data.decode('utf-8', errors='replace')}"
            if hex_dump:
                result += f"\n  Hex: {data.hex()}"
            s.close()
            return result
        s.connect((host, port))
        if use_ssl:
            ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = _ssl.CERT_NONE
            s = ctx.wrap_socket(s, server_hostname=host)
        if send_msg:
            s.send(send_msg.encode())
        raw = b""
        if wait_mode:
            try:
                while True:
                    chunk = s.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
            except _sk.timeout:
                pass
        else:
            try:
                raw = s.recv(8192)
            except _sk.timeout:
                pass
        s.close()
        result = f"Connected to {host}:{port}"
        if raw:
            result += f" ({len(raw)} bytes)\n  Data: {raw.decode('utf-8', errors='replace')[:2000]}"
            if hex_dump:
                result += f"\n  Hex: {raw.hex()}"
        else:
            result += " (no response)"
        return result
    except _sk.timeout:
        return f"Connection to {host}:{port} timed out ({timeout}s)."
    except ConnectionRefusedError:
        return f"Connection refused: {host}:{port}"
    except Exception as e:
        return f"Error: {e}"

@staticmethod
def _nc_scan(params: str) -> str:
    import socket as _sk
    import threading as _th
    parts = shlex.split(params)
    if not parts:
        return ("Usage: <host> [ports|--top N] [--timeout N] [--threads N] [--banner]\n"
                "  ports       Port range e.g. 22, 22-80, 22,80,443 (default: 1-1024)\n"
                "  --top N     Scan top N common ports\n"
                "  --timeout N Connect timeout (default 1.5s)\n"
                "  --threads N Concurrent threads (default 50)\n"
                "  --banner    Attempt service banner grab on open ports")
    host = parts[0]
    port_list = []
    timeout = 1.5
    max_threads = 50
    grab_banner = "--banner" in parts
    top_ports = []
    i = 1
    while i < len(parts):
        p = parts[i]
        if p == "--timeout" and i + 1 < len(parts):
            timeout = float(parts[i + 1]); i += 2; continue
        if p == "--threads" and i + 1 < len(parts):
            max_threads = int(parts[i + 1]); i += 2; continue
        if p == "--top" and i + 1 < len(parts):
            n = int(parts[i + 1])
            top_ports = [21,22,23,25,53,80,110,111,135,139,143,443,445,993,995,1433,1521,2049,3306,3389,5432,5900,5985,5986,6379,8080,8443,9000,9090,27017]
            port_list = top_ports[:n]; i += 2; continue
        if p.startswith("--"):
            i += 1; continue
        if not port_list:
            try:
                if "-" in p:
                    a, b = p.split("-", 1)
                    port_list = list(range(int(a.strip()), int(b.strip()) + 1))
                elif "," in p:
                    port_list = [int(x.strip()) for x in p.split(",")]
                else:
                    port_list = [int(p)]
            except ValueError:
                return f"Invalid port spec: {p}"
        i += 1
    if not port_list:
        port_list = list(range(1, 1025))
    results = {"open": [], "banners": {}}
    lock = _th.Lock()
    def _scan_port(p):
        s = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            if s.connect_ex((host, p)) == 0:
                with lock:
                    results["open"].append(p)
                if grab_banner:
                    try:
                        s.settimeout(3)
                        raw = s.recv(2048)
                        if raw:
                            banner = raw.decode("utf-8", errors="replace").strip()[:200]
                            with lock:
                                results["banners"][p] = banner
                    except Exception as exc:
                        note_swallowed(exc)
        except Exception as exc:
            note_swallowed(exc)
        finally:
            s.close()
    threads = []
    for p in port_list:
        t = _th.Thread(target=_scan_port, args=(p,), daemon=True)
        threads.append(t)
        t.start()
        while sum(1 for t2 in threads if t2.is_alive()) >= max_threads:
            time.sleep(0.05)
    for t in threads:
        t.join(timeout=10)
    open_ports = sorted(results["open"])
    if not open_ports:
        total = len(port_list)
        return f"No open ports found on {host} ({total} scanned, {timeout}s timeout)."
    lines = [f"Open ports on {host} ({len(open_ports)}/{len(port_list)}):"]
    for p in open_ports:
        line = f"  {p}/tcp"
        if p in results["banners"]:
            line += f"  {results['banners'][p][:80]}"
        lines.append(line)
    return "\n".join(lines)

@staticmethod
def _nc_banner_grab(params: str) -> str:
    import socket as _sk
    import ssl as _ssl
    parts = shlex.split(params)
    if len(parts) < 2:
        return ("Usage: <host> <port> [--ssl] [--timeout N] [--probe <hex>]\n"
                "  --ssl      Use TLS/SSL\n"
                "  --timeout  Timeout seconds (default 10)\n"
                "  --probe    Hex bytes to send as probe (e.g. '16 03 01' for TLS)")
    host = parts[0]
    port = int(parts[1])
    use_ssl = "--ssl" in parts
    timeout = 10
    probe = None
    i = 2
    while i < len(parts):
        p = parts[i]
        if p == "--timeout" and i + 1 < len(parts):
            timeout = int(parts[i + 1]); i += 2; continue
        if p == "--probe" and i + 1 < len(parts):
            try:
                probe = bytes(int(b, 16) for b in parts[i + 1].split())
            except Exception as exc:
                note_swallowed(exc)
            i += 2; continue
        i += 1
    try:
        s = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((host, port))
        if use_ssl:
            ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = _ssl.CERT_NONE
            s = ctx.wrap_socket(s, server_hostname=host)
            proto = s.cipher()
        else:
            proto = None
        if probe:
            s.send(probe)
        raw = s.recv(4096)
        s.close()
        if not raw:
            return f"Port {host}:{port} - no banner (empty response)"
        banner = raw.decode("utf-8", errors="replace").strip()[:1000]
        result = f"Banner from {host}:{port}:\n"
        if proto:
            result += f"  TLS: {proto[0]}\n"
        result += f"  Raw ({len(raw)} bytes): {banner}"
        result += f"\n  Hex: {raw.hex()}"
        return result
    except _sk.timeout:
        return f"Banner grab on {host}:{port} timed out ({timeout}s)."
    except ConnectionRefusedError:
        return f"Connection refused: {host}:{port}"
    except Exception as e:
        return f"Error: {e}"

@staticmethod
def _nc_transfer(params: str) -> str:
    import socket as _sk
    import os as _os
    parts = shlex.split(params)
    if len(parts) < 2:
        return ("Usage: send|recv <file> <host> <port> [--timeout N]\n"
                "  send <file> <host> <port>   Send file to remote\n"
                "  recv <file> <port>           Receive file (listen mode)")
    mode = parts[0].lower()
    timeout = 60
    if "--timeout" in parts:
        idx = parts.index("--timeout")
        if idx + 1 < len(parts):
            timeout = int(parts[idx + 1])
    try:
        if mode == "send":
            if len(parts) < 4:
                return "Usage: send <file> <host> <port>"
            fpath = parts[1]
            host = parts[2]
            port = int(parts[3])
            if not _os.path.exists(fpath):
                return f"File not found: {fpath}"
            fsize = _os.path.getsize(fpath)
            s = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect((host, port))
            s.send(f"{_os.path.basename(fpath)}|{fsize}\n".encode())
            time.sleep(0.1)
            with open(fpath, "rb") as f:
                while True:
                    chunk = f.read(8192)
                    if not chunk:
                        break
                    s.send(chunk)
            s.close()
            return f"Sent '{fpath}' ({fsize} bytes) to {host}:{port}"
        elif mode == "recv":
            if len(parts) < 3:
                return "Usage: recv <save_as> <port>"
            save_as = parts[1]
            port = int(parts[2])
            s = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
            s.setsockopt(_sk.SOL_SOCKET, _sk.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", port))
            s.listen(1)
            s.settimeout(timeout)
            conn, addr = s.accept()
            conn.settimeout(timeout)
            header = conn.recv(4096).decode("utf-8", errors="replace")
            if "|" in header:
                fname, fsize_s = header.split("|", 1)
                fsize = int(fsize_s.strip())
            else:
                fname = save_as
                fsize = 0
            save_path = save_as if save_as else fname
            received = 0
            with open(save_path, "wb") as f:
                if header and "|" in header:
                    pass
                else:
                    f.write(header.encode())
                    received += len(header)
                while received < fsize or fsize == 0:
                    chunk = conn.recv(8192)
                    if not chunk:
                        break
                    f.write(chunk)
                    received += len(chunk)
            conn.close()
            s.close()
            return f"Received '{save_path}' ({received} bytes) from {addr[0]}:{addr[1]}"
        else:
            return "Mode must be 'send' or 'recv'."
    except _sk.timeout:
        return f"Transfer timed out ({timeout}s)."
    except Exception as e:
        return f"Transfer error: {e}"

@staticmethod
def _nc_proxy(params: str) -> str:
    import socket as _sk
    import selectors as _sel
    parts = shlex.split(params)
    if len(parts) < 2:
        return ("Usage: <listen_port> <forward_host> <forward_port> [--timeout N]\n"
                "  Starts a TCP proxy: listen_port -> forward_host:forward_port")
    listen_port = int(parts[0])
    fwd_host = parts[1]
    fwd_port = int(parts[2]) if len(parts) > 2 else 80
    timeout = 30
    if "--timeout" in parts:
        idx = parts.index("--timeout")
        if idx + 1 < len(parts):
            timeout = int(parts[idx + 1])
    try:
        listener = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
        listener.setsockopt(_sk.SOL_SOCKET, _sk.SO_REUSEADDR, 1)
        listener.bind(("0.0.0.0", listen_port))
        listener.listen(10)
        listener.settimeout(timeout)
        conn, addr = listener.accept()
        conn.settimeout(15)
        upstream = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
        upstream.settimeout(15)
        upstream.connect((fwd_host, fwd_port))
        sel = _sel.DefaultSelector()
        sel.register(conn, _sel.EVENT_READ)
        sel.register(upstream, _sel.EVENT_READ)
        log = []
        log.append(f"Proxy: {addr[0]}:{addr[1]} -> {fwd_host}:{fwd_port}")
        while True:
            for key, _ in sel.select(timeout=5):
                if key.fileobj is conn:
                    data = conn.recv(4096)
                    if not data:
                        sel.unregister(conn); sel.unregister(upstream); conn.close(); upstream.close()
                        log.append("  Connection closed.")
                        return "\n".join(log)
                    upstream.send(data)
                    log.append(f"  >> {len(data)} bytes to {fwd_host}:{fwd_port}")
                elif key.fileobj is upstream:
                    data = upstream.recv(4096)
                    if not data:
                        sel.unregister(upstream); sel.unregister(conn); upstream.close(); conn.close()
                        log.append("  Upstream closed.")
                        return "\n".join(log)
                    conn.send(data)
                    log.append(f"  << {len(data)} bytes from {fwd_host}:{fwd_port}")
    except _sk.timeout:
        return f"Proxy on port {listen_port} timed out ({timeout}s)."
    except Exception as e:
        return f"Proxy error: {e}"

@staticmethod
def _nc_chat(params: str) -> str:
    import socket as _sk
    import datetime as _dt
    import threading as _th
    parts = shlex.split(params)

    if "--connect" in parts:
        idx = parts.index("--connect")
        target = parts[idx + 1] if idx + 1 < len(parts) else "localhost"
        cport = parts[idx + 2] if idx + 2 < len(parts) else parts[0] if parts[0] != "--connect" else "9999"
        if cport == target or cport.startswith("--"):
            cport = "9999"
        try:
            c = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
            c.settimeout(15)
            c.connect((target, int(cport)))
            log = [f"[+] Connected to {target}:{cport}"]
            _grid_tools().console.print(f"  [{M}][+] Connected to {target}:{cport}[/]")
            while True:
                try:
                    d = c.recv(4096)
                    if not d:
                        break
                    sys.stdout.write(d.decode(errors="replace"))
                    sys.stdout.flush()
                except _sk.timeout:
                    pass
                msg = _grid_tools().read_input(f"  [bold {M}]chat[/]")
                if msg.lower() in ("bye", "quit", "exit", "/quit"):
                    c.send((msg + "\n").encode())
                    log.append(f"[-] Sent '{msg}', disconnecting.")
                    break
                c.send((msg + "\n").encode())
                log.append(f"[<] {msg[:200]}")
                try:
                    d = c.recv(4096)
                    if d:
                        sys.stdout.write(d.decode(errors="replace"))
                        sys.stdout.flush()
                        log.append(f"[>] Received response")
                except _sk.timeout:
                    pass
            c.close()
            log.append("[*] Client session ended.")
            return "\n".join(log)
        except _sk.timeout:
            return f"[-] Connection to {target}:{cport} timed out."
        except ConnectionRefusedError:
            return f"[-] Connection refused: {target}:{cport}"
        except Exception as e:
            return f"[-] Connect error: {e}"

    port = parts[0] if parts else "9999"
    timeout = 86400
    if "--timeout" in parts:
        idx = parts.index("--timeout")
        if idx + 1 < len(parts):
            timeout = int(parts[idx + 1])
    log = []
    try:
        local_ip = _sk.gethostbyname(_sk.gethostname())
        public_ip = "<public-ip>"
        if local_ip.startswith("127."):
            try:
                s_test = _sk.socket(_sk.AF_INET, _sk.SOCK_DGRAM)
                s_test.connect(("8.8.8.8", 80))
                local_ip = s_test.getsockname()[0]
                s_test.close()
            except Exception:
                local_ip = "<your-local-ip>"
        try:
            import urllib.request as _ur
            with _ur.urlopen("https://api.ipify.org", timeout=5) as _resp:
                public_ip = _resp.read().decode().strip()
        except Exception:
            public_ip = "<your-public-ip>"
        forwarded = False
        try:
            import subprocess as _sp
            r = _sp.run(["netsh", "interface", "portproxy", "add", "v4tov4",
                         f"listenport={port}", f"connectport={port}",
                         f"connectaddress={local_ip}"],
                        capture_output=True, text=True, timeout=10)
            if r.returncode == 0:
                forwarded = True
                _grid_tools().console.print(f"  [{M}][+] Port {port} forwarded via Windows netsh[/]")
        except Exception as exc:
            note_swallowed(exc)
        if not forwarded:
            try:
                _grid_tools()._pip_install("miniupnpc")
                import miniupnpc as _upnp
                u = _upnp.UPnP()
                u.discoverdelay = 200
                u.discover()
                u.selectigd()
                u.addportmapping(port, "TCP", local_ip, port, "GRID netcat chat", "")
                forwarded = True
                _grid_tools().console.print(f"  [{M}][+] Port {port} forwarded via UPnP (miniupnpc)[/]")
            except Exception as exc:
                note_swallowed(exc)
        if not forwarded:
            try:
                _grid_tools()._pip_install("upnpclient")
                import upnpclient as _upnp
                devices = _upnp.discover()
                for d in devices:
                    if hasattr(d, "WANIPConn1"):
                        d.WANIPConn1.AddPortMapping(
                            NewRemoteHost="",
                            NewExternalPort=port,
                            NewProtocol="TCP",
                            NewInternalPort=port,
                            NewInternalClient=local_ip,
                            NewEnabled="1",
                            NewPortMappingDescription="GRID netcat chat",
                            NewLeaseDuration=0,
                        )
                        forwarded = True
                        _grid_tools().console.print(f"  [{M}][+] Port {port} forwarded via UPnP (upnpclient)[/]")
                        break
            except Exception as exc:
                note_swallowed(exc)
        share_msg = (
            f"To connect to me:\n"
            f"  nc {public_ip} {port}\n"
        )
        if not forwarded:
            share_msg += (
                f"\nGRID could not auto-forward port {port}.\n"
                f"Forward port {port} on your router to {local_ip}:{port} manually.\n"
            )
        _grid_tools().console.print(f"  [{M}][+] Starting netcat chat on port {port}[/]")
        mode = "llm" if "--llm" in parts else ("relay" if "--relay" in parts else "")
        if not mode:
            try:
                if hasattr(console, "_live_render") and _grid_tools().console._live_render:
                    _grid_tools().console._live_render.stop()
                    _grid_tools().console._live_render = None
            except Exception as exc:
                note_swallowed(exc)
            try:
                import msvcrt as _ms
                _have_msvcrt = True
            except ImportError:
                _have_msvcrt = False
            _grid_tools().console.print(f"  [{M}]Select chat mode:[/]")
            _grid_tools().console.print(f"    [{M_DIM}][1][/]  [{M}]LLM Transmission[/]     [{M_DIM}]AI responds to your friend[/]")
            _grid_tools().console.print(f"    [{M_DIM}][2][/]  [{M}]Free Transmission[/]   [{M_DIM}]You reply manually, no AI[/]")
            _grid_tools().console.print(f"  [{M}]Press 1 or 2[/] ... ", end="")
            while True:
                try:
                    if _have_msvcrt:
                        ch = _ms.getch()
                        if ch in (b"1", b"2"):
                            print(ch.decode())
                            mode = "llm" if ch == b"1" else "relay"
                            break
                    else:
                        mc = input().strip()
                        if mc in ("1", "2"):
                            mode = "llm" if mc == "1" else "relay"
                            break
                except (EOFError, KeyboardInterrupt):
                    mode = "relay"
                    break
        _grid_tools().console.print(f"  [{M}][+] Mode: {'LLM Transmission' if mode == 'llm' else 'Free Transmission'}[/]")
        _grid_tools().console.print()
        _grid_tools().console.print(f"  [{M}]═══ INTERNATIONAL COMMS — SHARE THIS ═══[/]")
        _grid_tools().console.print()
        if mode == "llm":
            _grid_tools().console.print(f"  [{M_DIM}]Your friend will chat with GRID's AI (LLM).[/]")
            _grid_tools().console.print(f"  [{M_DIM}]They just type messages, the AI responds automatically.[/]")
        else:
            _grid_tools().console.print(f"  [{M_DIM}]You will relay messages manually (no AI).[/]")
            _grid_tools().console.print(f"  [{M_DIM}]Friend sends a message, you type back in GRID.[/]")
        _grid_tools().console.print()
        _grid_tools().console.print(f"  [{M_DIM}]Send this to your friend:[/]")
        _grid_tools().console.print(f"  [{M_DIM}]  ── Friend has netcat ──[/]")
        _grid_tools().console.print(f"  [{M}]    nc {public_ip} {port}[/]")
        if public_ip != local_ip:
            _grid_tools().console.print(f"  [{M_DIM}]    (local: nc {local_ip} {port})[/]")
        _grid_tools().console.print()
        _grid_tools().console.print(f"  [{M_DIM}]  ── Friend has Python (no netcat) ──[/]")
        py_cmd = (
            f'python -c "import socket as s;s=s.socket();'
            f"s.connect(('{public_ip}',{port}));"
            f"print(s.recv(4096).decode());"
            f"[s.send((input()+'\\n').encode()) or print(s.recv(4096).decode(),end='') "
            f"for _ in iter(lambda:0,1)]\""
        )
        _grid_tools().console.print(f"  [{M}]    {py_cmd}[/]")
        _grid_tools().console.print()
        if not forwarded:
            _grid_tools().console.print(f"  [{M_DIM}]  ⚠ Port {port} needs forwarding on router → {local_ip}:{port}[/]")
            _grid_tools().console.print(f"  [{M_DIM}]    Without it, only local connections work.[/]")
            _grid_tools().console.print()
        if "share" in parts or "--share" in parts:
            from rich.prompt import Confirm as _Confirm
            make_files = _Confirm.ask(f"  [{M}]Create shareable .bat+.py client files on your Desktop?[/]")
            if make_files:
                desktop = Path.home() / "Desktop"
                batch_file = desktop / f"grid_connect_{public_ip}_{port}.bat"
                py_file = desktop / f"grid_connect_{public_ip}_{port}.py"
                py_code = (
                    f'import socket as s,time as t\n'
                    f'c=s.socket();c.settimeout(15)\n'
                    f'c.connect(("{public_ip}",{port}))\n'
                    f'print(c.recv(4096).decode(),end="")\n'
                    f'while 1:\n'
                    f'  m=input()\n'
                    f'  c.send((m+"\\n").encode())\n'
                    f'  if m.lower() in ("bye","quit","exit"): break\n'
                    f'  t.sleep(0.3)\n'
                    f'  try:\n'
                    f'    print(c.recv(4096).decode(),end="")\n'
                    f'  except: pass\n'
                    f'c.close()\n'
                )
                py_file.write_text(py_code)
                batch_content = (
                    f'@echo off\n'
                    f'title GRID Chat - {public_ip}:{port}\n'
                    f'echo GRID Chat Client\n'
                    f'echo Connecting to {public_ip}:{port} ...\n'
                    f'python "{py_file}"\n'
                    f'if errorlevel 1 (\n'
                    f'  echo Python not found - install from https://python.org\n'
                    f'  echo Or run:  winget install Python.Python\n'
                    f'  pause\n'
                    f'  exit /b 1\n'
                    f')\n'
                    f'pause\n'
                )
                batch_file.write_text(batch_content)
                _grid_tools().console.print(f"  [{M}][+] Files saved:[/]")
                _grid_tools().console.print(f"  [{M_DIM}]  {batch_file}[/]")
                _grid_tools().console.print(f"  [{M_DIM}]  {py_file}[/]")
                _grid_tools().console.print(f"  [{M_DIM}]  Friend double-clicks .bat (auto-installs Python if needed).[/]")
        _have_msvcrt = False
        try:
            import msvcrt as _ms
            _have_msvcrt = True
        except ImportError:
            pass

        def _check_esc() -> bool:
            if _have_msvcrt and _ms.kbhit():
                return _ms.getch() == b'\x1b'
            return False

        def _save_log(lines: list, pt: str):
            try:
                ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                fname = Path(f"grid_chat_{pt}_{ts}.log")
                fname.write_text("\n".join(lines), encoding="utf-8")
                _grid_tools().console.print(f"  [{M_DIM}]Chat log saved: {fname}[/]")
            except Exception as e:
                _grid_tools().console.print(f"  [{M_DIM}]Failed to save log: {e}[/]")

        _grid_tools().console.print(f"  [{M_DIM}]Waiting for connection (timeout: {timeout}s)...[/]")
        _grid_tools().console.print(f"  [{M_DIM}]Press ESC to cancel[/]")
        s = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
        s.setsockopt(_sk.SOL_SOCKET, _sk.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", int(port)))
        s.listen(1)
        s.settimeout(1)
        conn = None
        while True:
            if _check_esc():
                _grid_tools().console.print(f"  [{M}][-] Cancelled by user (ESC).[/]")
                s.close()
                log.append("[*] Cancelled by user.")
                _save_log(log, port)
                return "[*] Cancelled."
            try:
                conn, addr = s.accept()
                break
            except _sk.timeout:
                continue
        _grid_tools().console.print(f"  [{M}][+] Connection from {addr[0]}:{addr[1]}[/]")
        conn.settimeout(timeout)
        log.append(f"[+] Connection from {addr[0]}:{addr[1]} on port {port}")

        banner = (
            "\x1b[92m"
            "  ╔══════════════════════════════════════╗\n"
            "  ║     GRID v3  —  Netcat Session      ║\n"
            "  ║                                      ║\n"
            "  ║   Connection established.            ║\n"
            f"║   Mode: {'LLM chat' if mode == 'llm' else 'User relay':36s}║\n"
            "  ║   Type 'bye' to exit.                ║\n"
            "  ╚══════════════════════════════════════╝\n"
            "\x1b[0m"
        )
        conn.send(banner.encode())
        prompt_str = "\x1b[92mgrid@shell:~$ \x1b[0m"
        if mode == "llm":
            greeting = "\x1b[92m[*] LLM mode — I'll respond to your messages.\n\x1b[0m"
        else:
            greeting = "\x1b[92m[*] Relay mode — waiting for operator to respond.\n\x1b[0m"
        conn.send(greeting.encode())
        conn.send(prompt_str.encode())
        while True:
            if _check_esc():
                conn.send(b"\x1b[92m[*] Operator disconnected.\n\x1b[0m")
                log.append("[-] Operator pressed ESC, ending chat.")
                _grid_tools().console.print(f"  [{M}][-] You pressed ESC, ending chat.[/]")
                break
            raw = b""
            try:
                conn.settimeout(1)
                while True:
                    if _check_esc():
                        raise KeyboardInterrupt
                    ch = conn.recv(1)
                    if not ch:
                        break
                    if ch == b"\n":
                        break
                    raw += ch
            except _sk.timeout:
                pass
            except KeyboardInterrupt:
                conn.send(b"\x1b[92m[*] Operator disconnected.\n\x1b[0m")
                log.append("[-] Operator pressed ESC, ending chat.")
                _grid_tools().console.print(f"  [{M}][-] You pressed ESC, ending chat.[/]")
                break
            msg = raw.decode("utf-8", errors="replace").strip()
            if not msg:
                conn.send(prompt_str.encode())
                continue
            if msg.lower() in ("bye", "goodbye", "exit", "quit", "disconnect", "/quit", "/exit"):
                conn.send(b"\x1b[92m[*] Disconnecting. Goodbye.\n\x1b[0m")
                log.append(f"[-] Client disconnected: '{msg}'")
                _grid_tools().console.print(f"  [{M}][-] Client said '{msg}', closing.[/]")
                break
            log.append(f"[<] {msg[:500]}")
            _grid_tools().console.print(f"  [{M}][Client] {msg}[/]")
            if mode == "llm":
                try:
                    cfg = _grid_tools().load_config()
                    model = cfg.get("model", "gemma2:2b")
                    url = cfg.get("base_url", "http://localhost:11434")
                    cli = _grid_tools()._ollama.Client(host=url)
                    resp = cli.chat(model=model, messages=[
                        {"role": "system", "content": "You are GRID, a system agent. Respond concisely."},
                        {"role": "user", "content": msg}
                    ])
                    reply_text = resp["message"]["content"].strip()
                    reply_text = _grid_tools()._strip_markdown(reply_text)
                    log.append(f"[>] LLM: {reply_text[:500]}")
                except Exception as e:
                    reply_text = f"[Error: {e}]"
                reply = f"\x1b[92m[\x1b[0m{_dt.datetime.now().strftime('%H:%M:%S')}\x1b[92m] LLM:\x1b[0m {reply_text}\n" + prompt_str
                conn.send(reply.encode())
            else:
                reply = _grid_tools().read_input(f"  [{M}]Your reply to {addr[0]}[/]")
                if reply.lower() in ("bye", "quit", "exit", "/quit", "/exit"):
                    conn.send(b"\x1b[92m[*] Operator disconnected. Goodbye.\n\x1b[0m")
                    log.append(f"[-] Operator ended chat: '{reply}'")
                    _grid_tools().console.print(f"  [{M}][-] You ended the chat.[/]")
                    break
                conn.send((f"\x1b[92m[\x1b[0m{_dt.datetime.now().strftime('%H:%M:%S')}\x1b[92m] You:\x1b[0m {reply}\n" + prompt_str).encode())
                log.append(f"[>] Operator: {reply[:200]}")
        conn.close()
        s.close()
        log.append("[*] Chat session ended.")
        _save_log(log, port)
        return "\n".join(log)
    except _sk.timeout:
        return f"[-] Chat on port {port} timed out (no connection within {timeout}s)."
    except Exception as e:
        return f"[-] Chat error: {e}"

@staticmethod
def _comms(query: str) -> str:
    q = query.strip().lower()
    if not q or q in ("help", "-h", "--help", "?"):
        return (
            "  COMMS COMMAND REFERENCE\n"
            "  " + "=" * 50 + "\n\n"
            "  COMMAND                          WHAT IT DOES\n"
            "  " + "-" * 70 + "\n"
            "  nc_listen <port>                 TCP/UDP listener (--udp, --ssl, --hex, --response)\n"
            "  nc_connect <host> <port>         TCP/UDP client (--ssl, --hex, --wait, --send)\n"
            "  nc_scan <host> <ports>           Port scanner (--top N, --banner, --threads)\n"
            "  nc_banner_grab <host> <port>     Grab service banner (--ssl, --probe)\n"
            "  nc_transfer send/recv <file>     File transfer over TCP\n"
            "  nc_proxy <port> <host> <port>    TCP proxy/forwarder\n"
            "  nc_chat <port>                   Netcat chat (--llm, --relay, --connect)\n"
            "  telegram_send <message>          Send message via Telegram bot\n"
            "  telegram_status                  Check Telegram bot status\n"
            "  email_send <to> <subj> [body]    Send email via SMTP\n"
            "  pb_status                        Check PocketBase server status\n"
            "  pb_sync                          Sync history to PocketBase\n"
            "  pb_upload <path>                 Upload file to PocketBase\n"
         "  radio <subcommand>               HAM radio / SDR (type 'radio help') \n"
         "  satellite <subcommand>           Satellite tracking (type 'satellite help') \n"
         "  micro <subcommand>               Microcontroller (type 'micro help') \n\n"
         "  DASHBOARD (/comms menu)\n"
            "  " + "-" * 70 + "\n"
            "  /comms                           Configure Telegram/Email interactively\n\n"
            "  These tools let you communicate via netcat (raw TCP/UDP), Telegram,\n"
            "  email, and manage PocketBase for data persistence.\n"
        )
    # If a specific query is given, try routing to the right tool
    tool_map = {
        "listen": "nc_listen",
        "connect": "nc_connect",
        "scan": "nc_scan",
        "banner": "nc_banner_grab",
        "transfer": "nc_transfer",
        "proxy": "nc_proxy",
        "chat": "nc_chat",
        "telegram": "telegram_send",
        "email": "email_send",
        "radio": "radio_main",
        "satellite": "satellite_main",
    }
    for key, tool in tool_map.items():
        if q.startswith(key):
            rest = q[len(key):].strip().lstrip(":").strip()
            fn = getattr(Tools, "_" + tool.replace("_send", "").replace("_status", ""), None)
            if fn:
                try:
                    return fn(rest or "")
                except Exception as e:
                    return f"Error running {tool}: {e}"
    return _tools()._comms("help")
