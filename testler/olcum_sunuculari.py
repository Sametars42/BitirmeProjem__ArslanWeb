"""Gecikme olcumunu dogrulamak icin yerel sahte sunucular: sunucu tarafi gecikmeleri BILINIR, olcum bunlara yakin cikmali.

HTTP  :80   -> HTTP_MS sonra 301 (https'e yonlendirme)
HTTPS :443  -> ClientHello'dan sonra TLS_ON_MS bekler, istekten sonra HTTPS_MS bekleyip 200 doner (kendinden imzali sertifika)
TCP   :PORT -> baglantiyi kabul eder ve tutar
Yalniz test icindir; 80/443 icin root gerekir (yoksa ilgili sunucu baslatilmaz).
"""
import os
import socket
import ssl
import subprocess
import tempfile
import threading
import time


def sertifika():
    d = tempfile.mkdtemp(prefix="olcum-")
    k, c = os.path.join(d, "k.pem"), os.path.join(d, "c.pem")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", k, "-out", c, "-days", "2",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"],
                   check=True, capture_output=True)
    return c, k


class Sunucu:
    def __init__(self, port, isleyici, adres="127.0.0.1"):
        self.s = socket.socket(); self.s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.s.bind((adres, port)); self.s.listen(64); self.port = self.s.getsockname()[1]; self.acik = True
        self.isleyici = isleyici
        threading.Thread(target=self.dongu, daemon=True).start()

    def dongu(self):
        while self.acik:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=self._is, args=(c,), daemon=True).start()

    def _is(self, c):
        try:
            self.isleyici(c)
        except Exception:
            pass
        finally:
            try: c.close()
            except OSError: pass

    def kapat(self):
        self.acik = False
        self.s.close()


def _oku(c):
    veri = b""
    while b"\r\n\r\n" not in veri:
        p = c.recv(4096)
        if not p:
            break
        veri += p
    return veri


def http_sunucu(port=80, ms=40, durum=b"301 Moved Permanently", konum=b"https://localhost/"):
    def isle(c):
        _oku(c); time.sleep(ms / 1000)
        c.sendall(b"HTTP/1.1 " + durum + b"\r\nLocation: " + konum + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    return Sunucu(port, isle)


def https_sunucu(port=443, on_ms=50, ms=30, sert=None, cevap=b"200 OK"):
    c0, k0 = sert or sertifika()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(c0, k0)

    def isle(c):
        c.recv(1, socket.MSG_PEEK)          # ClientHello gelsin; gecikme bundan SONRA baslar (gercek sunucu gibi)
        time.sleep(on_ms / 1000)
        s = ctx.wrap_socket(c, server_side=True)
        _oku(s); time.sleep(ms / 1000)
        s.sendall(b"HTTP/1.1 " + cevap + b"\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
    return Sunucu(port, isle)


def tcp_sunucu(port=0, bekle=2):
    return Sunucu(port, lambda c: time.sleep(bekle))


def sessiz_sunucu(port=0, bekle=30):
    """Baglanti kabul eder ama hic yanit vermez (okuma zaman asimi testi)."""
    return Sunucu(port, lambda c: (_oku(c), time.sleep(bekle)))
