"""
Transferência de uma pasta inteira por TCP, com SHA-256 em cada arquivo.

Lado que tem os arquivos (servidor):
    python FolderTransfer.py serve "C:\\caminho\\da\\pasta" --port 5000 --token SEGREDO

Lado que recebe (cliente):
    python FolderTransfer.py fetch 192.168.15.189 --port 5000 --token SEGREDO --dest "C:\\destino"

Protocolo: cada mensagem de controle é JSON precedido de 8 bytes com o tamanho (big-endian).
  1. cliente -> servidor: {"token": ...}
  2. servidor -> cliente: {"files": [{"path", "size", "sha256"}, ...]}
  3. cliente -> servidor: {"need": [caminhos que faltam ou estão diferentes]}
  4. servidor -> cliente: bytes brutos de cada arquivo de "need", na ordem da lista.
  5. cliente confere o SHA-256 de cada arquivo recebido.

Se a conexão cair, rode o fetch de novo: os arquivos já corretos são pulados.
Não há criptografia: use somente na sua rede local.
Usa só a biblioteca padrão do Python 3.
"""

import argparse
import hashlib
import json
import socket
import struct
import sys
from pathlib import Path

CHUNK = 1024 * 1024
HEADER = struct.Struct("!Q")
TIMEOUT = 300


def send_json(sock, obj):
    data = json.dumps(obj).encode("utf-8")
    sock.sendall(HEADER.pack(len(data)) + data)


def recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(min(CHUNK, n - len(buf)))
        if not chunk:
            raise ConnectionError("conexão fechada pelo outro lado")
        buf += chunk
    return bytes(buf)


def recv_json(sock):
    (n,) = HEADER.unpack(recv_exact(sock, HEADER.size))
    return json.loads(recv_exact(sock, n).decode("utf-8"))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def build_manifest(root):
    files = []
    for p in sorted(root.rglob("*")):
        if p.is_file():
            files.append({
                "path": p.relative_to(root).as_posix(),
                "size": p.stat().st_size,
                "sha256": sha256_file(p),
            })
    return files


def safe_target(dest, rel):
    target = (dest / rel).resolve()
    if dest not in target.parents:
        raise ValueError(f"caminho inválido recebido do servidor: {rel}")
    return target


# ---------------- servidor ----------------

def handle_client(conn, root, manifest, token):
    request = recv_json(conn)
    if request.get("token") != token:
        print("Token inválido, conexão recusada.")
        return

    send_json(conn, {"files": manifest})
    need = recv_json(conn)["need"]
    by_path = {f["path"]: f for f in manifest}

    total = sum(by_path[p]["size"] for p in need)
    print(f"Enviando {len(need)} arquivos ({total / 1e9:.2f} GB)...")
    for rel in need:
        info = by_path.get(rel)
        if info is None:
            raise ValueError(f"cliente pediu arquivo fora do manifesto: {rel}")
        remaining = info["size"]
        with open(root / rel, "rb") as f:
            while remaining:
                block = f.read(min(CHUNK, remaining))
                if not block:
                    raise IOError(f"arquivo mudou durante o envio: {rel}")
                conn.sendall(block)
                remaining -= len(block)
        print("enviado:", rel)
    print("Envio concluído.")


def serve(folder, port, token):
    root = Path(folder).resolve()
    if not root.is_dir():
        sys.exit(f"Pasta não encontrada: {root}")

    print("Calculando SHA-256 dos arquivos (pode demorar)...")
    manifest = build_manifest(root)
    total = sum(f["size"] for f in manifest)
    print(f"{len(manifest)} arquivos, {total / 1e9:.2f} GB.")
    print(f"Aguardando conexão na porta {port}. Ctrl+C para parar.")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("", port))
        srv.listen(1)
        while True:
            conn, addr = srv.accept()
            with conn:
                conn.settimeout(TIMEOUT)
                print(f"Conexão de {addr[0]}:{addr[1]}")
                try:
                    handle_client(conn, root, manifest, token)
                except Exception as e:
                    print(f"Erro na conexão: {e}")


# ---------------- cliente ----------------

def fetch(host, port, token, dest):
    dest = Path(dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    try:
        return _fetch(host, port, token, dest)
    except (ConnectionError, OSError) as e:
        print(f"\nFalha na conexão: {e}")
        print("Confira o IP, a porta e o token, e se o servidor está rodando. Rode de novo para retomar.")
        return False


def _fetch(host, port, token, dest):
    with socket.create_connection((host, port), timeout=TIMEOUT) as conn:
        send_json(conn, {"token": token})
        files = recv_json(conn)["files"]

        need = []
        for f in files:
            target = safe_target(dest, f["path"])
            if target.is_file() and target.stat().st_size == f["size"] \
                    and sha256_file(target) == f["sha256"]:
                continue
            need.append(f)

        total = sum(f["size"] for f in need)
        print(f"{len(files)} arquivos no servidor, {len(need)} para baixar ({total / 1e9:.2f} GB).")
        send_json(conn, {"need": [f["path"] for f in need]})

        failures = []
        for f in need:
            target = safe_target(dest, f["path"])
            target.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            remaining = f["size"]
            with open(target, "wb") as out:
                while remaining:
                    block = conn.recv(min(CHUNK, remaining))
                    if not block:
                        raise ConnectionError(f"conexão caiu durante: {f['path']}")
                    out.write(block)
                    h.update(block)
                    remaining -= len(block)
            if h.hexdigest() == f["sha256"]:
                print("OK      ", f["path"])
            else:
                print("FALHOU  ", f["path"])
                failures.append(f["path"])

    if failures:
        print(f"\n{len(failures)} arquivo(s) com SHA-256 diferente. Rode de novo para refazê-los.")
        return False
    print("\nTudo certo: todos os arquivos conferem com o SHA-256 do servidor.")
    return True


def main():
    parser = argparse.ArgumentParser(description="Transfere uma pasta por TCP com SHA-256.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="envia uma pasta")
    s.add_argument("pasta")
    s.add_argument("--port", type=int, default=5000)
    s.add_argument("--token", required=True)

    f = sub.add_parser("fetch", help="recebe uma pasta")
    f.add_argument("host")
    f.add_argument("--port", type=int, default=5000)
    f.add_argument("--token", required=True)
    f.add_argument("--dest", required=True)

    args = parser.parse_args()
    if args.cmd == "serve":
        serve(args.pasta, args.port, args.token)
    else:
        sys.exit(0 if fetch(args.host, args.port, args.token, args.dest) else 1)


if __name__ == "__main__":
    main()
