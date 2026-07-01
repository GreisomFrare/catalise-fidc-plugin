"""
Wrapper HTTP para todas as chamadas à API Catálise.
Retorna sempre o corpo JSON parseado — nunca lança exceção silenciosamente.
"""
import requests


def _headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }


def _url(base_url, modulo, versao, metodo):
    base = base_url.rstrip("/")
    return f"{base}/modulos/{modulo}/{versao}/{metodo}.php"


def testar_conexao(base_url, token):
    url = base_url.rstrip("/") + "/modulos/000"
    resp = requests.get(url, headers=_headers(token), timeout=10)
    return resp.status_code, resp.text


# ── Express v4 ──────────────────────────────────────────────────────────────

def express_enviar_titulo(base_url, token, payload):
    url = _url(base_url, "express", "v4", "titulo")
    resp = requests.put(url, json=payload, headers=_headers(token), timeout=30)
    return resp.json()


def express_fechar_operacao(base_url, token, payload):
    url = _url(base_url, "express", "v4", "fechar_operacao")
    resp = requests.put(url, json=payload, headers=_headers(token), timeout=30)
    return resp.json()


# ── Connect v5 ───────────────────────────────────────────────────────────────

def connect_comprados(base_url, token, data_ini, data_fim, pg=1):
    url = _url(base_url, "connect", "v5", "comprados")
    params = {"dataCompraIni": data_ini, "dataCompraFim": data_fim, "pg": pg}
    resp = requests.get(url, params=params, headers=_headers(token), timeout=30)
    return resp.json()


def connect_finalizados(base_url, token, data_ini, data_fim, pg=1):
    url = _url(base_url, "connect", "v5", "finalizados")
    params = {"dataCompraIni": data_ini, "dataCompraFim": data_fim, "pg": pg}
    resp = requests.get(url, params=params, headers=_headers(token), timeout=30)
    return resp.json()


def connect_removidos(base_url, token, data_envio):
    url = _url(base_url, "connect", "v5", "removidos")
    params = {"dataEnvio": data_envio}
    resp = requests.get(url, params=params, headers=_headers(token), timeout=30)
    return resp.json()


# ── Baixa Título v3 ─────────────────────────────────────────────────────────

def baixa_enviar_titulo(base_url, token, payload):
    url = _url(base_url, "baixaTitulo", "v3", "titulo")
    resp = requests.put(url, json=payload, headers=_headers(token), timeout=30)
    return resp.json()


def baixa_fechar_operacao(base_url, token, payload):
    url = _url(base_url, "baixaTitulo", "v3", "fechar_operacao")
    resp = requests.put(url, json=payload, headers=_headers(token), timeout=30)
    return resp.json()
